/**
 * 主进程里和「她的作品」「日记」有关的事：调 AI 服务的接口，以及打开作品的预览窗口。
 *
 * 预览窗口：作品是她写的代码，只当作品看——单独的窗口、沙盒、没有预加载（碰不到本机的任何接口），
 * 单独的会话分区里只放行这件作品自己的文件（AI 服务给的时候还带了最严的 CSP：不能联网），
 * 页面里的链接、弹窗一律不开（全局的 lockDown 管）。
 */

import { BrowserWindow, session, shell } from 'electron'
import { basename, dirname, isAbsolute } from 'node:path'
import { MAX_VIDEO_IMAGE_BYTES, type Creation, type CreationAction, type CreationBrief, type CreationFile,
  type CreationKind, type ImageAsset, type SceneEdit } from '../shared/creation'
import type { AiResult } from '../shared/settings'
import type { DiaryEntry, Work, WorkDetail } from '../shared/studio'
import type { ReviewEntry } from '../shared/review'
import type { ReviewBody } from './weekReview'
import { attempt, json } from './ai'
import { tm } from './lang'

const enc = encodeURIComponent

function call<T>(aiUrl: string, method: string, path: string, body?: unknown, timeout = 15_000): Promise<AiResult<T>> {
  return attempt(async () =>
    json<T>(
      await fetch(`${aiUrl}${path}`, {
        method,
        ...(body === undefined ? {} : { headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) }),
        signal: AbortSignal.timeout(timeout)
      })
    )
  )
}

export interface StartWorkBody {
  hints?: { memories: string[]; tasks: string[]; occasion: string }
  idea?: { title: string; idea: string; kind: 'web' | 'script'; why: string }
  budget?: number
}

export const studio = {
  creations: (aiUrl: string, kind: CreationKind) => call<Creation[]>(aiUrl, 'GET', `/studio/creations?kind=${enc(kind)}`),
  create: (aiUrl: string, brief: CreationBrief) => call<Creation>(aiUrl, 'POST', '/studio/creations', brief),
  creationImageService: (aiUrl: string) => call<{ available: boolean }>(aiUrl, 'GET', '/studio/creations/image-service'),
  creationIllustrate: (aiUrl: string, id: string, scene?: number) =>
    call<Creation>(aiUrl, 'POST', `/studio/creations/${enc(id)}/illustrations${scene === undefined ? '' : `?scene=${scene}`}`),
  creationIllustration: (aiUrl: string, id: string, asset: string) => attempt(async () => {
    const url = `${aiUrl}/studio/creations/${enc(id)}/illustrations/${enc(asset)}`
    const response = await fetch(url, { signal: AbortSignal.timeout(15_000) })
    if (!response.ok || response.headers.get('content-type') !== 'image/jpeg'
      || Number(response.headers.get('content-length')) > MAX_VIDEO_IMAGE_BYTES) throw new Error(tm('请求失败'))
    return response.arrayBuffer()
  }),
  creationScene: (aiUrl: string, id: string, index: number, edit: SceneEdit) =>
    call<Creation>(aiUrl, 'POST', `/studio/creations/${enc(id)}/scenes/${index}`, edit),
  creationImage: (aiUrl: string, name: string, data: ArrayBuffer): Promise<AiResult<ImageAsset>> =>
    attempt(async () => json<ImageAsset>(await fetch(`${aiUrl}/studio/creations/images?name=${enc(name)}`, {
      method: 'POST', headers: { 'content-type': 'application/octet-stream' }, body: data,
      signal: AbortSignal.timeout(30_000)
    }))),
  creationAction: (aiUrl: string, id: string, action: CreationAction, feedback: string) =>
    call<Creation>(aiUrl, 'POST', `/studio/creations/${enc(id)}/action?action=${enc(action)}`, { feedback }),
  works: (aiUrl: string) => call<Work[]>(aiUrl, 'GET', '/studio/works'),
  work: (aiUrl: string, id: string) => call<WorkDetail>(aiUrl, 'GET', `/studio/works/${enc(id)}`),
  // 挑点子要问一次大模型：多给点时间
  start: (aiUrl: string, body: StartWorkBody) => call<Work>(aiUrl, 'POST', '/studio/works', body, 60_000),
  seen: (aiUrl: string, id: string) => call<{ ok: boolean }>(aiUrl, 'POST', `/studio/works/${enc(id)}/seen`),
  remove: (aiUrl: string, id: string) => call<{ ok: boolean }>(aiUrl, 'DELETE', `/studio/works/${enc(id)}`, undefined, 30_000),
  diary: (aiUrl: string) => call<DiaryEntry[]>(aiUrl, 'GET', '/studio/diary'),
  writeDiary: (aiUrl: string, day: string, facts: string[]) =>
    call<DiaryEntry>(aiUrl, 'POST', '/studio/diary', { day, facts }, 60_000),
  reviews: (aiUrl: string) => call<ReviewEntry[]>(aiUrl, 'GET', '/studio/reviews'),
  writeReview: (aiUrl: string, body: ReviewBody) => call<ReviewEntry>(aiUrl, 'POST', '/studio/reviews', body, 90_000)
}

