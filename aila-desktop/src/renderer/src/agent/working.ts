/**
 * 任务列表里每个任务下面那一行「哪几个模型在做」：主模型（或者本机 Agent）、派出去的助手、派出去的子任务。
 *
 * 数据来自服务（GET /agent/sessions：running、model、engine、helpers、parent）；正打开的那个任务再加上对话里
 * 这会儿还在跑的助手卡片（列表 15 秒才刷新一次，打开的任务要马上看到）。只列真的在跑的，做完就没有这一行。
 */
import type { AgentSessionSummary } from '../../../shared/agent'
import { t } from '../i18n'

export interface WorkingModel {
  name: string
  /** main：这个任务自己；helper：派出去查资料的助手；child：派出去的子任务 */
  role: 'main' | 'helper' | 'child'
  count: number
}

type Summary = Pick<AgentSessionSummary, 'id' | 'model' | 'engine' | 'running' | 'parent' | 'helpers'>

/** 这个任务这会儿哪几个模型在做。liveHelpers：打开的任务里还在跑的助手（用的模型，不知道是空串） */
export function workingModels(s: Summary, all: readonly Summary[], liveHelpers: readonly string[] = []): WorkingModel[] {
  const out: WorkingModel[] = []
  if (s.running) out.push({ name: s.model || s.engine || t('艾拉'), role: 'main', count: 1 })
  const helpers = liveHelpers.length ? [...liveHelpers] : (s.helpers ?? []).map((h) => h.model)
  add(out, helpers, 'helper')
  add(out, all.filter((c) => c.parent === s.id && c.running && c.id !== s.id).map((c) => c.model || c.engine || ''), 'child')
  return out
}

function add(out: WorkingModel[], names: string[], role: WorkingModel['role']): void {
  for (const name of names) {
    // 模型还不知道（助手刚派出去）就是空串：显示成「助手」「子任务」
    const same = out.find((w) => w.role === role && w.name === name)
    if (same) same.count++
    else out.push({ name, role, count: 1 })
  }
}

/** 一行字：「deepseek-flash 在做 · 助手 deepseek-flash ×2 · 子任务 Codex」 */
export function workingLine(list: readonly WorkingModel[]): string {
  const parts = list.map((w) => {
    const n = w.count > 1 ? ` ×${w.count}` : ''
    if (w.role === 'main') return t('{name} 在做', { name: w.name })
    if (w.role === 'helper') return (w.name ? t('助手 {name}', { name: w.name }) : t('助手')) + n
    return (w.name ? t('子任务 {name}', { name: w.name }) : t('子任务')) + n
  })
  if (parts.length && list[0]?.role !== 'main') parts[0] = t('在做：') + parts[0]
  return parts.join(' · ')
}
