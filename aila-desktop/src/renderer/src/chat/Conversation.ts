/** 对话全文用于记录，口播片段和标签走原有的语音、打字队列。 */
import { cleanSteps, MAX_STEPS, type ChatStep } from '../../../shared/steps'
import { desktopPreview, MAX_CHAT_IMAGES, pictureNote, type ChatContentPart, type ChatErrorCode, type ChatEvent, type ChatMessage, type ChatPicture, type ConfirmAsk, type Emotion, type Gesture, type LiveReply } from '../../../shared/chat'
import type { RemoteChanges, StoredMessage } from '../../../shared/cloud'
import type { Mouth } from '../avatar/types'
import type { Behavior } from '../behavior/Behavior'
import { lines } from '../persona/lines'
import { sentenceCut, speakableLength } from '../voice/sentences'
import { confirmIntent } from './confirmIntent'
import { t } from '../i18n'
import type { Spot } from '../../../shared/move'
import type { ChatStream, ChatTransport } from './transport'

type Item =
  | { kind: 'char'; ch: string; save: boolean }
  | { kind: 'emotion'; name: Emotion }
  | { kind: 'action'; name: Gesture }
  | { kind: 'status'; text: string }
  /** 问完「要我……吗？」，轮到这里时显示「好 / 不要」 */
  | { kind: 'ask'; ask: ConfirmAsk }

/** 让她出声：合成一句、播放一句。没有或关掉时她只打字 */
export interface Voice {
  readonly enabled: boolean
  synthesize(text: string): Promise<AudioBuffer | null>
  /** 返回是否真的出声了（浏览器可能不让） */
  play(buffer: AudioBuffer): boolean
  stop(): void
  readonly playing: boolean
  mouth(): Mouth
}

/** 出声时按句处理：一句合成好、轮到它，才开始播放并显示文字 */
interface Sentence {
  items: Item[]
  text: string
  /** undefined：还在合成；null：没有声音（合成失败或没有能念的字），按打字节奏显示 */
  audio?: AudioBuffer | null
  requested: boolean
}

interface Current {
  items: Item[]
  chars: number
  revealed: number
  t: number
  duration: number
  voiced: boolean
}

/** 进度提示太长会把气泡撑满，截短 */
const MAX_STATUS_CHARS = 24
/** 进度提示至少显示这么久，工具返回很快时也看得清她在干什么 */
const STATUS_MIN_SECONDS = 0.8

/** 打字速度：不管网络一次来多少字，都按这个节奏一个个说出来 */
const CHARS_PER_SECOND = 18
const LONG_PAUSE = 0.32 // 句号、问号、省略号后
const SHORT_PAUSE = 0.12 // 逗号、顿号后
const LONG_STOPS = '。！？!?…'
const SHORT_STOPS = '，、,；;：:'
/** 出声时提前合成几句：播当前句时下一句已经在合成 */
const PREFETCH = 2
/**
 * 发给 AI 服务的最多这么多条。服务那边自己再按它的窗口（AILA_MAX_HISTORY，默认 40 句）裁：
 * 滑出窗口的那段它在后台写成摘要存进记忆库，以后每次带上，聊了一下午她还记得上午说的事。
 * 以前这里也裁到 40，服务那边永远看不到滑出去的话，摘要一次都没触发过。
 */
const MAX_HISTORY = 160
/** 超过上限时一次丢掉这么多条（服务那边已经摘要过了）：开头隔好几轮才变一次，请求不会每轮都变 */
const HISTORY_CHUNK = 40

/** 对话记录太长时从前面一次丢一批（不是每次丢一条）；真正发给大模型的窗口见 aila-ai routes/chat.py 的 build_messages */
export function trimHistory<T>(list: T[], max = MAX_HISTORY, chunk = HISTORY_CHUNK): T[] {
  return list.length > max ? list.slice(-(max - chunk)) : list
}

/**
 * 一轮轮对话：发消息、收流式回复、把文字按说话节奏放出来，
 * 表情和动作标签排在文字中间，说到那里才触发，和那句话同步。
 *
 * 两种节奏：
 * - 只打字：每秒 18 个字，标点后停顿
 * - 出声：按句合成语音，一句的文字随着这句声音的长度逐字显示，口型由声音驱动
 */
