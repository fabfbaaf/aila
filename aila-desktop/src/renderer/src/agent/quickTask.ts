/**
 * 开新任务的弹窗（AgentApp.vue）：先写一句要她做什么，项目默认上次那个，打「@项目名」也能选，点「开始」就开、这句话直接发出去。
 *
 * 为什么这样设计：以前要先在八个选项里挑完、点项目开任务，再去输入框里打字；大多数时候你只想说一句话。
 * 模型、权限这些默认用上次的（记在 localStorage），收在「更多选项」里，弹窗里一行写着现在用的是什么。
 * 这里只放纯函数（认 @、挑默认项目、权限模式的记忆），有测试；弹窗本身在 AgentApp.vue。
 */
import type { AgentMode } from '../../../shared/agent'
import type { ProjectChoice } from './source'

export const LAST_PROJECT = 'aila.agent.project'
export const LAST_MODE = 'aila.agent.mode'

const norm = (path: string): string => path.toLowerCase().replace(/[\\/]+$/, '')

/** 默认选哪个项目：上次用的还在列表里就是它，不然是列表第一个（最近做过任务的），都没有是空 */
export function defaultProject(choices: ProjectChoice[], last: string | null): string {
  const hit = last ? choices.find((c) => norm(c.path) === norm(last)) : undefined
  return hit?.path ?? choices[0]?.path ?? ''
}

/** 话里打的「@项目名」对上了哪个项目（多个时最后一个算数；名字不分大小写） */
export function mentionedProject(goal: string, choices: ProjectChoice[]): ProjectChoice | null {
  let found: ProjectChoice | null = null
  for (const m of goal.matchAll(/(^|\s)@([^\s@]+)/g)) {
    const hit = choices.find((c) => c.name.toLowerCase() === m[2].toLowerCase())
    if (hit) found = hit
  }
  return found
}

/** 发给她之前把「@项目名」去掉：已经在那个项目里了，留着她会以为是别的东西 */
export function stripMention(goal: string, choice: ProjectChoice | null): string {
  if (!choice) return goal.trim()
  const name = choice.name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  return goal.replace(new RegExp(`(^|\\s)@${name}(?=\\s|$)`, 'gi'), '$1').replace(/[ \t]{2,}/g, ' ').trim()
}

/**
 * 上次用的权限模式。「全部放开」不记：它连开网页、用外部工具都不问，每次都得你自己选；
 * 这次能用的里没有（电脑任务没有「工作区内自动」）也退回「先问再改」
 */
export function lastMode(raw: string | null, allowed: readonly AgentMode[]): AgentMode {
  return raw && raw !== 'full' && (allowed as readonly string[]).includes(raw) ? (raw as AgentMode) : 'ask'
}

/** 这次开任务以后记下的权限模式（「全部放开」不记，见 lastMode） */
export function modeToRemember(mode: AgentMode): AgentMode | null {
  return mode === 'full' ? null : mode
}
