import { randomUUID } from 'crypto'
import { readFileSync, statSync } from 'fs'
import type { MemoryForAi } from './keeper'
import type { MemoryKind, MemoryOp, StoredMemory } from '../../shared/cloud'
import { Saver } from './persist'

const KINDS: readonly MemoryKind[] = ['profile', 'preference', 'event', 'other']

const SAVE_DELAY_MS = 300
const MAX_HISTORY = 50

export interface MemoryChange {
  before: StoredMemory | null
  after: StoredMemory
}

function sameVersion(a: StoredMemory, b: StoredMemory): boolean {
  return a.content === b.content && a.kind === b.kind && (a.expiresAt ?? null) === (b.expiresAt ?? null)
    && (a.archivedAt ?? null) === (b.archivedAt ?? null)
    && JSON.stringify(a.history ?? []) === JSON.stringify(b.history ?? [])
    && a.updatedAt === b.updatedAt && !!a.deleted === !!b.deleted
}

/**
 * 她记得的事，本地存一份（没登录也能用）。和对话记录一样也是同步的发件箱：dirty 的就是还没传上去的。
 *
 * 冲突规则：
 * - 删除优先：云端说删了，本地哪怕有没传上去的修改也一起删（用户在别的电脑上让她忘掉的事，不能被复活）
 * - 否则本地没传上去的修改优先（马上会传上去，成为最新版本）
 * - 都没有就以序号大的为准
 */
export class MemoryStore {
  private items = new Map<string, StoredMemory>()
  private saver: Saver

  constructor(private file: string | null) {
    this.saver = new Saver(file, () => JSON.stringify([...this.items.values()]), SAVE_DELAY_MS)
  }

  load(): void {
    if (!this.file) return
    try {
      const data = JSON.parse(readFileSync(this.file, 'utf-8')) as StoredMemory[]
      this.items = new Map((Array.isArray(data) ? data : []).map((m) => [m.id, m]))
    } catch {
      this.items = new Map()
    }
  }

  /** 默认给当前记忆的调用方。记忆页和完整同步可以同时读以前的。 */
  list(includeArchived = false): StoredMemory[] {
    return [...this.items.values()].filter((m) => !m.deleted && (includeArchived || !m.archivedAt))
      .sort((a, b) => (a.updatedAt < b.updatedAt ? 1 : -1))
  }

  dirty(): StoredMemory[] {
    return [...this.items.values()].filter((m) => m.dirty)
  }

  /** 执行 AI 服务整理出来的操作。返回有没有变化 */
  apply(ops: MemoryOp[], now = new Date()): boolean {
    const at = now.toISOString()
    let changed = false
    for (const op of ops) {
      if (op.op === 'add') {
        const id = randomUUID()
        this.items.set(id, { id, content: op.content, kind: op.kind, expiresAt: op.expiresAt, createdAt: at, updatedAt: at, dirty: true })
        changed = true
      } else {
        const m = this.items.get(op.id)
        if (!m || m.deleted || m.archivedAt) continue
        if (op.op === 'delete') this.items.set(m.id, { ...m, archivedAt: at, updatedAt: at, dirty: true })
        else {
          if (m.content === op.content && m.kind === op.kind && (m.expiresAt ?? null) === op.expiresAt) continue
          const { content, kind, expiresAt, updatedAt } = m
          const history = [...(m.history ?? []), { content, kind, expiresAt: expiresAt ?? null, updatedAt, replacedAt: at }].slice(-MAX_HISTORY)
          this.items.set(m.id, { ...m, content: op.content, kind: op.kind, expiresAt: op.expiresAt, history, updatedAt: at, dirty: true })
        }
        changed = true
      }
    }
    if (changed) this.scheduleSave()
    return changed
  }

  /** 返回前后版本，撤销时核对没有被另一项操作覆盖。 */
  applyOne(op: MemoryOp, now = new Date()): MemoryChange | null {
    if (op.op === 'add') {
      const at = now.toISOString()
      const id = randomUUID()
      const after = { id, content: op.content, kind: op.kind, expiresAt: op.expiresAt, createdAt: at, updatedAt: at, dirty: true }
      this.items.set(id, after)
      this.scheduleSave()
      return { before: null, after }
    }
    const m = this.items.get(op.id)
    if (!m || m.deleted) return null
    return this.apply([op], now) ? { before: m, after: this.items.get(op.id)! } : null
  }

  /** 整理前落盘的是这对前后版本；提交时只处理仍和快照一致的记录。 */
  archiveChange(before: StoredMemory, at: string): MemoryChange | null {
    const m = this.items.get(before.id)
    if (!m || m.deleted || m.archivedAt || !sameVersion(m, before)) return null
    return { before: m, after: { ...m, archivedAt: at, updatedAt: at, dirty: true } }
  }

