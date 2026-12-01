import { describe, expect, it } from 'vitest'
import { characterMenu, menuActions, type CharacterMenuState } from './characterMenu'

const state = (over: Partial<CharacterMenuState> = {}): CharacterMenuState => ({
  voice: { wake: true, speak: false, watch: false },
  skills: [{ id: 'web', label: '联网', enabled: true }, { id: 'knowledge', label: '资料库（还没有资料）', enabled: false }],
  packaged: true,
  shortcuts: { chat: 'Alt+Shift+A', listen: 'Alt+Shift+V', hide: 'Alt+Shift+H' },
  ...over
})

describe('她的右键菜单', () => {
  it('第一层只放常用的几样，其余收成组', () => {
    const top = characterMenu(state()).filter((n) => n.type !== 'separator').map((n) => n.label)
    expect(top).toEqual(['和她说话', '听我说', '看看剪贴板里的报错', '今天做了什么', '打开艾拉', '开关', '免打扰（先藏起来）', '去哪儿', '退出'])
    expect(top.length).toBeLessThanOrEqual(10)
  })

  it('以前能点的一样都没少，也不重复', () => {
    const actions = menuActions(characterMenu(state({ packaged: false })))
    for (const a of ['chat', 'listen', 'clipboard', 'report', 'open-tasks', 'open-chat-page', 'open-map', 'open-knowledge', 'open-memory',
      'open-reminders', 'open-settings', 'open-extensions', 'toggle-wake', 'toggle-speak', 'toggle-watch', 'dnd', 'home', 'devtools', 'quit',
      'walk:topright', 'walk:center', 'skill:web', 'skill:knowledge'] as const) expect(actions).toContain(a)
    expect(new Set(actions).size).toBe(actions.length)
  })

  it('开关的勾、快捷键、技能包照实显示；AI 服务没开时技能包那一项点不了', () => {
    const toggles = characterMenu(state()).find((n) => n.label === '开关')!.submenu!
    expect(toggles.filter((n) => n.type === 'checkbox').map((n) => [n.label, n.checked])).toEqual([
      ['语音唤醒「你好艾拉」', true], ['出声说话', false], ['留意屏幕上的报错', false]
    ])
    const skills = toggles.find((n) => n.label === '技能包')!.submenu!
    expect(skills.map((n) => [n.label, n.checked])).toEqual([['联网', true], ['资料库（还没有资料）', false]])
    expect(characterMenu(state()).find((n) => n.label === '和她说话')?.accelerator).toBe('Alt+Shift+A')
    const off = characterMenu(state({ skills: null })).find((n) => n.label === '开关')!.submenu!.find((n) => n.label === '技能包')!.submenu!
    expect(off).toEqual([{ label: '（AI 服务没开）', enabled: false }])
  })

  it('开发者工具只在开发版里有；文字交给翻译', () => {
    expect(menuActions(characterMenu(state({ packaged: true })))).not.toContain('devtools')
    expect(menuActions(characterMenu(state({ packaged: false })))).toContain('devtools')
    expect(characterMenu(state(), (zh) => `EN:${zh}`)[0].label).toBe('EN:和她说话')
  })
})
