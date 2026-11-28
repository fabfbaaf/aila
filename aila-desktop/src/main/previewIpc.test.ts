/** 任务页「做出来的」：只认主窗口，只交第几个；真地址由服务查，主进程再检查一遍才打开。 */
import { describe, expect, it, vi } from 'vitest'
import { pathToFileURL } from 'node:url'
import { registerPreviewIpc } from './previewIpc'
import { fileInside, requestAllowed } from './previewRules'
import { isLocalUrl, kindOf } from '../shared/preview'

function setup(resolved: unknown) {
  const main = {}
  const callbacks = new Map<string, (...args: any[]) => any>()
  const previews = vi.fn(async () => ({ ok: true, data: { urls: [], files: [], ports: null } }))
  const resolvePreview = vi.fn(async () => resolved as any)
  const open = vi.fn(async () => ({ ok: true }))
  const openPath = vi.fn(async () => '')
  registerPreviewIpc(
    { handle: (name, callback) => { callbacks.set(name, callback) } },
    { previews, resolvePreview },
    (event) => event.sender === main,
    (sid): sid is string => typeof sid === 'string' && /^[\w-]{1,64}$/.test(sid),
    open,
    openPath
  )
  return { main, callbacks, previews, resolvePreview, open, openPath }
}

describe('做出来的 IPC', () => {
  it('只认主窗口，只交第几个', async () => {
    const { main, callbacks, previews, resolvePreview, open } = setup({ ok: true, data: { kind: 'url', url: 'http://localhost:41000/' } })
    const list = callbacks.get('agent:previews')!
    const pick = callbacks.get('agent:open-preview')!
    expect(await list({ sender: {} }, 's1')).toMatchObject({ ok: false })
    expect(await list({ sender: main }, '../x')).toMatchObject({ ok: false })
    await list({ sender: main }, 's1')
    expect(previews).toHaveBeenLastCalledWith('s1')
    for (const [kind, index] of [['dir', 0], ['url', -1], ['url', 1.5], ['file', 'C:/x'], ['url', 101]]) {
      expect(await pick({ sender: main }, 's1', kind, index)).toMatchObject({ ok: false })
    }
    expect(await pick({ sender: {} }, 's1', 'url', 0)).toMatchObject({ ok: false })
    expect(resolvePreview).not.toHaveBeenCalled()
    expect(await pick({ sender: main }, 's1', 'url', 0)).toEqual({ ok: true })
    expect(resolvePreview).toHaveBeenLastCalledWith('s1', 'url', 0)
    expect(open).toHaveBeenLastCalledWith({ kind: 'url', url: 'http://localhost:41000/' })
  })

  it('Office 文档交给系统程序，只认三种扩展名；服务说打不开就不打开', async () => {
    const doc = setup({ ok: true, data: { kind: 'office', path: 'C:/p/report.docx' } })
    expect(await doc.callbacks.get('agent:open-preview')!({ sender: doc.main }, 's1', 'file', 0)).toEqual({ ok: true })
    expect(doc.openPath).toHaveBeenLastCalledWith('C:/p/report.docx')
    expect(doc.open).not.toHaveBeenCalled()
    const exe = setup({ ok: true, data: { kind: 'office', path: 'C:/p/run.exe' } })
    expect(await exe.callbacks.get('agent:open-preview')!({ sender: exe.main }, 's1', 'file', 0)).toMatchObject({ ok: false })
    expect(exe.openPath).not.toHaveBeenCalled()
    const gone = setup({ ok: false, error: '这个已经打不开了' })
    expect(await gone.callbacks.get('agent:open-preview')!({ sender: gone.main }, 's1', 'file', 0)).toEqual({ ok: false, error: '这个已经打不开了' })
  })
})

describe('预览窗口的范围', () => {
  it('网址只认本机的 http(s)', () => {
    for (const ok of ['http://localhost:41000/', 'https://127.0.0.1:8443/a?b=1', 'http://[::1]:3000/']) expect(isLocalUrl(ok)).toBe(true)
    for (const bad of ['http://localhost.evil.com/', 'http://example.com', 'file:///C:/x.html', 'http://u:p@localhost/', 'javascript:alert(1)', 42]) {
      expect(isLocalUrl(bad)).toBe(false)
    }
  })

  it('文件只能看同一个文件夹里的', () => {
    const dir = process.platform === 'win32' ? 'C:\\proj\\site' : '/proj/site'
    const url = (p: string): string => pathToFileURL(p).href
    expect(fileInside(url(dir + (process.platform === 'win32' ? '\\index.html' : '/index.html')), dir)).toBe(true)
    expect(fileInside(url(dir + (process.platform === 'win32' ? '\\img\\a.png' : '/img/a.png')), dir)).toBe(true)
    expect(fileInside(url(dir + '-other' + (process.platform === 'win32' ? '\\x.html' : '/x.html')), dir)).toBe(false)
    expect(fileInside(url(process.platform === 'win32' ? 'C:\\proj\\.env' : '/proj/.env'), dir)).toBe(false)
    expect(fileInside('http://localhost/', dir)).toBe(false)
    expect(requestAllowed(url(process.platform === 'win32' ? 'C:\\Windows\\win.ini' : '/etc/passwd'), [dir])).toBe(false)
    expect(requestAllowed('https://fonts.example.com/a.css', [dir])).toBe(true)
    expect(requestAllowed('chrome://settings', [dir])).toBe(false)
  })

  it('按扩展名决定怎么打开', () => {
    expect(kindOf('a/b/Index.HTML')).toBe('page')
    expect(kindOf('deck.pptx')).toBe('office')
    expect(kindOf('x.exe')).toBeNull()
    expect(kindOf('noext')).toBeNull()
  })
})
