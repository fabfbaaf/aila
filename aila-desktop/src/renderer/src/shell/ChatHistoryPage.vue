<script setup lang="ts">
/**
 * 对话：在主窗口里也能和她聊，长回答、代码、列表完整排好版；聊过的话按天排，能搜。
 *
 * 为什么这样设计：
 * - 对话只有一份，在桌面上的她那里跑（出声、动作、记忆、桌面上的气泡都在那）。这里打的字交给她去说（chat:say），
 *   她正在说的回复由角色窗口推过来（chat:live）实时显示；说完记进对话记录，这里从记录里显示。所以两边永远是同一段对话
 * - 桌面上的气泡只放短的、念出来的那部分；这里显示全文，按 Markdown 排（agent/markdown.ts：先转义再插固定标签，回复里的 HTML 不会执行）
 * - 她问「要不要……」时这里也有按钮，回答交回给她，只认她正在问的那一个
 * - 每句话能复制；她最后一次的回答能「重说一遍」，你最后一句能「改一下再发」（都交给她那边去做：
 *   删掉记录里原来的那几句、拿同样的上文再问，见 chat/Conversation.ts 的 regenerate / editLast）；代码块一键复制
 * - 她每句回答下面能展开看做了哪几步（查了什么、读了哪些网页）；链接只交「第几句、第几步、第几个」，主进程查出地址再开
 * - 往对话里塞东西：拖文件进来（和拖到她身上一样检查：密钥文件、二进制不看，Excel / PPT 先转成文字，内容打码）、
 *   粘贴截图（本机识字；能看图的模型在你点击发送后也会收到图）、打「@」引用项目或任务（句末加一段引用，她自己去查）
 * - 「开成任务」：输入框里这句话交给任务页，开新任务的弹窗里填好（@ 了项目就在那个项目里），你按回车才开
 */
import { t, lang, dateText } from '../i18n'
import { computed, nextTick, onActivated, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { MAX_CHAT_IMAGES, type ChatPicture, type LiveReply } from '../../../shared/chat'
import { shortLink, type ChatStep } from '../../../shared/steps'
import type { StoredMessage } from '../../../shared/cloud'
import { attachMessage, mentionNote, mentionQuery, ocrBlock, taskFromDraft, type DropInfo, type Mention } from '../../../shared/drop'
import type { ShellRoute } from '../../../shared/shell'
import { renderMarkdown } from '../agent/markdown'
import { bridge } from '../platform/bridge'
import { cleanText, groupHistory, timeOf } from './historyView'
import { chatDraftRequest, chatQueryRequest, newTaskDraft } from './intents'
import BrandMark from '../theme/BrandMark.vue'
import ModelPicker from '../agent/ModelPicker.vue'
import { AILA, chatPick, chatUpdate, samePick, stillLoading, type ModelPick } from '../agent/models'
import type { AgentEngine, ModelGroup } from '../../../shared/agent'

const emit = defineEmits<{ go: [route: ShellRoute] }>()
const messages = ref<StoredMessage[]>([])
/** 她每句回答做了哪几步（按回答的 id；只有本机记过的才有） */
const steps = ref<Record<string, ChatStep[]>>({})
const query = ref('')
const now = ref(new Date())
const live = ref<LiveReply | null>(null)
const draft = ref('')
const scroller = ref<HTMLElement | null>(null)
const focusedMessage = ref('')
const input = ref<HTMLTextAreaElement | null>(null)
const offs: (() => void)[] = []

/** 「这段对话不记」开着没有（主进程管：重启或 30 分钟不说话就自己关） */
const offRecord = ref(false)
async function toggleOffRecord(): Promise<void> {
  if (bridge) offRecord.value = await bridge.chatOffRecord(!offRecord.value)
}
/** 她当场记下、忘掉的几条：显示在回答下面，能撤销；别的步骤收在「她做了几步」里 */
const memorySteps = (list: ChatStep[] | undefined): ChatStep[] => (list ?? []).filter((s) => s.memory)
const toolCount = (list: ChatStep[] | undefined): number => (list ?? []).filter((s) => !s.memory).length
/** 「记下了：……」的前半句换成界面语言 */
function chipText(label: string): string {
  const [head, ...rest] = label.split('：')
  return rest.length ? t('{what}：{text}', { what: t(head), text: rest.join('：') }) : label
}
const undoNote = ref('')
async function undoMemory(token: string): Promise<void> {
  undoNote.value = ''
  if (!(await bridge?.memoryUndo(token))) undoNote.value = t('这次改动已经无法撤销，可以去「记忆」页查看。')
}

/** 还没聊过时给的几句开头：点了只是填进输入框，改完自己发（发出去才花钱） */
const starters = computed(() => [t('你能帮我做些什么？'), t('帮我看看这个报错是怎么回事'), t('下午三点提醒我开会')])

async function useStarter(text: string): Promise<void> {
  draft.value = text
  await nextTick()
  input.value?.focus()
}

const groups = computed(() => groupHistory(messages.value, query.value, now.value, true))
const total = computed(() => messages.value.filter((m) => !m.deleted).length)
const replying = computed(() => live.value?.phase === 'waiting' || live.value?.phase === 'streaming')
/** 回复说完了，但还没记进对话记录（她可能还在念）：先接着显示这段 */
const showLive = computed(() => !!live.value && !query.value && (replying.value || live.value.phase === 'done' || !!live.value.ask))

async function load(): Promise<void> {
  if (!bridge) return
  const stick = nearBottom()
  const [list, done] = await Promise.all([bridge.historyLoad(), bridge.historyStepsLoad()])
  messages.value = list
  steps.value = done
  now.value = new Date()
  // 说完的那句已经记进来了，就不用再单独显示
  if (live.value?.phase === 'done' && !live.value.ask) live.value = null
  if (stick) void toBottom()
}

function nearBottom(): boolean {
  const el = scroller.value
  return !el || el.scrollHeight - el.scrollTop - el.clientHeight < 120
}

async function toBottom(): Promise<void> {
  await nextTick()
  const el = scroller.value
  if (el) el.scrollTop = el.scrollHeight
}

async function jumpToMessage(id: string): Promise<void> {
  query.value = ''
  focusedMessage.value = id
  await nextTick()
  const target = document.getElementById(`chat-message-${id}`)
  target?.focus({ preventScroll: true })
  target?.scrollIntoView({ block: 'center' })
}

async function send(): Promise<void> {
  if (!bridge || sending.value || pasting.value) return
  let text = draft.value.trim()
  if (!text && !attachments.value.length && !pictures.value.length) return
  if (attachments.value.length) {
    sending.value = true
    const files: { name: string; content: string }[] = []
    for (const a of attachments.value) {
      const content = await bridge.chatAttachRead(a.path)
      if (content !== null) files.push({ name: a.name, content })
    }
    sending.value = false
    if (!files.length) {
      hint.value = t('文件读不出来了（可能被移走或者改了），重新拖一次试试')
      return
    }
    text = attachMessage(text, files)
  }
  text = mentionNote(text, mentions.value)
  const images = pictures.value.map((image) => ({ ...image }))
  pictures.value = []
  attachments.value = []
  mentions.value = []
  hint.value = ''
  draft.value = ''
  query.value = ''
  live.value = { phase: 'waiting', text: '', status: '', error: '', ask: null }
  if (editing.value) {
    editing.value = false
    bridge.chatEdit(text, images) // 换掉你上一句和她后面的回答
  } else {
    bridge.sayToAila(text, images) // 她正在说的话会被打断，和在桌面上再说一句一样
  }
  void toBottom()
}

// ---------- 每句话的操作：复制、重说一遍、改一下再发 ----------

/** 刚复制过的那句（按钮上显示「复制好了」一会儿） */
const copied = ref('')
let copiedTimer = 0
async function copyText(key: string, text: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(text)
    copied.value = key
    window.clearTimeout(copiedTimer)
    copiedTimer = window.setTimeout(() => (copied.value = ''), 1500)
  } catch {
    copied.value = ''
  }
}

