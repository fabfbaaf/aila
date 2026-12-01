// 任务页只接受原对话的 URL，公开分享和其他域名不做会话绑定。
import { describe, expect, it } from 'vitest'
import { geminiConversationUrl } from '../../../shared/gemini'

const chat = 'https://gemini.google.com/app/abcdef123456'

describe('Gemini 原对话', () => {
  it('只保留 Gemini 的原对话地址', () => {
    expect(geminiConversationUrl(`${chat}/?hl=en#x`)).toBe(chat)
    expect(geminiConversationUrl('https://gemini.google.com/u/1/app/abcdef123456')).toContain('/u/1/app/')
    expect(geminiConversationUrl('https://gemini.google.com.evil.test/app/abcdef123456')).toBeNull()
    expect(geminiConversationUrl('https://evil@gemini.google.com/app/abcdef123456')).toBeNull()
    expect(geminiConversationUrl('https://gemini.google.com/share/abcdef123456')).toBeNull()
    expect(geminiConversationUrl('http://gemini.google.com/app/abcdef123456')).toBeNull()
  })
})
