/**
 * 预览窗口：在任务里打开做出来的东西（本机的开发服务器、网页、图片、PDF、视频）。
 *
 * 为什么单独一种窗口：
 * - 没有预加载脚本，拿不到 window.aila；用单独的、不落盘的分区，不和艾拉自己的页面共用 cookie、存储；摄像头这类权限一律不给
 * - 所有窗口都过 navigation.lockDown（只许待在艾拉自己的页面），预览窗口另有自己的范围（previewAllows）：
 *   开的是网址就只能在本机地址之间跳；开的是文件就只能看这个文件所在的文件夹里的东西
 * - 新窗口（window.open、target=_blank）一律不开
 * Office 文档（pptx/docx/xlsx）交给系统里的程序打开，只认这三种扩展名。
 */
import { BrowserWindow, session, type WebContents } from 'electron'
import { dirname, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { isLocalUrl, kindOf, type ResolvedPreview } from '../shared/preview'
import { tm } from './lang'
import { fileInside, requestAllowed } from './previewRules'

const PARTITION = 'aila-task-preview'
// 每个预览窗口能去哪：网址预览是本机地址，文件预览是那个文件夹
const scopes = new WeakMap<WebContents, { kind: 'url' } | { kind: 'file'; dir: string }>()
const fileDirs = new Set<string>()
let sessionReady = false

/** navigation.lockDown 问：这个预览窗口能不能去这个地址（不是预览窗口就是 false） */
export function previewAllows(contents: WebContents, url: string): boolean {
  const scope = scopes.get(contents)
  if (!scope) return false
  return scope.kind === 'url' ? isLocalUrl(url) : fileInside(url, scope.dir)
}

function prepareSession(): Electron.Session {
  const ses = session.fromPartition(PARTITION)
  if (!sessionReady) {
    sessionReady = true
    ses.webRequest.onBeforeRequest((details, cb) => cb({ cancel: !requestAllowed(details.url, fileDirs) }))
    ses.setPermissionRequestHandler((_wc, _perm, cb) => cb(false))
    ses.setPermissionCheckHandler(() => false)
  }
  return ses
}

/** 打开一个预览窗口；target 是 AI 服务重新查过的地址或路径（这里再检查一遍） */
export async function openPreview(target: ResolvedPreview, parent: BrowserWindow | null): Promise<{ ok: boolean; error?: string }> {
  let url: string
  let scope: { kind: 'url' } | { kind: 'file'; dir: string }
  if (target.kind === 'url') {
    if (!isLocalUrl(target.url)) return { ok: false, error: tm('只能打开本机的地址。') }
    url = target.url
    scope = { kind: 'url' }
  } else {
    const kind = kindOf(target.path)
    if (!kind || kind === 'office' || kind !== target.kind) return { ok: false, error: tm('这种文件不在预览窗口里打开。') }
    const dir = dirname(resolve(target.path))
    fileDirs.add(dir)
    url = pathToFileURL(resolve(target.path)).href
    scope = { kind: 'file', dir }
  }
  prepareSession()
  const win = new BrowserWindow({
    width: 1100,
    height: 760,
    title: tm('预览 · {what}', { what: target.kind === 'url' ? target.url : target.path }),
    parent: parent ?? undefined,
    autoHideMenuBar: true,
    backgroundColor: '#ffffff',
    webPreferences: { partition: PARTITION, sandbox: true, contextIsolation: true, nodeIntegration: false }
  })
  win.setMenu(null)
  scopes.set(win.webContents, scope)
  try {
    await win.loadURL(url)
  } catch {
    // 开发服务器停了：页面会显示打不开，窗口留着，起来以后刷新就行
  }
  return { ok: true }
}
