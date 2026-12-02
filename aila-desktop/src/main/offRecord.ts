/**
 * 后台整理记忆（cloud/keeper.ts）要跳过的消息：
 *
 * 1. 「这段对话不记」开着的时候说的话（你说的和她回的）：OffRecord
 *    - 发给 AI 服务时标成 private：不写进对话摘要；最新一句是 private 时这次不给记忆工具
 *    - 对话记录照常存、照常同步（你自己看得到），只是她不记进记忆
 *    - 开关只管这一段：重启以后、或者 30 分钟没说话，自动关掉（下次聊天就是新的一段）
 * 2. 她已经在对话里当场记过、忘过的那句（「记住我……」）：handled
 *    不然后台整理时又从这句里记一遍，你刚点了「撤销」的那条下一轮又回来了
 *
 * 编号都存在 userData 下的小文件里（重启后后台整理会从最近几句重新看，也要跳过），最多留 MAX_IDS 个：
 * 很早以前的消息早就不会再发给 AI 服务、也不会再被整理了。
 */
import { readFileSync } from 'node:fs'
import { Saver } from './cloud/persist'

export const IDLE_MS = 30 * 60_000
export const MAX_IDS = 5000

/** 存在文件里的一组消息编号（只增，满了丢最早的） */
export class IdSet {
  private ids: string[] = []
  private set = new Set<string>()
  private saver: Saver

  constructor(file: string | null) {
    this.saver = new Saver(file, () => JSON.stringify(this.ids), 300)
    if (!file) return
    try {
      const data = JSON.parse(readFileSync(file, 'utf-8')) as unknown
      if (Array.isArray(data)) this.ids = data.filter((x): x is string => typeof x === 'string' && x.length <= 64).slice(-MAX_IDS)
      this.set = new Set(this.ids)
    } catch {
      // 第一次运行或文件坏了
    }
  }

  add(id: string): void {
    if (!id || id.length > 64 || this.set.has(id)) return
    this.ids.push(id)
    this.set.add(id)
    if (this.ids.length > MAX_IDS) for (const old of this.ids.splice(0, this.ids.length - MAX_IDS)) this.set.delete(old)
    this.saver.schedule()
  }

  has(id: string): boolean {
    return this.set.has(id)
  }

  saveNow(): void {
    this.saver.now()
  }
}

/** 「这段对话不记」的开关和开着时说的话 */
export class OffRecord {
  private ids: IdSet
  private on = false
  private lastAt = 0

  constructor(file: string | null, private now: () => number = Date.now) {
    this.ids = new IdSet(file)
  }

  /** 现在开着没有（太久没说话就自己关了） */
  active(): boolean {
    if (this.on && this.now() - this.lastAt > IDLE_MS) this.on = false
    return this.on
  }

  toggle(on: boolean): boolean {
    this.on = on
    this.lastAt = this.now()
    return on
  }

  /** 新说了一句（你的或她的）：开着就记下编号，返回记了没有 */
  note(id: string): boolean {
    if (!this.active()) return false
    this.lastAt = this.now()
    this.ids.add(id)
    return true
  }

  has(id: string): boolean {
    return this.ids.has(id)
  }

  saveNow(): void {
    this.ids.saveNow()
  }
}
