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
