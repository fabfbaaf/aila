/**
 * 挪窗口，不改它的大小。
 *
 * 缩放不是 100%（比如 150%）时，Windows 上的 Electron 只 setPosition 的话，窗口每挪一下都会变大一两个像素。
 * 她走几趟、开场演一遍，300×480 的角色窗口就长到 800×950；她画在窗口下半截，
 * 窗口一大，人就沉到任务栏下面、掉出屏幕，看着像被页面盖住了。
 * 所以角色窗口、艾拉指针挪动时一律带上原来的大小用 setBounds。
 */

import type { BrowserWindow } from 'electron'

export interface Size {
  width: number
  height: number
}

export function placeWindow(w: Pick<BrowserWindow, 'setBounds'>, x: number, y: number, size: Size): void {
  w.setBounds({ x: Math.round(x), y: Math.round(y), width: size.width, height: size.height })
}
