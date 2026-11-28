/**
 * 「做出来的」的纯逻辑（可以单测）：网址、文件在右边栏怎么显示。
 * 列表本身由 AI 服务从日志里找（preview.py），这里只管怎么念出来。
 */
import type { PreviewFile, PreviewList, PreviewUrl } from '../../../shared/preview'

/** 网址显示成「localhost:41000/api」：去掉协议和末尾的斜杠 */
export function shortUrl(url: string): string {
  return url.replace(/^https?:\/\//i, '').replace(/\/$/, '')
}

/** 文件显示文件名，鼠标停上去看完整路径 */
export function fileName(path: string): string {
  const parts = path.split(/[\\/]/)
  return parts[parts.length - 1] || path
}

export function hasPreviews(list: PreviewList | null): boolean {
  return !!list && (list.urls.length > 0 || list.files.length > 0)
}

/** 网址的状态：在跑、停了、不知道；还有是不是别的任务的端口（可能打开的是别的任务的页面） */
export function urlState(u: PreviewUrl): 'live' | 'down' | 'unknown' {
  return u.live === true ? 'live' : u.live === false ? 'down' : 'unknown'
}

export function fileIcon(f: PreviewFile): string {
  return { page: '网页', image: '图片', pdf: 'PDF', video: '视频', office: '文档' }[f.kind]
}
