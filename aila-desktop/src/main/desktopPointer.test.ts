import { afterEach, describe, expect, it, vi } from 'vitest'

const electron = vi.hoisted(() => {
  const window = {
    setAlwaysOnTop: vi.fn(), setIgnoreMouseEvents: vi.fn(), showInactive: vi.fn(), once: vi.fn(),
    setBounds: vi.fn(), loadURL: vi.fn(async () => undefined), isDestroyed: vi.fn(() => false)
  }
  const screen = {
    getPrimaryDisplay: vi.fn(() => ({ workArea: { x: 10, y: 20 } })),
    getDisplayNearestPoint: vi.fn(() => ({ bounds: { x: -1000, y: 0, width: 1000, height: 500 } })),
    screenToDipPoint: vi.fn(({ x, y }: { x: number; y: number }) => ({ x: x / 2, y: y / 2 })),
    on: vi.fn(), off: vi.fn()
  }
  return { window, screen, BrowserWindow: vi.fn(function () { return window }) }
})
vi.mock('electron', () => ({ BrowserWindow: electron.BrowserWindow, screen: electron.screen }))

import { DesktopPointer } from './desktopPointer'

afterEach(() => {
  vi.useRealTimers()
  vi.clearAllMocks()
})

describe('艾拉指针', () => {
  it('启动时显示独立指针，点击穿透且不抢焦点', () => {
    new DesktopPointer()
    expect(electron.BrowserWindow).toHaveBeenCalledWith(expect.objectContaining({
      width: 30, height: 30, focusable: false, transparent: true, skipTaskbar: true
    }))
    expect(electron.window.setIgnoreMouseEvents).toHaveBeenCalledWith(true)
    expect(electron.window.setBounds).toHaveBeenLastCalledWith({ x: 34, y: 44, width: 30, height: 30 })
    const show = electron.window.once.mock.calls.find(([event]) => event === 'ready-to-show')?.[1]
    show?.()
    expect(electron.window.showInactive).toHaveBeenCalledOnce()
  })

  it('换算跨屏物理坐标，闲下来回到停靠位置', () => {
    vi.useFakeTimers()
    const pointer = new DesktopPointer()
    pointer.move(1, [-400, 200])
    expect(electron.window.setBounds).toHaveBeenLastCalledWith({ x: -202, y: 98, width: 30, height: 30 })
    pointer.move(2, [-301, 241])
    pointer.rest(1)
    expect(electron.window.setBounds).toHaveBeenLastCalledWith({ x: -152, y: 119, width: 30, height: 30 })
    vi.advanceTimersByTime(900)
    expect(electron.window.setBounds).toHaveBeenLastCalledWith({ x: 34, y: 44, width: 30, height: 30 })
  })
})
