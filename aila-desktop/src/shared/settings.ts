// 设置窗口：主进程、预加载和渲染层共用的类型
import type { AgentProgress } from './agent'
import type { Reminder } from './desktop'

export type SettingsSection =
  | 'model'
  | 'voice'
  | 'skills'
  | 'knowledge'
  | 'code'
  | 'memory'
  | 'account'
  | 'appearance'
  | 'status'
  /** 桌面上的她：全屏时躲开、免打扰、省电、开机启动、提醒 */
  | 'desktop'
  | 'agent'
  /** 扩展包：导入、开关、设置、卸载 */
  | 'extensions'
  /** 手机连接（局域网）：开关、配对码、配过的手机 */
  | 'phone'

/** 定时任务（aila-ai/app/runtime/schedules.py）：到点她自己开一个编程任务 */
export interface ScheduleItem {
  id: string
  name: string
  project: string
  prompt: string
  kind: 'daily' | 'interval'
  time: string
  /** 星期几：0 是周一 */
  days: number[]
  hours: number
  /** run 直接做；tests 先跑测试，没过才做 */
  action: 'run' | 'tests'
  mode: 'read_only' | 'ask' | 'auto'
  enabled: boolean
  last_run: string
  last_session: string
  last_result: string
  /** 「什么时候、做什么」，服务那边拼好的 */
  describe: string
  next: string | null
}

export type ScheduleInput = Pick<ScheduleItem, 'name' | 'project' | 'prompt' | 'kind' | 'time' | 'days' | 'hours' | 'action' | 'mode'>

/** 设置 → 手机 →「让她操作安卓手机」：ADB 找没找到、连着哪些手机、选的哪台（aila-ai/app/android） */
export interface AndroidStatus {
  enabled: boolean
  serial: string
  /** adb 程序的路径；没找到是 null */
  adb: string | null
  /** state：device 能用；unauthorized 要在手机上点「允许 USB 调试」；offline 断了 */
  devices: { serial: string; state: string; model: string }[]
  error: string
}

/** 设置 → 手机：AI 服务那边局域网的门（aila-ai/app/phone） */
export interface PhoneStatus {
  enabled: boolean
  /** 端口真的开着 */
  running: boolean
  /** 开不了的原因（比如端口被占） */
  error: string
  port: number
  /** 手机浏览器里打开的地址（这台电脑在局域网里的每个地址一个） */
  addresses: string[]
  devices: { id: string; name: string; created: number; lastSeen: number }[]
  /** 正在等手机输入的配对码（过期时间是秒级时间戳） */
  pairing: { code: string; expires: number } | null
  /** 推到手机通知栏：哪家、填没填地址（地址不回显） */
  push: { kind: PushKind; set: boolean }
}

export type PushKind = 'none' | 'ntfy' | 'bark' | 'wecom' | 'feishu'

/** 一个项目里「以后都允许」的命令；路径和命令都按原文删除。 */
export interface AgentRuleGroup {
  project: string
  commands: string[]
}

/** 她修代码的记录：修过几次、跑了测试的几次、测试通过几次、改进用户代码几次（GET /code/fixes） */
export interface FixStats {
  attempts: number
  tested: number
  passed: number
  merged: number
}

/** 登记的代码项目（AI 服务 GET /code/projects） */
export interface CodeProject {
  id: string
  name: string
  root: string
  addedAt: string
  files?: number
  chunks?: number
  languages?: Record<string, number>
  refreshedAt?: number | null
  /** new：还没建索引；indexing：正在建；ready：好了；error：出错了 */
  state: 'new' | 'indexing' | 'ready' | 'error'
  error?: string
  last?: { parsed: number; removed: number; embedded: number; seconds: number }
  /** 「项目」页里加的忽略（文件夹、文件、通配符） */
  ignore?: string[]
  /** 项目里 .ailaignore 写的（只读，改要改那个文件） */
  ignoreFile?: string[]
}

/** 角色窗口里的开关：语音唤醒、出声说话、留意屏幕上的报错（存在角色窗口那边，设置窗口通过主进程读写） */
export interface VoicePrefs {
  wake: boolean
  speak: boolean
  watch: boolean
}

