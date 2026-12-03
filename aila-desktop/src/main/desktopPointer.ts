// 艾拉的常驻指针。窗口只画标记，布局和移动都在主进程，不接收用户输入。

import { BrowserWindow, screen } from 'electron'
import { placeWindow } from './place'

const SIZE = 30
const TIP = 2
const MARGIN = 24
const REST_MS = 900
const PAGE = `<!doctype html><meta charset="utf-8"><title>艾拉指针</title>
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<style>
  i { position: absolute; clip-path: polygon(0% 0%, 98% 53%, 61% 62%, 35% 99%); }
  i:nth-of-type(1) { inset: 2px 3px 1px 2px; background: #2e1557; }
  i:nth-of-type(2) { inset: 4px 4px 5px 4px; background: #fff; }
  i:nth-of-type(3) { inset: 6px 7px 8px 6px; background: #a871ff; }
</style><i></i><i></i><i></i>`

export class DesktopPointer {
  private readonly window: BrowserWindow
  private owner?: number
  private timer?: ReturnType<typeof setTimeout>

  constructor() {
    this.window = new BrowserWindow({
      width: SIZE, height: SIZE, show: false, transparent: true, frame: false, resizable: false,
      movable: false, focusable: false, skipTaskbar: true, hasShadow: false, alwaysOnTop: true,
      webPreferences: { contextIsolation: true, sandbox: true }
    })
    const window = this.window
    window.setIgnoreMouseEvents(true)
    window.setAlwaysOnTop(true, 'floating')
    window.once('ready-to-show', () => window.showInactive())
    const reset = (): void => this.rest()
    screen.on('display-metrics-changed', reset)
    screen.on('display-removed', reset)
    window.once('closed', () => {
      clearTimeout(this.timer)
      screen.off('display-metrics-changed', reset)
      screen.off('display-removed', reset)
    })
    this.rest()
    void window.loadURL(`data:text/html;charset=UTF-8,${encodeURIComponent(PAGE)}`).catch((err: unknown) => {
      if (!window.isDestroyed()) console.warn('艾拉指针载入失败', err)
    })
  }

  move(chat: number, input: unknown): void {
    if (this.window.isDestroyed()) return
    if (input === null) {
      this.rest(chat)
      return
    }
    if (!Array.isArray(input) || input.length !== 2 || !input.every(Number.isSafeInteger)) return
    // Windows UI Automation 给的是物理像素，Electron 的窗口位置用 DIP。
    const dip = screen.screenToDipPoint({ x: input[0], y: input[1] })
    const point = { x: Math.round(dip.x), y: Math.round(dip.y) }
    const { x, y, width, height } = screen.getDisplayNearestPoint(point).bounds
    if (point.x < x || point.y < y || point.x >= x + width || point.y >= y + height) return
    placeWindow(this.window, point.x - TIP, point.y - TIP, { width: SIZE, height: SIZE })
    this.owner = chat
    clearTimeout(this.timer)
    this.timer = setTimeout(() => this.rest(chat), REST_MS)
  }

  rest(chat?: number): void {
    if (this.window.isDestroyed() || (chat !== undefined && this.owner !== chat)) return
    clearTimeout(this.timer)
    this.owner = undefined
    const { x, y } = screen.getPrimaryDisplay().workArea
    placeWindow(this.window, x + MARGIN, y + MARGIN, { width: SIZE, height: SIZE })
  }
}
