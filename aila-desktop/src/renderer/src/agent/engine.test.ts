import { describe, expect, it } from 'vitest'
import type { AgentEvent } from '../../../shared/agent'
import { commandMenu } from './commands'
import { Transcript, engineUsageLine } from './fold'

const ev = (type: string, extra: Record<string, unknown> = {}): AgentEvent => ({ type, ...extra })

describe('本机 Agent 另外发来的', () => {
  it('思考过程：边想边显示，说完收起；回看日志时想的在说的前面', () => {
    const t = new Transcript()
    t.apply(ev('start', { seq: 0, mode: 'ask' }))
    t.apply(ev('user', { seq: 1, t: 1, text: '做' }))
    t.apply(ev('reasoning_delta', { text: '先看' }))
    t.apply(ev('reasoning_delta', { text: '看代码' }))
    expect(t.items.at(-1)).toMatchObject({ kind: 'thought', text: '先看看代码', live: true })
    t.apply(ev('text_delta', { text: '改好了' }))
    t.apply(ev('assistant', { seq: 2, text: '改好了。', reasoning: '先看看代码', tool_calls: [] }))
    expect(t.items.slice(1).map((i) => [i.kind, 'live' in i ? i.live : null])).toEqual([['thought', false], ['text', false]])

    const replay = new Transcript()
    replay.apply(ev('start', { seq: 0, mode: 'ask' }))
    replay.apply(ev('user', { seq: 1, t: 1, text: '做' }))
    replay.apply(ev('assistant', { seq: 2, text: '改好了。', reasoning: '想了想', tool_calls: [] }))
    expect(replay.items.slice(1).map((i) => (i.kind === 'thought' || i.kind === 'text' ? `${i.kind}:${i.text}` : i.kind))).toEqual(['thought:想了想', 'text:改好了。'])
  })

  it('它的命令、用量、建议的下一句（你再说话就清掉建议）', () => {
    const t = new Transcript()
    t.apply(ev('start', { seq: 0, mode: 'ask' }))
    t.apply(ev('engine_commands', { seq: 1, commands: [{ name: 'compact', description: '压缩' }, { name: 'commit', description: '它的提交' }, { bad: 1 }] }))
    t.apply(ev('engine_usage', { seq: 2, used: 12000, size: 200000, cost: 0.123, currency: 'USD' }))
    t.apply(ev('engine_suggestions', { seq: 3, items: ['跑一下测试', ' '] }))
    expect(t.engineCommands.map((c) => c.name)).toEqual(['compact', 'commit'])
    expect(t.suggestions).toEqual(['跑一下测试'])
    expect(engineUsageLine(t.engineUsage!)).toEqual({ context: '12.0k / 200.0k（6%）', percent: 6, cost: '$0.123' })
    t.apply(ev('user', { seq: 4, t: 1, text: '再改改' }))
    expect(t.suggestions).toEqual([])
  })

  it('命令菜单：本机 Agent 的任务里没有 /plan /review，同名的听艾拉的', () => {
    const engine = [{ name: 'compact', description: '压缩' }, { name: 'commit', description: '它的提交' }]
    const names = commandMenu('/', [], false, 20, engine).map((c) => `${c.name}:${c.source}`)
    expect(names).toEqual(['commit:builtin', 'pr:builtin', 'pr-comments:builtin', 'compact:engine'])
    expect(commandMenu('/co', [], false, 20, engine).map((c) => c.name)).toEqual(['commit', 'compact'])
    expect(commandMenu('/', [], false, 20).map((c) => c.name)).toContain('plan') // 艾拉自己做的任务照旧
  })
})
