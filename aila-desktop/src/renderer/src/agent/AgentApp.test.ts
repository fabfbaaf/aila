/** 真实任务页的预算交互回归：HTTP 与实时流乱序，以及金额输入不能触发工具确认快捷键。 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createRenderer, nextTick, type App } from 'vue'
import type { AgentBudgetEvent, AgentEvent, AgentSession, AgentSessionSummary, ModelGroup, PairPick } from '../../../shared/agent'
import type { AgentSource } from './source'
import type { Transcript } from './fold'
import AgentApp from './AgentApp.vue'
import { lang } from '../i18n'
import { newTaskDraft } from '../shell/intents'

const fixture = vi.hoisted(() => ({ source: {} as AgentSource }))
vi.mock('./source', () => ({ createAgentSource: () => fixture.source }))
vi.mock('../platform/bridge', () => ({ bridge: null }))

interface ViewNode {
  tag: string
  text: string
  value: string
  children: ViewNode[]
  parent: ViewNode | null
  props: Record<string, any>
  listeners: Map<string, (event: any) => void>
  addEventListener: (event: string, callback: (event: any) => void) => void
  getRootNode: () => object
  focus: () => void
  select: () => void
  close: () => void
}
function node(tag: string, text = ''): ViewNode {
  const listeners = new Map<string, (event: any) => void>()
  return {
    tag, text, value: '', children: [], parent: null, props: {}, listeners,
    addEventListener: (event, callback) => { listeners.set(event, callback) },
    getRootNode: () => ({}), focus: vi.fn(), select: vi.fn(), close: vi.fn()
  }
}
const renderer = createRenderer<ViewNode, ViewNode>({
  createElement: (tag) => node(tag), createText: (text) => node('#text', text), createComment: (text) => node('#comment', text),
  setText: (target, text) => { target.text = text },
  setElementText: (target, text) => { target.text = text; target.children = [] },
  parentNode: (target) => target.parent,
  nextSibling: (target) => target.parent?.children[target.parent.children.indexOf(target) + 1] ?? null,
  patchProp: (target, key, _before, after) => { target.props[key] = after },
  insert: (target, parent, anchor) => {
    if (target.parent) target.parent.children.splice(target.parent.children.indexOf(target), 1)
    target.parent = parent
    const index = anchor ? parent.children.indexOf(anchor) : -1
    parent.children.splice(index < 0 ? parent.children.length : index, 0, target)
  },
  remove: (target) => {
    if (target.parent) target.parent.children.splice(target.parent.children.indexOf(target), 1)
    target.parent = null
  }
})
function find(target: ViewNode, test: (item: ViewNode) => boolean): ViewNode | undefined {
  return test(target) ? target : target.children.map((child) => find(child, test)).find(Boolean)
}
const byId = (root: ViewNode, id: string): ViewNode => find(root, (item) => item.props.id === id)!
const byClass = (root: ViewNode, name: string): ViewNode => find(root, (item) => typeof item.props.class === 'string' && item.props.class.split(' ').includes(name))!
const viewText = (target: ViewNode): string => (target.tag === '#comment' ? '' : target.text) + target.children.map(viewText).join('')
function all(target: ViewNode, test: (item: ViewNode) => boolean): ViewNode[] {
  return [...(test(target) ? [target] : []), ...target.children.flatMap((child) => all(child, test))]
}
async function settle(): Promise<void> { for (let i = 0; i < 10; i++) await Promise.resolve(); await nextTick() }
function keydown(target: ViewNode, key: string, global: (event: any) => void): void {
  let stopped = false
  const event = { key, target, preventDefault: vi.fn(), stopPropagation: () => { stopped = true } }
  for (let n: ViewNode | null = target; n; n = n.parent) {
    const handlers = n.props.onKeydown
    for (const handler of Array.isArray(handlers) ? handlers : handlers ? [handlers] : []) handler(event)
    if (stopped) return
  }
  global(event)
}

const summary = (): AgentSessionSummary => ({
  id: 's1', cwd: 'C:/项目', title: '任务', mode: 'ask', model: 'mock', events: 2, running: true,
  usage: { prompt: 0, completion: 0, cache_hit: 0, cache_miss: 0 }, cost: null, budget: 0.01
})
let app: App | undefined
let root: ViewNode
let event: (sid: string, e: AgentEvent) => void
let globalKey: (event: any) => void
let debug: { t: { value: Transcript }; open: (sid: string) => Promise<void> }
beforeEach(async () => {
  vi.useFakeTimers()
  vi.stubGlobal('Document', class {})
  vi.stubGlobal('ShadowRoot', class {})
  vi.stubGlobal('HTMLTextAreaElement', class {})
  const host = {
    setTimeout, setInterval, clearTimeout,
    addEventListener: (name: string, listener: (e: any) => void) => { if (name === 'keydown') globalKey = listener },
    removeEventListener: vi.fn()
  }
  vi.stubGlobal('window', host)
  fixture.source = {
    list: vi.fn(async () => [summary()]),
    get: vi.fn(async () => ({ ...summary(), events: [{ type: 'start', seq: 0, budget: 0.01 }, { type: 'user', seq: 1, t: 1, text: '做任务' }] })),
    linkGemini: vi.fn(async (_sid: string, url: string | null) => ({ ...summary(), gemini_url: url })),
    openGemini: vi.fn(async () => true),
    setBudget: vi.fn(), screenshot: vi.fn(async () => 'data:image/png;base64,preview'),
    create: vi.fn(), memory: vi.fn(async () => []), send: vi.fn(), plan: vi.fn(async () => {}),
    pair: vi.fn(async () => ({ message: '' })),
    watch: vi.fn(), projects: vi.fn(async () => []), models: vi.fn(async () => null),
    takeFocus: vi.fn(async () => null), confirm: vi.fn(async () => true), interrupt: vi.fn(async () => {}),
    onEvent: (cb: (sid: string, e: AgentEvent) => void) => { event = cb }, onStreamEnd: vi.fn(), onFocus: vi.fn()
  } as unknown as AgentSource
  root = node('root')
  app = renderer.createApp(AgentApp)
  app.mount(root)
  await settle()
  debug = (host as unknown as { __agent: typeof debug }).__agent
})
afterEach(() => { app?.unmount(); app = undefined; vi.useRealTimers(); vi.unstubAllGlobals() })

describe('新任务的模型', () => {
  it('可以搜到并选中本机模型，列表刷新时不会换掉用户的选择，开任务失败在弹窗内说明', async () => {
    const group: ModelGroup = {
      engine: 'codex', title: 'ChatGPT', ready: true, logged_in: true, problem: '', hints: [],
      can_login: false, installs_adapter: false, loading: false,
      models: [{ value: 'base', name: '默认模型', default: true }, { value: 'gpt-6-luna', name: 'GPT-6 Luna' }]
    }
    fixture.source.modelGroups = vi.fn(async () => [group])
    vi.mocked(fixture.source.create).mockRejectedValue(new Error('项目路径不可用'))
    byClass(root, 'new').props.onClick()
    await settle()
    const picker = byClass(root, 'picker')
    byClass(picker, 'trigger').props.onClick()
    await settle()
    const search = byClass(picker, 'model-search')
    expect(search.props['aria-label']).toBe('搜索模型或厂商')
    search.props['onUpdate:modelValue']('luna')
    await settle()
    const choice = find(picker, (element) => element.tag === 'button' && viewText(element) === 'GPT-6 Luna')!
    choice.props.onClick()
    await settle()
    expect(viewText(byClass(picker, 'trigger'))).toContain('GPT-6 Luna')
    byClass(picker, 'trigger').props.onClick()
    await settle()
    const reload = find(picker, (element) => element.tag === 'button' && viewText(element) === '刷新')!
    vi.mocked(fixture.source.modelGroups).mockResolvedValueOnce([{ ...group, loading: true, models: [group.models[0]] }])
    reload.props.onClick()
    await settle()
    expect(viewText(byClass(picker, 'trigger'))).toContain('gpt-6-luna')
    expect(viewText(picker)).toContain('正在获取模型列表…')
    reload.props.onClick()
    await settle()
    const project = find(picker, (element) => element.tag === 'button' && element.props.title === summary().cwd)!
    await project.props.onClick()
    await settle()
    expect(fixture.source.create).not.toHaveBeenCalled() // 点项目只是选上，点「开始」才开
    await byClass(picker, 'start-new').props.onClick()
    await settle()
    expect(fixture.source.create).toHaveBeenCalledWith(summary().cwd, 'ask', false, null, 'project', 'codex', 'gpt-6-luna', [])
    expect(find(picker, (element) => element.props.role === 'alert')?.text).toBe('项目路径不可用')
  })
  it('新任务的主模型和协作者分别保存，协作者名单随任务打开', async () => {
    const group = (engine: 'codex' | 'codebuddy', title: string, value: string): ModelGroup => ({
      engine, title, ready: true, logged_in: true, problem: '', hints: [], can_login: false, installs_adapter: false,
      loading: false, models: [{ name: title, value }]
    })
    fixture.source.modelGroups = vi.fn(async () => [
      group('codex', 'Codex', 'gpt-6-luna'), group('codebuddy', 'CodeBuddy', 'hy4flash-free')
    ])
    const picks: PairPick[] = [{ agent: 'codex', model: 'gpt-6-luna' }, { agent: 'codebuddy', model: 'hy4flash-free' }]
    const idle = { ...summary(), id: 'team1', collaborators: picks, running: false, events: 1 }
    vi.mocked(fixture.source.list).mockResolvedValue([idle])
    vi.mocked(fixture.source.create).mockResolvedValue(idle)
    vi.mocked(fixture.source.get).mockResolvedValue({
      ...idle, events: [{ type: 'start', seq: 0, mode: 'ask' }]
    })
    byClass(root, 'new').props.onClick()
    await settle()
    const picker = byClass(root, 'picker')
    const team = byClass(picker, 'new-team')
    for (const label of ['Codex', 'CodeBuddy']) {
      byClass(team, 'trigger').props.onClick()
      await settle()
      find(team, (element) => element.tag === 'button' && viewText(element) === label)!.props.onClick()
      await settle()
    }
    expect(viewText(team)).toContain('Codex')
    expect(viewText(team)).toContain('CodeBuddy')
    await find(picker, (element) => element.tag === 'button' && element.props.title === summary().cwd)!.props.onClick()
    await byClass(picker, 'start-new').props.onClick()
    await settle()
    expect(fixture.source.create).toHaveBeenLastCalledWith(summary().cwd, 'ask', false, null, 'project', null, '', picks)
    expect(viewText(byClass(root, 'team-roster'))).toContain('主模型先拟分工')
  })
})

describe('主任务协作', () => {
  it.each([true, false])('补齐后台启动或已结束的任务事件（运行中 %s）', async (running) => {
    const streamEnd = vi.mocked(fixture.source.onStreamEnd).mock.calls[0][0]
    const watch = vi.mocked(fixture.source.watch)
    vi.mocked(fixture.source.list).mockResolvedValue([{ ...summary(), running: false, events: 3 }])
    event('s1', { type: 'turn_end', seq: 2, t: 2, reason: 'done' })
    streamEnd('s1')
    await settle()
    watch.mockClear()

    await vi.advanceTimersByTimeAsync(15000)
    expect(watch).not.toHaveBeenCalled()

    vi.mocked(fixture.source.list).mockResolvedValue([{ ...summary(), running, events: running ? 3 : 5 }])
    await vi.advanceTimersByTimeAsync(15000)
    expect(watch.mock.calls).toEqual([['s1', 2]])

    event('s1', { type: 'user', seq: 3, t: 3, handback: ['child'], title: '「后端」交回来了', text: '后端修好了' })
    event('s1', { type: 'turn_end', seq: 4, t: 4, reason: 'done' })
    await settle()
    expect(viewText(root)).toContain('「后端」交回来了')
  })

  it('单独派出的子任务也能直接返回主任务', async () => {
    vi.mocked(fixture.source.get).mockResolvedValueOnce({
      ...summary(), id: 'child', parent: 's1', running: false,
      events: [{ type: 'start', seq: 0 }]
    })
    await debug.open('child')
    const back = find(root, (item) => item.tag === 'button' && viewText(item) === '返回主任务')
    expect(back).toBeDefined()
    await back!.props.onClick()
    expect(fixture.source.get).toHaveBeenLastCalledWith('s1')
  })

  it('显示接口与负责文件，点击确认后才提交派工', async () => {
    const proposal = {
      type: 'pair_proposal', seq: 2, proposal_id: 'p1', contract: '返回 items',
      acceptance: '前端显示返回的数据', test_file: 'tests/test_flow.py',
      assignments: [
        { agent: 'claude', model: '', title: '前端', task: '显示任务', paths: ['frontend.py'] },
        { agent: 'codex', model: 'gpt-6.2', title: '后端', task: '查询任务', paths: ['backend.py'] }
      ]
    }
    event('s1', proposal)
    await settle()
    expect(viewText(root)).toContain('返回 items')
    expect(viewText(root)).toContain('frontend.py')
    expect(fixture.source.pair).not.toHaveBeenCalled()
    const approve = find(root, (item) => item.tag === 'button' && viewText(item) === '确认并派工')!
    await approve.props.onClick()
    expect(fixture.source.pair).toHaveBeenCalledWith('s1', {
      action: 'approve', proposal_id: 'p1',
      picks: [{ agent: 'claude', model: '' }, { agent: 'codex', model: 'gpt-6.2' }]
    })
  })
})

describe('任务页的 Gemini 对话', () => {
  it('校验、保存、打开并解除当前任务的对话关联', async () => {
    const button = (text: string): ViewNode => find(root, (item) => item.tag === 'button' && viewText(item) === text)!
    const chat = 'https://gemini.google.com/app/abcdef123456'
    expect(button('关联 Gemini 对话')).toBeUndefined()
    expect(button('Gemini 对话')).toBeUndefined()
    byClass(root, 'more').props.onClick({ stopPropagation() {} })
    await settle()
    expect(viewText(byClass(root, 'menu-pop'))).toContain('关联 Gemini 对话')
    await button('关联 Gemini 对话').props.onClick()
    const input = find(root, (item) => item.tag === 'input' && item.props.type === 'url')!
    const form = input.parent!
    input.value = 'https://example.com'
    input.listeners.get('input')!({ target: input })
    await form.props.onSubmit({ preventDefault() {} })
    await settle()
    expect(viewText(byId(root, input.props['aria-describedby']))).toContain('Gemini')
    expect(fixture.source.linkGemini).not.toHaveBeenCalled()
    input.value = `${chat}?hl=en`
    input.listeners.get('input')!({ target: input })
    await form.props.onSubmit({ preventDefault() {} })
    await settle()
    expect(fixture.source.linkGemini).toHaveBeenCalledWith('s1', chat)
    expect(viewText(byClass(root, 'top'))).toContain('Gemini 对话')
    await button('Gemini 对话').props.onClick()
    expect(fixture.source.openGemini).toHaveBeenCalledWith(chat)
    const options = find(root, (item) => item.props['aria-label'] === 'Gemini 对话选项')!
    options.props.onClick()
    await settle()
    await button('更改关联').props.onClick()
    const editor = find(root, (item) => item.tag === 'input' && item.props.type === 'url')!
    const nextChat = 'https://gemini.google.com/app/987654fedcba'
    editor.value = nextChat
    editor.listeners.get('input')!({ target: editor })
    await editor.parent!.props.onSubmit({ preventDefault() {} })
    await settle()
    expect(fixture.source.linkGemini).toHaveBeenLastCalledWith('s1', nextChat)
    options.props.onClick()
    await settle()
    await button('解除关联').props.onClick()
    await settle()
    expect(fixture.source.linkGemini).toHaveBeenLastCalledWith('s1', null)
    expect(button('Gemini 对话')).toBeUndefined()
    expect(button('关联 Gemini 对话')).toBeDefined()
  })
})

describe('任务页网页截图', () => {
  it('成功的截图事件可以在原工具卡片里展开预览', async () => {
    const screenshot = '1234567890abcdef1234567890abcdef.png'
    event('s1', { type: 'tool', seq: 2, id: 'shot', name: 'browser_screenshot', status: 'ok', content: '截图已保存', screenshot })
    await settle()
    expect(fixture.source.screenshot).not.toHaveBeenCalled()
    const header = byClass(root, 'head')
    expect(header.tag).toBe('button')
    expect(header.props['aria-expanded']).toBe(false)
    header.props.onClick()
    await settle()
    expect(fixture.source.screenshot).toHaveBeenCalledWith('s1', screenshot)
    expect(find(root, (item) => item.tag === 'img')?.props).toMatchObject({
      src: 'data:image/png;base64,preview',
      alt: '编程任务截取的网页'
    })
  })
})

it('项目依据随工具结果进入任务卡片，展开后可核对出处', async () => {
  const evidence = [
    { id: 'd1', document: '规格.md', heading: '刷新', page: null, version: '18dc01233211', text: '每两小时检查' },
    { id: 'c1', file: 'poll.py', symbol: 'tick', start: 6, end: 7, depth: 0, text: 'INTERVAL = 6 * 3600',
      from_id: null, relation: null, via: null }
  ]
  event('s1', { type: 'tool', seq: 2, id: 'p1', name: 'project_evidence', status: 'ok', content: '检索结果', evidence })
  await settle()
  const header = byClass(root, 'head')
  expect(viewText(header)).toContain('2 条项目依据')
  header.props.onClick()
  await settle()
  const sources = all(root, (item) => item.tag === 'details')
  expect(sources.map(viewText).join(' ')).toContain('规格.md · 刷新')
  expect(sources.map(viewText).join(' ')).toContain('poll.py:6–7')
  expect(sources.map(viewText).join(' ')).toContain('INTERVAL = 6 * 3600')
})

describe('任务页预算', () => {
  it('保存先返回较大 seq 时补齐日志，晚到的流不会丢掉工具、用量或结束记录', async () => {
    const budget: AgentBudgetEvent = { type: 'budget', seq: 6, t: 3, amount: 0.02 }
    const middle: AgentEvent[] = [
      { type: 'assistant', seq: 2, text: '读到文件', tool_calls: [{ id: 'a', name: 'read_file', arguments: '{"path":"a.txt"}' }] },
      { type: 'usage', seq: 3, prompt: 10, completion: 5 },
      { type: 'tool', seq: 4, id: 'a', name: 'read_file', status: 'ok', content: '文件内容' },
      { type: 'turn_end', seq: 5, t: 2, reason: 'done', cost: 0.004 }
    ]
    let respond!: (session: AgentSession) => void
    vi.mocked(fixture.source.get).mockImplementationOnce(() => new Promise((resolve) => { respond = resolve }))
    vi.mocked(fixture.source.setBudget).mockResolvedValue(budget)
    await byClass(root, 'budget-button').props.onClick()
    await settle()
    const input = byId(root, 'task-budget-amount')
    input.value = '0.02'
    input.listeners.get('input')!({ target: input })
    await byId(root, 'task-budget-editor').props.onSubmit({ preventDefault() {} })
    expect(fixture.source.get).toHaveBeenCalledTimes(2)
    expect(debug.t.value.lastSeq).toBe(1)
    respond({ ...summary(), running: false, budget: 0.02, events: [...debug.t.value.events, ...middle, budget] })
    await settle()
    for (const e of middle) event('s1', e)
    event('s1', budget)
    await settle()
    expect(debug.t.value.lastSeq).toBe(6)
    expect(debug.t.value.budget).toBe(0.02)
    expect(debug.t.value.usage).toMatchObject({ prompt: 10, completion: 5 })
    expect(debug.t.value.items.filter((item) => item.kind === 'text')).toMatchObject([{ text: '读到文件' }])
    expect(debug.t.value.items.filter((item) => item.kind === 'tool')).toMatchObject([{ status: 'ok', content: '文件内容' }])
    expect(debug.t.value.items.filter((item) => item.kind === 'end')).toMatchObject([{ reason: 'done', cost: 0.004 }])
  })

  it('等待工具确认时，两处预算输入的 1/2/Esc 不批准工具也不打断，表单 Enter 仍可保存', async () => {
    event('s1', { type: 'confirm', seq: 2, id: 'c1', call_id: 'a', tool: 'run_command', can_remember: true })
    await settle()
    expect(debug.t.value.pending?.confirm?.id).toBe('c1')
    await byClass(root, 'budget-button').props.onClick()
    await settle()
    const input = byId(root, 'task-budget-amount')
    for (const key of ['1', '2', 'Enter']) keydown(input, key, globalKey)
    const saved: AgentBudgetEvent = { type: 'budget', seq: 3, amount: 0.01 }
    vi.mocked(fixture.source.setBudget).mockResolvedValue(saved)
    vi.mocked(fixture.source.get).mockResolvedValueOnce({ ...summary(), events: [...debug.t.value.events, saved] })
    await byId(root, 'task-budget-editor').props.onSubmit({ preventDefault() {} })
    await settle()
    expect(fixture.source.setBudget).toHaveBeenCalledWith('s1', 0.01)
    await byClass(root, 'budget-button').props.onClick()
    await settle()
    keydown(byId(root, 'task-budget-amount'), 'Escape', globalKey)
    await settle()
    expect(find(root, (item) => item.props.id === 'task-budget-editor')).toBeUndefined()
    await byClass(root, 'new').props.onClick()
    await settle()
    expect(debug.t.value.pending?.confirm?.id).toBe('c1')
    for (const key of ['1', '2', 'Escape']) keydown(byId(root, 'new-task-budget'), key, globalKey)
    expect(fixture.source.confirm).not.toHaveBeenCalled()
    expect(fixture.source.interrupt).not.toHaveBeenCalled()
    globalKey({ key: '1', target: root, preventDefault: vi.fn() })
    expect(fixture.source.confirm).toHaveBeenCalledWith('c1', true, false)
  })

  it('切换会话尚未返回时，旧预算保存回执不能抢回旧会话', async () => {
    let saved!: (event: AgentBudgetEvent) => void
    let loaded!: (session: AgentSession) => void
    vi.mocked(fixture.source.setBudget).mockImplementationOnce(() => new Promise((resolve) => { saved = resolve }))
    await byClass(root, 'budget-button').props.onClick()
    await settle()
    const saving = byId(root, 'task-budget-editor').props.onSubmit({ preventDefault() {} })
    vi.mocked(fixture.source.get).mockImplementationOnce(() => new Promise((resolve) => { loaded = resolve }))
    const switching = debug.open('s2')
    saved({ type: 'budget', seq: 2, amount: 0.01 })
    await saving
    await settle()
    expect(fixture.source.get).toHaveBeenCalledTimes(2)
    expect(fixture.source.get).toHaveBeenLastCalledWith('s2')
    loaded({ ...summary(), id: 's2', budget: 0.5, events: [{ type: 'start', seq: 0, budget: 0.5 }] })
    await switching
    await settle()
    expect(debug.t.value.budget).toBe(0.5)
    expect(byClass(root, 'budget-button').props.title).toContain('上限 ¥0.50')
  })
})

describe('电脑任务入口', () => {
  it('电脑命令记住按钮写清跨电脑任务的范围，项目命令保留项目范围', async () => {
    event('s1', { type: 'confirm', seq: 2, id: 'project-confirm', call_id: 'a', tool: 'run_command', can_remember: true })
    await settle()
    expect(viewText(root)).toContain('这条命令在这个项目里不用再问')
    vi.mocked(fixture.source.get).mockResolvedValue({
      ...summary(), id: 'computer-confirm', kind: 'computer', running: true,
      events: [{ type: 'start', seq: 0, mode: 'ask', kind: 'computer' }]
    })
    await debug.open('computer-confirm')
    event('computer-confirm', { type: 'confirm', seq: 1, id: 'computer-command', call_id: 'b', tool: 'run_command', can_remember: true })
    await settle()
    expect(viewText(root)).toContain('这条命令在电脑任务里不用再问')
    expect(viewText(root)).not.toContain('这条命令在这个项目里不用再问')
  })

  it('从自动和新分支切到电脑后只留两种权限，创建时不夹带项目、自动或分支状态', async () => {
    await byClass(root, 'new').props.onClick()
    await settle()
    const auto = find(root, (item) => item.tag === 'input' && item.props.value === 'auto')!
    auto.props['onUpdate:modelValue']('auto')
    byId(root, 'new-task-isolate').props['onUpdate:modelValue'](true)
    byId(root, 'new-task-plan').props['onUpdate:modelValue'](true)
    const computer = find(root, (item) => item.tag === 'input' && item.props.value === 'computer')!
    computer.props['onUpdate:modelValue']('computer')
    await settle()
    const picker = byClass(root, 'picker')
    expect(viewText(picker)).not.toContain('工作区内自动')
    expect(find(picker, (item) => item.props.id === 'new-task-isolate')).toBeUndefined()
    expect(viewText(picker)).toContain('先出方案再动手')
    const computerSession: AgentSession = {
      ...summary(), id: 'computer1', kind: 'computer', cwd: 'C:/Users/test', running: false,
      events: [{ type: 'start', seq: 0, mode: 'ask', kind: 'computer' }]
    }
    vi.mocked(fixture.source.create).mockResolvedValue({ ...computerSession, events: 1 })
    vi.mocked(fixture.source.get).mockResolvedValue(computerSession)
    await byClass(root, 'start-new').props.onClick()
    await settle()
    expect(fixture.source.create).toHaveBeenCalledWith(undefined, 'ask', false, null, 'computer', null, '', [])
    expect(viewText(byClass(root, 'proj'))).toContain('电脑')
    expect(all(byClass(root, 'mode'), (item) => item.tag === 'option').map(viewText)).toEqual(['只读', '先问再改'])
    expect(find(root, (item) => item.tag === 'section' && item.props.class === 'memory')).toBeUndefined()
    const composer = find(root, (item) => item.tag === 'textarea')!
    composer.props['onUpdate:modelValue']('先整理测试文件夹')
    await settle()
    byClass(root, 'send').props.onClick()
    expect(fixture.source.send).toHaveBeenCalledWith('computer1', '先整理测试文件夹', false, true)
    // 电脑任务没有项目代码：不给「审查改动」，输入 /review 只提示
    expect(viewText(root)).not.toContain('审查改动')
    vi.mocked(fixture.source.send).mockClear()
    composer.props['onUpdate:modelValue']('/review')
    await settle()
    byClass(root, 'send').props.onClick()
    await settle()
    expect(fixture.source.send).not.toHaveBeenCalled()
    expect(viewText(root)).toContain('电脑任务没有项目代码可审')
  })

  it('电脑任务仍可查看和批准计划，阶段流显示在原任务页', async () => {
    const planEvents: AgentEvent[] = [
      { type: 'start', seq: 0, mode: 'ask', kind: 'computer' },
      { type: 'user', seq: 1, text: '整理测试文件夹', plan_request: true },
      { type: 'assistant', seq: 2, text: '', tool_calls: [{ id: 'p1', name: 'propose_plan', arguments: '{}' }] },
      { type: 'tool', seq: 3, id: 'p1', name: 'propose_plan', status: 'ok',
        plan: { goal: '整理测试文件夹', stages: [
          { title: '列出文件', goal: '只读盘点', verify: '列出将要移动的文件' },
          { title: '按类型整理', goal: '等待确认后移动', verify: '核对文件数量' }
        ] } },
      { type: 'turn_end', seq: 4, reason: 'done' }
    ]
    vi.mocked(fixture.source.get).mockResolvedValue({
      ...summary(), id: 'c2', kind: 'computer', running: false, events: planEvents
    })
    await debug.open('c2')
    await settle()
    expect(viewText(byClass(root, 'plan-card'))).toContain('列出文件')
    await byClass(root, 'go').props.onClick()
    expect(fixture.source.plan).toHaveBeenCalledWith('c2', 'approve', false)
    event('c2', { type: 'plan_decision', seq: 5, approved: true, pause_each: false })
    event('c2', { type: 'user', seq: 6, text: '开始盘点', plan_stage: 0, title: '第 1/2 阶段：列出文件' })
    await settle()
    expect(viewText(byClass(root, 'stage-line'))).toContain('第 1/2 阶段：列出文件')
    expect(viewText(byClass(root, 'plan-card'))).toContain('做到第 1/2 阶段')
  })
})

describe('换界面语言', () => {
  it('服务端拼好的文字按新语言重新取：任务列表、打开着的任务', async () => {
    await debug.open('s1')
    await settle()
    vi.mocked(fixture.source.get).mockClear()
    vi.mocked(fixture.source.list).mockClear()
    try {
      lang.value = 'en'
      await settle()
      expect(fixture.source.get).toHaveBeenCalledWith('s1')
      expect(fixture.source.list).toHaveBeenCalled()
    } finally {
      lang.value = 'zh'
    }
  })
})

describe('一句话开任务', () => {
  it('新任务详情加载失败时保留草稿，重试原任务且不会向旧项目发消息', async () => {
    const old = { ...summary(), running: false, events: 2 }
    const created = { ...old, id: 'new-failed', cwd: 'D:/work/shop' }
    vi.mocked(fixture.source.list).mockResolvedValue([old, created])
    vi.mocked(fixture.source.create).mockResolvedValue(created)
    let failNew = true
    vi.mocked(fixture.source.get).mockImplementation(async (sid) => {
      if (sid === created.id && failNew) throw new Error('暂时读不到刚开的任务')
      const start = { type: 'start', seq: 0, mode: 'ask' }
      return sid === created.id ? { ...created, events: [start] } :
        { ...old, events: [start, { type: 'turn_end', seq: 1, t: 1, reason: 'done' }] }
    })
    await debug.open(old.id)
    await settle()
    byClass(root, 'new').props.onClick()
    await settle()
    const picker = byClass(root, 'picker')
    byClass(picker, 'goal').props['onUpdate:modelValue']('@shop 新项目的工作')
    await settle()
    await byClass(picker, 'start-new').props.onClick()
    await settle()
    expect(fixture.source.get).toHaveBeenCalledWith(created.id)
    expect(fixture.source.send).not.toHaveBeenCalled()
    expect(viewText(picker)).toContain('重试打开任务')
    failNew = false
    await byClass(picker, 'start-new').props.onClick()
    await settle()
    expect(fixture.source.create).toHaveBeenCalledTimes(1)
    expect(fixture.source.send).toHaveBeenCalledTimes(1)
    expect(fixture.source.send).toHaveBeenCalledWith(created.id, '新项目的工作')
  })
  it('写下要做什么、打 @项目名 选项目，回车就开任务并把这句话发出去（@ 去掉）', async () => {
    const other = { ...summary(), id: 's2', cwd: 'D:/work/shop', title: '别的任务', running: false }
    vi.mocked(fixture.source.list).mockResolvedValue([summary(), other])
    const created = { ...summary(), id: 'new1', cwd: 'D:/work/shop', running: false, events: 1 }
    vi.mocked(fixture.source.create).mockResolvedValue(created)
    const original = fixture.source.get
    fixture.source.get = vi.fn(async (sid: string) => (sid === 'new1' ? { ...created, events: [{ type: 'start', seq: 0, mode: 'ask' }] } : original(sid))) as typeof original
    await debug.open('s1') // 刷新一下列表，最近的项目里有 shop
    await settle()
    byClass(root, 'new').props.onClick()
    await settle()
    const picker = byClass(root, 'picker')
    const goal = byClass(picker, 'goal')
    goal.props['onUpdate:modelValue']('@shop 给购物车加个打折函数')
    await settle()
    const chosen = find(picker, (el) => el.tag === 'button' && el.props.title === 'D:/work/shop')!
    expect(chosen.props['aria-checked']).toBe(true)
    const prevent = vi.fn()
    goal.props.onKeydown({ key: 'Enter', shiftKey: false, isComposing: false, preventDefault: prevent, stopPropagation: vi.fn() })
    await settle()
    expect(prevent).toHaveBeenCalled()
    expect(fixture.source.create).toHaveBeenCalledWith('D:/work/shop', 'ask', false, null, 'project', null, '', [])
    await settle()
    expect(fixture.source.send).toHaveBeenCalledWith('new1', '给购物车加个打折函数')
  })

  it('没写要做什么：只开任务，不发消息；其余选项收在「更多选项」里，标题后写着现在用的', async () => {
    const created = { ...summary(), id: 'new2', running: false, events: 1 }
    vi.mocked(fixture.source.create).mockResolvedValue(created)
    const original = fixture.source.get
    fixture.source.get = vi.fn(async (sid: string) => (sid === 'new2' ? { ...created, events: [{ type: 'start', seq: 0, mode: 'ask' }] } : original(sid))) as typeof original
    await debug.open('s1')
    await settle()
    byClass(root, 'new').props.onClick()
    await settle()
    const picker = byClass(root, 'picker')
    expect(viewText(byClass(picker, 'more-summary'))).toContain('花费不限')
    await byClass(picker, 'start-new').props.onClick()
    await settle()
    expect(fixture.source.create).toHaveBeenCalledWith(summary().cwd, 'ask', false, null, 'project', null, '', [])
    expect(fixture.source.send).not.toHaveBeenCalled()
  })
})

describe('对话页开成任务', () => {
  it('开新任务的弹窗里填好那句话和项目（没在列表里的项目放最前面），回车才开', async () => {
    const created = { ...summary(), id: 'fromchat', cwd: 'E:/side/blog', running: false, events: 1 }
    vi.mocked(fixture.source.create).mockResolvedValue(created)
    const original = fixture.source.get
    fixture.source.get = vi.fn(async (sid: string) => (sid === 'fromchat' ? { ...created, events: [{ type: 'start', seq: 0, mode: 'ask' }] } : original(sid))) as typeof original
    newTaskDraft.value = { goal: '@blog 首页加个标题', project: { name: 'blog', path: 'E:/side/blog' } }
    await settle()
    expect(newTaskDraft.value).toBeNull()
    const picker = byClass(root, 'picker')
    const chips = all(picker, (el) => el.tag === 'button' && el.props.role === 'radio')
    expect(chips[0].props.title).toBe('E:/side/blog')
    expect(chips[0].props['aria-checked']).toBe(true)
    expect(fixture.source.create).not.toHaveBeenCalled()
    await byClass(picker, 'start-new').props.onClick()
    await settle()
    expect(fixture.source.create).toHaveBeenCalledWith('E:/side/blog', 'ask', false, null, 'project', null, '', [])
    expect(fixture.source.send).toHaveBeenCalledWith('fromchat', '首页加个标题')
  })
})
