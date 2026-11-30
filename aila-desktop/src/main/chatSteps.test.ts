import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { MAX_ENTRIES, StepStore } from './chatSteps'

const dirs: string[] = []
afterEach(() => {
  for (const d of dirs.splice(0)) rmSync(d, { recursive: true, force: true })
})

describe('StepStore：她每句回答做了什么', () => {
  it('链接按编号查出来，查不到是 null；本机地址存不进来', () => {
    const store = new StepStore(null)
    expect(store.set('m1', [{ label: '读网页', links: ['https://a.com', 'http://127.0.0.1:8765/x', 'https://b.com'] }])).toBe(true)
    expect(store.link('m1', 0, 0)).toBe('https://a.com')
    expect(store.link('m1', 0, 1)).toBe('https://b.com')
    expect(store.link('m1', 0, 2)).toBeNull()
    expect(store.link('m1', 3, 0)).toBeNull()
    expect(store.link('nope', 0, 0)).toBeNull()
    expect(store.set('m2', [{ label: '' }])).toBe(false)
  })

  it('只留最近的几百句', () => {
    const store = new StepStore(null)
    for (let i = 0; i < MAX_ENTRIES + 3; i++) store.set(`m${i}`, [{ label: `第 ${i} 句`, links: [] }])
    const ids = Object.keys(store.all())
    expect(ids).toHaveLength(MAX_ENTRIES)
    expect(ids[0]).toBe('m3')
  })

  it('存盘以后重新打开还在', () => {
    const dir = mkdtempSync(join(tmpdir(), 'aila-steps-'))
    dirs.push(dir)
    const file = join(dir, 'chat-steps.json')
    const a = new StepStore(file)
    a.set('m1', [{ label: '搜索「运费」', links: ['https://a.com'] }])
    a.saveNow()
    expect(JSON.parse(readFileSync(file, 'utf-8')).m1[0].label).toBe('搜索「运费」')
    expect(new StepStore(file).link('m1', 0, 0)).toBe('https://a.com')
  })
})
