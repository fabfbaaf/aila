import { describe, expect, it, vi } from 'vitest'
import { WaitingWatch, countWaiting } from './waitingWatch'

describe('谁在等你', () => {
  it('数等你确认、等你看计划的任务；变了才告诉她', async () => {
    expect(countWaiting([{ waiting: 'confirm' }, { waiting: null }, { waiting: 'plan' }] as never)).toBe(2)
    let data: unknown[] = [{ waiting: 'confirm' }]
    const send = vi.fn()
    const watch = new WaitingWatch(async () => ({ ok: true, data: data as never }), send)
    await watch.tick()
    await watch.tick()
    expect(send.mock.calls).toEqual([[1]])
    data = []
    await watch.tick()
    expect(send.mock.calls).toEqual([[1], [0]])
    watch.reset()
    await watch.tick()
    expect(send.mock.calls.at(-1)).toEqual([0])
  })

  it('AI 服务没开、出错时不动', async () => {
    const send = vi.fn()
    await new WaitingWatch(async () => ({ ok: false, error: 'x' }), send).tick()
    await new WaitingWatch(async () => { throw new Error('断了') }, send).tick()
    expect(send).not.toHaveBeenCalled()
  })
})
