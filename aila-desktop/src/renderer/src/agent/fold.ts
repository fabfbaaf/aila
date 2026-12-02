/**
 * 把会话事件折叠成工作窗口里一条条显示的内容（纯逻辑，可以单测）。
 *
 * - 她说的话：逐字事件拼成一段，一步结束时用完整的 assistant 文字校正
 * - 工具：第一次出现（要确认、开始执行、出结果，哪个先到算哪个）时加一张卡片，之后原地更新；
 *   要确认的操作，确认按钮就在这张卡片里
 * - 一轮结束：一行统计（几步、多久、输入多少、命中缓存多少、输出多少）
 * - 整个会话：最新的待办清单、改过的文件、累计用量、权限模式、是不是正在做
 */
import type { EvidenceSource } from '../../../shared/evidence'
import type { AgentEvent, AgentMode, AgentUndoEvent } from '../../../shared/agent'
import { isAgentScreenshotName } from '../../../shared/agent'
import { validBudget, yuan } from '../../../shared/budget'
import { t, localized } from '../i18n'

export interface TodoItem {
  content: string
  status: 'pending' | 'in_progress' | 'completed'
}

export interface ConfirmState {
  id: string
  action: string
  detail: string
  reason: string
  kind: string
  canRemember: boolean
  result?: string
  remember?: boolean
}

export interface ToolItem {
  kind: 'tool'
  key: string
  name: string
  args: Record<string, unknown>
  action: string
  status: string // pending / asking / running / ok / error / denied / rejected / timeout / skipped / interrupted
  content: string
  diff?: string
  file?: string
  todos?: TodoItem[]
  exitCode?: number | null
  screenshot?: string
  evidence?: EvidenceSource[]
  confirm?: ConfirmState
  /** explore、delegate：派出去的助手用的模型、走了几步（报告在 content 里） */
  sub?: { model: string; steps: number }
  /** 跑得久的工具（子 Agent）这会儿在做什么：谁、在做什么。做完就清掉 */
  progress?: { who: string; text: string }
  /** delegate：子 Agent 在自己的分支上改了哪些文件（「M 路径」） */
  files?: string[]
}

export interface EndItem {
  kind: 'end'
  key: string
  reason: string
  error?: string
  steps: number
  seconds: number
  prompt: number
  hit: number
  completion: number
  estimated: boolean
  cost?: number | null
  undo?: UndoPreview
  /** 这一轮做了什么（代码按工具结果算的，不用她自己的描述）：结尾那一行列出来，文件点开看这一轮的改动 */
  summary: TurnSummary
}

export interface TurnSummary {
  files: TurnFile[]
  /** 跑了几条命令、其中几条没成（退出码不是 0） */
  commands: number
  failed: number
  /** 派了几个助手、用的什么模型 */
  helpers: { model: string; count: number }[]
}

export interface TurnFile {
  path: string
  added: number
  deleted: number
  /** 这一轮新建的文件 */
  created: boolean
  /** 这一轮对这个文件的每一次改动（diff），点开文件时按顺序显示 */
  diffs: string[]
}

/** 一段 diff 加了几行、删了几行（不算 +++、--- 文件头） */
export function diffCounts(diff: string): { added: number; deleted: number } {
  let added = 0
  let deleted = 0
  for (const line of diff.split('\n')) {
    if (line.startsWith('+') && !line.startsWith('+++')) added++
    else if (line.startsWith('-') && !line.startsWith('---')) deleted++
  }
  return { added, deleted }
}