export class Conversation {
  /** holdMs 为 null 表示一直显示（还在说），否则多少毫秒后收起气泡 */
  onBubble: (text: string, holdMs: number | null, fullText?: string) => void = () => {}
  /** 这次回复说完了（正常结束或出错，不包括被打断） */
  onReplyEnd: () => void = () => {}
  /** 开口了：第一句声音开始播放，或第一个字显示出来 */
  onFirstWords: () => void = () => {}
  /** 一句话正式进入对话记录：交给主进程保存和同步 */
  onCommit: (m: StoredMessage) => void = () => {}
  /** 开始 / 结束等用户确认（界面显示或收起「好 / 不要」） */
  onAsk: (ask: ConfirmAsk | null) => void = () => {}
  /** 回复里让她走到屏幕上的某个位置（[go-topright]）：收到就走，不等这句念完 */
  onMove: (spot: Spot) => void = () => {}
  /** 正在说的这句回复有进展（主窗口的对话页实时显示）：等第一个字、收到字、在查东西、要你确认、说完、出错 */
  onLive: (reply: LiveReply) => void = () => {}
  /** 从对话记录里删掉一句（重说一遍、改了再发）：交给主进程删、同步 */
  onRemove: (id: string) => void = () => {}
  /** 她这句回答做了哪几步（查了什么、读了哪些网页）：跟着这句回答记下来 */
  onSteps: (id: string, steps: ChatStep[]) => void = () => {}

  /** 对话记录：带 id 和时间，方便本地保存、多设备合并 */
  private history: StoredMessage[] = []
  /** 图片留在这一窗口的最近两张，历史记录与同步仍只保存文字和 OCR。 */
  private pictureMessages = new Map<string, ChatContentPart[]>()
  private stream: ChatStream | null = null
  private shown = ''
  /**
   * 服务收完后存全文（保留表情和动作标签），收完前打断或出错只存已经说出口的部分。
   * 气泡展开用不带标签的全文。
   */
  private transcript = ''
  private delivered = ''
  private fullText = ''
  private hasSummary = false
  private hasDetails = false
  private moreHint = false
  private lastTextSpoken = true
  private gestures: Extract<Item, { kind: 'emotion' | 'action' }>[] = []
  /** 正在搜索、阅读时显示在气泡最后一行；她开口说下一句时清掉。不算说出口的话，不进历史 */
  private status = ''
  private committed = false
  private receiving = false
  private receivedDone = false
  private replying = false
  /** 不是大模型的回复（比如被唤醒时说的「我在」），不进历史 */
  private announcing = false
  private pause = 0
  private spokeYet = false
  /** 正在等用户回答的确认 */
  private ask: ConfirmAsk | null = null
  /** 已经结束的确认（用户回答了、超时了）：还排在队列里的按钮不再显示 */
  private endedAsks = new Set<string>()
  private livePhase: LiveReply['phase'] = 'done'
  private liveStatus = ''
  /** 这次回答做了哪几步 */
  private steps: ChatStep[] = []

  // 只打字
  private queue: Item[] = []
  private budget = 0

  // 出声
  private voiced = false
  private sentences: Sentence[] = []
  private building: Item[] = []
  private buildingText = ''
  private sentenceCount = 0
  private current: Current | null = null
  private recent: string[] = []

  constructor(
    private behavior: Behavior,
    private transport: ChatTransport,
    private voice: Voice | null = null
  ) {}

  /** 正在回复（包括等待第一个字和说话中） */
  get busy(): boolean {
    return this.replying
  }

  /** 正在和用户对话（不算她自己念的固定台词）：这时候别的事不插嘴 */
  get chatting(): boolean {
    return this.replying && !this.announcing
  }

  /** 正在出声 */
  get audible(): boolean {
    return this.voice?.playing ?? false
  }

  /** 最近说的两句（判断听到的是不是自己的回声） */
  get recentSpeech(): string {
    return this.recent.join('')
  }

