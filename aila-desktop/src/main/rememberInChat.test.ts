import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import type { MemoryOp, StoredMessage } from '../shared/cloud'
import { cleanChatMemoryOp, memoryLabel, undoOp } from '../shared/memoryChip'
import { cleanSteps } from '../shared/steps'
import { MemoryKeeper, type ExtractRequest } from './cloud/keeper'
import { MemoryStore } from './cloud/memories'
import { StepStore } from './chatSteps'
import { IDLE_MS, IdSet, MAX_IDS, OffRecord } from './offRecord'

describe('对话里当场记、忘：检查、显示、撤销', () => {
  it('AI 服务推来的操作照记忆页的规则检查', () => {
    expect(cleanChatMemoryOp({ op: 'add', content: '  用户对花生过敏 ', kind: 'profile', expiresAt: null })).toEqual({
      op: 'add', content: '用户对花生过敏', kind: 'profile', expiresAt: null
    })
    expect(cleanChatMemoryOp({ op: 'delete', id: 'm1' })).toEqual({ op: 'delete', id: 'm1' })
    expect(cleanChatMemoryOp({ op: 'delete', id: 'x'.repeat(65) })).toBeNull()
    expect(cleanChatMemoryOp({ op: 'add', content: '' })).toBeNull()
    expect(cleanChatMemoryOp({ op: 'wipe' })).toBeNull()
    expect(cleanChatMemoryOp('add')).toBeNull()
  })

  it('执行一条、显示的话、撤销以后回到原样', () => {
    const store = new MemoryStore(null)
    const added = store.applyOne({ op: 'add', content: '用户住在北京', kind: 'profile', expiresAt: null })!
    const id = added.addedId!
    expect(memoryLabel({ op: 'add', content: '用户住在北京', kind: 'profile', expiresAt: null }, null)).toBe('记下了：用户住在北京')

    const update: MemoryOp = { op: 'update', id, content: '用户搬到了上海', kind: 'profile', expiresAt: null }
    const changed = store.applyOne(update)!
    expect(memoryLabel(update, changed.before)).toBe('改了：用户搬到了上海')
    store.applyOne(undoOp(update, changed.before, null)!)
    expect(store.list().map((m) => m.content)).toEqual(['用户住在北京'])

    const del: MemoryOp = { op: 'delete', id }
    const gone = store.applyOne(del)!
    expect(memoryLabel(del, gone.before)).toBe('忘掉了：用户住在北京')
    expect(store.list()).toEqual([])
    store.applyOne(undoOp(del, gone.before, null)!) // 撤销删除：加回来一条一样的
    expect(store.list().map((m) => [m.content, m.kind])).toEqual([['用户住在北京', 'profile']])

    const again = store.applyOne({ op: 'add', content: '用户喜欢猫', kind: 'preference', expiresAt: null })!
    store.applyOne(undoOp({ op: 'add', content: '用户喜欢猫', kind: 'preference', expiresAt: null }, null, again.addedId)!)
    expect(store.list().map((m) => m.content)).toEqual(['用户住在北京'])
    expect(store.applyOne({ op: 'delete', id: 'nope' })).toBeNull() // 没这条：什么也不变
  })

  it('对话里的步骤留着撤销编号；撤销过的标出来', () => {
    const steps = cleanSteps([
      { label: '记下了：用户对花生过敏', links: [], memory: { undo: 'u1' } },
      { label: '搜索「花生」', links: ['https://example.com/a'] },
      { label: '坏的', links: [], memory: { undo: 42 } }
    ])
    expect(steps[0].memory).toEqual({ undo: 'u1' })
    expect(steps[1].memory).toBeUndefined()
    expect(steps[2].memory).toBeUndefined()
    const store = new StepStore(null)
    store.set('r1', steps)
    expect(store.markUndone('u1')).toBe(true)
    expect(store.all().r1[0].memory).toEqual({ undo: 'u1', undone: true })
    expect(store.markUndone('nope')).toBe(false)
  })
})

describe('这段对话不记', () => {
  let dir = ''
  beforeEach(() => (dir = mkdtempSync(join(tmpdir(), 'off-record-'))))
  afterEach(() => rmSync(dir, { recursive: true, force: true }))

  it('开着时记下说的话；30 分钟不说话自己关；编号重启后还在、开关不在', () => {
    let now = 1_000_000
    const file = join(dir, 'off-record.json')
    const off = new OffRecord(file, () => now)
    expect(off.note('a')).toBe(false)
    off.toggle(true)
    expect(off.note('b')).toBe(true)
    now += IDLE_MS - 1000
    expect(off.note('c')).toBe(true) // 说着话就一直开着
    now += IDLE_MS + 1
    expect(off.active()).toBe(false)
    expect(off.note('d')).toBe(false)
    expect([off.has('a'), off.has('b'), off.has('c'), off.has('d')]).toEqual([false, true, true, false])
    off.saveNow()
    const again = new OffRecord(file, () => now)
    expect(again.has('b') && again.has('c')).toBe(true)
    expect(again.active()).toBe(false)
  })

  it('已经当场记过的那句：编号存下来，重启后还在，满了丢最早的', () => {
    const file = join(dir, 'memory-handled.json')
    const set = new IdSet(file)
    for (let i = 0; i <= MAX_IDS; i++) set.add(`m${i}`)
    set.saveNow()
    const again = new IdSet(file)
    expect(again.has('m0')).toBe(false)
    expect(again.has('m1') && again.has(`m${MAX_IDS}`)).toBe(true)
  })

  describe('后台整理记忆跳过不记的话', () => {
    beforeEach(() => vi.useFakeTimers())
    afterEach(() => vi.useRealTimers())

    const msg = (id: string, role: StoredMessage['role']): StoredMessage => ({ id, role, content: id, createdAt: '2026-12-01T10:00:00Z' })

    it('不记的那几句不交出去；全是不记的就跳过去', async () => {
      const list = [msg('u1', 'user'), msg('a1', 'assistant')]
      const calls: ExtractRequest[] = []
      const secret = new Set(['u1', 'a1'])
      const keeper = new MemoryKeeper({
        history: { visible: () => list } as never,
        memories: { list: () => [], apply: () => false } as never,
        extract: async (req) => (calls.push(req), []),
        onChanged: () => undefined,
        skip: (id) => secret.has(id)
      })
      await keeper.run()
      expect(calls).toHaveLength(0)
      list.push(msg('u2', 'user'), msg('a2', 'assistant'))
      await keeper.run()
      expect(calls).toHaveLength(1)
      expect(calls[0].messages.map((m) => m.id)).toEqual(['u2', 'a2']) // 前面带的上下文也不带不记的
    })
  })
})