/** 最后一句是她的回答、前面是你的话：能重说一遍 */
const lastAssistant = computed(() => {
  const list = messages.value.filter((m) => !m.deleted)
  const last = list[list.length - 1]
  return last?.role === 'assistant' && list[list.length - 2]?.role === 'user' ? last.id : ''
})
/** 你说的最后一句：能改一下再发 */
const lastUser = computed(() => [...messages.value].reverse().find((m) => !m.deleted && m.role === 'user')?.id ?? '')

function redo(): void {
  if (!bridge || replying.value || !lastAssistant.value) return
  live.value = { phase: 'waiting', text: '', status: '', error: '', ask: null }
  bridge.chatRedo()
  void toBottom()
}

/** 改你上一句：填进输入框，发出去的时候换掉原来那句和她后面的回答 */
/** 这句话开成任务：交给任务页的「开一个新任务」（话和 @ 的项目填好），输入框清空 */
function toTask(): void {
  const draftTask = taskFromDraft(draft.value, mentions.value)
  if (!draftTask) return
  newTaskDraft.value = draftTask
  draft.value = ''
  mentions.value = []
  menu.value = []
  emit('go', { page: 'tasks' })
}

const editing = ref(false)
async function startEdit(m: StoredMessage): Promise<void> {
  if (replying.value) return
  draft.value = m.content
  editing.value = true
  await nextTick()
  input.value?.focus()
}
function cancelEdit(): void {
  editing.value = false
  draft.value = ''
  pictures.value = []
}

/** 代码块里的「复制」（markdown.ts 放的固定按钮） */
function onScrollClick(e: MouseEvent): void {
  const btn = (e.target as HTMLElement | null)?.closest('.code-copy')
  const code = btn?.parentElement?.querySelector('code')?.textContent
  if (!btn || code == null) return
  void navigator.clipboard.writeText(code).then(() => {
    btn.textContent = t('复制好了')
    window.setTimeout(() => (btn.textContent = t('复制')), 1500)
  })
}

function onKey(e: KeyboardEvent): void {
  if (menu.value.length && !e.isComposing) {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      const n = menu.value.length
      menuIndex.value = (menuIndex.value + (e.key === 'ArrowDown' ? 1 : n - 1)) % n
      return
    }
    if (e.key === 'Enter' || e.key === 'Tab') {
      e.preventDefault()
      pickMention(menu.value[menuIndex.value])
      return
    }
    if (e.key === 'Escape') {
      e.preventDefault()
      menu.value = []
      return
    }
  }
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault()
    void send()
  }
}

// ---------- 往对话里塞东西：拖进来的文件、粘贴的截图、@ 引用 ----------

