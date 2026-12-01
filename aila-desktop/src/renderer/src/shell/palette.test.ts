import { describe, expect, it } from 'vitest'
import type { StoredMemory, StoredMessage } from '../../../shared/cloud'
import type { AgentSessionSummary } from '../../../shared/agent'
import type { CodeProject } from '../../../shared/settings'
import { draftItem, historyItems, memoryItems, searchStatic, sessionLookup, snippet, staticItems, workItems } from './palette'

const ITEMS = staticItems()

describe('Ctrl+K 快捷跳转', () => {
  it('没输入时列动作和页面，不列设置分区和私事', () => {
    const shown = searchStatic(ITEMS, '')
    expect(shown[0].title).toBe('开新任务')
    expect(shown.some((i) => i.group === '设置')).toBe(false)
    expect(historyItems([msg('a', '我在杭州')], '')).toEqual([])
  })

  it('标题开头对上的排最前；设置分区也搜得到', () => {
    expect(searchStatic(ITEMS, '记忆')[0]).toMatchObject({ title: '记忆', act: { kind: 'go', route: { page: 'memory' } } })
    expect(searchStatic(ITEMS, '语音')[0]).toMatchObject({ act: { route: { page: 'settings', section: 'voice' } } })
    expect(searchStatic(ITEMS, '新任务')[0].act).toEqual({ kind: 'new-task' })
    expect(searchStatic(ITEMS, '没有这种东西')).toEqual([])
  })

  it('搜聊过的话（新的在前）和记忆，空格分开的词都要有', () => {
    const list = [msg('a', '周末去杭州爬山'), msg('b', '[happy]杭州的天气不错'), msg('c', '上海', true)]
    const found = historyItems(list, '杭州')
    expect(found.map((i) => i.id)).toEqual(['chat:b', 'chat:a'])
    expect(found[0].title).toBe('杭州的天气不错') // 标签去掉
    expect(found[0].act).toEqual({ kind: 'chat', query: '杭州' })
    expect(historyItems(list, '杭州 爬山').map((i) => i.id)).toEqual(['chat:a'])
    const mems = [{ id: 'm', content: '用户在杭州工作', kind: 'profile' } as StoredMemory]
    expect(memoryItems(mems, '杭州')[0]).toMatchObject({ group: '记忆', act: { route: { page: 'memory' } } })
  })

  it('长的话只截找到的那一段', () => {
    const long = `${'前'.repeat(60)}关键${'后'.repeat(60)}`
    const s = snippet(long, '关键', 5)
    expect(s).toBe('…前前前前前关键后后后后后…')
  })

  it('在任务和项目里按标题开头、标题内、路径和状态排序，平级新的在前', () => {
    const tasks = [
      task('path', '修折扣', 'C:/购物车', 30),
      task('inside', '修购物车', 'C:/shop', 20),
      task('old-prefix', '购物车测试', 'C:/shop', 1),
      task('new-prefix', '购物车新功能', 'C:/shop', 2)
    ]
    const projects: CodeProject[] = [
      { id: 'shop', name: '购物车项目', root: 'C:/shop', addedAt: '2026-11-28T00:00:00Z', state: 'ready' }
    ]
    const items = workItems(tasks, projects, '购物车')
    expect(items.map((item) => item.id)).toEqual(['project:shop', 'task:new-prefix', 'task:old-prefix', 'task:inside', 'task:path'])
    expect(items[0].act).toEqual({ kind: 'new-task', draft: { goal: '', project: { name: '购物车项目', path: 'C:/shop' } } })
    expect(items.at(-1)?.act).toEqual({ kind: 'task', sid: 'path' })
    expect(workItems(tasks, projects, '  ')).toEqual([])
  })

  it('只在状态里命中也能找到任务，查服务时先除去状态词', () => {
    const waiting = { ...task('a', '订单', 'C:/shop', 3), waiting: 'confirm' as const, running: true }
    expect(workItems([waiting], [], 'shop 等你确认')[0]).toMatchObject({ hint: 'shop · 等你确认' })
    expect(sessionLookup('等你确认')).toBe('')
    expect(sessionLookup('订单 等你确认')).toBe('订单')
    expect(sessionLookup('shop Waiting for you', (s) => s === '等你确认' ? 'Waiting for you' : s)).toBe('shop')
  })

  it('识别开任务命令，保留 @项目名和原话作为草稿', () => {
    for (const prefix of ['开新任务：', '新任务:', 'NEW TASK: ']) {
      expect(draftItem(prefix + '@shop 加个打折函数')).toMatchObject({
        act: { kind: 'new-task', draft: { goal: '@shop 加个打折函数', project: null } }
      })
    }
    expect(draftItem('开新任务：')?.act).toEqual({ kind: 'new-task', draft: { goal: '', project: null } })
    expect(draftItem('这个是开新任务：')).toBeNull()
  })
})

function msg(id: string, content: string, deleted = false): StoredMessage {
  return { id, role: 'user', content, createdAt: `2026-11-2${id.charCodeAt(0) - 96}T10:00:00Z`, deleted }
}

function task(id: string, title: string, cwd: string, updated: number): AgentSessionSummary {
  return {
    id, title, cwd, updated, mode: 'ask', model: 'mock', events: 2, outcome: 'done',
    usage: { prompt: 0, completion: 0, cache_hit: 0, cache_miss: 0 }
  }
}
