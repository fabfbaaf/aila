import { describe, expect, it } from 'vitest'
import { cleanSteps, isPublicLink, MAX_LINKS, MAX_STEPS, shortLink } from './steps'

describe('她做了哪几步：链接检查', () => {
  it('只认公网的 http(s)', () => {
    for (const u of ['https://example.com/a', 'http://docs.python.org/3/']) expect(isPublicLink(u)).toBe(true)
    for (const u of [
      'file:///C:/Windows/system32',
      'javascript:alert(1)',
      'http://localhost:8765/agent',
      'http://127.0.0.1:3000',
      'http://192.168.1.1/admin',
      'http://10.0.0.8',
      'http://172.20.1.1',
      'http://[::1]/',
      'http://printer.local',
      'https://user:pass@example.com',
      'https://example.com/' + 'a'.repeat(600),
      42,
      null
    ])
      expect(isPublicLink(u)).toBe(false)
  })

  it('收到的步骤：不认识的丢掉，太多截掉，链接只留公网的', () => {
    const raw = [
      { label: '搜索「运费」', links: ['https://a.com', 'http://localhost/x', 'ftp://b.com'] },
      { label: '', links: [] },
      'oops',
      { label: '读网页', links: Array.from({ length: 10 }, (_, i) => `https://x.com/${i}`) },
      ...Array.from({ length: 20 }, (_, i) => ({ label: `第 ${i} 步` }))
    ]
    const steps = cleanSteps(raw)
    expect(steps).toHaveLength(MAX_STEPS)
    expect(steps[0]).toEqual({ label: '搜索「运费」', links: ['https://a.com'] })
    expect(steps[1].links).toHaveLength(MAX_LINKS)
    expect(steps[2]).toEqual({ label: '第 0 步', links: [] })
    expect(cleanSteps('nope')).toEqual([])
  })

  it('链接显示得短一点', () => {
    expect(shortLink('https://example.com/a/b/')).toBe('example.com/a/b')
    expect(shortLink('https://example.com/' + 'x'.repeat(100))).toHaveLength(58)
  })
})