const attachments = ref<DropInfo[]>([])
const pictures = ref<ChatPicture[]>([])
const pasting = ref(false)
const sending = ref(false)
/** 输入框上面的一行小字：哪个文件看不了、正在认截图…… */
const hint = ref('')
const dragging = ref(false)
const REASONS: Record<string, string> = {
  secret: '像是存着密钥的文件，不看',
  binary: '不是文字文件，看不了',
  'too-big': '太大了',
  missing: '找不到这个文件',
  dir: '是个文件夹，拖里面的文件进来'
}

async function onDrop(e: DragEvent): Promise<void> {
  dragging.value = false
  const files = [...(e.dataTransfer?.files ?? [])]
  if (!bridge || !files.length) return
  const paths = files.map((f) => bridge!.pathForFile(f)).filter(Boolean)
  const infos = await bridge.chatAttachInspect(paths)
  const ok = infos.filter((d) => d.kind === 'text' || d.kind === 'office')
  const bad = infos.filter((d) => d.kind !== 'text' && d.kind !== 'office')
  const known = new Set(attachments.value.map((a) => a.path))
  attachments.value = [...attachments.value, ...ok.filter((d) => !known.has(d.path))].slice(0, 5)
  hint.value = bad.map((d) => t('「{name}」{why}', { name: d.name, why: t(REASONS[d.kind] ?? '看不了') })).join('；')
  input.value?.focus()
}

function dropAttachment(path: string): void {
  attachments.value = attachments.value.filter((a) => a.path !== path)
}

function readDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader()
    r.onload = () => resolve(String(r.result))
    r.onerror = () => reject(r.error)
    r.readAsDataURL(file)
  })
}

/** 粘贴截图：能看图时保留待发送的图片，否则把 OCR 填在光标处。 */
async function onPaste(e: ClipboardEvent): Promise<void> {
  const item = [...(e.clipboardData?.items ?? [])].find((i) => i.kind === 'file' && i.type.startsWith('image/'))
  const file = item?.getAsFile()
  if (!bridge || !file) return
  e.preventDefault()
  if (pasting.value || sending.value) return
  if (pictures.value.length >= MAX_CHAT_IMAGES) {
    hint.value = t('一条消息最多带两张截图')
    return
  }
  pasting.value = true
  hint.value = t('正在认截图里的字……')
  try {
    const r = await bridge.chatOcr(await readDataUrl(file))
    if (!r.ok || !r.data) {
      hint.value = r.error ?? t('没认出来')
    } else if (r.data.image) {
      pictures.value.push({ url: r.data.image, ocr: r.data.text })
      hint.value = ''
    } else if (r.data.text.trim()) {
      hint.value = ''
      insertAtCaret(ocrBlock(r.data.text))
    } else hint.value = t('截图里没认出字来')
  } catch {
    hint.value = t('没认出来')
  } finally {
    pasting.value = false
  }
}

function insertAtCaret(text: string): void {
  const el = input.value
  const at = el ? el.selectionStart : draft.value.length
  const before = draft.value.slice(0, at)
  const sep = before && !before.endsWith('\n') ? '\n' : ''
  draft.value = before + sep + text + draft.value.slice(at)
}

/** 打「@」：项目（代码库里登记的）和最近的任务 */
interface Candidate extends Mention {
  hint: string
}
const mentions = ref<Mention[]>([])
const menu = ref<Candidate[]>([])
const menuIndex = ref(0)
let candidates: Candidate[] = []
let candidatesAt = 0

async function loadCandidates(): Promise<Candidate[]> {
  if (!bridge) return []
  if (Date.now() - candidatesAt < 30_000) return candidates
  const [projects, tasks] = await Promise.all([bridge.codeList(), bridge.agentList('')])
  candidates = [
    ...(projects.ok && projects.data ? projects.data.map((p) => ({ kind: 'project' as const, name: p.name, ref: p.root, hint: t('项目') })) : []),
    ...(tasks.ok && tasks.data ? tasks.data.slice(0, 20).map((s) => ({ kind: 'task' as const, name: s.title.slice(0, 30), ref: s.id, hint: t('任务') })) : [])
  ]
  candidatesAt = Date.now()
  return candidates
}

async function onInput(): Promise<void> {
  const el = input.value
  const q = el ? mentionQuery(draft.value.slice(0, el.selectionStart)) : null
  if (q === null) {
    menu.value = []
    return
  }
  const all = await loadCandidates()
  const key = q.toLowerCase()
  menu.value = all.filter((c) => c.name.toLowerCase().includes(key)).slice(0, 8)
  menuIndex.value = 0
}

function pickMention(c: Candidate | undefined): void {
  const el = input.value
  if (!c || !el) return
  const at = el.selectionStart
  const before = draft.value.slice(0, at).replace(/@[^\s@]*$/, `@${c.name} `)
  draft.value = before + draft.value.slice(at)
  mentions.value = [...mentions.value, { kind: c.kind, name: c.name, ref: c.ref }]
  menu.value = []
  void nextTick(() => {
    el.focus()
    el.selectionStart = el.selectionEnd = before.length
  })
}

function answer(approved: boolean, remember = false): void {
  const ask = live.value?.ask
  if (ask) bridge?.chatAnswer(ask.id, approved, remember)
}

const WEEKDAYS_EN = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']

