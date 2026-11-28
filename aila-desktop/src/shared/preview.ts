/**
 * 在任务里打开做出来的东西：主进程、预加载、渲染层共用的类型（接口见 aila-ai 的 /agent/sessions/{id}/previews）。
 *
 * 列表由 AI 服务从日志里找（命令输出里的本机网址、这个任务新建改过的网页图片文档）；
 * 界面点开时只交「第几个」，主进程再问服务要真地址、真路径，自己检查一遍才打开。
 */

export type PreviewKind = 'page' | 'image' | 'pdf' | 'video' | 'office'

export interface PreviewUrl {
  url: string
  port: number
  seq?: number
  /** 这个端口现在有没有在听；没查是 null */
  live: boolean | null
  /** 是不是这个任务分到的端口 */
  mine: boolean
}

export interface PreviewFile {
  path: string
  kind: PreviewKind
}

export interface PreviewList {
  urls: PreviewUrl[]
  files: PreviewFile[]
  /** 这个任务分到的端口（以前开的任务没有） */
  ports: { first: number; last: number } | null
}

export type ResolvedPreview = { kind: 'url'; url: string } | { kind: PreviewKind; path: string }

const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1', '[::1]'])

/** 预览窗口能去的网址：本机的 http(s)，不带用户名密码 */
export function isLocalUrl(url: unknown): url is string {
  if (typeof url !== 'string' || url.length > 2000) return false
  try {
    const u = new URL(url)
    return (u.protocol === 'http:' || u.protocol === 'https:') && LOCAL_HOSTS.has(u.hostname) && !u.username && !u.password
  } catch {
    return false
  }
}

export const OFFICE_EXT = ['.pptx', '.docx', '.xlsx']
const VIEW_EXT: Record<string, PreviewKind> = {
  '.html': 'page', '.htm': 'page', '.svg': 'image', '.png': 'image', '.jpg': 'image', '.jpeg': 'image', '.gif': 'image',
  '.webp': 'image', '.pdf': 'pdf', '.mp4': 'video', '.webm': 'video'
}

/** 按扩展名能怎么打开（和服务那边 preview.KINDS 一样）；不认识的是 null */
export function kindOf(path: string): PreviewKind | null {
  const dot = path.lastIndexOf('.')
  const ext = dot < 0 ? '' : path.slice(dot).toLowerCase()
  if (OFFICE_EXT.includes(ext)) return 'office'
  return VIEW_EXT[ext] ?? null
}
