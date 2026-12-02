import { describe, expect, it } from 'vitest'
import type { AgentEvent } from '../../../shared/agent'
import { diffCounts, summaryText, Transcript, type EndItem } from './fold'
import { workingLine, workingModels } from './working'

const ev = (type: string, extra: Record<string, unknown> = {}): AgentEvent => ({ type, ...extra })

describe('一轮做完后的「做了什么」', () => {
  it('列出改了的文件（加减行数、每次的 diff）、跑了几条命令、派了哪些助手', () => {
    const t = new Transcript()
    for (const e of [
      ev('start', { seq: 0, mode: 'ask', model: 'deepseek-flash' }),
      ev('user', { seq: 1, t: 100, text: '加运费' }),
      ev('tool_start', { id: 'a', name: 'edit_file', status: '改 cart.py' }),
      ev('tool', { seq: 2, id: 'a', name: 'edit_file', status: 'ok', file: 'src/cart.py', diff: '--- a\n+++ b\n@@ -1 +1,2 @@\n-x\n+y\n+z' }),
      ev('tool_start', { id: 'b', name: 'edit_file', status: '改 cart.py' }),
      ev('tool', { seq: 3, id: 'b', name: 'edit_file', status: 'ok', file: 'src/cart.py', diff: '@@ -5 +5 @@\n-a\n+b' }),
      ev('tool_start', { id: 'c', name: 'write_file', status: '新建 test.py' }),
      ev('tool', { seq: 4, id: 'c', name: 'write_file', status: 'ok', file: 'test.py', created: true, diff: '+def test():\n+    pass' }),
      ev('tool_start', { id: 'd', name: 'run_command', status: '跑测试' }),
      ev('tool', { seq: 5, id: 'd', name: 'run_command', status: 'ok', exit_code: 1 }),
      ev('tool_start', { id: 'e', name: 'run_command', status: '再跑一次' }),
      ev('tool', { seq: 6, id: 'e', name: 'run_command', status: 'ok', exit_code: 0 }),
      ev('tool_start', { id: 'f', name: 'explore', status: '派助手' }),
      ev('tool', { seq: 7, id: 'f', name: 'explore', status: 'ok', sub: 's1', model: 'deepseek-flash', steps: 3 }),
      ev('tool_start', { id: 'g', name: 'explore', status: '派助手' }),
      ev('tool', { seq: 8, id: 'g', name: 'explore', status: 'ok', sub: 's2', model: 'deepseek-flash', steps: 2 }),
      ev('turn_end', { seq: 9, t: 130, reason: 'done' })
    ]) t.apply(e)
    const end = t.items.find((i): i is EndItem => i.kind === 'end')!
    expect(end.summary.files.map((f) => [f.path, f.added, f.deleted, f.created, f.diffs.length])).toEqual([
      ['src/cart.py', 3, 2, false, 2],
      ['test.py', 2, 0, true, 1]
    ])
    expect(end.summary.commands).toBe(2)
    expect(end.summary.failed).toBe(1)
    expect(end.summary.helpers).toEqual([{ model: 'deepseek-flash', count: 2 }])
    expect(summaryText(end.summary)).toBe('改了 2 个文件 · 跑了 2 条命令，1 条没成 · 派了 2 个助手（deepseek-flash）')
  })

  it('只看了看、没动手：说没改文件；没改成的不算', () => {
    const t = new Transcript()
    for (const e of [
      ev('start', { seq: 0, mode: 'ask' }),
      ev('user', { seq: 1, t: 1, text: '看看' }),
      ev('tool_start', { id: 'a', name: 'edit_file', status: '改 a' }),
      ev('tool', { seq: 2, id: 'a', name: 'edit_file', status: 'error', file: 'a.py', diff: '+x' }),
      ev('turn_end', { seq: 3, t: 2, reason: 'done' })
    ]) t.apply(e)
    const end = t.items.find((i): i is EndItem => i.kind === 'end')!
    expect(end.summary.files).toEqual([])
    expect(summaryText(end.summary)).toBe('没改文件')
    expect(diffCounts('--- a\n+++ b\n+1\n-2\n 3')).toEqual({ added: 1, deleted: 1 })
  })
})

describe('任务下面「哪几个模型在做」', () => {
  const main = { id: 'm', model: 'deepseek-flash', engine: null, running: true, parent: null }
  it('主模型、助手（同一个模型合在一起）、派出去的子任务；没在做的不列', () => {
    const all = [
      main,
      { id: 'c1', model: '', engine: 'codex' as const, running: true, parent: 'm' },
      { id: 'c2', model: 'kimi-k2', engine: null, running: false, parent: 'm' }
    ]
    const list = workingModels({ ...main, helpers: [{ model: 'deepseek-flash', task: 'a' }, { model: 'deepseek-flash', task: 'b' }] }, all)
    expect(workingLine(list)).toBe('deepseek-flash 在做 · 助手 deepseek-flash ×2 · 子任务 codex')
    expect(workingModels({ ...main, running: false }, [])).toEqual([])
  })

  it('打开的任务用对话里正在跑的助手（还不知道模型就叫助手）；主任务停了助手还在跑也列出来', () => {
    expect(workingLine(workingModels(main, [main], ['', '']))).toBe('deepseek-flash 在做 · 助手 ×2')
    expect(workingLine(workingModels({ ...main, running: false, helpers: [{ model: 'qwen', task: 'x' }] }, []))).toBe('在做：助手 qwen')
    expect(workingLine(workingModels({ ...main, model: '', engine: 'claude' as const }, []))).toBe('claude 在做')
  })
})
