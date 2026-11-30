import { describe, expect, it } from 'vitest'
import { defaultProject, lastMode, mentionedProject, modeToRemember, stripMention } from './quickTask'

const choices = [
  { name: 'aila', path: 'C:/Users/yan/Documents/aila' },
  { name: 'Shop', path: 'D:/work/Shop' }
]

describe('开新任务', () => {
  it('默认项目：上次用的还在就用它（路径大小写、结尾斜杠不算），不然用最近的', () => {
    expect(defaultProject(choices, 'd:/work/shop/')).toBe('D:/work/Shop')
    expect(defaultProject(choices, 'E:/gone')).toBe('C:/Users/yan/Documents/aila')
    expect(defaultProject(choices, null)).toBe('C:/Users/yan/Documents/aila')
    expect(defaultProject([], 'x')).toBe('')
  })

  it('认「@项目名」：开头或空格后面，不分大小写，最后一个算数；邮箱、没登记的不算', () => {
    expect(mentionedProject('@shop 加个打折函数', choices)?.path).toBe('D:/work/Shop')
    expect(mentionedProject('先在 @aila 看看，再去 @Shop 改', choices)?.name).toBe('Shop')
    expect(mentionedProject('发给 me@shop', choices)).toBeNull()
    expect(mentionedProject('@nothing 做点事', choices)).toBeNull()
  })

  it('发出去前去掉「@项目名」', () => {
    const shop = choices[1]
    expect(stripMention('@shop 给购物车加个打折函数', shop)).toBe('给购物车加个打折函数')
    expect(stripMention('在 @Shop 里改', shop)).toBe('在 里改')
    expect(stripMention('不动 me@shop', shop)).toBe('不动 me@shop')
    expect(stripMention('  原样  ', null)).toBe('原样')
  })

  it('权限模式：记上次的，「全部放开」不记也不读，这次不能用的退回「先问再改」', () => {
    const project = ['read_only', 'ask', 'auto', 'full'] as const
    expect(lastMode('auto', project)).toBe('auto')
    expect(lastMode('full', project)).toBe('ask')
    expect(lastMode('auto', ['read_only', 'ask'])).toBe('ask')
    expect(lastMode(null, project)).toBe('ask')
    expect(lastMode('weird', project)).toBe('ask')
    expect(modeToRemember('full')).toBeNull()
    expect(modeToRemember('read_only')).toBe('read_only')
  })
})