/** 每天的标题：中文用 historyView 排好的；英文自己排（Today、Yesterday、Mon, Nov 23） */
function dayTitle(g: { key: string; label: string }): string {
  if (lang.value !== 'en' || g.label === '今天' || g.label === '昨天') return t(g.label)
  const [y, m, d] = g.key.split('-').map(Number)
  const day = new Date(y, m - 1, d)
  const year = y === new Date().getFullYear() ? '' : `, ${y}`
  return `${WEEKDAYS_EN[day.getDay()]}, ${dateText(day)}${year}`
}

// 开场演出：她在输入框里打字、再删掉（只改输入框，不发）
watch(chatDraftRequest, (text) => {
  if (text === null) return
  draft.value = text
  chatDraftRequest.value = null
})

// Ctrl+K 里点了一段聊过的话：搜框里填上它
watch(
  chatQueryRequest,
  (q) => {
    if (!q) return
    query.value = q
    chatQueryRequest.value = ''
  },
  { immediate: true }
)

watch(() => live.value?.text, () => {
  if (nearBottom()) void toBottom()
})

// 右下角选模型：和任务页同一个按钮；选了存成「对话的大脑」（艾拉自己的、或者这台电脑上的 Codex、Claude Code……）
const modelGroups = ref<ModelGroup[]>([])
const chatModel = ref<ModelPick>(AILA)
const apiKeySet = ref<boolean | null>(null)
const modelNote = ref('')
let modelsTimer = 0
let modelsTries = 0
let loginWatch = ''
async function loadModels(refresh = false): Promise<void> {
  if (!bridge) return
  window.clearTimeout(modelsTimer)
  const [groups, settings] = await Promise.all([bridge.agentModels('chat', refresh), bridge.aiSettings()])
  if (groups.ok && groups.data) modelGroups.value = groups.data
  if (settings.ok && settings.data) {
    chatModel.value = chatPick(settings.data)
    apiKeySet.value = settings.data.llm.apiKeySet
  }
  if (loginWatch && modelGroups.value.find((g) => g.engine === loginWatch)?.logged_in === true) {
    loginWatch = ''
    modelNote.value = t('登好了')
  }
  if ((stillLoading(modelGroups.value) || loginWatch) && modelsTries++ < 50) modelsTimer = window.setTimeout(() => void loadModels(), 2500)
  else {
    modelsTries = 0
    loginWatch = ''
  }
}
async function pickModel(pick: ModelPick): Promise<void> {
  if (!bridge || samePick(pick, chatModel.value)) return
  const update = chatUpdate(pick)
  if (!update) return
  const r = await bridge.aiSettingsPut(update)
  if (r.ok && r.data) {
    chatModel.value = chatPick(r.data)
    modelNote.value = t('换好了，从下一句起用它')
  } else modelNote.value = r.error ?? t('没换成')
}
async function loginTo(engine: AgentEngine): Promise<void> {
  if (!bridge) return
  const r = await bridge.agentLocalLogin(engine)
  if (!r.ok) {
    modelNote.value = r.error ?? t('登录窗口没打开')
    return
  }
  if (modelGroups.value.find((g) => g.engine === engine)?.logged_in === false) loginWatch = engine
  modelsTries = 0
  modelNote.value = t('在打开的窗口里登录，登好了这里会自己更新')
  void loadModels()
}
async function installFor(engine: AgentEngine): Promise<void> {
  const result = await bridge?.agentLocalOpenInstall(engine)
  if (!result?.ok) modelNote.value = result?.error ?? t('没打开官方安装页。')
}

onMounted(async () => {
  if (!bridge) return
  offs.push(
    bridge.onHistoryChanged(() => void load()),
    bridge.onChatLive((r) => (live.value = r))
  )
  offs.push(bridge.onChatOffRecord((on) => (offRecord.value = on)))
  offRecord.value = await bridge.chatOffRecord()
  const r = await bridge.chatLiveState()
  if (r && (r.phase === 'waiting' || r.phase === 'streaming' || r.ask)) live.value = r
  await load()
  void toBottom()
})
onActivated(async () => {
  void loadModels()
  if (bridge) offRecord.value = await bridge.chatOffRecord() // 可能已经因为太久没说话自己关了
  await load()
  void toBottom()
  input.value?.focus()
})
onBeforeUnmount(() => {
  offs.forEach((off) => off())
  window.clearTimeout(modelsTimer)
})
</script>

