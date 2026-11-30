/**
 * 「谁在等你」交给桌面上的她：所有编程任务（艾拉自己做的、Codex / Claude Code 做的）里等你确认、等你看计划的有几个，
 * 显示在她身上。主窗口没开也知道（主进程自己隔一会儿问一次任务列表，不靠主窗口转告）。
 * 手机那边本来就会推「等你同意」（aila-ai 的 notify.py），这里只管桌面。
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

export class WaitingWatch {
  private timer: ReturnType<typeof setInterval> | undefined
  private last = -1

  constructor(
    private readonly list: () => Promise<AiResult<Pick<AgentSessionSummary, 'waiting'>[]>>,
    private readonly send: (count: number) => void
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
    try {
      const r = await this.list()
      if (!r.ok || !r.data) return // AI 服务没开：不动
      count = countWaiting(r.data)
    } catch {
      return
    }
    if (count !== this.last) {
      this.last = count
      this.send(count)
    }
  }
}