  get messages(): readonly ChatMessage[] {
    return this.history.map(({ role, content, id }) => ({ role, content, id }))
  }

  /** 正在等用户回答的确认（没有时为 null） */
  get asking(): ConfirmAsk | null {
    return this.ask
  }

  /** 用户回答了确认（点按钮，或者打字、说话被认出是在回答）。没有在等确认时返回 false */
  answer(approved: boolean, remember = false): boolean {
    const ask = this.ask
    if (!ask) return false
    this.endedAsks.add(ask.id)
    this.setAsk(null)
    if (approved) this.behavior.gesture('nod')
    this.behavior.setThinking(true) // 等结果：同意了要去执行，不同意她也要回一句
    void this.transport.confirm(ask.id, approved, remember && ask.rememberWindow === true).then((ok) => {
      if (!ok) console.warn('[chat] 这个确认已经结束了', ask.id)
    })
    return true
  }

  /** 打字或说的话：是在回答确认就处理掉并返回 true；否则调用方照常当成新的一句话 */
  answerText(text: string): boolean {
    if (!this.ask) return false
    const intent = confirmIntent(text)
    return intent !== null && this.answer(intent === 'yes')
  }

  /** 启动时恢复上次的对话记录 */
  restore(saved: StoredMessage[]): void {
    this.history = trimHistory(saved.filter((m) => !m.deleted))
    this.pictureMessages.clear()
  }

  /** 别的设备说的话同步过来了（或者记录被删了、退出登录清空了） */
  applyRemote(changes: RemoteChanges): void {
    if (changes.removed.includes('*')) {
      this.history = []
      this.pictureMessages.clear()
      return
    }
    const removed = new Set(changes.removed)
    const known = new Set(this.history.map((m) => m.id))
    const merged = this.history.filter((m) => !removed.has(m.id))
    for (const m of changes.added) {
      if (!known.has(m.id) && !m.deleted) merged.push(m)
    }
    merged.sort((a, b) => (a.createdAt < b.createdAt ? -1 : a.createdAt > b.createdAt ? 1 : 0))
    this.history = trimHistory(merged)
    this.prunePictures()
  }

  /** heard：这句话是听来的（语音），气泡里先复述一下，让用户知道她听对了没有 */
  send(text: string, heard = false, pictures: ChatPicture[] = []): void {
    this.begin(false)
    const images = pictures.slice(-MAX_CHAT_IMAGES)
    const content = images.length ? [text, ...images.map(({ ocr }) => pictureNote(ocr))].filter(Boolean).join('\n').slice(0, 8000) : text
    const message = this.record('user', content)
    if (images.length) {
      const parts: ChatContentPart[] = text ? [{ type: 'text', text }] : []
      parts.push(...images.map(({ url, ocr }) => ({ type: 'image_url' as const, image_url: { url }, ocr })))
      this.pictureMessages.set(message.id, parts)
      this.prunePictures()
    }
    this.startReply(heard ? text : null)
  }

  private prunePictures(): void {
    let remaining = MAX_CHAT_IMAGES
    const visible = new Set(this.history.map(({ id }) => id))
    for (const [id, saved] of [...this.pictureMessages].reverse()) {
      if (!visible.has(id) || !remaining) {
        this.pictureMessages.delete(id)
        continue
      }
      const parts = [...saved]
      for (let i = parts.length - 1; i >= 0; i--) {
        const part = parts[i]
        if (part.type !== 'image_url') continue
        if (remaining) remaining--
        else parts[i] = { type: 'text', text: pictureNote(part.ocr) }
      }
      this.pictureMessages.set(id, parts)
    }
  }

  /**
   * 让她把上一次的回答重说一遍：删掉她上一次的回答，拿同样的上文再问一次。
   * 正在说、最后一句不是她的回答（或者前面不是你说的话）时什么都不做
   */
  regenerate(): boolean {
    if (this.replying) return false
    const n = this.history.length
    const last = this.history[n - 1]
    if (!last || last.role !== 'assistant' || this.history[n - 2]?.role !== 'user') return false
    this.history.pop()
    this.onRemove(last.id)
    this.begin(false)
    this.startReply(null)
    return true
  }

