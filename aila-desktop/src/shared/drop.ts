/**
 * 拖给她的文件、剪贴板里的文字：哪些能看、怎么交给她。纯逻辑，主进程和角色窗口共用，有测试。
 *
 * - 看起来存着密钥的文件（.env、私钥……）不看：和编程 Agent 的规则一样（aila-ai runtime/workspace.py 的 SECRET_NAME）
 * - Excel 和 PowerPoint 先在本机转成文字，普通图片和二进制文件不看
 * - 内容会发给大模型，所以发之前把常见的密钥写法打码（和看屏幕的规则一样：aila-ai screen/detect.py 的 SECRETS）
 * - 对话的一句话最多 8000 字（AI 服务的限制），文件内容只放前 MAX_CONTENT 字
 */

export type DropKind = 'text' | 'office' | 'binary' | 'too-big' | 'secret' | 'dir' | 'missing'

export interface DropInfo {
  path: string
  name: string
  kind: DropKind
  size: number
  /** 在哪个 git 仓库里（找得到的话）：可以交给任务页去处理 */
  project?: string
  /** 相对那个仓库的路径 */
  rel?: string
}

/** 最多看多大的文件 */
export const MAX_FILE_BYTES = 200 * 1024
export const MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
export const DOCUMENT_EXTENSIONS = ['txt', 'md', 'markdown', 'pdf', 'docx', 'html', 'htm', 'xlsx', 'pptx']
/** 发给她的文件内容、剪贴板内容最多多少字 */
export const MAX_CONTENT = 6000

const SECRET_NAME = /(^\.env(\..+)?$|\.pem$|\.key$|\.pfx$|\.p12$|^id_(rsa|dsa|ecdsa|ed25519)(\.pub)?$|credentials|secrets?\.(json|ya?ml|toml)$)/i
const SAFE_ENV_EXAMPLES = /^\.env\.(example|sample|template)$/i

export function isSecretName(name: string): boolean {
  return SECRET_NAME.test(name) && !SAFE_ENV_EXAMPLES.test(name)
}

export const isOfficeName = (name: string): boolean => /\.(xlsx|pptx)$/i.test(name)

/** 文件开头有 NUL 字节、或者不可见字符太多：当二进制 */
export function looksBinary(head: Uint8Array): boolean {
  if (!head.length) return false
  let odd = 0
  for (const b of head) {
    if (b === 0) return true
    if (b < 9 || (b > 13 && b < 32)) odd++
  }
  return odd / head.length > 0.1
}

export function classify(name: string, size: number, head: Uint8Array): DropKind {
  if (isSecretName(name)) return 'secret'
  if (isOfficeName(name)) return size > MAX_DOCUMENT_BYTES ? 'too-big' : 'office'
  if (size > MAX_FILE_BYTES) return 'too-big'
  if (looksBinary(head)) return 'binary'
  return 'text'
}

const SECRETS: [RegExp, string][] = [
  [/\bbearer\s+\S+/gi, 'Bearer ***'],
  [/\bsk-[A-Za-z0-9_-]{12,}/g, 'sk-***'],
  [/\b(authorization|cookie)(\s*:\s*).+/gi, '$1$2***'],
  [/\b(api[_-]?key|access[_-]?key|token|secret|password|passwd|pwd)(\s*[:=]\s*)(\S+)/gi, '$1$2***'],
  // 很长的一串、字母数字混着的（令牌、密钥）；不含 / 和 .，路径、网址不受影响
  [/\b(?=[A-Za-z0-9+_-]*\d)(?=[A-Za-z0-9+_-]*[A-Za-z])[A-Za-z0-9+_-]{32,}={0,2}/g, '***']
]

export function redact(text: string): string {
  return SECRETS.reduce((t, [re, repl]) => t.replace(re, repl), text)
}

function cap(text: string): { text: string; cut: boolean } {
  return text.length > MAX_CONTENT ? { text: text.slice(0, MAX_CONTENT), cut: true } : { text, cut: false }
}

/** 拖给她的文件：「讲讲它」时发给她的那句话 */
export function fileMessage(name: string, content: string): string {
  const { text, cut } = cap(redact(content))
  return `帮我看看这个文件「${name}」，说说它是做什么的，有没有明显的问题。${cut ? `（太长了，只给了前 ${MAX_CONTENT} 字）` : ''}\n\`\`\`\n${text}\n\`\`\``
}

