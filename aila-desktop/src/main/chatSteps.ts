/**
 * 她每句回答做了什么（shared/steps.ts）：存在本机 userData/chat-steps.json，不同步到云端（别的设备上的回答只是没有这一栏）。
 * 只留最近 MAX_ENTRIES 句；对话页点链接时从这里查出地址，渲染层交不进来别的地址。
 */
import { readFileSync } from 'node:fs'
import { cleanSteps, type ChatStep } from '../shared/steps'
import { Saver } from './cloud/persist'

export const MAX_ENTRIES = 500

export class StepStore {
  private steps = new Map<string, ChatStep[]>()
  private saver: Saver

  constructor(private file: string | null) {
    this.saver = new Saver(file, () => JSON.stringify(Object.fromEntries(this.steps)), 300)
    if (!file) return
    try {
      const data = JSON.parse(readFileSync(file, 'utf-8')) as Record<string, unknown>
      for (const [id, list] of Object.entries(data)) {
        const clean = cleanSteps(list)
        if (clean.length) this.steps.set(id, clean)
      }
    } catch {
      // 第一次运行或文件坏了
    }
  }

  set(id: string, raw: unknown): boolean {
    const clean = cleanSteps(raw)
    if (!clean.length) return false
    this.steps.delete(id)
    this.steps.set(id, clean)
    while (this.steps.size > MAX_ENTRIES) this.steps.delete(this.steps.keys().next().value as string)
    this.saver.schedule()
    return true
  }

  all(): Record<string, ChatStep[]> {
    return Object.fromEntries(this.steps)
  }

  /** 撤销了某一条记忆：那一步标成撤销过（对话页显示「撤销了」）。返回找到没有 */
  markUndone(undo: string): boolean {
    for (const list of this.steps.values()) {
      const step = list.find((s) => s.memory?.undo === undo)
      if (step?.memory) {
        step.memory.undone = true
        this.saver.schedule()
        return true
      }
    }
    return false
  }

  /** 对话页点了第几步的第几个链接：查出地址（没有就是 null） */
  link(id: string, step: number, index: number): string | null {
    return this.steps.get(id)?.[step]?.links[index] ?? null
  }

  saveNow(): void {
    this.saver.now()
  }
}
