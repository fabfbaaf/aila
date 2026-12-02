import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { MemoryMaintenance } from './maintenance'
import { MemoryStore } from './memories'

const yesterday = new Date('2026-11-30T12:00:00Z')
const today = new Date('2026-12-01T12:00:00Z')
const tomorrow = new Date('2026-12-02T12:00:00Z')

describe('每日整理', () => {
  let dir = ''
  beforeEach(() => { dir = mkdtempSync(join(tmpdir(), 'aila-memory-maintenance-')) })
  afterEach(() => rmSync(dir, { recursive: true, force: true }))

  function setup() {
    const file = join(dir, 'memories.json')
    const path = join(dir, 'memory-maintenance.json')
    const memories = new MemoryStore(file)
    memories.apply([{ op: 'add', kind: 'profile', content: '初始的工作', expiresAt: null }], yesterday)
    const id = memories.list()[0].id
    memories.apply([{ op: 'update', id, kind: 'event', content: '昨天的面试', expiresAt: yesterday.toISOString() }], yesterday)
    memories.saveNow()
    const idle = vi.fn(() => true)
    const request = vi.fn(async () => [{ id, reason: 'expired' }])
    const deps = { memories, path, idle, request, onMemories: vi.fn(), onReport: vi.fn() }
    const maintenance = new MemoryMaintenance(deps)
    return { file, path, memories, id, idle, request, deps, maintenance }
  }

  it('空闲时一天一次，写好快照再归档，重启后可以撤销', async () => {
    const { file, path, memories, id, idle, request, deps, maintenance } = setup()
    idle.mockReturnValue(false)
    await maintenance.tick(today)
    expect(request).not.toHaveBeenCalled()
    idle.mockReturnValue(true)
    const restore = memories.restoreChanges.bind(memories)
    vi.spyOn(memories, 'restoreChanges').mockImplementation((...args) => {
      expect(JSON.parse(readFileSync(path, 'utf8'))).toMatchObject({
        status: 'applying', entries: [{ change: { before: { id, content: '昨天的面试' } } }]
      })
      return restore(...args)
    })
    await maintenance.tick(today)
    await maintenance.tick(today)
    expect(request).toHaveBeenCalledTimes(1)
    expect(memories.list()).toEqual([])
    expect(maintenance.report()?.changes).toEqual([{ content: '昨天的面试', reason: 'expired' }])

    const reloaded = new MemoryStore(file)
    reloaded.load()
    expect(reloaded.list(true)[0]).toMatchObject({
      id, archivedAt: today.toISOString(), history: [{ content: '初始的工作', replacedAt: yesterday.toISOString() }]
    })
    const reopened = new MemoryMaintenance({ ...deps, memories: reloaded })
    expect(reopened.undo(today.toISOString(), tomorrow)).toBe(1)
    expect(reopened.undo(today.toISOString())).toBe(0)
    expect(reloaded.list()[0]).toMatchObject({ id, content: '昨天的面试', history: [{ content: '初始的工作' }] })
  })

  it('恢复未完成的整理，永久删除会清除快照', async () => {
    const { path, memories, id, deps } = setup()
    const change = memories.archiveChange(memories.list()[0], today.toISOString())
    writeFileSync(path, JSON.stringify({ at: today.toISOString(), status: 'applying', entries: [{ change, reason: 'expired' }] }))
    const reopened = new MemoryMaintenance(deps)
    await reopened.tick(today)
    expect(deps.request).not.toHaveBeenCalled()
    expect(memories.list()).toEqual([])
    memories.delete(id)
    reopened.forgetMissing(memories.list(true))
    memories.saveNow()
    expect(reopened.undo(today.toISOString())).toBe(0)
    expect(readFileSync(path, 'utf8')).not.toContain('昨天的面试')
  })

  it('同步来了更新的版本时撤销跳过这条', async () => {
    const { id, memories, maintenance } = setup()
    await maintenance.tick(today)
    const [m] = memories.list(true)
    memories.markSynced(id, 1)
    memories.applyRemote({ ...m, content: '更新的版本', updatedAt: tomorrow.toISOString(), seq: 2 })
    expect(maintenance.undo(today.toISOString(), tomorrow)).toBe(0)
    expect(memories.list(true)[0].content).toBe('更新的版本')
  })
})