/** AI 服务看屏幕的状态（GET /screen/status） */
export interface ScreenStatus {
  available: boolean
  watching: boolean
  apps: string[]
  /** 上一次看屏幕的统计：每一层过滤掉多少 */
  stats: {
    ticks: number
    other_app: number
    unchanged: number
    unsettled: number
    ocr: number
    ocr_avg_ms: number
    errors: number
    duplicates: number
    asked: number
  } | null
}

/** 在设置窗口里做了某件事，让她在桌面上有点反应 */
export type CharacterEvent =
  | { kind: 'discovery'; report: import('./discoveries').Discovery }
  | { kind: 'forget-one' }
  | { kind: 'forget-all' }
  | { kind: 'knowledge-added'; names: string[] }
  | { kind: 'settings-saved' }
  /** 工作窗口里的编程任务有进展：她说一句、做个动作 */
  | { kind: 'agent'; progress: AgentProgress }
  /** 提醒到点了（late：程序没开时就过了点，现在补上） */
  | { kind: 'reminder'; reminder: Reminder; late: boolean }
  /** 对话里让她记的提醒没记上（主进程那边检查没过） */
  | { kind: 'reminder-failed'; why: string }
  /** 连续用电脑满 N 分钟了 */
  | { kind: 'sit-break'; minutes: number }
  /** 每天第一次见面说说昨天和今天（morning）、晚上的日报（evening）。detail：有具体的事可说（会给「看看任务」） */
  | { kind: 'briefing'; when: 'morning' | 'evening'; text: string; detail: boolean }
  /** 她自己做好了一件作品：冒个气泡问你要不要看 */
  | { kind: 'work'; work: { id: string; title: string; why: string } }
  /** 她在做自己的作品（on）/ 做完了（off）：在桌面上「敲键盘」 */
  | { kind: 'work-making'; on: boolean; title: string }
  /** 深夜你还在用电脑：提醒一次早点睡 */
  | { kind: 'late-night' }
  /** 这周的回顾写好了（作品页「回顾」） */
  | { kind: 'review'; week: string }

import type { Lang } from './i18n'

/** 她的说话风格：温柔（默认）、元气、冷静、爱吐槽 */
export type PersonaStyle = 'gentle' | 'lively' | 'calm' | 'teasing'

export const PERSONA_STYLES: { id: PersonaStyle; name: string; hint: string }[] = [
  { id: 'gentle', name: '温柔', hint: '安静、认真，偶尔用「……」停顿（原来的她）' },
  { id: 'lively', name: '元气', hint: '更轻快，会说「好耶」「冲」' },
  { id: 'calm', name: '冷静', hint: '话少、直接，像靠谱的资深同事' },
  { id: 'teasing', name: '爱吐槽', hint: '偶尔轻轻吐槽一句，点到为止' }
]

/** AI 服务的设置（GET /settings）。密钥只告诉设没设 */
export type VisionMode = 'auto' | 'on' | 'off'
export interface AiTestResult { ok: boolean; message: string; vision?: boolean }

