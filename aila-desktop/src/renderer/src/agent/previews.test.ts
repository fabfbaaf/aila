import { describe, expect, it } from 'vitest'
import { fileName, hasPreviews, shortUrl, urlState } from './previews'

describe('做出来的：怎么显示', () => {
  it('网址去掉协议和末尾斜杠，文件只显示名字', () => {
    expect(shortUrl('http://localhost:41000/')).toBe('localhost:41000')
    expect(shortUrl('https://127.0.0.1:8443/api/items')).toBe('127.0.0.1:8443/api/items')
    expect(fileName('site\\pages/index.html')).toBe('index.html')
  })

  it('有东西才算；网址在不在跑', () => {
    expect(hasPreviews(null)).toBe(false)
    expect(hasPreviews({ urls: [], files: [], ports: { first: 41000, last: 41009 } })).toBe(false)
    expect(hasPreviews({ urls: [], files: [{ path: 'a.html', kind: 'page' }], ports: null })).toBe(true)
    expect(urlState({ url: 'http://localhost:1/', port: 1, live: true, mine: true })).toBe('live')
    expect(urlState({ url: 'http://localhost:1/', port: 1, live: false, mine: true })).toBe('down')
    expect(urlState({ url: 'http://localhost:1/', port: 1, live: null, mine: true })).toBe('unknown')
  })
})
