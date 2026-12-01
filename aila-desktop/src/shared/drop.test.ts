import { describe, expect, it } from 'vitest'
import { attachMessage, classify, clipboardMessage, fileMessage, isSecretName, MAX_ATTACH_TOTAL, MAX_CONTENT, MAX_FILE_BYTES, mentionNote, mentionQuery, mentionsClipboard, ocrBlock, redact, taskFromDraft } from './drop'

const bytes = (s: string): Uint8Array => new TextEncoder().encode(s)

describe('拖给她的文件', () => {
  it('密钥文件不看（和编程 Agent 的规则一样），示例配置可以', () => {
    for (const n of ['.env', '.env.local', 'id_rsa', 'server.pem', 'credentials.json', 'secrets.yaml']) expect(isSecretName(n)).toBe(true)
    for (const n of ['.env.example', 'cart.py', 'README.md']) expect(isSecretName(n)).toBe(false)
  })

  it('分类：文本、二进制、太大、密钥', () => {
    expect(classify('cart.py', 100, bytes('def total(items):\n    return 1\n'))).toBe('text')
    expect(classify('a.png', 100, new Uint8Array([137, 80, 78, 71, 0, 1, 2]))).toBe('binary')
    expect(classify('big.log', MAX_FILE_BYTES + 1, bytes('x'))).toBe('too-big')
    expect(classify('.env', 10, bytes('A=1'))).toBe('secret')
    expect(classify('中文.md', 10, bytes('你好，世界'))).toBe('text')
  })

  it('发给她之前打码、截断', () => {
    const msg = fileMessage('cfg.py', 'API_KEY = "sk-abcdefghijklmnop1234"\npassword=hunter2\n')
    expect(msg).not.toContain('abcdefghijklmnop')
    expect(msg).not.toContain('hunter2')
    expect(msg).toContain('cfg.py')
    const long = fileMessage('a.txt', 'x'.repeat(MAX_CONTENT + 100))
    expect(long).toContain(`只给了前 ${MAX_CONTENT} 字`)
    expect(long.length).toBeLessThan(8000) // AI 服务一句话最多 8000 字
  })
})

describe('剪贴板', () => {
  it('认得「剪贴板」的几种说法', () => {
    expect(mentionsClipboard('看看我剪贴板里的报错')).toBe(true)
    expect(mentionsClipboard('剪切板里那段')).toBe(true)
    expect(mentionsClipboard('今天天气怎么样')).toBe(false)
  })

  it('带上内容、打码；空的返回 null', () => {
    const msg = clipboardMessage('看看我剪贴板里的报错', 'Traceback...\nAuthorization: Bearer abc.def.ghi\n')!
    expect(msg.startsWith('看看我剪贴板里的报错')).toBe(true)
    expect(msg).toContain('Traceback')
    expect(msg).not.toContain('abc.def.ghi')
    expect(clipboardMessage('看看', '   ')).toBeNull()
  })

  it('打码不动路径和网址', () => {
    expect(redact('File "C:/work/shop/app/cart_service_implementation.py", line 3')).toContain('cart_service_implementation.py')
    expect(redact('https://example.com/a/b')).toBe('https://example.com/a/b')
  })
})

describe('主窗口对话框里塞进来的东西', () => {
  it('拖进来的文件：带上内容，密钥打码；没说话就用默认的一句', () => {
    const one = attachMessage('', [{ name: 'cart.py', content: 'key = "sk-abcdefghijklmnop1234"' }])
    expect(one).toContain('帮我看看这个文件「cart.py」')
    expect(one).toContain('sk-***')
    expect(one).not.toContain('abcdefghijklmnop')
    const two = attachMessage('这两个哪里不一样', [
      { name: 'a.txt', content: 'x'.repeat(10_000) },
      { name: 'b.txt', content: 'y' }
    ])
    expect(two.startsWith('这两个哪里不一样')).toBe(true)
    expect(two).toContain('文件「a.txt」（太长了，只给了前')
    expect(two).toContain('文件「b.txt」：')
    expect(two.length).toBeLessThan(MAX_ATTACH_TOTAL + 200)
  })

  it('截图里认出来的字：打码，放进代码块', () => {
    const block = ocrBlock('  Traceback: Authorization: Bearer abc.def  ')
    expect(block.startsWith('（截图里的字，本机认出来的）')).toBe(true)
    expect(block).toContain('```')
    expect(block).not.toContain('abc.def')
    expect(ocrBlock('z'.repeat(MAX_CONTENT + 10))).toContain(`太长只留了前 ${MAX_CONTENT} 字`)
  })

  it('@ 引用：只加真的还在话里的，重复的只加一次', () => {
    const mentions = [
      { kind: 'project' as const, name: 'shop', ref: 'C:/work/shop' },
      { kind: 'task' as const, name: '修购物车', ref: 's1' },
      { kind: 'project' as const, name: 'shop', ref: 'C:/work/shop' },
      { kind: 'project' as const, name: 'blog', ref: 'C:/work/blog' }
    ]
    expect(mentionNote('看看 @shop 和 @修购物车 进度', mentions)).toBe(
      '看看 @shop 和 @修购物车 进度\n\n（引用：项目「shop」（C:/work/shop）；任务「修购物车」（编号 s1，用 task_status 看进度））'
    )
    expect(mentionNote('没有引用', mentions)).toBe('没有引用')
  })

  it('光标前正在打 @：开头或空格后面才算，邮箱不算', () => {
    expect(mentionQuery('@')).toBe('')
    expect(mentionQuery('看看 @sh')).toBe('sh')
    expect(mentionQuery('发给 a@b')).toBeNull()
    expect(mentionQuery('@shop 好了 ')).toBeNull()
    expect(mentionQuery('没有')).toBeNull()
  })
})

describe('对话里这句话开成任务', () => {
  const mentions = [
    { kind: 'project' as const, name: 'shop', ref: 'C:/work/shop' },
    { kind: 'task' as const, name: '修购物车', ref: 's1' },
    { kind: 'project' as const, name: 'blog', ref: 'D:/blog' }
  ]

  it('带上话里还 @ 着的最后一个项目；删掉了的 @ 不算', () => {
    expect(taskFromDraft('  @shop 加个打折函数 ', mentions)).toEqual({ goal: '@shop 加个打折函数', project: { name: 'shop', path: 'C:/work/shop' } })
    expect(taskFromDraft('先看 @shop 再改 @blog 首页', mentions)?.project?.path).toBe('D:/blog')
    expect(taskFromDraft('改首页（原来 @ 过 blog，删掉了）', mentions)?.project).toBeNull()
    expect(taskFromDraft('看看 @修购物车 的进度', mentions)?.project).toBeNull() // 任务不是项目
    expect(taskFromDraft('发给 me@shop', mentions)?.project).toBeNull()
  })

  it('没写字就不开', () => {
    expect(taskFromDraft('   ', mentions)).toBeNull()
  })
})