export interface AiSettings {
  /** coderModel：编程 Agent 用的模型，空 = 和对话一样；coderFastModel：派出去查资料的子 Agent 用的，空 = 和 coderModel 一样 */
  /** coderPlanModel / coderReviewModel：出方案、审查那一轮用的，空 = 和 coderModel 一样 */
  llm: { baseUrl: string; model: string; apiKeySet: boolean; vision?: VisionMode; coderModel?: string; coderFastModel?: string; coderPlanModel?: string; coderReviewModel?: string }
  search: { provider: 'bocha' | 'tavily' | 'none'; apiKeySet: boolean }
  image?: { baseUrl: string; model: string; apiKeySet: boolean; reference: boolean }
  computer: { inventory: boolean }
  /** 日历和邮件（只读）：订阅链接、授权码不回显，只说填了没有（旧服务没有） */
  agenda?: { calendarSet: boolean; mailUser: string; mailPassSet: boolean; mailHost: string }
  /** 性格：说话风格、怎么称呼你、口头禅（旧服务没有）；profile 是自己写的人设补充（更旧的服务没有） */
  persona?: { style: PersonaStyle; call: string; catchphrase: string; profile?: string }
  /** 对话的大脑：空 = 上面填的大模型；codex / claude = 本机的 Codex / Claude Code（旧服务没有） */
  chatBrain?: ChatBrain
  /** 对话的大脑用哪个模型（它给的编号）；空 = 它的默认 */
  chatBrainModel?: string
  voice: {
    enabled: boolean
    ttsEngine: string
    /** remote：别处的语音服务（云端、GPT-SoVITS），不用下载模型、要填地址；旧版服务没有这一项 */
    /** imported：自己导入的声音（编号 voice:名字，aila-ai/app/models_import.py） */
    ttsEngines: { id: string; name: string; installed: boolean; remote?: boolean; imported?: boolean }[]
    ttsSpeaker: number
    ttsSpeed: number
    /** 别处的语音服务（aila-ai/app/voice/remote.py）：密钥只说填了没有；旧版服务没有这几项 */
    ttsBaseUrl?: string
    ttsApiKeySet?: boolean
    ttsModel?: string
    /** 云端是音色编号，GPT-SoVITS 是参考音频的路径 */
    ttsVoice?: string
    /** GPT-SoVITS：参考音频里说的话 */
    ttsRefText?: string
    wakeThreshold: number
    endSilence: number
    asrLanguage: 'zh' | 'auto'
    /** 默认要的语音模型里还没下载的类别（kws、vad、asr、tts）；旧版服务没有这一项 */
    modelsMissing?: string[]
  }
  status: Record<string, string>
  mcp: { id: string; name: string; connected: boolean; error: string | null }[]
  paths: { env: string; models: string; data: string; mcp: string }
}

/** 只传要改的项；密钥传空字符串表示清掉 */
/** 对话的大脑：空 = 填的大模型；codex / claude = 本机的 Codex / Claude Code（aila-ai/app/brain.py） */
export const CHAT_BRAINS = ['', 'codex', 'claude', 'antigravity', 'codebuddy'] as const
export type ChatBrain = (typeof CHAT_BRAINS)[number]

export interface AiSettingsUpdate {
  computerInventory?: boolean
  chatBrain?: ChatBrain
  chatBrainModel?: string
  /** 界面语言：en 时她用英文回答 */
  language?: Lang
  personaStyle?: PersonaStyle
  personaCall?: string
  personaCatchphrase?: string
  /** 人设补充：几句话（最多 600 字），空字符串表示清掉 */
  personaProfile?: string
  llmBaseUrl?: string
  llmModel?: string
  llmVision?: VisionMode
  llmApiKey?: string
  coderModel?: string
  coderFastModel?: string
  coderPlanModel?: string
  coderReviewModel?: string
  searchProvider?: 'bocha' | 'tavily' | 'none'
  searchApiKey?: string
  imageBaseUrl?: string
  imageModel?: string
  imageApiKey?: string
  imageReference?: boolean
  ttsEngine?: string
  ttsSpeaker?: number
  ttsSpeed?: number
  ttsBaseUrl?: string
  /** 空字符串表示清掉 */
  ttsApiKey?: string
  ttsModel?: string
  ttsVoice?: string
  ttsRefText?: string
  wakeThreshold?: number
  endSilence?: number
  asrLanguage?: 'zh' | 'auto'
  /** 日历订阅链接、邮箱、授权码、IMAP 服务器（空字符串 = 清掉） */
  calendarUrl?: string
  mailUser?: string
  mailPass?: string
  mailHost?: string
}

/** 日历上的一件事（aila-ai/app/agenda.py），时间是带时区的 ISO 字符串 */
export interface AgendaEvent {
  uid: string
  title: string
  start: string
  end: string
  allDay: boolean
  location: string
}

export interface AiResult<T> {
  ok: boolean
  data?: T
  error?: string
}
