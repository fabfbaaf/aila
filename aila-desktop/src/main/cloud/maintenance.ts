/**
 * 每天空闲时整理一次记忆。本机日志先存前后版本，再修改记忆；
 * 重启能补上未完成的写入，撤销时只动仍处于该版本的记录。
 */
import { readFileSync } from 'fs'
import type { MemoryMaintenanceReason, MemoryMaintenanceView, StoredMemory } from '../../shared/cloud'
import { forAi, type MemoryForAi } from './keeper'
import type { MemoryChange, MemoryStore } from './memories'
import { Saver } from './persist'

const MAX_CHANGES = 20
const RETRY_MS = 15 * 60_000

interface Archived {
  change: MemoryChange
  reason: MemoryMaintenanceReason
}

interface Run {
  at: string
  status: 'applying' | 'done' | 'undoing' | 'undone'
  entries: Archived[]
}

interface Deps {
  memories: MemoryStore
  path: string
  idle(): boolean
  request(memories: MemoryForAi[]): Promise<unknown>
  onMemories(): void
  onReport(report: MemoryMaintenanceView | null): void
}

export class MemoryMaintenance {
  private last: Run | null = null
  private saver: Saver
  private running = false
  private generation = 0
  private retryAt = 0

  constructor(private deps: Deps) {
    try {
      this.last = JSON.parse(readFileSync(deps.path, 'utf-8')) as Run | null
    } catch {
      // 第一次运行还没有整理记录。
    }
    this.saver = new Saver(deps.path, () => JSON.stringify(this.last), 0)
    this.forgetMissing(deps.memories.list(true))
  }

  report(): MemoryMaintenanceView | null {
    if (!this.last || this.last.status === 'applying') return null
    return {
      at: this.last.at,
      undone: this.last.status !== 'done',
      changes: this.last.entries.map(({ change, reason }) => ({ content: change.after.content, reason }))
    }
  }

  /** 用户在界面删掉的内容不能留在快照里，别的设备删掉时也一样。 */
  forgetMissing(list: StoredMemory[]): void {
    if (!this.last?.entries.length) return
    const ids = new Set(list.map((m) => m.id))
    const entries = this.last.entries.filter(({ change }) => ids.has(change.after.id))
    if (entries.length === this.last.entries.length) return
    this.last = { ...this.last, entries }
    this.saver.now()
    this.deps.onReport(this.report())
  }

  reset(): void {
    this.generation++
    this.retryAt = 0
    this.last = null
    this.saver.now()
    this.deps.onReport(null)
  }

  async tick(now = new Date()): Promise<void> {
    if (this.running || !this.deps.idle()) return
    if (this.last?.status === 'applying' || this.last?.status === 'undoing') {
      this.finishPending(now)
      return
    }
    if (now.getTime() < this.retryAt) return
    if (this.last && new Date(this.last.at).toDateString() === now.toDateString()) return
    const generation = this.generation
    const current = this.deps.memories.list()
    this.running = true
    try {
      const proposed = current.length ? await this.deps.request(forAi(current)) : []
      if (generation !== this.generation) return
      const snapshot = new Map(current.map((m) => [m.id, m]))
      const entries: Archived[] = []
      const archived = new Set<string>()
      const kept = new Set<string>()
      const at = now.toISOString()
      const rows: unknown[] = Array.isArray(proposed) ? proposed : []
      for (const row of rows) {
        if (!row || typeof row !== 'object' || !('id' in row) || !('reason' in row)) continue
        const { id, reason } = row
        if (typeof id !== 'string' || archived.has(id) || kept.has(id)) continue
        const before = snapshot.get(id)
        if (!before) continue
        if (reason === 'expired') {
          if (!before.expiresAt || !(Date.parse(before.expiresAt) <= now.getTime())) continue
        } else if (reason === 'duplicate' || reason === 'superseded') {
          if (!('keepId' in row) || typeof row.keepId !== 'string') continue
          const keep = snapshot.get(row.keepId)
          if (!keep || keep.id === before.id || archived.has(keep.id) || !this.deps.memories.matchesVersion(keep)) continue
          kept.add(keep.id)
        } else continue
        const change = this.deps.memories.archiveChange(before, at)
        if (!change) continue
        archived.add(before.id)
        entries.push({ change, reason })
        if (entries.length === MAX_CHANGES) break
      }
      this.last = { at, status: 'applying', entries }
      this.finishPending(now)
    } catch (err) {
      if (generation === this.generation) this.retryAt = now.getTime() + RETRY_MS
      throw err
    } finally {
      this.running = false
    }
  }

  undo(at: string, now = new Date()): number {
    if (this.last?.status !== 'done' || this.last.at !== at) return 0
    this.last.status = 'undoing'
    return this.finishPending(now)
  }

  private finishPending(now: Date): number {
    if (!this.last || !this.saver.now()) return 0
    const undo = this.last.status === 'undoing'
    const store = this.deps.memories
    const count = store.restoreChanges(this.last.entries.map(({ change }) => change), undo, now)
    if (this.last.entries.length && !store.saveNow()) return count
    if (!undo) this.last.entries = this.last.entries.filter(({ change }) => store.matchesVersion(change.after))
    this.last.status = undo ? 'undone' : 'done'
    this.saver.now()
    if (count || this.last.entries.length) this.deps.onMemories()
    this.deps.onReport(this.report())
    return count
  }
}
