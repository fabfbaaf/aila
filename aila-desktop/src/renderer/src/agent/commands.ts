/**
 * 输入框里打「/」时弹出的命令菜单：内置的（/review、/plan）加上自定义命令（项目里的、自己的）。
 * 抽成纯函数方便单测；展开命令文件是 AI 服务做的，这里只管列出来、按前缀筛。
 */
import type { AgentCommand } from '../../../shared/agent'
import { localized } from '../i18n'

export interface MenuItem {
  name: string
  description: string
  /** engine：本机 Agent（Codex、Claude Code）自己的命令，原样发给它 */
  source: 'builtin' | AgentCommand['source'] | 'engine'
}

const BUILTIN: MenuItem[] = localized([
  { name: 'plan', description: '先出分阶段的计划，批准后一段一段做', source: 'builtin' },
  { name: 'review', description: '只读地审一遍没提交的改动', source: 'builtin' },
  { name: 'commit', description: '把这次的改动提交到 git（只提交相关文件）', source: 'builtin' },
  { name: 'pr', description: '推送并开 GitHub PR（推送、开 PR 都要你点头）', source: 'builtin' },
  { name: 'pr-comments', description: '按 PR 上的评论接着改', source: 'builtin' }
])
/** 电脑任务不在项目里：没有审查、提交、PR */
const PROJECT_ONLY = new Set(['review', 'commit', 'pr', 'pr-comments'])

export const SOURCE_LABEL: Record<MenuItem['source'], string> = localized({ builtin: '内置', project: '项目', user: '我的', engine: '它的' })
/** 本机 Agent 做的任务：出方案、审查要直接跟它说（服务那边不接） */
const NOT_FOR_ENGINE = new Set(['plan', 'review'])

/**
 * 现在输入的是「/开头、还没打空格」时，列出名字对得上的命令（内置的在前）；否则空列表。
 * 电脑任务没有 /review、/commit、/pr
 */
export function commandMenu(
  text: string,
  custom: AgentCommand[],
  computer = false,
  limit = 8,
  engine: { name: string; description: string }[] | null = null
): MenuItem[] {
  if (!text.startsWith('/') || text.startsWith('//') || /\s/.test(text)) return []
  const q = text.slice(1).toLowerCase()
  const builtin = BUILTIN.filter((c) => !(computer && PROJECT_ONLY.has(c.name)) && !(engine && NOT_FOR_ENGINE.has(c.name)))
  const own: MenuItem[] = [...builtin, ...custom.map((c) => ({ name: c.name, description: c.description, source: c.source }))]
  // 同名的听艾拉的（服务那边也是先认艾拉的命令），它的命令排在后面
  const taken = new Set(own.map((c) => c.name.toLowerCase()))
  const theirs: MenuItem[] = (engine ?? []).filter((c) => !taken.has(c.name.toLowerCase())).map((c) => ({ name: c.name, description: c.description, source: 'engine' }))
  const all = [...own, ...theirs]
  return all.filter((c) => c.name.toLowerCase().startsWith(q)).slice(0, limit)
}

/**
 * 菜单开着时按了 Enter：输入已经是选中的那个完整命令名 → 不拦着（照常发送）；否则补全成「/名字 」
 */
export function pickOnEnter(text: string, item: MenuItem | undefined): string | null {
  if (!item) return null
  return text.toLowerCase() === `/${item.name.toLowerCase()}` ? null : `/${item.name} `
}