<template>
  <div class="history" @dragover.prevent="dragging = !!$event.dataTransfer?.types.includes('Files')" @dragleave.self="dragging = false" @drop.prevent="onDrop">
    <div v-if="dragging" class="drop-cover">{{ t('松手，把文件交给她看') }}</div>
    <!-- 标题和它下面的提示条算一行（页面是「标题、对话、输入框」几行的网格） -->
    <div class="top">
    <header class="bar">
      <b>{{ t('对话') }}</b>
      <input v-model="query" type="search" :placeholder="t('搜聊过的话……')" spellcheck="false" :aria-label="t('搜对话记录')" />
      <span class="count">{{ query ? t('找到 {n} 条', { n: groups.reduce((n, g) => n + g.items.length, 0) }) : t('{n} 条', { n: total }) }}</span>
      <button
        class="ghost off-record"
        :class="{ on: offRecord }"
        :aria-pressed="offRecord"
        :title="t('开着的时候说的话她不会记进记忆（重启或 30 分钟不说话自动关）')"
        @click="toggleOffRecord"
      >
        {{ offRecord ? t('这段不记：开着') : t('这段不记') }}
      </button>
      <button class="ghost" :title="t('在桌面上打开对话框（Alt+Shift+A）')" @click="bridge?.openChat()">{{ t('在桌面上说') }}</button>
    </header>
    <div v-if="offRecord" class="off-note">{{ t('这段对话不记：说的话照常留在对话记录里，但她不会记进记忆，也不写进对话摘要。') }}</div>
    <div v-if="undoNote" class="off-note">{{ undoNote }}</div>
    </div>

    <div ref="scroller" class="scroll" @click="onScrollClick">
      <div v-if="!bridge" class="empty">{{ t('对话只在桌面版里能用（npm run dev）。') }}</div>
      <div v-else-if="!total && !showLive" class="hello">
        <BrandMark :size="64" />
        <p class="hello-title">{{ t('和她聊聊') }}</p>
        <p v-if="apiKeySet === false" class="hello-sub">
          {{ t('还没填大模型密钥：现在她只会几句固定的话。') }}
          <button type="button" class="ghost" @click="emit('go', { page: 'settings', section: 'model' })">{{ t('去填') }}</button>
        </p>
        <p class="hello-sub">{{ t('还没聊过。在下面打字，或者双击桌面上的她、按') }} <kbd>Alt+Shift+A</kbd>。</p>
        <div class="starters">
          <button v-for="s in starters" :key="s" class="starter" @click="useStarter(s)">{{ s }}</button>
        </div>
      </div>
      <div v-else-if="query && !groups.length" class="empty">{{ t('没有含「{q}」的话。', { q: query }) }}</div>
      <section v-for="g in groups" :key="g.key" class="day">
        <h3>{{ dayTitle(g) }}</h3>
        <div v-for="m in g.items" :id="`chat-message-${m.id}`" :key="m.id" class="msg" :class="[m.role, { 'chat-target': focusedMessage === m.id }]" tabindex="-1">
          <span class="who">{{ m.role === 'user' ? t('你') : t('她') }}</span>
          <!-- eslint-disable-next-line vue/no-v-html -- renderMarkdown 先整段转义，只插固定标签 -->
          <div v-if="m.role === 'assistant'" class="text md" v-html="renderMarkdown(cleanText(m.content), t('复制'))" />
          <span v-else class="text plain">{{ m.content }}</span>
          <span class="time">{{ timeOf(m.createdAt) }}</span>
          <ul v-if="m.role === 'assistant' && memorySteps(steps[m.id]).length" class="mem-chips">
            <li v-for="s in memorySteps(steps[m.id])" :key="s.memory!.undo" :class="{ undone: s.memory!.undone }">
              <span class="mem-text">{{ chipText(s.label) }}</span>
              <span v-if="s.memory!.undone" class="mem-state">{{ t('撤销了') }}</span>
              <button v-else type="button" class="mem-undo" @click="undoMemory(s.memory!.undo)">{{ t('撤销') }}</button>
            </li>
          </ul>
          <details v-if="m.role === 'assistant' && toolCount(steps[m.id])" class="steps">
            <summary>{{ t('她做了 {n} 步', { n: toolCount(steps[m.id]) }) }}</summary>
            <ol>
              <template v-for="(s, si) in steps[m.id]" :key="si">
                <li v-if="!s.memory">
                  {{ s.label }}
                  <a v-for="(l, li) in s.links" :key="li" href="#" :title="l" @click.prevent="bridge?.chatOpenLink(m.id, si, li)">{{ shortLink(l) }}</a>
                  <button v-for="(id, ri) in s.chatRefs" :key="id" type="button" class="ghost" :disabled="!messages.some((item) => item.id === id)" @click="jumpToMessage(id)">{{ t('查看原话 {n}', { n: ri + 1 }) }}</button>
                </li>
              </template>
            </ol>
          </details>
          <div class="acts">
            <button type="button" @click="copyText(m.id, m.role === 'assistant' ? cleanText(m.content) : m.content)">{{ copied === m.id ? t('复制好了') : t('复制') }}</button>
            <button v-if="m.id === lastAssistant && !query" type="button" :disabled="replying" @click="redo">{{ t('重说一遍') }}</button>
            <button v-if="m.id === lastUser && !query" type="button" :disabled="replying" @click="startEdit(m)">{{ t('改一下再发') }}</button>
          </div>
        </div>
      </section>

      <div v-if="showLive && live" class="msg assistant live">
        <span class="who">{{ t('她') }}</span>
        <div class="text">
          <!-- eslint-disable-next-line vue/no-v-html -- 同上 -->
          <div v-if="live.text" class="md" v-html="renderMarkdown(cleanText(live.text), t('复制'))" />
          <ol v-if="live.steps?.length" class="live-steps">
            <li v-for="(s, si) in live.steps" :key="si">
              ✓ {{ s.memory ? chipText(s.label) : s.label }}
              <button v-for="(id, ri) in s.chatRefs" :key="id" type="button" class="ghost" :disabled="!messages.some((item) => item.id === id)" @click="jumpToMessage(id)">{{ t('查看原话 {n}', { n: ri + 1 }) }}</button>
            </li>
          </ol>
          <div v-if="live.status" class="status">{{ live.status }}</div>
          <div v-else-if="live.phase === 'waiting'" class="status">{{ t('在想……') }}</div>
          <div v-if="live.ask" class="ask">
            <div class="ask-head">{{ t('要我{action}吗？', { action: live.ask.action }) }}<span class="skill">{{ live.ask.skill }}</span></div>
            <pre class="ask-detail">{{ live.ask.detail }}</pre>
            <img v-if="live.ask.image" class="ask-preview" :src="live.ask.image" :alt="t('框出目标的窗口截图')" />
            <div class="ask-btns">
              <button class="primary" @click="answer(true)">{{ t('好') }}</button>
              <button v-if="live.ask.rememberWindow" class="ghost" @click="answer(true, true)">{{ t('这个窗口里接下来都不用问') }}</button>
              <button class="ghost" @click="answer(false)">{{ t('不要') }}</button>
            </div>
          </div>
        </div>
        <span class="time" />
      </div>
      <div v-if="live?.phase === 'error' && !query" class="error">{{ t('没说完：{why}。可以再说一次。', { why: live.error || t('出错了') }) }}</div>
    </div>

    <div v-if="editing" class="editing">
      {{ t('在改你上一句：发出去以后会换掉原来那句和她后面的回答') }}
      <button class="ghost" type="button" @click="cancelEdit">{{ t('不改了') }}</button>
    </div>
    <div v-if="attachments.length || pictures.length || hint || menu.length" class="extras">
      <ul v-if="menu.length" class="mention-menu" role="listbox" :aria-label="t('引用项目或任务')">
        <li
          v-for="(c, i) in menu"
          :key="c.kind + c.ref"
          role="option"
          :aria-selected="i === menuIndex"
          :class="{ on: i === menuIndex }"
          @mousedown.prevent="pickMention(c)"
        >
          <span class="kind">{{ c.hint }}</span>{{ c.name }}
        </li>
      </ul>
      <div v-if="attachments.length || pictures.length" class="chips">
        <span v-for="a in attachments" :key="a.path" class="chip" :title="a.path">
          {{ a.name }}
          <button type="button" :aria-label="t('不带这个文件')" @click="dropAttachment(a.path)">×</button>
        </span>
        <span v-for="(picture, i) in pictures" :key="i" class="chip">
          <img class="picture-preview" :src="picture.url" alt="" />
          {{ t('截图 {n}', { n: i + 1 }) }}
          <button type="button" :aria-label="t('移除截图 {n}', { n: i + 1 })" @click="pictures.splice(i, 1)">×</button>
        </span>
      </div>
      <div v-if="hint" class="hint" role="status">{{ hint }}</div>
    </div>
    <footer v-if="bridge" class="composer">
      <textarea
        ref="input"
        v-model="draft"
        rows="1"
        :placeholder="t('和她说点什么……（Enter 发送，Shift+Enter 换行；拖文件、粘贴截图、打 @ 引用项目或任务）')"
        :aria-label="t('和她说的话')"
        @keydown="onKey"
        @input="onInput"
        @paste="onPaste"
      />
      <ModelPicker
        class="chat-model"
        :groups="modelGroups"
        :value="chatModel"
        :note="modelNote || t('人格、记忆、表情、语音和提醒都照旧；换成本机的 Agent 每句慢几秒')"
        @open="loadModels()"
        @refresh="loadModels(true)"
        @login="loginTo"
        @install="installFor"
        @pick="pickModel"
      />
      <button v-if="replying" class="ghost" :title="t('让她别说了')" @click="bridge?.chatStop()">{{ t('停下') }}</button>
      <button
        v-if="draft.trim() && !editing && !pictures.length && !pasting"
        type="button"
        class="ghost to-task"
        :title="t('把这句话交给任务页开一个任务（@ 了项目就在那个项目里做），你确认了再开')"
        @click="toTask"
      >{{ t('开成任务') }}</button>
      <button class="primary" :disabled="(!draft.trim() && !attachments.length && !pictures.length) || sending || pasting" @click="send">{{ t('发送') }}</button>
    </footer>
  </div>