  /** 改一下你上一句再发：删掉你上一句和她后面的回答，发改过的这句 */
  editLast(text: string, pictures: ChatPicture[] = []): boolean {
    if (this.replying || (!text.trim() && !pictures.length)) return false
    const i = this.history.map((m) => m.role).lastIndexOf('user')
    if (i < 0) return false
    for (const m of this.history.splice(i)) {
      this.pictureMessages.delete(m.id)
      this.onRemove(m.id)
    }
    this.send(text, false, pictures)
    return true
  }

  /** heardText：听来的那句（气泡里先复述），null 就只显示「……」 */
  private startReply(heardText: string | null): void {
    this.receiving = true
    this.behavior.setThinking(true)
    this.onBubble(heardText !== null ? `「${heardText}」\n……` : '……', null)
    // 复制一份普通对象，跨进程传输不能带 Vue 的响应式代理
    const snapshot = this.history.map((m) => ({ role: m.role, content: this.pictureMessages.get(m.id) ?? m.content, id: m.id }))
    this.stream = this.transport.start(snapshot, (ev) => this.onEvent(ev))
    this.liveStatus = ''
    this.emitLive('waiting')
  }

  /** 说一句固定台词（不经过大模型，不进历史），出声设置和正常回复一样 */
  announce(text: string): void {
    this.begin(true)
    this.receiving = true
    this.onEvent({ type: 'text', text: t(text) }) // 固定台词：英文界面时换成英文（中文原文是键，不认识的原样）
    this.onEvent({ type: 'done' })
  }

  /** 打断当前回复：服务收完后保留全文，否则只记已经说出口的部分 */
  interrupt(): void {
    if (!this.replying) return
    this.stream?.cancel()
    this.stream = null
    this.receiving = false
    this.commit()
    this.stopAll()
    this.replying = false
    this.emitLive('done')
  }

  /** 每帧调用 */
  tick(dt: number): void {
    if (!this.replying) return
    if (this.voiced) this.tickVoiced(dt)
    else this.tickTyped(dt)
  }

  // ---------- 只打字 ----------

  private tickTyped(dt: number): void {
    if (this.queue.length === 0) {
      this.behavior.setTalking(false)
      if (!this.receiving) this.finish()
      return
    }

    if (!this.status) this.behavior.setThinking(false) // 显示进度时保持思考的样子
    if (this.pause > 0) {
      this.pause -= dt
      this.behavior.setTalking(false)
      return
    }

    this.budget = Math.min(this.budget + dt * CHARS_PER_SECOND, 2)
    let changed = false
    while (this.queue.length > 0 && this.pause <= 0) {
      const item = this.queue[0]
      if (item.kind === 'char') {
        if (this.budget < 1) break
        this.budget -= 1
        if (LONG_STOPS.includes(item.ch)) this.pause = LONG_PAUSE
        else if (SHORT_STOPS.includes(item.ch)) this.pause = SHORT_PAUSE
      }
      changed = this.consume(item) || changed
      this.queue.shift()
    }
    if (changed) this.showReply()
    this.behavior.setTalking(this.pause <= 0 && this.queue.length > 0)
  }

  // ---------- 出声 ----------

  private tickVoiced(dt: number): void {
    if (!this.current && !this.startNextSentence(dt)) return
    const c = this.current!
    c.t += dt
    // 文字比声音稍快一点显示完，免得声音说完了字还没出来
    const target = c.chars && Math.min(c.chars, Math.ceil((c.chars * c.t) / Math.max(0.05, c.duration * 0.9)))
    let changed = false
    while (c.items.length > 0 && (c.items[0].kind !== 'char' || c.revealed < target)) {
      const item = c.items.shift()!
      if (item.kind === 'char') c.revealed++
      changed = this.consume(item) || changed
    }
    if (changed) this.showReply()

    if (c.voiced) this.behavior.setMouth(this.voice!.mouth())
    else this.behavior.setTalking(c.items.length > 0)

    // 正常靠播放结束判断；万一没收到结束通知，超过时长 1 秒也算说完，不会卡住
    const soundOver = c.voiced ? !this.voice!.playing || c.t > c.duration + 1 : c.t >= c.duration
    if (c.items.length === 0 && soundOver) {
      this.current = null
      this.behavior.setMouth(null)
      this.behavior.setTalking(false)
    }
  }

