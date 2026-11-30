import { describe, expect, it } from 'vitest'
import { renderMarkdown } from './markdown'

describe('renderMarkdown 的代码块复制按钮', () => {
  it('给了按钮文字才加按钮，代码照样转义', () => {
    const src = '看这个：\n```js\nconst a = "<b>"\n```'
    const plain = renderMarkdown(src)
    expect(plain).not.toContain('code-copy')
    const withCopy = renderMarkdown(src, '复制')
    expect(withCopy).toContain('<button type="button" class="code-copy">复制</button>')
    expect(withCopy).toContain('&lt;b&gt;')
    expect(withCopy).not.toContain('<b>')
  })

  it('按钮文字也转义', () => {
    expect(renderMarkdown('```\nx\n```', '<i>')).toContain('class="code-copy">&lt;i&gt;</button>')
  })
})
