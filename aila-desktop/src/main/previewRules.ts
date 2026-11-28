/** 预览窗口能去哪、能加载什么（纯函数，可以单测；窗口本身在 previewWindow.ts） */
import { resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'

/** 文件地址在不在这个文件夹里（Windows 上不分大小写） */
export function fileInside(url: string, dir: string, win = process.platform === 'win32'): boolean {
  let path: string
  try {
    const u = new URL(url)
    if (u.protocol !== 'file:') return false
    path = resolve(fileURLToPath(u))
  } catch {
    return false
  }
  const base = resolve(dir)
  const norm = (p: string): string => (win ? p.toLowerCase() : p)
  const root = base.endsWith(sep) ? base : base + sep
  return norm(path) === norm(base) || norm(path).startsWith(norm(root))
}

/** 页面里加载的东西：file: 只许读开着的文件预览所在的文件夹；网页、图片这些照常（开发服务器常用到 CDN） */
export function requestAllowed(url: string, dirs: Iterable<string>): boolean {
  if (/^file:/i.test(url)) return [...dirs].some((d) => fileInside(url, d))
  return /^(https?|data|blob|devtools|wss?):/i.test(url)
}