  /** 轮到下一句：合成好了就开始播放。返回是否有句子在进行 */
  private startNextSentence(dt: number): boolean {
    if (this.pause > 0) {
      this.pause -= dt
      return false
    }
    const next = this.sentences[0]
    if (!next) {
      this.behavior.setTalking(false)
      if (!this.receiving) this.finish()
      return false
    }
    if (next.audio === undefined) {
      this.request(next) // 还在合成，等着
      return false
    }

    this.sentences.shift()
    const chars = next.items.filter((i) => i.kind === 'char').length
    const voiced = next.audio ? this.voice!.play(next.audio) : false
    if (chars > 0) {
      this.behavior.setThinking(false)
      this.firstWords()
    }
    this.current = {
      items: [...next.items],
      chars,
      revealed: 0,
      t: 0,
      duration: voiced ? next.audio!.duration : chars / CHARS_PER_SECOND + (chars ? LONG_PAUSE : 0),
      voiced
    }
    if (next.text) this.recent = [...this.recent, next.text].slice(-2)
    this.prefetch()
    return true
  }

  /** 收到一个字：攒成句子，句子完整了就去合成 */
  private pushChar(item: Extract<Item, { kind: 'char' }>): void {
    const cut = sentenceCut(this.buildingText, item.ch, this.sentenceCount)
    if (cut === 'before') this.closeSentence()
    this.building.push(item)
    this.buildingText += item.ch
    if (cut === 'after') this.closeSentence()
  }

  /** force：没有字（只有标签）也要结束这句；否则标签留给下一句 */
  private closeSentence(force = false): void {
    if (this.building.length === 0 || (!this.buildingText && !force)) return
    const s: Sentence = { items: this.building, text: this.buildingText, requested: false }
    if (speakableLength(s.text) === 0) {
      s.audio = null
      s.requested = true
    }
    this.sentences.push(s)
    this.building = []
    this.buildingText = ''
    this.sentenceCount++
    this.prefetch()
  }

  private prefetch(): void {
    for (const s of this.sentences.slice(0, PREFETCH)) this.request(s)
  }

  private request(s: Sentence): void {
    if (s.requested) return
    s.requested = true
    this.voice!.synthesize(s.text).then(
      (audio) => (s.audio = audio),
      (err) => {
        console.warn('[voice] 合成失败，这句改为只显示文字', err)
        s.audio = null
      }
    )
  }

  // ---------- 共用 ----------

  private begin(announcing: boolean): void {
    this.interrupt()
    this.stopAll()
    this.shown = ''
    this.transcript = ''
    this.delivered = ''
    this.fullText = ''
    this.hasSummary = false
    this.hasDetails = false
    this.moreHint = false
    this.lastTextSpoken = true
    this.status = ''
    this.committed = false
    this.receivedDone = false
    this.announcing = announcing
    this.pause = 0
    this.budget = 0
    this.spokeYet = false
    this.endedAsks.clear()
    this.steps = []
    this.replying = true
    this.voiced = this.voice?.enabled ?? false
    this.behavior.attend()
  }

  private setAsk(ask: ConfirmAsk | null): void {
    if (this.ask === ask) return
    this.ask = ask
    this.onAsk(ask)
    this.emitLive()
  }

