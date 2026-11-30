import { describe, expect, it, vi } from 'vitest'
import { RemoteWatch, WaitingWatch, countWaiting, remoteLine } from './waitingWatch'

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

  it('手机远程操作：有就告诉她，过了两分钟（服务那边不报了）就收起', async () => {
    expect(remoteLine({ remote: { at: 1, text: '截了一张电脑屏幕' } })).toBe('截了一张电脑屏幕')
    expect(remoteLine({ remote: null })).toBe('')
    let remote: { at: number; text: string } | null = { at: 1, text: '截了一张电脑屏幕' }
    const send = vi.fn()
    const watch = new RemoteWatch(async () => ({ ok: true, data: { remote } }), send)
    await watch.tick()
    await watch.tick()
    remote = null
    await watch.tick()
    expect(send.mock.calls).toEqual([['截了一张电脑屏幕'], ['']])
  })
})
