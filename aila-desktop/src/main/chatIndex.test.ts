import { describe, expect, it } from 'vitest'
import type { StoredMessage } from '../shared/cloud'
import { indexableMessages, indexBatches, localChatIndexUrl } from './chatIndex'
import { OffRecord } from './offRecord'

const msg = (id: string, extra: Partial<StoredMessage> = {}): StoredMessage => ({
  id, role: 'user', content: id, createdAt: '2026-11-15T12:00:00Z', ...extra
})

describe('聊天索引增量', () => {
  it('只向本机服务推送聊天', () => {
    expect(localChatIndexUrl('http://localhost:8765')?.href).toBe('http://localhost:8765/memory/chat-index')
    expect(localChatIndexUrl('http://[::1]:8765')?.hostname).toBe('[::1]')
    expect(localChatIndexUrl('https://192.168.1.2:8765')).toBeNull()
    expect(localChatIndexUrl('https://example.org')).toBeNull()
  })

  it('启动时补齐，排除不记和已删的消息', () => {
    const visible = indexableMessages([msg('keep'), msg('private'), msg('old', { deleted: true })], (id) => id === 'private')
    expect(indexBatches(null, visible)).toEqual([{ keep: ['keep'] }, { upsert: [msg('keep')] }])
  })

  it('只排除打开「这段对话不记」后记过编号的消息', () => {
    const off = new OffRecord(null)
    off.toggle(true)
    off.note('private')
    off.toggle(false)
    off.note('public')
    const history = indexableMessages([msg('private'), msg('public')], (id) => off.has(id))
    expect([...history.keys()]).toEqual(['public'])
  })

  it('后续只推新增、修改和删除，也能清理后来标为隐私的旧条目', () => {
    const previous = indexableMessages([msg('delete'), msg('update'), msg('keep')], () => false)
    const update = msg('update', { content: 'updated' })
    const next = indexableMessages([msg('delete'), update, msg('keep', { seq: 999 }), msg('new')], (id) => id === 'delete')
    expect(indexBatches(previous, next)).toEqual([{ remove: ['delete'] }, { upsert: [update, msg('new')] }])
    expect(indexBatches(next, next)).toEqual([])
  })
})
