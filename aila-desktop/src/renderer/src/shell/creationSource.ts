/** 作品制作在桌面用主进程，在浏览器调试时用 AI 代理和下载。 */
import type { Creation, CreationAction, CreationBrief, CreationFile, CreationKind, ImageAsset, SceneEdit } from '../../../shared/creation'
import type { AiResult } from '../../../shared/settings'
import { bridge } from '../platform/bridge'

function unwrap<T>(result: AiResult<T>): T {
  if (!result.ok || result.data === undefined) throw new Error(result.error)
  return result.data
}

const enc = encodeURIComponent
const route = '/studio/creations'
const item = (id: string): string => route + '/' + enc(id)
async function call<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch('/ai' + path, body === undefined ? undefined : {
    method: 'POST', headers: { 'content-type': body instanceof ArrayBuffer ? 'application/octet-stream' : 'application/json' },
    body: body instanceof ArrayBuffer ? body : JSON.stringify(body)
  })
  if (!res.ok) {
    const data: { detail?: unknown } = await res.json().catch(() => ({}))
    throw new Error(typeof data.detail === 'string' ? data.detail : String(res.status))
  }
  return res.json() as Promise<T>
}

const api = bridge

export const creationSource = {
  list: async (kind: CreationKind): Promise<Creation[]> => bridge
    ? unwrap(await bridge.creationList(kind))
    : call(route + '?kind=' + enc(kind)),
  start: async (brief: CreationBrief): Promise<Creation> => bridge ? unwrap(await bridge.creationStart(brief)) : call(route, brief),
  imageService: async (): Promise<{ available: boolean }> => bridge
    ? unwrap(await bridge.creationImageService()) : call(route + '/image-service'),
  illustrate: async (id: string, scene?: number): Promise<Creation> => bridge
    ? unwrap(await bridge.creationIllustrate(id, scene))
    : call(item(id) + '/illustrations' + (scene === undefined ? '' : '?scene=' + scene), {}),
  illustration: async (id: string, asset: string): Promise<string> => bridge
    ? URL.createObjectURL(new Blob([unwrap(await bridge.creationIllustration(id, asset))], { type: 'image/jpeg' }))
    : '/ai' + item(id) + '/illustrations/' + enc(asset),
  edit: async (id: string, index: number, edit: SceneEdit): Promise<Creation> => bridge
    ? unwrap(await bridge.creationScene(id, index, edit))
    : call(item(id) + '/scenes/' + index, edit),
  image: async (name: string, data: ArrayBuffer): Promise<ImageAsset> => bridge
    ? unwrap(await bridge.creationImage(name, data))
    : call(route + '/images?name=' + enc(name), data),
  action: async (id: string, action: CreationAction, feedback = ''): Promise<Creation> => bridge
    ? unwrap(await bridge.creationAction(id, action, feedback))
    : call(item(id) + '/action?action=' + enc(action), { feedback }),
  open: api ? async (id: string, file?: CreationFile): Promise<void> => { unwrap(await api.creationOpen(id, file)) } : undefined,
  preview: async (id: string): Promise<void> => {
    if (api) unwrap(await api.creationPreview(id))
    else window.open('/ai' + item(id) + '/preview/index.html?preview=1', '_blank', 'noopener')
  },
  download: (id: string, file: CreationFile): string => '/ai' + item(id) + '/files/' + enc(file)
}
