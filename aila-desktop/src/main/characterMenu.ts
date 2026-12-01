/**
 * 桌面上的她右键弹出的菜单：长什么样（这里，纯函数，有测试），点了做什么（index.ts 按 action 接上）。
 *
 * 为什么这样排：以前二十多项平铺一长串，常用的「和她说话」和很少点的「导入扩展」「开发者工具」挤在一起。
 * 第一层只放常用的几样（说话、听、看剪贴板、今天做了什么、免打扰），打开某一页、各种开关、她站哪儿各收成一组；
 * 开发者工具只在开发版里有。
 */
import type { Spot } from '../shared/move'
import { SPOT_NAMES, SPOTS } from '../shared/move'

export type MenuAction =
  | 'chat' | 'listen' | 'clipboard' | 'report'
  | 'open-tasks' | 'open-chat-page' | 'open-map' | 'open-knowledge' | 'open-memory' | 'open-reminders' | 'open-settings' | 'open-extensions'
  | 'toggle-wake' | 'toggle-speak' | 'toggle-watch'
  | 'dnd' | 'home' | `walk:${Spot}` | `skill:${string}`
  | 'devtools' | 'quit'

export interface MenuNode {
  label?: string
  type?: 'separator' | 'checkbox'
  action?: MenuAction
  checked?: boolean
  enabled?: boolean
  accelerator?: string
  toolTip?: string
  submenu?: MenuNode[]
}

export interface SkillChoice {
  id: string
  label: string
  enabled: boolean
  toolTip?: string
}

export interface CharacterMenuState {
  voice: { wake: boolean; speak: boolean; watch: boolean }
  /** 技能包（AI 服务没开时是 null） */
  skills: SkillChoice[] | null
  /** 打包好的安装版没有开发者工具 */
  packaged: boolean
  shortcuts: { chat: string; listen: string; hide: string }
}

type Tr = (zh: string) => string

const SEP: MenuNode = { type: 'separator' }

export function characterMenu(s: CharacterMenuState, tr: Tr = (x) => x): MenuNode[] {
  const skills: MenuNode[] = s.skills
    ? s.skills.map((k) => ({ label: k.label, type: 'checkbox', checked: k.enabled, toolTip: k.toolTip, action: `skill:${k.id}` as const }))
    : [{ label: tr('（AI 服务没开）'), enabled: false }]
  return [
    { label: tr('和她说话'), accelerator: s.shortcuts.chat, action: 'chat' },
    { label: tr('听我说'), accelerator: s.shortcuts.listen, action: 'listen' },
    { label: tr('看看剪贴板里的报错'), action: 'clipboard' },
    { label: tr('今天做了什么'), action: 'report' },
    SEP,
    {
      label: tr('打开艾拉'),
      submenu: [
        { label: tr('任务'), action: 'open-tasks' },
        { label: tr('对话'), action: 'open-chat-page' },
        { label: tr('项目和地图'), action: 'open-map' },
        { label: tr('资料库'), action: 'open-knowledge' },
        { label: tr('她记得的事'), action: 'open-memory' },
        { label: tr('提醒'), action: 'open-reminders' },
        SEP,
        { label: tr('设置'), action: 'open-settings' },
        { label: tr('导入扩展…'), action: 'open-extensions' }
      ]
    },
    {
      label: tr('开关'),
      submenu: [
        { label: tr('语音唤醒「你好艾拉」'), type: 'checkbox', checked: s.voice.wake, action: 'toggle-wake' },
        { label: tr('出声说话'), type: 'checkbox', checked: s.voice.speak, action: 'toggle-speak' },
        {
          label: tr('留意屏幕上的报错'),
          type: 'checkbox',
          checked: s.voice.watch,
          toolTip: tr('只看写代码的窗口（编辑器、终端），看到报错先问你'),
          action: 'toggle-watch'
        },
        SEP,
        { label: tr('技能包'), submenu: skills }
      ]
    },
    { label: tr('免打扰（先藏起来）'), accelerator: s.shortcuts.hide, action: 'dnd' },
    // 也可以直接对她说「去右上角」「往左一点」
    {
      label: tr('去哪儿'),
      submenu: [
        { label: tr('回到右下角'), action: 'home' },
        SEP,
        ...SPOTS.map((spot): MenuNode => ({ label: tr(SPOT_NAMES[spot]), action: `walk:${spot}` }))
      ]
    },
    SEP,
    ...(s.packaged ? [] : [{ label: tr('开发者工具'), action: 'devtools' as const }]),
    { label: tr('退出'), action: 'quit' }
  ]
}

/** 所有能点的项（测试、查重用） */
export function menuActions(nodes: MenuNode[]): MenuAction[] {
  return nodes.flatMap((n) => [...(n.action ? [n.action] : []), ...(n.submenu ? menuActions(n.submenu) : [])])
}
