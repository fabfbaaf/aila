/**
 * 她回答一句话时做了什么（aila-ai agent.py 的 step 事件）：每个工具一步，写着做了什么、相关的网址。
 * 对话页上每句回答下面能展开看；记在本机（chat-steps.json，不同步），主进程、角色窗口、主窗口共用这份检查。
 *
 * 网址来自网页、搜索结果（外部内容），所以：
 * - 只留公网的 http(s) 地址（本机、局域网、带用户名密码的都不要）
 * - 对话页点链接时只交「第几句回答、第几步、第几个」，主进程从自己存的那份里查出地址再开
 */

export interface ChatStep {
  /** 做了什么（「搜索「运费」」「读「https://…」」） */
  label: string
  links: string[]
  chatRefs?: string[]
  /** 她当场记下、忘掉的一件事（shared/memoryChip.ts）：undo 是主进程给的撤销编号，undone 是撤销过了 */
  memory?: { undo: string; undone?: boolean }
}

export const MAX_STEPS = 12
export const MAX_LINKS = 6

const PRIVATE_HOST = /^(localhost|.*\.local|.*\.localhost|127\.\d+\.\d+\.\d+|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|169\.254\.\d+\.\d+|0\.0\.0\.0|\[.*\])$/i

/** 能在系统浏览器里打开的：公网的 http(s) 地址 */
export function isPublicLink(url: unknown): url is string {
  if (typeof url !== 'string' || url.length > 500) return false
  try {
    const u = new URL(url)
    return (u.protocol === 'https:' || u.protocol === 'http:') && !u.username && !u.password && !PRIVATE_HOST.test(u.hostname)
  } catch {
    return false
  }
}

/** 收到的步骤像不像样：多的截掉，不认识的丢掉，链接只留公网的 */
export function cleanSteps(raw: unknown): ChatStep[] {
  if (!Array.isArray(raw)) return []
  const out: ChatStep[] = []
  for (const s of raw) {
    if (!s || typeof s !== 'object') continue
    const label = (s as { label?: unknown }).label
    if (typeof label !== 'string' || !label.trim()) continue
    const links = Array.isArray((s as { links?: unknown }).links) ? (s as { links: unknown[] }).links.filter(isPublicLink).slice(0, MAX_LINKS) : []
    const refs = (s as { chatRefs?: unknown }).chatRefs
    const chatRefs = Array.isArray(refs) ? [...new Set(refs.filter((id): id is string => typeof id === 'string' && /^[\w-]{1,64}$/.test(id)))].slice(0, 5) : []
    const mem = (s as { memory?: { undo?: unknown; undone?: unknown } }).memory
    const memory = mem && typeof mem.undo === 'string' && mem.undo.length <= 64 ? { undo: mem.undo, ...(mem.undone === true ? { undone: true } : {}) } : null
    out.push({ label: label.slice(0, 120), links, ...(chatRefs.length ? { chatRefs } : {}), ...(memory ? { memory } : {}) })
    if (out.length >= MAX_STEPS) break
  }
  return out
}

/** 链接显示成「example.com/a/b」：去掉协议，太长截短 */
export function shortLink(url: string): string {
  const s = url.replace(/^https?:\/\//i, '').replace(/\/$/, '')
  return s.length > 60 ? s.slice(0, 57) + '…' : s
}