</template>

<style scoped>
.chat-target {
  outline: 1px solid var(--accent);
  outline-offset: 3px;
}
.history {
  position: relative;
  display: grid;
  /* 标题、对话；下面的改话提示、附件条、输入框有几个排几行 */
  grid-template-rows: auto minmax(0, 1fr);
  grid-auto-rows: auto;
  height: 100%;
}

.bar {
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 52px;
  box-sizing: border-box;
  padding: 0 18px;
  border-bottom: 1px solid var(--ui-line);
  background: var(--ui-bg);
}

.bar input {
  flex: 0 1 320px;
  min-width: 0;
  padding: 5px 10px;
  border: 1px solid var(--ui-field);
  border-radius: 8px;
  outline: none;
  background: var(--ui-sunken);
  color: var(--ui-text);
  font: inherit;
  font-size: 13px;
}

.bar input:focus {
  border-color: var(--ui-accent);
}

.count {
  flex: 1;
  color: var(--ui-muted);
  font-size: 12.5px;
  white-space: nowrap;
}

.primary,
.ghost {
  flex-shrink: 0;
  padding: 5px 14px;
  border-radius: var(--ui-r);
  font: inherit;
  font-size: 13px;
  cursor: pointer;
  white-space: nowrap;
  transition: filter var(--ui-fast);
}

.primary {
  border: 1px solid transparent;
  background: var(--ui-brand);
  color: #160f2a;
  font-weight: 600;
  box-shadow: 0 3px 12px rgba(167, 139, 250, 0.22);
}

.primary:disabled {
  opacity: 0.45;
  cursor: default;
  box-shadow: none;
}