  matchesVersion(snapshot: StoredMemory): boolean {
    const current = this.items.get(snapshot.id)
    return !!current && sameVersion(current, snapshot)
  }

  restoreChanges(changes: MemoryChange[], undo: boolean, now = new Date()): number {
    let changed = 0
    for (const { before, after } of changes) {
      const m = this.items.get(after.id)
      const expected = undo ? after : before
      const next = undo ? before : after
      if (!m || m.deleted || !expected || !sameVersion(m, expected)) continue
      if (next) this.items.set(m.id, { ...next, seq: m.seq, updatedAt: undo ? now.toISOString() : after.updatedAt, dirty: true })
      else this.remove(m, now.toISOString())
      changed++
    }
    if (changed) this.scheduleSave()
    return changed
  }

  /** 用户在界面上删掉一条 */
  delete(id: string): boolean {
    const m = this.items.get(id)
    if (!m || m.deleted) return false
    this.remove(m, new Date().toISOString())
    this.scheduleSave()
    return true
  }

  /** 全部忘掉 */
  deleteAll(): number {
    const at = new Date().toISOString()
    const alive = [...this.items.values()].filter((m) => !m.deleted)
    for (const m of alive) this.remove(m, at)
    if (alive.length) this.scheduleSave()
    return alive.length
  }

  markSynced(id: string, seq: number, sent?: StoredMemory): void {
    const m = this.items.get(id)
    if (!m) return
    if (sent && sent !== m) {
      // 请求返回时这条记忆又被改过，新的版本（包括墓碑）还要再传。
      this.items.set(id, { ...m, seq })
    } else if (m.deleted) this.items.delete(id)
    else this.items.set(id, { ...m, seq, dirty: false })
    this.scheduleSave()
  }

  /** 云端说这条早就删了（410）：放弃本地的修改，也删掉 */
  markGone(id: string): boolean {
    const changed = this.items.delete(id)
    if (changed) this.scheduleSave()
    return changed
  }

  /** 云端的变化。返回界面要不要刷新 */
  applyRemote(remote: StoredMemory & { seq: number }): boolean {
    const local = this.items.get(remote.id)
    if (remote.deleted) {
      if (!local || local.deleted) {
        if (local) this.markGone(remote.id)
        return false
      }
      this.items.delete(remote.id) // 删除优先
      this.scheduleSave()
      return true
    }
    if (local?.dirty) return false // 本地的修改还没传上去，传上去之后它就是最新的
    if (local && (local.seq ?? 0) >= remote.seq) return false
    this.items.set(remote.id, { ...remote, dirty: false })
    this.scheduleSave()
    return true
  }

  clear(): void {
    this.items = new Map()
    this.saveNow()
  }

  /** 立刻写盘。写不进去时记下错误、过一会儿再试（persist.ts） */
  saveNow(): boolean {
    return this.saver.now()
  }

  /**
   * 取回丢了的记忆：本地一条都没有（以前存不进文件，重启就空了），AI 服务的记忆库里还留着的，拿回来。
   * 只要比本地文件新的：你在这台电脑上「忘掉一切」以后，文件是那时写的，更早的不会被拿回来。返回取回了几条
   */
  recover(remote: MemoryForAi[], now = new Date()): number {
    if (this.items.size) return 0
    let since = 0
    try {
      if (this.file) since = statSync(this.file).mtimeMs
    } catch {
      since = 0 // 没有文件：从没存上过
    }
    const at = now.toISOString()
    let n = 0
    for (const m of remote) {
      const updated = Date.parse(m.updatedAt)
      if (!m.id || !m.content || this.items.has(m.id) || !(updated > since)) continue
      const kind = (KINDS as readonly string[]).includes(m.kind) ? (m.kind as MemoryKind) : 'other'
      this.items.set(m.id, { id: m.id, content: m.content, kind, expiresAt: m.expiresAt, history: m.history, archivedAt: m.archivedAt,
        createdAt: m.updatedAt || at, updatedAt: m.updatedAt || at, dirty: true })
      n++
    }
    if (n) this.scheduleSave()
    return n
  }

  private remove(m: StoredMemory, at: string): void {
    // 即使没有序号，之前的上传也可能正在进行或在服务端已写入但未收到回执。
    this.items.set(m.id, { ...m, deleted: true, content: '', history: undefined, archivedAt: undefined, updatedAt: at, dirty: true })
  }

  private scheduleSave(): void {
    this.saver.schedule()
  }
}
