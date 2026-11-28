import { describe, expect, it } from 'vitest'
import { cleanConflicts } from '../../../shared/conflicts'
import { conflictLine, conflictTip } from './conflicts'

describe('冲突预警', () => {
  it('你这边变了、和别的任务撞了，各一句', () => {
    expect(conflictLine({ kind: 'yours', files: ['a.py'], count: 1 })).toBe('你的代码里 a.py 在开分支以后变了：现在合并会被拦下')
    expect(conflictLine({ kind: 'task', files: ['a.py', 'b.py'], count: 12, with: 's2', title: '文档' })).toBe(
      '和「文档」都改了 a.py、b.py 等 12 个文件：先合并的那个会让另一个合不进来'
    )
    expect(conflictTip([{ kind: 'yours', files: ['a'], count: 1 }, { kind: 'task', files: ['b'], count: 1, title: 'x' }]).split('\n')).toHaveLength(2)
  })

  it('接口返回的东西不像样就丢掉', () => {
    expect(cleanConflicts(null)).toEqual({})
    expect(cleanConflicts({ s1: [{ kind: 'yours', files: ['a'], count: 1 }, { kind: 'boom' }, { kind: 'task', files: [1], count: 1 }], s2: 'x', s3: [] })).toEqual({
      s1: [{ kind: 'yours', files: ['a'], count: 1 }]
    })
  })
})