.ghost {
  border: 1px solid var(--ui-field);
  background: transparent;
  color: var(--ui-text);
}

.primary:not(:disabled):hover,
.ghost:hover {
  filter: brightness(1.08);
}

.scroll {
  overflow-y: auto;
  padding: 8px 24px 24px;
}

.day h3 {
  position: sticky;
  top: 0;
  margin: 14px 0 6px;
  padding: 4px 0;
  background: var(--ui-sunken);
  color: var(--ui-muted);
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.06em;
}

.msg {
  display: grid;
  grid-template-columns: 28px minmax(0, 1fr) auto;
  gap: 10px;
  padding: 5px 0;
  max-width: 860px;
  line-height: 1.6;
}

.who {
  color: var(--ui-muted);
  font-size: 12.5px;
}

.msg.assistant .who {
  color: var(--ui-accent);
}

.text {
  min-width: 0;
  word-break: break-word;
}

.text.plain {
  white-space: pre-wrap;
}

.time {
  color: var(--ui-faint);
  font-size: 11.5px;
  font-variant-numeric: tabular-nums;
}

/* 她当场记下、忘掉的：一条一条露在回答下面，能撤销 */
.mem-chips {
  grid-column: 2;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: -2px 0 0;
  padding: 0;
  list-style: none;
}

.mem-chips li {
  display: inline-flex;
  align-items: baseline;
  gap: 8px;
  max-width: 100%;
  padding: 2px 10px;
  border: 1px solid var(--ui-accent-line, var(--ui-line));
  border-radius: 999px;
  background: var(--ui-accent-soft, var(--ui-sunken));
  color: var(--ui-text-2, var(--ui-text));
  font-size: 12.5px;
}

.mem-chips li.undone {
  border-color: var(--ui-line);
  background: none;
  color: var(--ui-faint);
}

.mem-chips li.undone .mem-text {
  text-decoration: line-through;
}

.mem-text {
  overflow-wrap: anywhere;
}

.mem-undo {
  flex: none;
  padding: 0;
  border: 0;
  background: none;
  color: var(--ui-accent);
  font: inherit;
  cursor: pointer;
}

.mem-undo:hover {
  text-decoration: underline;
}

.mem-state {
  flex: none;
  font-size: 11.5px;
}

/* 「这段不记」开着：按钮和提示条换成提醒的颜色 */
.off-record.on {
  border-color: var(--ui-warn-line, var(--ui-line));
  background: var(--ui-warn-soft, var(--ui-sunken));
  color: var(--ui-warn, var(--ui-text));
}

.off-note {
  padding: 6px 18px;
  border-bottom: 1px solid var(--ui-line);
  background: var(--ui-warn-soft, var(--ui-sunken));
  color: var(--ui-text-2, var(--ui-text));
  font-size: 12.5px;
}

/* 她做了哪几步：收着，点开看 */
.steps {
  grid-column: 2;
  margin-top: -2px;
  color: var(--ui-muted);
  font-size: 12.5px;
}

.steps summary {
  cursor: pointer;
  user-select: none;
}

.steps ol,
.live-steps {
  margin: 4px 0 2px;
  padding-left: 20px;
}

.steps li,
.live-steps li {
  margin: 2px 0;
}

.steps a {
  margin-left: 8px;
  color: var(--ui-accent);
  text-decoration: none;
  word-break: break-all;
}

.steps a:hover {
  text-decoration: underline;
}

.live-steps {
  padding-left: 0;
  list-style: none;
  color: var(--ui-muted);
  font-size: 12.5px;
}

/* 每句话下面的操作：平时淡淡的，鼠标停上去才显出来 */
.acts {
  grid-column: 2;
  display: flex;
  gap: 12px;
  margin-top: -2px;
  opacity: 0;
  transition: opacity 0.15s;
}

.msg:hover .acts,
.acts:focus-within {
  opacity: 1;
}

.acts button {
  padding: 0;
  border: none;
  background: none;
  color: var(--ui-muted);
  font-size: 12px;
  cursor: pointer;
}

.acts button:hover:not(:disabled) {
  color: var(--ui-accent);
}

.acts button:disabled {
  opacity: 0.4;
  cursor: default;
}

.drop-cover {
  position: absolute;
  inset: 0;
  z-index: 5;
  display: grid;
  place-items: center;
  border: 2px dashed var(--ui-accent);
  border-radius: var(--ui-r);
  background: color-mix(in srgb, var(--ui-sunken) 85%, transparent);
  color: var(--ui-accent);
  font-size: 15px;
  pointer-events: none;
}

.extras {
  position: relative;
  margin: 0 18px;
}

.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 4px 0;
}

.chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 4px 2px 10px;
  border: 1px solid var(--ui-line);
  border-radius: 999px;
  font-size: 12.5px;
}

.picture-preview {
  width: 32px;
  height: 32px;
  object-fit: contain;
  border-radius: 4px;
}

.chip button {
  padding: 0 6px;
  border: none;
  background: none;
  color: var(--ui-muted);
  cursor: pointer;
}

.hint {
  padding: 2px 0;
  color: var(--ui-muted);
  font-size: 12.5px;
}