  /** 让一个条目生效（字显示出来、标签触发）。返回气泡内容是否变了 */
  private consume(item: Item): boolean {
    switch (item.kind) {
      case 'emotion':
        this.behavior.emote(item.name)
        this.delivered += `[${item.name}]`
        return false
      case 'action':
        this.behavior.gesture(item.name)
        this.delivered += `[${item.name}]`
        return false
      case 'status':
        // 说完「我查一下」才显示进度，然后摆出思考的样子等结果
        this.status = item.text
        this.behavior.setThinking(true)
        this.pause = STATUS_MIN_SECONDS
        return true
      case 'char':
        this.status = ''
        this.shown += item.ch
        if (item.save) this.delivered += item.ch
        if (!this.voiced) this.firstWords()
        return true
      case 'ask':
        // 问完了，显示按钮等回答；回复流在 AI 服务那边暂停着
        if (this.endedAsks.has(item.ask.id)) return false
        this.status = ''
        this.behavior.setThinking(false)
        this.setAsk(item.ask)
        return true
    }
  }

  private firstWords(): void {
    if (this.spokeYet) return
    this.spokeYet = true
    this.onFirstWords()
  }

  private bubbleText(): string {
    if (!this.status) return this.shown
    const s = this.status.length > MAX_STATUS_CHARS ? this.status.slice(0, MAX_STATUS_CHARS) + '…' : this.status
    return `${this.shown}${this.shown ? '\n' : ''}（${s}……）`
  }

  private showReply(holdMs: number | null = null): void {
    const summary = this.bubbleText() || (this.hasDetails ? '……' : '')
    this.onBubble(summary, holdMs, this.hasDetails ? this.fullText : undefined)
  }

  private queueText(text: string, save: boolean): void {
    for (const ch of text) {
      const item = { kind: 'char' as const, ch, save }
      if (this.voiced) this.pushChar(item)
      else this.queue.push(item)
    }
  }

  private queueGestures(spoken: boolean): void {
    if (spoken) {
      if (this.voiced) this.building.push(...this.gestures)
      else this.queue.push(...this.gestures)
    }
    this.gestures = []
  }

  private onEvent(ev: ChatEvent): void {
    if (!this.receiving) return
    switch (ev.type) {
      case 'text':
        if (ev.text) {
          this.transcript += ev.text
          this.fullText += ev.text
          this.liveStatus = ''
          this.emitLive('streaming')
          this.lastTextSpoken = ev.spoken !== false
          if (!this.lastTextSpoken || ev.text.trim()) this.queueGestures(this.lastTextSpoken)
          if (this.lastTextSpoken) {
            this.hasSummary ||= Boolean(ev.text.trim())
            this.queueText(ev.text, true)
          } else if (this.hasDetails || ev.text.trim()) {
            this.hasDetails = true
            this.showReply()
          }
        }
        if (ev.hint === 'more' && !this.moreHint) {
          this.moreHint = true
          this.queueGestures(false)
          // 单独念固定提示，也让它在气泡里有自己的一行；不记进对话。
          if (this.hasSummary) this.queueText('\n', false)
          this.queueText(t(lines.chatMore), false)
        }
        break
      case 'move':
        this.transcript += `[go-${ev.spot}]` // 记进历史，下一轮大模型看到的是它自己说的原话
        this.onMove(ev.spot)
        break
      case 'emotion':
      case 'action':
        this.transcript += `[${ev.name}]`
        this.gestures.push(ev.type === 'emotion' ? { kind: 'emotion', name: ev.name } : { kind: 'action', name: ev.name })
        break
      case 'status': {
        const item: Item = { kind: 'status', text: ev.text }
        this.liveStatus = ev.text
        this.emitLive()
        this.queueGestures(this.lastTextSpoken)
        if (this.voiced) {
          this.closeSentence(true)
          this.sentences.push({ items: [item], text: '', audio: null, requested: true })
        } else {
          this.queue.push(item)
        }
        break
      }
      case 'confirm': {
        // 先问一句（和平常说话一样打字或出声），问完再显示按钮；具体内容只显示，不念
        this.queueGestures(this.lastTextSpoken)
        this.onEvent({ type: 'action', name: 'tilt' })
        this.onEvent({ type: 'text', text: lines.confirmAsk(ev.action) })
        const image = desktopPreview(ev.image)
        const ask: Item = { kind: 'ask', ask: { id: ev.id, skill: ev.skill, action: ev.action, detail: ev.detail,
          ...(image ? { image } : {}), ...(ev.rememberWindow === true ? { rememberWindow: true } : {}) } }
        if (this.voiced) {
          this.closeSentence(true)
          this.sentences.push({ items: [ask], text: '', audio: null, requested: true })
        } else {
          this.queue.push(ask)
        }
        break
      }
      case 'step':
        if (this.steps.length < MAX_STEPS && ev.label) {
          this.steps.push(...cleanSteps([ev]))
          this.emitLive()
        }
        break
      case 'memory':
        // 她当场记下、忘掉一件事：对话页上是一条能撤销的，气泡里也说一下
        if (this.steps.length < MAX_STEPS && ev.label) {
          this.steps.push({ label: ev.label, links: [], ...(ev.undo ? { memory: { undo: ev.undo } } : {}) })
          this.emitLive()
          const item: Item = { kind: 'status', text: ev.label }
          if (this.voiced) {
            this.closeSentence(true)
            this.sentences.push({ items: [item], text: '', audio: null, requested: true })
          } else {
            this.queue.push(item)
          }
        }
        break
      case 'confirm_end':
        // 回答过了，或者等太久 AI 服务那边放弃了
        this.endedAsks.add(ev.id)
        if (this.ask?.id === ev.id) this.setAsk(null)
        break
      case 'done':
        // 收完了，但可能还没说完：等 tick 把剩下的说完再结束
        this.receiving = false
        this.receivedDone = true
        this.stream = null
        this.queueGestures(this.lastTextSpoken)
        if (this.voiced) this.closeSentence(true)
        this.emitLive('done')
        break
      case 'error':
        this.receiving = false
        this.stream = null
        this.fail(ev.code, ev.message)
        this.emitLive('error', ev.message)
        break
    }
  }

