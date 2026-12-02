import { describe, expect, it } from 'vitest'
import type { KnowledgeDoc } from '../../../shared/cloud'
import { noteTitle, splitKnowledge } from './knowledgeList'

const doc = (id: string, name: string, memoryNote?: boolean): KnowledgeDoc =>
  ({ id, name, size: 1, chars: 1, chunks: 1, addedAt: '2026-12-02T00:00:00Z', ...(memoryNote ? { memoryNote } : {}) })

describe('资料页的列表', () => {
  it('她整理的记忆笔记和你放进来的分开', () => {
    const { mine, notes } = splitKnowledge([doc('a', '周报.md'), doc('b', '记忆笔记 · 关于你.md', true), doc('c', '记忆笔记 · 我自己写的.md')])
    expect(mine.map((d) => d.id)).toEqual(['a', 'c']) // 名字像也不算：看 AI 服务给的标记
    expect(notes.map((d) => d.id)).toEqual(['b'])
  })

  it('笔记名去掉前缀和扩展名', () => {
    expect(noteTitle('记忆笔记 · 一起做过的事 · 2026 年 11 月.md')).toBe('一起做过的事 · 2026 年 11 月')
  })
})