/** 打开这次创作的导出目录或白名单中的交付物。 */
export async function openCreation(aiUrl: string, id: string, filename?: CreationFile): Promise<AiResult<{ ok: boolean }>> {
  const query = filename ? `?filename=${enc(filename)}` : ''
  const result = await call<{ path: string }>(aiUrl, 'GET', `/studio/creations/${enc(id)}/location${query}`)
  const path = result.data?.path
  if (!result.ok || !path) return { ok: false, error: result.error ?? tm('找不到这个交付文件。') }
  const folder = filename ? dirname(path) : path
  const item = dirname(folder)
  if (!isAbsolute(path) || basename(folder) !== 'output' || basename(item) !== id
      || basename(dirname(item)) !== 'creations' || (filename && basename(path) !== filename)) {
    return { ok: false, error: tm('找不到这个交付文件。') }
  }
  const error = await shell.openPath(path)
  return error ? { ok: false, error } : { ok: true, data: { ok: true } }
}

export async function openCreationPreview(aiUrl: string, id: string): Promise<AiResult<{ ok: boolean }>> {
  return attempt(async () => {
    await shell.openExternal(`${aiUrl}/studio/creations/${enc(id)}/preview/index.html?preview=1`)
    return { ok: true }
  })
}

/** 作品 id 的样子（和 AI 服务、shared/shell.ts 一样） */
export const WORK_ID = /^[\w-]{4,64}$/

const PREVIEW_PARTITION = 'aila-studio-preview'

/** 打开网页作品：单独的沙盒窗口，只能加载这件作品自己的文件 */
export async function openWorkPreview(aiUrl: string, id: string, parent: BrowserWindow | null): Promise<AiResult<{ ok: boolean }>> {
  if (!WORK_ID.test(id)) return { ok: false, error: tm('没有这件作品') }
  const detail = await studio.work(aiUrl, id)
  if (!detail.ok || !detail.data) return { ok: false, error: detail.error ?? tm('没有这件作品') }
  const w = detail.data
  if (!w.entry.endsWith('.html')) return { ok: false, error: tm('这件作品不是网页，看它的代码和说明就好') }
  const base = `${aiUrl}/studio/works/${enc(id)}/raw/`
  const ses = session.fromPartition(PREVIEW_PARTITION)
  // 只放行这件作品自己的文件；别的请求（联网、本机别的接口）一律拦下
  ses.webRequest.onBeforeRequest((details, cb) => cb({ cancel: !details.url.startsWith(base) }))
  ses.setPermissionRequestHandler((_wc, _perm, cb) => cb(false))
  const win = new BrowserWindow({
    width: 900,
    height: 700,
    title: tm('艾拉的作品 · {title}', { title: w.title }),
    parent: parent ?? undefined,
    autoHideMenuBar: true,
    backgroundColor: '#101218',
    webPreferences: { partition: PREVIEW_PARTITION, sandbox: true, contextIsolation: true, nodeIntegration: false }
  })
  win.setMenu(null)
  await win.loadURL(base + enc(w.entry))
  return { ok: true, data: { ok: true } }
}

/** 在资源管理器里打开作品文件夹（只认 AI 服务告诉我们的那个） */
export async function revealWork(aiUrl: string, id: string): Promise<AiResult<{ ok: boolean }>> {
  if (!WORK_ID.test(id)) return { ok: false, error: tm('没有这件作品') }
  const detail = await studio.work(aiUrl, id)
  if (!detail.ok || !detail.data) return { ok: false, error: detail.error ?? tm('没有这件作品') }
  const folder = detail.data.folder
  // 文件夹得是 …/works/<id>：防止 AI 服务那边给出别的地方
  if (!/[\\/]works[\\/][\w-]{4,64}$/.test(folder) || !folder.endsWith(id)) return { ok: false, error: tm('作品文件夹不对') }
  const err = await shell.openPath(folder)
  return err ? { ok: false, error: err } : { ok: true, data: { ok: true } }
}