/** 拖给她的文件：「交给任务页」时开的任务 */
export function fileTask(rel: string): string {
  return `看看 ${rel}：先读一下，说说它是做什么的、有没有明显的问题。先别改，等我说。`
}

/** 说的话里提到剪贴板（「看看我剪贴板里的报错」） */
export function mentionsClipboard(text: string): boolean {
  return /剪[贴切]板|粘贴板|clipboard/i.test(text)
}

/** 带上剪贴板内容的那句话；剪贴板空的返回 null */
export function clipboardMessage(said: string, clip: string): string | null {
  const trimmed = clip.trim()
  if (!trimmed) return null
  const { text, cut } = cap(redact(trimmed))
  return `${said}\n\n（剪贴板里的内容${cut ? `，太长只给了前 ${MAX_CONTENT} 字` : ''}，密钥已打码）\n\`\`\`\n${text}\n\`\`\``
}

// ---------- 主窗口对话框里塞进来的东西：拖进来的文件、粘贴的截图、@ 引用 ----------

/** 一句话里文件内容一共最多这么多字（加上你说的话不超过 AI 服务的 8000 字） */
export const MAX_ATTACH_TOTAL = 7000

/** 你说的话带上拖进来的几个文件（密钥打码，太长截断）；没说话就用默认的「帮我看看」 */
export function attachMessage(said: string, files: { name: string; content: string }[]): string {
  const head = said.trim() || (files.length === 1 ? `帮我看看这个文件「${files[0].name}」，说说它是做什么的，有没有明显的问题。` : '帮我看看这几个文件。')
  if (!files.length) return head
  const per = Math.max(300, Math.floor((MAX_ATTACH_TOTAL - head.length) / files.length))
  const parts = files.map((f) => {
    const text = redact(f.content)
    const cut = text.length > per
    return `文件「${f.name}」${cut ? `（太长了，只给了前 ${per} 字）` : ''}：\n\`\`\`\n${text.slice(0, per)}\n\`\`\``
  })
  return [head, ...parts].join('\n\n')
}

/** 粘贴的截图在本机认出来的字：填进输入框（你看过再发） */
export function ocrBlock(text: string): string {
  const { text: body, cut } = cap(redact(text.trim()))
  return `（截图里的字，本机认出来的${cut ? `，太长只留了前 ${MAX_CONTENT} 字` : ''}）\n\`\`\`\n${body}\n\`\`\``
}

export interface Mention {
  kind: 'project' | 'task'
  name: string
  /** 项目的路径 / 任务的编号 */
  ref: string
}

/** 你说的话里 @ 了哪些项目、任务：句末加一段引用，她用自己的工具去查（项目按名字搜代码，任务用 task_status 看进度） */
export function mentionNote(said: string, mentions: Mention[]): string {
  const used = mentions.filter((m, i) => said.includes(`@${m.name}`) && mentions.findIndex((x) => x.kind === m.kind && x.ref === m.ref) === i)
  if (!used.length) return said
  const parts = used.map((m) => (m.kind === 'project' ? `项目「${m.name}」（${m.ref}）` : `任务「${m.name}」（编号 ${m.ref}，用 task_status 看进度）`))
  return `${said}\n\n（引用：${parts.join('；')}）`
}

/** 输入框里光标前面是不是正在打「@xx」：返回打了的那几个字（没在打是 null） */
export function mentionQuery(beforeCaret: string): string | null {
  const m = /(^|\s)@([^\s@]{0,30})$/.exec(beforeCaret)
  return m ? m[2] : null
}

/** 对话框里这句话「开成任务」交给任务页：话原样带过去，话里还 @ 着的最后一个项目就是在哪做（没有就用任务页默认的） */
export interface TaskDraft {
  goal: string
  project: { name: string; path: string } | null
}

export function taskFromDraft(said: string, mentions: Mention[]): TaskDraft | null {
  const goal = said.trim()
  if (!goal) return null
  const projects = mentions.filter((m) => m.kind === 'project' && new RegExp(`(^|\\s)@${m.name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?=\\s|$)`).test(goal))
  const last = projects.at(-1)
  return { goal: goal.slice(0, 4000), project: last ? { name: last.name, path: last.ref } : null }
}