/** 结尾那一行：「改了 2 个文件 · 跑了 3 条命令，1 条没成 · 派了 2 个助手（deepseek-flash）」 */
export function summaryText(s: TurnSummary): string {
  const parts: string[] = []
  if (s.files.length) parts.push(t('改了 {n} 个文件', { n: s.files.length }))
  if (s.commands) parts.push(s.failed ? t('跑了 {n} 条命令，{m} 条没成', { n: s.commands, m: s.failed }) : t('跑了 {n} 条命令', { n: s.commands }))
  const helpers = s.helpers.reduce((n, h) => n + h.count, 0)
  if (helpers) parts.push(t('派了 {n} 个助手（{models}）', { n: helpers, models: s.helpers.map((h) => h.model || t('助手')).join('、') }))
  return parts.length ? parts.join(' · ') : t('没改文件')
}

/** 这一轮的总结：文件按第一次改的先后，助手按模型合在一起 */
export function turnSummary(turn: ReturnType<typeof newTurn>): TurnSummary {
  return {
    files: [...turn.files.values()].map((f) => ({ ...f, diffs: [...f.diffs] })),
    commands: turn.commandCount,
    failed: turn.failedCommands,
    helpers: [...turn.helpers].map(([model, count]) => ({ model, count }))
  }
}

export interface UndoPreview {
  turnSeq: number
  files: { path: string; created: boolean }[]
  missing: string[]
  commands: boolean
}

export interface MergeItem {
  kind: 'merge'
  key: string
  merged: boolean
  reason: string
  files: string[]
  tests: { label: string; ok: boolean; seconds: number; tail: string }[]
  conflicts: string[]
  /** 没找到测试命令：可以选「不跑测试直接合并」 */
  noTests: boolean
}

export type Item =
  /**
   * 代码发的那几种（/review、出方案、计划的某个阶段）：text 是一句话的标题，完整的请求不摆出来。
   * 自定义命令（tag: command）：text 是「/发布 v1.2」，detail 是按命令文件展开后真正发给她的话（可以展开看）
   */
  | { kind: 'user'; key: string; text: string; review?: boolean; tag?: 'review' | 'plan' | 'stage' | 'command'; detail?: string }
  | MergeItem
  | { kind: 'text'; key: string; text: string; live: boolean }
  /** 思考过程（艾拉自己的推理模型、本机 Agent 的 agent_thought_chunk 都是 reasoning_delta + assistant.reasoning） */
  | { kind: 'thought'; key: string; text: string; live: boolean }
  | ToolItem
  | EndItem
  | { kind: 'undo'; key: string; result: AgentUndoEvent }
  | { kind: 'note'; key: string; text: string }
  /** 换了别家的模型接着做：这一行带着去另一个任务的按钮（sid） */
  | { kind: 'handoff'; key: string; text: string; sid: string; link: string }

export const MODE_NOTE: Record<string, string> = localized({ read_only: '只读', ask: '先问再改', auto: '工作区内自动', full: '全部放开' })

