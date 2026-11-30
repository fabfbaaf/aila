import { describe, expect, it, vi } from 'vitest'
import { WaitingWatch, newlyWaiting, shouldNotify, waitingKey, waitingNotice, type WaitingTask } from './waitingWatch'

const task = (id: string, waiting: WaitingTask['waiting'], pending: string | null = null, title = '修购物车'): WaitingTask => ({
  id, title, waiting, pending: pending ? { id: pending, action: '改 cart.py' } : null
})

describe('新出现的等待', () => {
  it('同一个确认只算一次；同一个任务换了下一个确认又算新的', () => {
    const first = newlyWaiting(new Set(), [task('s1', 'confirm', 'c1'), task('s2', null)])
    expect(first.fresh.map((s) => s.id)).toEqual(['s1'])
    expect(newlyWaiting(first.keys, [task('s1', 'confirm', 'c1')]).fresh).toEqual([])
    expect(newlyWaiting(first.keys, [task('s1', 'confirm', 'c2')]).fresh.map((s) => s.pending?.id)).toEqual(['c2'])
    expect(newlyWaiting(first.keys, [task('s1', 'plan')]).fresh.map((s) => s.waiting)).toEqual(['plan'])
    expect(waitingKey(task('s1', 'confirm', 'c1'))).not.toBe(waitingKey(task('s1', 'confirm', 'c2')))
  })

  it('主窗口在前面、或者她在桌面上能提醒时不发通知', () => {
    expect(shouldNotify({ mainFocused: false, characterCanTalk: false })).toBe(true)
    expect(shouldNotify({ mainFocused: true, characterCanTalk: false })).toBe(false)
    expect(shouldNotify({ mainFocused: false, characterCanTalk: true })).toBe(false)
  })

  it('通知的文字：一个任务说清在等什么，几个任务列出来', () => {
    expect(waitingNotice([task('s1', 'confirm', 'c1')])).toEqual({ title: '艾拉 · 任务「修购物车」在等你', body: '要改 cart.py，等你点头' })
    expect(waitingNotice([task('s1', 'plan', null, '')])).toEqual({ title: '艾拉 · 任务「（还没开始）」在等你', body: '计划写好了，等你看' })
    const many = waitingNotice([task('s1', 'confirm'), task('s2', 'paused', null, '迁移数据库')])
    expect(many.title).toBe('艾拉 · 2 个任务在等你')
    expect(many.body).toBe('「修购物车」有一步要你确认\n「迁移数据库」计划做到一半停下了，等你说继续')
    // 交给翻译：模板和参数都传过去
    const tr = vi.fn((zh: string) => `EN:${zh}`)
    expect(waitingNotice([task('s1', 'confirm', 'c1')], tr).title).toBe('EN:艾拉 · 任务「{name}」在等你')
  })

  it('WaitingWatch：第一次问到就在等的也报；之后只报新的；数量照旧告诉她', async () => {
    let data: WaitingTask[] = [task('s1', 'confirm', 'c1')]
    const send = vi.fn()
    const fresh = vi.fn()
    const watch = new WaitingWatch(async () => ({ ok: true, data }), send, fresh)
    await watch.tick()
    await watch.tick()
    expect(fresh.mock.calls.map((c) => c[0].map((s: WaitingTask) => s.id))).toEqual([['s1']])
    data = [task('s1', 'confirm', 'c1'), task('s2', 'plan')]
    await watch.tick()
    expect(fresh.mock.calls.at(-1)?.[0].map((s: WaitingTask) => s.id)).toEqual(['s2'])
    expect(send.mock.calls).toEqual([[1], [2]])
    // 回答了再等同一个：算新的
    data = []
    await watch.tick()
    data = [task('s1', 'confirm', 'c1')]
    await watch.tick()
    expect(fresh).toHaveBeenCalledTimes(3)
  })
})
