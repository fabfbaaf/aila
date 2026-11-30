/**
 * 「谁在等你」交给桌面上的她：所有编程任务（艾拉自己做的、Codex / Claude Code 做的）里等你确认、等你看计划的有几个，
 * 显示在她身上。主窗口没开也知道（主进程自己隔一会儿问一次任务列表，不靠主窗口转告）。
 * 手机那边本来就会推「等你同意」（aila-ai 的 notify.py），这里只管桌面。
 *
 * 新出现的等待还要交给主进程决定发不发系统通知：主窗口关着、她又藏起来（免打扰、全屏）时，
 * 以前任务就停在那儿等，没人知道。「新」按任务 + 等什么 + 哪一个确认来认，同一个确认只通知一次。
 */
import type { AgentSessionSummary } from '../shared/agent'
import type { AiResult } from '../shared/settings'

export const INTERVAL = 15_000

/** 等你的任务有几个（waiting 是服务那边算的：confirm 等你确认、plan 等你看计划、paused 计划停了） */
export function countWaiting(sessions: Pick<AgentSessionSummary, 'waiting'>[]): number {
  return sessions.filter((s) => !!s.waiting).length
}

/** 手机远程操作的那一行字（没有就是空字符串） */
export function remoteLine(r: { remote: { at: number; text: string } | null } | undefined): string {
  return r?.remote?.text ? r.remote.text : ''
}

/** 隔一会儿问一次手机刚才远程做了什么，变了就告诉她（和 WaitingWatch 一样，主窗口没开也知道） */
export class RemoteWatch {
  private timer: ReturnType<typeof setInterval> | undefined
  private last: string | null = null

  constructor(
    private readonly fetchRemote: () => Promise<AiResult<{ remote: { at: number; text: string } | null }>>,
    private readonly send: (text: string) => void
  ) {}

  start(interval = INTERVAL): void {
    this.stop()
    void this.tick()
    this.timer = setInterval(() => void this.tick(), interval)
  }

  stop(): void {
    if (this.timer) clearInterval(this.timer)
    this.timer = undefined
  }

  reset(): void {
    this.last = null
  }

  async tick(): Promise<void> {
    let text = ''
    try {
      const r = await this.fetchRemote()
      if (!r.ok) return
      text = remoteLine(r.data)
    } catch {
      return
    }
    if (text !== this.last) {
      this.last = text
      this.send(text)
    }
  }
}

/** 等你的任务里要用到的几样 */
export type WaitingTask = Pick<AgentSessionSummary, 'id' | 'title' | 'waiting'> & {
  pending?: { id: string; action: string } | null
}

/** 同一个任务等的是同一件事（同一个确认）就是同一个键 */
export function waitingKey(s: WaitingTask): string {
  return `${s.id}:${s.waiting ?? ''}:${s.pending?.id ?? ''}`
}

/** 这一轮里新出现的等待（上一轮没有的），以及这一轮所有等待的键 */
export function newlyWaiting(prev: ReadonlySet<string>, sessions: WaitingTask[]): { fresh: WaitingTask[]; keys: Set<string> } {
  const waiting = sessions.filter((s) => !!s.waiting)
  const keys = new Set(waiting.map(waitingKey))
  return { fresh: waiting.filter((s) => !prev.has(waitingKey(s))), keys }
}

/** 发不发系统通知：主窗口在前面（你看得到）、或者她在桌面上能提醒你时不发 */
export function shouldNotify(o: { mainFocused: boolean; characterCanTalk: boolean }): boolean {
  return !o.mainFocused && !o.characterCanTalk
}

/** 系统通知的标题和正文。tr：换成现在的语言（主进程传 tm；测试里不传就是中文） */
export function waitingNotice(tasks: WaitingTask[], tr: (zh: string, p?: Record<string, string | number>) => string = (s, p) =>
  p ? s.replace(/\{(\w+)\}/g, (_, k: string) => String(p[k] ?? '')) : s): { title: string; body: string } {
  const what = (s: WaitingTask): string =>
    s.waiting === 'confirm' && s.pending?.action ? tr('要{action}，等你点头', { action: s.pending.action })
    : s.waiting === 'confirm' ? tr('有一步要你确认')
    : s.waiting === 'plan' ? tr('计划写好了，等你看')
    : tr('计划做到一半停下了，等你说继续')
  const name = (s: WaitingTask): string => (s.title || tr('（还没开始）')).slice(0, 40)
  if (tasks.length === 1) return { title: tr('艾拉 · 任务「{name}」在等你', { name: name(tasks[0]) }), body: what(tasks[0]).slice(0, 200) }
  return {
    title: tr('艾拉 · {n} 个任务在等你', { n: tasks.length }),
    body: tasks.slice(0, 4).map((s) => `「${name(s)}」${what(s)}`).join('\n').slice(0, 300)
  }
}

export class WaitingWatch {
  private timer: ReturnType<typeof setInterval> | undefined
  private last = -1
  /** 上一轮在等的（新出现的才通知）；null：还没问过 */
  private seen: Set<string> | null = null

  constructor(
    private readonly list: () => Promise<AiResult<WaitingTask[]>>,
    private readonly send: (count: number) => void,
    /** 新出现的等待（同一个确认只给一次） */
    private readonly onFresh: (tasks: WaitingTask[]) => void = () => {}
  ) {}

  start(interval = INTERVAL): void {
    this.stop()
    void this.tick()
    this.timer = setInterval(() => void this.tick(), interval)
  }

  stop(): void {
    if (this.timer) clearInterval(this.timer)
    this.timer = undefined
  }

  /** 她的窗口重新加载了：下一次照样发 */
  reset(): void {
    this.last = -1
  }

  async tick(): Promise<void> {
    let count = 0
    let sessions: WaitingTask[] = []
    try {
      const r = await this.list()
      if (!r.ok || !r.data) return // AI 服务没开：不动
      sessions = r.data
      count = countWaiting(sessions)
    } catch {
      return
    }
    if (count !== this.last) {
      this.last = count
      this.send(count)
    }
    const { fresh, keys } = newlyWaiting(this.seen ?? new Set(), sessions)
    this.seen = keys
    if (fresh.length) this.onFresh(fresh)
  }
}