export function actionOf(name: string, args: Record<string, unknown>): string {
  const s = (k: string): string => String(args[k] ?? '')
  switch (name) {
    case 'read_file':
      return t('读 {path}', { path: s('path') })
    case 'list_files':
      return t('找文件 {pattern}', { pattern: s('pattern') || '*' })
    case 'search':
      return t('搜「{q}」', { q: s('pattern').slice(0, 40) })
    case 'edit_file':
      return t('改 {path}', { path: s('path') })
    case 'write_file':
      return t('写 {path}', { path: s('path') })
    case 'run_command':
      return (args.background ? t('后台：') : '') + (s('description') || s('command')).slice(0, 80)
    case 'todo_write':
      return t('更新待办清单')
    case 'code_search':
      return t('按意思搜「{q}」', { q: s('query').slice(0, 24) })
    case 'code_locate':
      return t('按报错定位代码')
    case 'project_evidence':
      return t('查项目资料和代码依据')
    case 'code_symbol':
      return t('看 {name} 的调用关系', { name: s('name').slice(0, 30) })
    case 'explore':
      return t('派助手去查「{task}」', { task: s('task').trim().slice(0, 30) })
    case 'delegate':
      return args.role === 'review'
        ? t('派审查员「{title}」', { title: s('title').trim().slice(0, 30) })
        : t('派助手做「{title}」', { title: s('title').trim().slice(0, 30) })
    case 'merge_work':
      return t('收回助手 {id} 的改动', { id: s('id') })
    case 'discard_work':
      return t('不要助手 {id} 的改动', { id: s('id') })
    case 'web_search':
      return t('搜网页「{q}」', { q: s('query').slice(0, 40) })
    case 'web_fetch':
      return t('读网页 {url}', { url: s('url').replace(/^https?:\/\//, '').slice(0, 60) })
    case 'job_output':
      return t('看后台任务 {id} 的输出', { id: s('id') })
    case 'job_stop':
      return t('停掉后台任务 {id}', { id: s('id') })
    case 'propose_plan':
      return t('交计划给你看')
    case 'stage_done':
      return t('这个阶段做完了')
    case 'stage_blocked':
      return t('这个阶段卡住了')
    case 'remember':
      return t('记进项目记忆')
    default:
      return name
  }
}

function parseArgs(raw: unknown): Record<string, unknown> {
  try {
    const v = JSON.parse(String(raw || '{}'))
    return v && typeof v === 'object' && !Array.isArray(v) ? v : {}
  } catch {
    return {}
  }
}

export function readUndo(e: AgentEvent): AgentUndoEvent | undefined {
  if (e.type !== 'undo' || typeof e.seq !== 'number' || typeof e.turn_seq !== 'number' ||
      !Array.isArray(e.restored) || !e.skipped || typeof e.skipped !== 'object' || Array.isArray(e.skipped)) return
  return {
    type: 'undo',
    seq: e.seq,
    t: e.t ?? 0,
    turn_seq: e.turn_seq,
    restored: e.restored.filter((path): path is string => typeof path === 'string'),
    skipped: Object.fromEntries(Object.entries(e.skipped).filter(([, reason]) => typeof reason === 'string')),
    commands: e.commands === true
  }
}

function newTurn(t = 0, seq?: number) {
  return {
    seq, start: t, steps: 0, prompt: 0, hit: 0, completion: 0, estimated: false,
    edits: new Map<string, { created: boolean; backedUp: boolean }>(), commands: false,
    // 给结尾的总结用：改了哪些文件（多少行、每次的 diff）、跑了几条命令、派了哪些助手
    files: new Map<string, TurnFile>(), commandCount: 0, failedCommands: 0, helpers: new Map<string, number>()
  }
}

export class Transcript {
  items: Item[] = []
  lastSeq = -1
  running = false
  mode: AgentMode = 'ask'
  model = ''
  /** 本机 Agent 这一轮用的模型编号（task_model 事件，比如 gemini-4-hydrogen）：任务下面「哪几个模型在做」用 */
  engineModel = ''
  budget: number | null = null
  todos: TodoItem[] = []
  /** 改过的文件 → 改了几次 */
  files = new Map<string, number>()
  usage = { prompt: 0, hit: 0, completion: 0, estimated: false }
  /** 在新分支上做：分支名（放弃了是 null）；closed：分支放弃了，这个会话不再接任务 */
  branch: string | null = null
  closed = false
  /** 写在日志里的事件（执行轨迹要用）；每一步的输入和命中缓存（上下文账本要用） */
  events: AgentEvent[] = []
  steps: { prompt: number; hit: number }[] = []
  /** 本机 Agent 自己的斜杠命令（engine_commands，最新的那份） */
  engineCommands: { name: string; description: string; hint?: string }[] = []
  /** 本机 Agent 报的用量：上下文用了多少、一共多大、花了多少（engine_usage，最近一轮的） */
  engineUsage: { used: number; size: number; cost?: number; currency?: string } | null = null
  /** 它建议的下一句（engine_suggestions）；你说了下一句就清掉 */
  suggestions: string[] = []

  private calls = new Map<string, { name: string; args: Record<string, unknown> }>()
  private tools = new Map<string, ToolItem>()
  private turn = newTurn()
  private lastEnd: EndItem | undefined
  private undone = new Set<number>()
  /** 第几轮：工具调用的 id 只在一轮里唯一（有的模型每轮都从 call_0 开始编号），按「轮 + id」找卡片 */
  private turnNo = 0
  private n = 0

  apply(e: AgentEvent): void {
    if (typeof e.seq === 'number') {
      if (e.seq <= this.lastSeq) return // 重复的（补发和实时重叠）
      this.lastSeq = e.seq
      this.events.push(e)
    }
    switch (e.type) {
      case 'start':
        this.mode = (e.mode as AgentMode) ?? 'ask'
        this.model = String(e.model ?? '')
        this.budget = validBudget(e.budget) ? e.budget : null
        this.branch = (e.branch as { branch?: string } | undefined)?.branch ?? null
        break
      case 'merge':
        this.items.push({
          kind: 'merge',
          key: this.key(),
          merged: Boolean(e.merged),
          reason: String(e.reason ?? ''),
          files: (e.files as string[]) ?? [],
          tests: (e.tests as MergeItem['tests']) ?? [],
          conflicts: (e.conflicts as string[]) ?? [],
          noTests: !e.merged && [ '没找到这个项目的测试命令', t('没找到这个项目的测试命令') ].some((k) => String(e.reason ?? '').includes(k)) // AI 服务的原因可能是中文也可能已经翻好
        })
        break
      case 'branch_closed':
        this.items.push({ kind: 'note', key: this.key(), text: t('放弃了分支 {branch}：你的代码保持原样', { branch: String(e.branch ?? '') }) })
        this.branch = null
        this.closed = true
        break
      case 'user':
        this.closeText()
        if (e.review) this.items.push({ kind: 'user', key: this.key(), text: String(e.title ?? t('审查没提交的改动')), review: true, tag: 'review' })
        else if (e.plan_request) this.items.push({ kind: 'user', key: this.key(), text: String(e.title ?? t('出方案')), tag: 'plan' })
        else if (typeof e.plan_stage === 'number') this.items.push({ kind: 'user', key: this.key(), text: String(e.title ?? t('第 {n} 阶段', { n: e.plan_stage + 1 })), tag: 'stage' })
        else if (e.rejection) // 退回修改：text 是一句标题，detail 是代码按你的意见拼出来、交给她的那段话
          this.items.push({ kind: 'user', key: this.key(), text: String(e.title ?? t('退回修改')), tag: 'command', detail: String(e.text ?? '') })
        else if (Array.isArray(e.handback)) // 派出去的活交回来：代码整理的报告，叫醒主模型汇总
          this.items.push({ kind: 'user', key: this.key(), text: String(e.title ?? t('派出去的活交回来了')), tag: 'command', detail: String(e.text ?? '') })
        else if (e.revision_from || e.pair_failure)
          this.items.push({ kind: 'user', key: this.key(), text: e.revision_from ? t('主任务退回修改') : t('联合验收未通过'), tag: 'command', detail: String(e.text ?? '') })
        else if (typeof e.command === 'string')
          this.items.push({ kind: 'user', key: this.key(), text: String(e.title ?? `/${e.command}`), tag: 'command', detail: String(e.text ?? '') })
        else this.items.push({ kind: 'user', key: this.key(), text: String(e.text ?? '') })
        this.suggestions = []
        this.turn = newTurn(Number(e.t ?? 0), e.seq)
        this.turnNo++
        this.running = true
        break
      case 'reasoning_delta': {
        const last = this.items[this.items.length - 1]
        if (last?.kind === 'thought' && last.live) last.text += String(e.text ?? '')
        else this.items.push({ kind: 'thought', key: this.key(), text: String(e.text ?? ''), live: true })
        break
      }
      case 'engine_commands':
        this.engineCommands = Array.isArray(e.commands)
          ? (e.commands as { name: unknown; description: unknown; hint?: unknown }[])
              .filter((c) => c && typeof c.name === 'string')
              .map((c) => ({ name: String(c.name), description: String(c.description ?? ''), ...(c.hint ? { hint: String(c.hint) } : {}) }))
          : []
        break
      case 'engine_usage':
        this.engineUsage = {
          used: Number(e.used ?? 0),
          size: Number(e.size ?? 0),
          ...(typeof e.cost === 'number' ? { cost: e.cost, currency: String(e.currency ?? '') } : {})
        }
        break
      case 'engine_suggestions':
        this.suggestions = Array.isArray(e.items) ? (e.items as unknown[]).map(String).filter((s) => s.trim()).slice(0, 4) : []
        break
      case 'text_delta': {
        const last = this.items[this.items.length - 1]
        if (last?.kind === 'text' && last.live) last.text += String(e.text ?? '')
        else this.items.push({ kind: 'text', key: this.key(), text: String(e.text ?? ''), live: true })
        break
      }
      case 'assistant': {
        this.turn.steps++
        const text = String(e.text ?? '')
        const reasoning = typeof e.reasoning === 'string' ? e.reasoning : ''
        const thinking = [...this.items].reverse().find((i): i is Extract<Item, { kind: 'thought' }> => i.kind === 'thought' && i.live)
        if (thinking) {
          if (reasoning) thinking.text = reasoning
          thinking.live = false
        } else if (reasoning.trim()) {
          this.closeText()
          this.items.push({ kind: 'thought', key: this.key(), text: reasoning, live: false }) // 回看日志：想的在说的前面
        }
        const last = this.items[this.items.length - 1]
        if (last?.kind === 'text' && last.live) {
          last.text = text
          last.live = false
          if (!text.trim()) this.items.pop()
        } else if (text.trim()) {
          this.items.push({ kind: 'text', key: this.key(), text, live: false })
        }
        for (const c of (e.tool_calls as { id: string; name: string; arguments: string }[]) ?? []) {
          this.calls.set(`${this.turnNo}:${c.id}`, { name: c.name, args: parseArgs(c.arguments) })
        }
        break
      }
      case 'usage': {
        const prompt = Number(e.prompt ?? 0)
        const hit = Number(e.cache_hit ?? 0)
        const completion = Number(e.completion ?? 0)
        const est = Boolean(e.estimated)
        this.turn.prompt += prompt
        this.turn.hit += hit
        this.turn.completion += completion
        this.turn.estimated ||= est
        this.usage.prompt += prompt
        this.usage.hit += hit
        this.usage.completion += completion
        this.usage.estimated ||= est
        // 压缩、子 Agent（purpose = 工具名）的用量算进总数，但不是主 Agent 的一步
        if (!e.purpose) this.steps.push({ prompt, hit })
        break
      }
      case 'confirm': {
        const tool = this.tool(String(e.call_id ?? ''), String(e.tool ?? ''))
        tool.status = 'asking'
        tool.confirm = {
          id: String(e.id),
          action: String(e.action ?? ''),
          detail: String(e.detail ?? ''),
          reason: String(e.reason ?? ''),
          kind: String(e.kind ?? ''),
          canRemember: Boolean(e.can_remember)
        }
        break
      }
      case 'confirm_end': {
        for (const t of this.tools.values()) {
          const c = t.confirm
          if (c && c.id === e.id) {
            c.result = String(e.result ?? '')
            c.remember = Boolean(e.remember)
            if (e.result === 'approved') t.status = 'pending'
          }
        }
        break
      }
      case 'tool_start': {
        const tool = this.tool(String(e.id), String(e.name ?? ''))
        tool.status = 'running'
        if (e.status) tool.action = String(e.status)
        break
      }
      case 'task_model':
        this.engineModel = String(e.model ?? '')
        break
      case 'tool_progress': {
        const tool = this.tools.get(`${this.turnNo}:${String(e.id)}`)
        if (tool && tool.status === 'running') tool.progress = { who: String(e.who ?? ''), text: String(e.text ?? '') }
        break
      }
      case 'tool': {
        const tool = this.tool(String(e.id), String(e.name ?? ''))
        tool.status = String(e.status ?? 'ok')
        tool.content = String(e.content ?? '')
        tool.progress = undefined
        if (Array.isArray(e.files) && tool.name === 'delegate') tool.files = e.files.map(String)
        if (tool.name === 'browser_screenshot' && tool.status === 'ok' && isAgentScreenshotName(e.screenshot)) {
          tool.screenshot = e.screenshot
        }
        if (tool.name === 'project_evidence' && tool.status === 'ok' && Array.isArray(e.evidence)) {
          tool.evidence = e.evidence as EvidenceSource[]
        }
        if (typeof e.diff === 'string') tool.diff = e.diff
        if (typeof e.file === 'string') {
          tool.file = e.file
          if (tool.status === 'ok') this.files.set(e.file, (this.files.get(e.file) ?? 0) + 1)
        }
        if (Array.isArray(e.todos)) {
          tool.todos = e.todos as TodoItem[]
          this.todos = tool.todos
        }
        if ('exit_code' in e) tool.exitCode = e.exit_code as number | null
        if (typeof e.sub === 'string') {
          tool.sub = { model: String(e.model ?? ''), steps: Number(e.steps ?? 0) }
          this.turn.helpers.set(tool.sub.model, (this.turn.helpers.get(tool.sub.model) ?? 0) + 1)
        }
        if (e.status === 'ok' && tool.name === 'run_command') this.turn.commands = true
        if (tool.name === 'run_command' && ['ok', 'error'].includes(tool.status)) {
          this.turn.commandCount++
          if (tool.status === 'error' || (typeof tool.exitCode === 'number' && tool.exitCode !== 0)) this.turn.failedCommands++
        }
        if (e.status === 'ok' && (tool.name === 'edit_file' || tool.name === 'write_file') && typeof e.file === 'string') {
          const counts = diffCounts(typeof e.diff === 'string' ? e.diff : '')
          const seen = this.turn.files.get(e.file)
          if (seen) {
            seen.added += counts.added
            seen.deleted += counts.deleted
            if (typeof e.diff === 'string' && e.diff) seen.diffs.push(e.diff)
          } else {
            this.turn.files.set(e.file, { path: e.file, ...counts, created: e.created === true, diffs: typeof e.diff === 'string' && e.diff ? [e.diff] : [] })
          }
        }
        if (e.status === 'ok' && (tool.name === 'edit_file' || tool.name === 'write_file') && typeof e.file === 'string') {
          const previous = this.turn.edits.get(e.file)
          const backedUp = typeof e.after === 'string' && e.after.length > 0 &&
            (e.created === true || (typeof e.snap === 'number' && Number.isSafeInteger(e.snap) && e.snap >= 0))
          this.turn.edits.set(e.file, { created: previous?.created ?? (e.created === true), backedUp: backedUp && (previous?.backedUp ?? true) })
        }
        break
      }
      case 'plan_decision':
        this.closeText()
        this.items.push({ kind: 'note', key: this.key(), text: e.approved ? (e.pause_each ? t('你批准了计划：每个阶段做完停一下') : t('你批准了计划：按阶段做下去')) : t('你没要这份计划') })
        break
      case 'stage_reset': {
        this.closeText()
        const restored = Array.isArray(e.restored) ? e.restored.length : 0
        const skipped = e.skipped && typeof e.skipped === 'object' ? Object.keys(e.skipped as object) : []
        let text = restored
          ? t('重做第 {n} 阶段：退回了这一阶段改的 {count} 个文件', { n: Number(e.stage ?? 0) + 1, count: restored })
          : t('重做第 {n} 阶段', { n: Number(e.stage ?? 0) + 1 })
        if (skipped.length) text += t('；没退回：{files}', { files: skipped.join('、') })
        if (e.commands) text += t('（跑过的命令退不回去）')
        this.items.push({ kind: 'note', key: this.key(), text })
        break
      }
      case 'plan_pause':
        this.closeText()
        this.items.push({ kind: 'note', key: this.key(), text: t('计划停在第 {n} 阶段：{why}', { n: Number(e.stage ?? 0) + 1, why: String(e.text ?? '') }) })
        break
      case 'acceptance': {
        this.closeText()
        const n = Array.isArray(e.comments) ? e.comments.length : 0
        const head = e.verdict === 'accepted' ? t('你验收通过了') : n ? t('你退回了修改（{n} 条意见）', { n }) : t('你退回了修改')
        this.items.push({ kind: 'note', key: this.key(), text: typeof e.note === 'string' && e.note ? `${head}：${e.note}` : head })
        break
      }
      case 'plan_end':
        this.closeText()
        this.items.push({ kind: 'note', key: this.key(), text: t('计划全部做完了') })
        break
      case 'handoff_in':
        this.closeText()
        this.items.push({
          kind: 'handoff', key: this.key(), sid: String(e.from ?? ''), link: t('看原来的任务'),
          text: t('从 {from} 换成 {to} 接着做：前情已经交给它', { from: String(e.from_model ?? ''), to: String(e.model ?? '') || t('新的模型') })
        })
        break
      case 'handoff_out':
        this.closeText()
        this.items.push({
          kind: 'handoff', key: this.key(), sid: String(e.to ?? ''), link: t('去新任务'),
          text: e.branch_moved
            ? t('换成 {to} 在新任务里接着做（分支也交给它了）', { to: String(e.model ?? '') || t('新的模型') })
            : t('换成 {to} 在新任务里接着做', { to: String(e.model ?? '') || t('新的模型') })
        })
        break
      case 'compaction':
        this.closeText()
        this.items.push({ kind: 'note', key: this.key(), text: t('上下文快满了：用交接说明代替了前面的对话') })
        break
      case 'mode':
        this.mode = e.mode as AgentMode
        this.items.push({ kind: 'note', key: this.key(), text: t('权限模式：{mode}', { mode: MODE_NOTE[String(e.mode)] ?? String(e.mode) }) })
        break
      case 'budget':
        if (validBudget(e.amount)) {
          this.budget = e.amount
          this.items.push({ kind: 'note', key: this.key(), text: e.amount === null ? t('花费上限已取消') : t('花费上限设为 {money}', { money: yuan(e.amount) }) })
        }
        break
      case 'turn_end': {
        this.closeText()
        const t = this.turn
        const undo = t.seq === undefined ? undefined : {
          turnSeq: t.seq,
          files: [...t.edits].filter(([, edit]) => edit.backedUp).map(([path, edit]) => ({ path, created: edit.created })),
          missing: [...t.edits].filter(([, edit]) => !edit.backedUp).map(([path]) => path),
          commands: t.commands
        }
        const end: EndItem = {
          kind: 'end',
          key: this.key(),
          reason: String(e.reason ?? ''),
          error: e.error ? String(e.error) : undefined,
          steps: t.steps,
          seconds: t.start && e.t ? Math.max(0, Number(e.t) - t.start) : 0,
          prompt: t.prompt,
          hit: t.hit,
          completion: t.completion,
          estimated: t.estimated,
          cost: validBudget(e.cost) ? e.cost : null,
          undo,
          summary: turnSummary(t)
        }
        this.items.push(end)
        this.lastEnd = end
        // 还在等的卡片（被打断时）不再转圈
        for (const tool of this.tools.values()) if (['pending', 'running', 'asking'].includes(tool.status)) tool.status = 'interrupted'
        this.running = false
        break
      }
      case 'undo': {
        const result = readUndo(e)
        if (result) {
          this.undone.add(result.turn_seq)
          this.items.push({ kind: 'undo', key: this.key(), result })
        }
        break
      }
    }
  }

  /** 只有最近一轮有底片或新文件，且会话停下、没有撤销过时，才可以给用户预览。 */
  get undoTarget(): EndItem | undefined {
    const end = this.lastEnd
    const undo = end?.undo
    if (!this.running && !this.closed && undo?.files.length && !this.undone.has(undo.turnSeq)) return end
    return undefined
  }

  /** 正在等用户回答的确认 */
  get pending(): ToolItem | undefined {
    for (const t of this.tools.values()) if (t.status === 'asking' && t.confirm && !t.confirm.result) return t
    return undefined
  }

  private tool(id: string, name: string): ToolItem {
    const key = `${this.turnNo}:${id}`
    let tool = this.tools.get(key)
    if (!tool) {
      this.closeText()
      const call = this.calls.get(key)
      const args = call?.args ?? {}
      const toolName = call?.name ?? name
      tool = { kind: 'tool', key: `tool-${key}`, name: toolName, args, action: actionOf(toolName, args), status: 'pending', content: '' }
      this.items.push(tool)
      // 留在列表里的是响应式代理：返回它，后面原地改才会刷新界面
      tool = this.items[this.items.length - 1] as ToolItem
      this.tools.set(key, tool)
    }
    return tool
  }

  private closeText(): void {
    const last = this.items[this.items.length - 1]
    if (last?.kind === 'text' || last?.kind === 'thought') last.live = false
  }

  private key(): string {
    return `i${this.n++}`
  }
}

/** 本机 Agent 报的用量念成一行：上下文用了多少（占几成）、一共花了多少 */
export function engineUsageLine(u: { used: number; size: number; cost?: number; currency?: string }): { context: string; percent: number; cost: string } {
  const percent = u.size > 0 ? Math.min(100, Math.round((u.used / u.size) * 100)) : 0
  const context = u.size > 0 ? `${compact(u.used)} / ${compact(u.size)}（${percent}%）` : compact(u.used)
  const money = typeof u.cost === 'number' ? `${u.currency === 'USD' || !u.currency ? '$' : u.currency + ' '}${u.cost.toFixed(u.cost < 1 ? 3 : 2)}` : ''
  return { context, percent, cost: money }
}

export function compact(n: number): string {
  return n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n)
}

export function endText(end: EndItem): string {
  const words: Record<string, string> = {
    done: t('做完了'),
    max_steps: t('步数到上限了，说「继续」接着做'),
    denied: t('她要做的事连着被权限挡下，先停下了：换个权限模式（比如「先问再改」），或者说清楚接下来怎么做'),
    rejected: t('停下来了，等你说接下来怎么做'),
    timeout: t('一直没等到你的回答，先停下了'),
    interrupted: t('被打断了，说「继续」接着做'),
    budget: t('花到上限了，调高或取消上限后说「继续」接着做'),
    error: end.error ? t('出错了：{why}', { why: end.error }) : t('出错了')
  }
  return words[end.reason] ?? end.reason
}

export function endStats(end: EndItem): string {
  const parts = [t('{n} 步', { n: end.steps }), t('{n} 秒', { n: end.seconds.toFixed(1) })]
  if (end.prompt) {
    parts.push(t('输入 {p}（命中缓存 {pct}%{est}）', { p: compact(end.prompt), pct: Math.round((end.hit / end.prompt) * 100), est: end.estimated ? t('，估算') : '' }))
    parts.push(t('输出 {o}', { o: compact(end.completion) }))
  }
  if (typeof end.cost === 'number' && Number.isFinite(end.cost) && end.cost >= 0) parts.push(yuan(end.cost))
  return parts.join(' · ')
}