  /** 她自己念的固定台词（「我在」）不算回复，不推 */
  private emitLive(phase?: LiveReply['phase'], error = ''): void {
    if (this.announcing) return
    if (phase) this.livePhase = phase
    this.onLive({ phase: this.livePhase, text: this.fullText, status: this.liveStatus, error, ask: this.ask, steps: this.steps.map((s) => ({ ...s, links: [...s.links] })) })
  }

  private stopAll(): void {
    this.queue = []
    this.voice?.stop()
    this.sentences = []
    this.building = []
    this.buildingText = ''
    this.sentenceCount = 0
    this.current = null
    this.gestures = []
    this.recent = []
    this.setAsk(null) // 回复被打断：AI 服务那边的确认随着流关闭作废，操作不会执行
    this.behavior.setThinking(false)
    this.behavior.setTalking(false)
    this.behavior.setMouth(null)
  }

  private commit(full = false): void {
    const content = full || this.receivedDone ? this.transcript : this.delivered
    if (this.committed || !content || this.announcing) return
    this.committed = true
    const m = this.record('assistant', content)
    if (this.steps.length) this.onSteps(m.id, cleanSteps(this.steps))
  }

  private record(role: StoredMessage['role'], content: string): StoredMessage {
    const m: StoredMessage = { id: crypto.randomUUID(), role, content, createdAt: new Date().toISOString() }
    this.history.push(m)
    this.history = trimHistory(this.history)
    this.onCommit(m)
    return m
  }

  private finish(): void {
    this.commit(true)
    this.setAsk(null)
    this.replying = false
    this.behavior.setTalking(false)
    this.behavior.setMouth(null)
    this.behavior.endReply()
    this.status = ''
    // 什么都没说（比如只调了工具就结束）时收起气泡，不让「……」一直挂着
    if (this.shown || this.hasDetails) this.showReply(Math.min(10000, 2500 + this.shown.length * 80))
    else this.onBubble('', 0)
    this.onReplyEnd()
  }

  private fail(code: ChatErrorCode, detail: string): void {
    console.warn(`[chat] ${code}: ${detail}`)
    this.commit()
    this.stopAll()
    this.replying = false
    this.behavior.endReply()
    this.behavior.react('sad')
    this.behavior.say(lines.chatError[code], 6000)
    this.onReplyEnd()
  }
}