.mention-menu {
  position: absolute;
  bottom: 100%;
  left: 0;
  z-index: 6;
  min-width: 260px;
  margin: 0 0 4px;
  padding: 4px;
  list-style: none;
  border: 1px solid var(--ui-line);
  border-radius: var(--ui-r);
  background: var(--ui-surface, var(--ui-sunken));
  box-shadow: 0 6px 20px rgba(0, 0, 0, 0.25);
}

.mention-menu li {
  padding: 5px 8px;
  border-radius: var(--ui-r-xs);
  font-size: 13px;
  cursor: pointer;
}

.mention-menu li.on {
  background: var(--ui-sunken);
  color: var(--ui-accent);
}

.mention-menu .kind {
  margin-right: 8px;
  color: var(--ui-muted);
  font-size: 11.5px;
}

.editing {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 0 18px;
  padding: 6px 10px;
  border-radius: var(--ui-r);
  background: var(--ui-sunken);
  color: var(--ui-muted);
  font-size: 12.5px;
}

.editing button {
  margin-left: auto;
}

.md :deep(p) {
  margin: 0 0 6px;
}

.md :deep(h4) {
  margin: 12px 0 4px;
  font-size: 15px;
}

.md :deep(ul),
.md :deep(ol) {
  margin: 4px 0;
  padding-left: 22px;
}

.md :deep(code) {
  padding: 1px 5px;
  border-radius: var(--ui-r-xs);
  background: var(--ui-sunken);
  font-family: var(--ui-mono);
  font-size: 12.5px;
  color: var(--ui-code-inline);
}

.md :deep(pre) {
  position: relative;
  margin: 8px 0;
  padding: 10px 12px;
  border: 1px solid var(--ui-line);
  border-radius: var(--ui-r);
  background: var(--ui-sunken);
  overflow-x: auto;
}

.md :deep(.code-copy) {
  position: absolute;
  top: 6px;
  right: 8px;
  padding: 1px 8px;
  border: 1px solid var(--ui-line);
  border-radius: var(--ui-r-xs);
  background: var(--ui-surface, var(--ui-sunken));
  color: var(--ui-muted);
  font-size: 11.5px;
  opacity: 0;
  cursor: pointer;
}

.md :deep(pre:hover .code-copy),
.md :deep(.code-copy:focus) {
  opacity: 1;
}

.md :deep(pre code) {
  padding: 0;
  background: none;
  color: var(--ui-code-text);
}

.md :deep(blockquote) {
  margin: 6px 0;
  padding-left: 12px;
  border-left: 3px solid var(--ui-line);
  color: var(--ui-muted);
}

.md :deep(.md-link) {
  color: var(--ui-cyan);
}

.status {
  color: var(--ui-muted);
  font-size: 13px;
}

.ask {
  margin-top: 8px;
  padding: 10px 12px;
  border: 1px solid var(--ui-accent);
  border-radius: var(--ui-r);
}

.ask-head .skill {
  margin-left: 8px;
  color: var(--ui-muted);
  font-size: 12px;
}

.ask-detail {
  max-height: 200px;
  margin: 6px 0 8px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-all;
  font-family: var(--ui-mono);
  font-size: 12.5px;
  color: var(--ui-muted);
}

.ask-preview {
  display: block;
  max-width: 100%;
  max-height: 300px;
  object-fit: contain;
  object-position: left;
  margin-bottom: 8px;
}

.ask-btns {
  display: flex;
  gap: 8px;
}

.error {
  max-width: 860px;
  margin: 6px 0 0 38px;
  color: var(--ui-bad, #f87171);
  font-size: 13px;
}

.composer {
  display: flex;
  align-items: flex-end;
  gap: 8px;
  padding: 10px 18px 14px;
  border-top: 1px solid var(--ui-line);
  background: var(--ui-bg);
}

.chat-model {
  align-self: center;
}

.composer textarea {
  flex: 1;
  min-width: 0;
  max-height: 160px;
  min-height: 34px;
  box-sizing: border-box;
  padding: 7px 10px;
  border: 1px solid var(--ui-field);
  border-radius: 8px;
  outline: none;
  background: var(--ui-sunken);
  color: var(--ui-text);
  font: inherit;
  font-size: 13.5px;
  line-height: 1.5;
  resize: vertical;
  field-sizing: content;
}

.composer textarea:focus {
  border-color: var(--ui-accent);
}

.empty {
  padding: 40px 0;
  color: var(--ui-muted);
  text-align: center;
}

/* 还没聊过：字标、一句说明、几句能点的开头 */
.hello {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 12vh 16px 24px;
  text-align: center;
}

.hello-title {
  margin: 8px 0 0;
  font-size: 18px;
  font-weight: 600;
  color: var(--ui-text);
}

.hello-sub {
  margin: 0;
  color: var(--ui-muted);
}

.starters {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 10px;
}

.starter {
  padding: 7px 14px;
  border: 1px solid var(--ui-line-strong);
  border-radius: 999px;
  background: var(--ui-surface);
  color: var(--ui-text-2);
  font: inherit;
  font-size: 13px;
  cursor: pointer;
  transition: border-color var(--ui-fast), color var(--ui-fast), background var(--ui-fast);
}

.starter:hover {
  border-color: var(--ui-accent-line);
  background: var(--ui-accent-soft);
  color: var(--ui-accent-hi);
}

.starter:focus-visible {
  outline: none;
  box-shadow: var(--ui-ring);
}

kbd {
  padding: 0 4px;
  border: 1px solid var(--ui-field);
  border-radius: 3px;
  font-size: 11px;
}
</style>
