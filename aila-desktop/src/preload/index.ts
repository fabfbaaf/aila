import type { ChatStep } from '../shared/steps'
import type { DocumentSource, ProjectAnswer, ProjectDocuments, ProjectEvidenceQuery } from '../shared/evidence'
import { contextBridge, ipcRenderer, webUtils, type IpcRendererEvent } from 'electron'
import { AI_SERVICE_URL, type Bond, type ChatEvent, type ChatMessage, type ChatPicture, type DesktopActionRow, type LiveReply, type PasteImageResult } from '../shared/chat'
import type { MoveTarget } from '../shared/move'
import type { StagePhase } from '../shared/entrance'
import type { IntroChecklistStatus, IntroCue, IntroScene } from '../shared/intro'
import type { UpdateInfo } from '../shared/update'
import type { Lang, LangPref } from '../shared/i18n'
import type {
  AccountStatus,
  AuthForm,
  AuthResult,
  KnowledgeAddResult,
  KnowledgeDoc,
  RemoteChanges,
  SkillInfo,
  MemoryEpisode,
  MemoryKind,
  MemoryMaintenanceView,
  StoredMemory,
  StoredMessage
} from '../shared/cloud'
import type {
  AgentRuleGroup,
  PhoneStatus,
  AndroidStatus,
  ScheduleInput,
  ScheduleItem,
  AiResult,
  AiSettings,
  AiSettingsUpdate,
  AiTestResult,
  CharacterEvent,
  CodeProject,
  FixStats,
  ScreenStatus,
  SettingsSection,
  VoicePrefs
} from '../shared/settings'
import type { VoiceMenuAction, VoiceMenuState } from '../shared/voice'
import type { McpPreviewItem, McpServerInfo } from '../shared/mcp'
import type { ClaudeQuotaConfig, ProviderQuota, QuotaRecord } from '../shared/providerQuotas'
import type { Creation, CreationAction, CreationBrief, CreationFile, CreationKind, ImageAsset, SceneEdit } from '../shared/creation'
import type { DiaryEntry, Work, WorkDetail } from '../shared/studio'
import type { ReviewEntry } from '../shared/review'
import type { AcceptanceEvent, DeliveryCard, Impact, LineComment, Verdict } from '../shared/delivery'
import type { PreviewList } from '../shared/preview'
import type { ConflictMap } from '../shared/conflicts'
import type { AgentActivity, AgentBudgetEvent, AgentCommandList, AgentEngine, AgentEvent, AgentKind, AgentLedger, AgentMemoryNote, AgentMode, AgentSession, AgentSessionSummary, AgentUndoEvent, ComputerContext, EngineOption, LocalAgentInfo, ModelGroup, ModelUse, PairPick } from '../shared/agent'
import type { ChunkSource, CodeGraph, LocatedError, OutlineItem, PendingFix, WorkbenchFocus } from '../shared/workbench'
import type { AreaView, ChainView, Diagnosis, EndpointInfo, ExplainDepth, ExplainTarget, Explanation, FileDetail, FunctionDetail } from '../shared/understand'
import { cleanRoute, type ShellRoute } from '../shared/shell'
import type { DesktopPrefs, DesktopStatus } from '../shared/desktop'
import type { DiscoveryAction, DiscoveryHistory, DiscoveryRule, DiscoverySource, DiscoveryState } from '../shared/discoveries'
import type { DropInfo } from '../shared/drop'
import type { ServiceLog, ServiceResult, ServiceState } from '../shared/service'
import type { ModelDownloadState } from '../shared/models'
import type { CatalogListing, Companion, ExtensionList, ExtensionPlan, ExtensionUpdate } from '../shared/extensions'
import type { BuiltinChoice, LoadedModel } from '../shared/model'

/** 取消订阅 */
export type Unsubscribe = () => void

/**
 * 订阅主进程推过来的消息，返回取消订阅的函数。
 * 开发时热更新会换掉页面组件：旧组件要退订，否则它还在响应菜单（比如偷偷把「看屏幕」又打开）。
 */
function listen<A extends unknown[]>(channel: string, cb: (...args: A) => void): Unsubscribe {
  const handler = (_e: IpcRendererEvent, ...args: unknown[]): void => cb(...(args as A))
  ipcRenderer.on(channel, handler)
  return () => void ipcRenderer.removeListener(channel, handler)
}

// 渲染层能用的全部能力都在这里，渲染层不直接接触 Node 和 Electron
const api = {
  // AI 服务托管：日志和重启在主进程核对主窗口身份。
  serviceStatus: (): Promise<ServiceState> => ipcRenderer.invoke('service:status'),
  serviceLogs: (): Promise<AiResult<ServiceLog[]>> => ipcRenderer.invoke('service:logs'),
  serviceRestart: (): Promise<ServiceResult> => ipcRenderer.invoke('service:restart'),
  onServiceState: (cb: (state: ServiceState) => void): Unsubscribe => listen('service:state', cb),
  // 下载语音模型（只有主窗口能用）
  modelsStatus: (): Promise<ModelDownloadState | null> => ipcRenderer.invoke('models:status'),
  modelsDownload: (): Promise<{ ok: boolean; error?: string }> => ipcRenderer.invoke('models:download'),
  /** 导入别处下好的语音模型：主进程弹窗选压缩包（file）或文件夹（folder），进度和下载一样从 onModelsState 推 */
  modelsImport: (kind: 'file' | 'folder'): Promise<{ ok: boolean; error?: string; canceled?: boolean }> =>
    ipcRenderer.invoke('models:import', kind),
  onModelsState: (cb: (state: ModelDownloadState) => void): Unsubscribe => listen('models:state', cb),
  setIgnoreMouse: (ignore: boolean): void => ipcRenderer.send('win:set-ignore-mouse', ignore),
  focusWindow: (): void => ipcRenderer.send('win:focus'),
  blurWindow: (): void => ipcRenderer.send('win:blur'),
  /** 对话框关了（设置里关了「桌面上显示她」时，临时叫出来的她会藏回去） */
  chatClosed: (): void => ipcRenderer.send('chat:closed'),
  dragStart: (): void => ipcRenderer.send('win:drag-start'),
  dragMove: (): void => ipcRenderer.send('win:drag-move'),
  dragEnd: (): void => ipcRenderer.send('win:drag-end'),
  showMenu: (voice: VoiceMenuState): void => ipcRenderer.send('menu:show', voice),
  getLastModel: (): Promise<LoadedModel | null> => ipcRenderer.invoke('model:get-last'),
  onCursor: (cb: (p: { x: number; y: number }) => void): Unsubscribe => listen('cursor', cb),
  onModelLoaded: (cb: (model: LoadedModel) => void): Unsubscribe => listen('model:loaded', cb),
  /** 几个编程任务在等你（确认、看计划）：显示在她身上 */
  onAgentWaiting: (cb: (count: number) => void): Unsubscribe => listen('agent:waiting', cb),
  /** 手机刚才远程做了什么（空字符串：没有） */
  onPhoneRemote: (cb: (text: string) => void): Unsubscribe => listen('phone:remote', cb),

  // 对话
  chatStart: (id: number, messages: ChatMessage[]): void => ipcRenderer.send('chat:start', id, messages),
  chatCancel: (id: number): void => ipcRenderer.send('chat:cancel', id),
  /** 回答她的确认（「好 / 不要」）；false 表示这个确认已经结束了 */
  chatConfirm: (confirmId: string, approved: boolean, remember?: boolean): Promise<boolean> =>
    ipcRenderer.invoke('chat:confirm', confirmId, approved, remember),
  desktopActions: (): Promise<DesktopActionRow[] | null> => ipcRenderer.invoke('desktop:actions'),
  onChatEvent: (cb: (id: number, ev: ChatEvent) => void): Unsubscribe => listen('chat:event', cb),
  /** 右键菜单或全局快捷键要求打开对话框 */
  onChatOpen: (cb: () => void): Unsubscribe => listen('chat:open', cb),

  // 语音
  /** 本地 AI 服务地址（语音 WebSocket 由渲染层直接连） */
  aiUrl: process.env['AILA_AI_URL'] ?? AI_SERVICE_URL,
  /** preview：设置页的「试听」，语音合成用不了时要报错（平时用不了就只显示文字） */
  synthesize: (text: string, preview = false): Promise<ArrayBuffer | null> => ipcRenderer.invoke('tts:synthesize', text, preview),
  /** 设置页试听：念不出来时带回原因 */
  previewVoice: (text: string): Promise<{ ok: boolean; audio?: ArrayBuffer; error?: string }> => ipcRenderer.invoke('tts:preview', text),
  voiceWarmup: (parts: { tts?: boolean; ears?: boolean }): Promise<void> => ipcRenderer.invoke('voice:warmup', parts),
  onVoiceMenu: (cb: (action: VoiceMenuAction) => void): Unsubscribe => listen('voice:menu', cb),

  // 对话记录（本地保存，登录后同步到云端）
  historyLoad: (): Promise<StoredMessage[]> => ipcRenderer.invoke('history:load'),
  historyAppend: (m: StoredMessage): void => ipcRenderer.send('history:append', m),
  /** 她这句回答做了哪几步（角色窗口记；主窗口的对话页读、点链接） */
  historySteps: (id: string, steps: ChatStep[]): void => ipcRenderer.send('history:steps', id, steps),
  historyStepsLoad: (): Promise<Record<string, ChatStep[]>> => ipcRenderer.invoke('history:steps-load'),
  chatOpenLink: (id: string, step: number, index: number): Promise<boolean> => ipcRenderer.invoke('chat:open-link', id, step, index),
  /** 撤销她在对话里当场记、忘的一件事（对话页上的「撤销」，撤销编号是主进程给的） */
  memoryUndo: (token: string): Promise<boolean> => ipcRenderer.invoke('memory:undo', token),
  /** 「这段对话不记」：传 on 是开关（只认主窗口），不传就是问现在开着没有 */
  chatOffRecord: (on?: boolean): Promise<boolean> => ipcRenderer.invoke('chat:off-record', on),
  onChatOffRecord: (cb: (on: boolean) => void): Unsubscribe => listen('chat:off-record', cb),
  /** 主窗口对话框：拖进来的文件先检查、再读；粘贴的截图在本机认字 */
  chatAttachInspect: (paths: string[]): Promise<DropInfo[]> => ipcRenderer.invoke('chat:attach-inspect', paths),
  chatAttachRead: (path: string): Promise<string | null> => ipcRenderer.invoke('chat:attach-read', path),
  chatOcr: (image: string): Promise<AiResult<PasteImageResult>> => ipcRenderer.invoke('chat:ocr', image),
  /** 从对话记录里删一句（角色窗口用：重说一遍、改了再发） */
  historyRemove: (id: string): void => ipcRenderer.send('history:remove', id),
  /** 认识多久了：桌面上的台词按熟不熟换着说 */
  bond: (): Promise<Bond | null> => ipcRenderer.invoke('bond:get'),
  onHistoryRemote: (cb: (changes: RemoteChanges) => void): Unsubscribe => listen('history:remote', cb),
  /** 主窗口的对话记录页：记录变了（说了新的话、别的设备同步过来）就重新读 */
  onHistoryChanged: (cb: () => void): Unsubscribe => listen('history:changed', cb),
  /** 从主窗口叫她：在桌面上打开对话框 */
  openChat: (): void => ipcRenderer.send('chat:open-request'),
  settingPut: (key: string, value: unknown): void => ipcRenderer.send('settings:put', key, value),

  // 账号
  accountStatus: (): Promise<AccountStatus> => ipcRenderer.invoke('account:status'),
  accountDetails: (): Promise<AccountStatus> => ipcRenderer.invoke('account:details'),
  accountAuth: (form: AuthForm): Promise<AuthResult> => ipcRenderer.invoke('account:auth', form),
  accountLogout: (): Promise<void> => ipcRenderer.invoke('account:logout'),
  onAccountStatus: (cb: (status: AccountStatus) => void): Unsubscribe => listen('account:status', cb),

  // 记忆
  memoryList: (): Promise<StoredMemory[]> => ipcRenderer.invoke('memory:list'),
  memoryDelete: (id: string): void => ipcRenderer.send('memory:delete', id),
  memoryForgetAll: (): Promise<number> => ipcRenderer.invoke('memory:forget-all'),
  /** 自己加一条（op: 'add'）或改一条（op: 'update', id） */
  memoryEdit: (edit: { op: 'add' | 'update'; id?: string; content: string; kind: MemoryKind; expiresAt?: string | null }): Promise<{ ok: boolean; error?: string }> =>
    ipcRenderer.invoke('memory:edit', edit),
  memoryEpisodes: (): Promise<MemoryEpisode[]> => ipcRenderer.invoke('memory:episodes'),
  memoryMaintenance: (): Promise<MemoryMaintenanceView | null> => ipcRenderer.invoke('memory:maintenance'),
  memoryUndoMaintenance: (at: string): Promise<number> => ipcRenderer.invoke('memory:undo-maintenance', at),
  onMemoryMaintenanceChanged: (cb: (report: MemoryMaintenanceView | null) => void): Unsubscribe =>
    listen('memory:maintenance-changed', cb),
  /** id 不给就是全部删 */
  memoryForgetEpisode: (id?: string): Promise<boolean> => ipcRenderer.invoke('memory:forget-episode', id),
  onMemoryChanged: (cb: (list: StoredMemory[]) => void): Unsubscribe => listen('memory:changed', cb),

  // 资料库（文件只存在本机的 AI 服务里）
  knowledgeSearch: (query: string): Promise<AiResult<Omit<DocumentSource, 'id'>[]>> => ipcRenderer.invoke('knowledge:search', query),
  knowledgeList: (): Promise<KnowledgeDoc[]> => ipcRenderer.invoke('knowledge:list'),
  /** 弹出选择文件的对话框并上传；取消时返回 null */
  knowledgeAdd: (): Promise<KnowledgeAddResult | null> => ipcRenderer.invoke('knowledge:add'),
  knowledgeDrop: (name: string, data: ArrayBuffer): Promise<AiResult<KnowledgeDoc>> =>
    ipcRenderer.invoke('knowledge:drop', name, data),
  knowledgeDelete: (id: string): Promise<void> => ipcRenderer.invoke('knowledge:delete', id),
  /** 选好文件、开始上传了（大文件要等一会儿） */
  // 代码星图
  codeGraph: (id: string): Promise<AiResult<CodeGraph>> => ipcRenderer.invoke('code:graph', id),
  codeOutline: (id: string, file: string): Promise<AiResult<OutlineItem[]>> => ipcRenderer.invoke('code:outline', id, file),
  codeChunk: (id: string, file: string, line: number): Promise<AiResult<ChunkSource>> =>
    ipcRenderer.invoke('code:chunk', id, file, line),
  /** 报错落在哪个登记的项目里（data 为 null：不在任何项目里） */
  codeLocateAll: (text: string): Promise<AiResult<LocatedError | null>> => ipcRenderer.invoke('code:locate-all', text),
  /** 看懂项目：一层（整体架构、某个目录）、链路、接口列表、文件、函数、AI 讲解、出问题了 */
  codeArea: (id: string, path: string, tests = false): Promise<AiResult<AreaView>> => ipcRenderer.invoke('code:area', id, path, tests),
  codeChain: (id: string, file: string, endpoint = ''): Promise<AiResult<ChainView>> => ipcRenderer.invoke('code:chain', id, file, endpoint),
  codeEndpoints: (id: string): Promise<AiResult<EndpointInfo[]>> => ipcRenderer.invoke('code:endpoints', id),
  codeFile: (id: string, file: string): Promise<AiResult<FileDetail>> => ipcRenderer.invoke('code:file', id, file),
  codeFunction: (id: string, file: string, line: number): Promise<AiResult<FunctionDetail>> => ipcRenderer.invoke('code:function', id, file, line),
  codeExplain: (id: string, target: ExplainTarget): Promise<AiResult<Explanation>> => ipcRenderer.invoke('code:explain', id, target),
  codeDiagnose: (id: string, text: string, depth: ExplainDepth): Promise<AiResult<Diagnosis>> => ipcRenderer.invoke('code:diagnose', id, text, depth),
  openWorkbench: (focus?: WorkbenchFocus): void => ipcRenderer.send('workbench:open', focus),
  /** 星图页面加载好后取一次：打开它时要定位的报错 */
  workbenchTakeFocus: (): Promise<WorkbenchFocus | null> => ipcRenderer.invoke('workbench:take-focus'),
  onWorkbenchFocus: (cb: (focus: WorkbenchFocus) => void): Unsubscribe => listen('workbench:focus', cb),
  /** 星图里点「问她」：让桌面上的她说（主进程只认星图窗口发来的） */
  // 检查更新（只给主窗口）
  updateCheck: (): Promise<UpdateInfo | null> => ipcRenderer.invoke('update:check'),
  updateLast: (): Promise<UpdateInfo | null> => ipcRenderer.invoke('update:last'),
  updateOpen: (url: string): void => ipcRenderer.send('update:open', url),
  // 界面语言
  languageGet: (): Promise<{ pref: LangPref; lang: Lang }> => ipcRenderer.invoke('lang:get'),
  languageSet: (pref: LangPref): Promise<{ pref: LangPref; lang: Lang } | null> => ipcRenderer.invoke('lang:set', pref),
  onLanguage: (cb: (lang: Lang) => void): Unsubscribe => listen('lang:changed', cb),
  sayToAila: (text: string, pictures?: ChatPicture[]): void => ipcRenderer.send('chat:say', text, pictures),
  // 主窗口的对话页：看她正在说的回复，回答她的确认，让她停下
  onChatLive: (cb: (r: LiveReply) => void): Unsubscribe => listen('chat:live', cb),
  chatLiveState: (): Promise<LiveReply | null> => ipcRenderer.invoke('chat:live-state'),
  chatAnswer: (id: string, approved: boolean, remember?: boolean): void => ipcRenderer.send('chat:answer', id, approved, remember),
  chatStop: (): void => ipcRenderer.send('chat:stop'),
  /** 主窗口对话页：让她把上一次的回答重说一遍 / 改一下你上一句再发 */
  chatRedo: (): void => ipcRenderer.send('chat:redo'),
  chatEdit: (text: string, pictures?: ChatPicture[]): void => ipcRenderer.send('chat:edit', text, pictures),
  onChatRedo: (cb: () => void): Unsubscribe => listen('chat:redo', cb),
  onChatEdit: (cb: (text: string, pictures: ChatPicture[]) => void): Unsubscribe => listen('chat:edit', cb),
  // 角色窗口：把回复的进度推出去；收主窗口那边的回答、停下
  chatLive: (r: LiveReply): void => ipcRenderer.send('chat:live', r),
  onChatAnswer: (cb: (id: string, approved: boolean, remember?: boolean) => void): Unsubscribe => listen('chat:answer', cb),
  onChatStop: (cb: () => void): Unsubscribe => listen('chat:stop', cb),
  onChatSay: (cb: (text: string, pictures: ChatPicture[]) => void): Unsubscribe => listen('chat:say', cb),
  /** 角色窗口：报告现在有没有等用户点头的代码修改 */
  reportPendingFix: (fix: PendingFix | null): void => ipcRenderer.send('fix:pending', fix),
  /** 星图窗口：等用户点头的代码修改（打开时取一次，之后听变化） */
  pendingFix: (): Promise<PendingFix | null> => ipcRenderer.invoke('workbench:pending-fix'),
  onPendingFix: (cb: (fix: PendingFix | null) => void): Unsubscribe => listen('workbench:pending-fix', cb),
  /** 星图窗口：双手合十，确认正显示着的这份修改；false 表示它已经不在等了 */
  gestureSeal: (id: string): Promise<boolean> => ipcRenderer.invoke('gesture:seal', id),
  /** 角色窗口：星图里结印确认了这份修改 */
  onGestureApprove: (cb: (id: string) => void): Unsubscribe => listen('gesture:approve', cb),

  // 工作窗口（编程 Agent）：主进程只认工作窗口发来的
  agentList: (q = ''): Promise<AiResult<AgentSessionSummary[]>> => ipcRenderer.invoke('agent:list', q),
  agentGet: (sid: string): Promise<AiResult<AgentSession>> => ipcRenderer.invoke('agent:get', sid),
  agentLinkGemini: (sid: string, url: string | null): Promise<AiResult<AgentSessionSummary>> =>
    ipcRenderer.invoke('agent:gemini:link', sid, url),
  agentOpenGemini: (url: string): Promise<boolean> => ipcRenderer.invoke('agent:gemini:open', url),
  agentCreate: (cwd: string | undefined, mode: AgentMode, isolate = false, budget: number | null = null, kind: AgentKind = 'project',
    engine: AgentEngine | null = null, model = '', collaborators: PairPick[] = []): Promise<AiResult<AgentSessionSummary>> =>
    ipcRenderer.invoke('agent:create', cwd, mode, isolate, budget, kind, engine, model, collaborators),
  /** 换别家的模型接着做：开一个新任务，前情交给新的模型 */
  agentHandoff: (sid: string, engine: AgentEngine | null, model: string, label: string): Promise<AiResult<AgentSessionSummary>> =>
    ipcRenderer.invoke('agent:handoff', sid, engine, model, label),
  agentTaskWork: <R extends import('../shared/taskWork').TaskWorkRequest>(request: R):
    Promise<AiResult<import('../shared/taskWork').TaskWorkResponses[R['action']]>> =>
    ipcRenderer.invoke('agent:taskwork', request),
  agentPair: (sid: string, action: import('../shared/agent').PairAction): Promise<AiResult<{ message: string }>> =>
    ipcRenderer.invoke('agent:pair', sid, action),
  /** 所有能选的模型，按账号分组（对话、编程任务输入框右下角用） */
  agentModels: (use: ModelUse, refresh = false): Promise<AiResult<ModelGroup[]>> => ipcRenderer.invoke('agent:models', use, refresh),
  /** 本机的 Codex、Claude Code：找到没有、登录没有、适配器装了没有 */
  agentLocal: (): Promise<AiResult<LocalAgentInfo[]>> => ipcRenderer.invoke('agent:local'),
  providerQuotas: (refresh = false): Promise<AiResult<ProviderQuota[]>> => ipcRenderer.invoke('agent:quotas', refresh),
  recordProviderQuota: (body: QuotaRecord): Promise<AiResult<ProviderQuota[]>> => ipcRenderer.invoke('agent:quotas:record', body),
  claudeQuotaConfig: (): Promise<AiResult<ClaudeQuotaConfig>> => ipcRenderer.invoke('agent:quotas:claude'),
  linkCursorQuota: (linked: boolean): Promise<AiResult<ProviderQuota[]>> => ipcRenderer.invoke('agent:quotas:cursor', linked),
  agentLocalOpenInstall: (id: AgentEngine): Promise<AiResult<never>> => ipcRenderer.invoke('agent:local:open-install', id),
  agentLocalLogin: (id: AgentEngine): Promise<AiResult<{ started: boolean }>> => ipcRenderer.invoke('agent:local:login', id),
  /** 本机 Agent 任务的模型、思考深度、快速模式 */
  agentOptions: (sid: string): Promise<AiResult<EngineOption[]>> => ipcRenderer.invoke('agent:options', sid),
  agentSetOption: (sid: string, id: string, value: string): Promise<AiResult<EngineOption[]>> => ipcRenderer.invoke('agent:options:set', sid, id, value),
  /** 装 ACP 适配器（要下载，几十秒） */
  agentLocalInstall: (): Promise<AiResult<{ message: string; agents: LocalAgentInfo[] }>> => ipcRenderer.invoke('agent:local:install'),
  agentComputerContext: (): Promise<AiResult<ComputerContext>> => ipcRenderer.invoke('agent:computer-context'),
  agentSetBudget: (sid: string, amount: number | null): Promise<AiResult<AgentBudgetEvent>> => ipcRenderer.invoke('agent:budget', sid, amount),
  /** 在新分支上做时：跑测试、合并回你的代码；返回合并结果（一条 merge 事件） */
  agentMerge: (sid: string, runTests: boolean): Promise<AiResult<AgentEvent>> => ipcRenderer.invoke('agent:merge', sid, runTests),
  agentDiscard: (sid: string): Promise<AiResult<AgentEvent>> => ipcRenderer.invoke('agent:discard', sid),
  agentUndo: (sid: string, turnSeq: number): Promise<AiResult<AgentUndoEvent>> => ipcRenderer.invoke('agent:undo', sid, turnSeq),
  /** 交付卡（ci：要不要问 PR 上的 CI，慢一点）和验收（退回修改会接着做一轮） */
  agentDelivery: (sid: string, ci: boolean): Promise<AiResult<DeliveryCard>> => ipcRenderer.invoke('agent:delivery', sid, ci),
  agentPreviews: (sid: string): Promise<AiResult<PreviewList>> => ipcRenderer.invoke('agent:previews', sid),
  agentOpenPreview: (sid: string, kind: 'url' | 'file', index: number): Promise<{ ok: boolean; error?: string }> =>
    ipcRenderer.invoke('agent:open-preview', sid, kind, index),
  agentConflicts: (): Promise<AiResult<ConflictMap>> => ipcRenderer.invoke('agent:conflicts'),
  agentImpact: (sid: string): Promise<AiResult<Impact>> => ipcRenderer.invoke('agent:impact', sid),
  agentAccept: (sid: string, verdict: Verdict, note: string, comments: LineComment[]): Promise<AiResult<AcceptanceEvent>> =>
    ipcRenderer.invoke('agent:accept', sid, verdict, note, comments),
  /** 用系统浏览器打开交付卡上的 PR、CI 链接（只认 GitHub） */
  agentOpenGithub: (url: string): Promise<AiResult<unknown>> => ipcRenderer.invoke('agent:open-github', url),
  /** 仅主窗口：改会话标题、删除会话 */
  agentRename: (sid: string, title: string): Promise<AiResult<AgentSessionSummary>> => ipcRenderer.invoke('agent:rename', sid, title),
  agentDelete: (sid: string): Promise<AiResult<{ ok: boolean }>> => ipcRenderer.invoke('agent:delete', sid),
  agentCommands: (cwd: string | null, kind: AgentKind): Promise<AiResult<AgentCommandList>> =>
    ipcRenderer.invoke('agent:commands', cwd, kind),
  agentMemory: (cwd: string): Promise<AiResult<AgentMemoryNote[]>> => ipcRenderer.invoke('agent:memory', cwd),
  agentRemember: (cwd: string, text: string, replaces?: string): Promise<AiResult<AgentMemoryNote & { added: boolean }>> =>
    replaces === undefined ? ipcRenderer.invoke('agent:memory-add', cwd, text)
      : ipcRenderer.invoke('agent:memory-add', cwd, text, replaces),
  agentForgetMemory: (cwd: string, id: string): Promise<AiResult<{ ok: boolean }>> => ipcRenderer.invoke('agent:memory-forget', cwd, id),
  /** 说一句话开始一轮；事件从 onAgentEvent 来 */
  agentSend: (sid: string, text: string, review = false, plan = false): void => ipcRenderer.send('agent:send', sid, text, review, plan),
  agentPlan: (sid: string, action: 'approve' | 'continue' | 'redo' | 'reject', pauseEach = false): Promise<AiResult<unknown>> =>
    ipcRenderer.invoke('agent:plan', sid, action, pauseEach),
  /** 接上一个会话：补发 after 之后的事件，正在做的话接着推 */
  agentWatch: (sid: string, after: number): void => ipcRenderer.send('agent:watch', sid, after),
  agentInterrupt: (sid: string): Promise<AiResult<unknown>> => ipcRenderer.invoke('agent:interrupt', sid),
  agentSetMode: (sid: string, mode: AgentMode): Promise<AiResult<unknown>> => ipcRenderer.invoke('agent:mode', sid, mode),
  agentCompact: (sid: string): Promise<AiResult<unknown>> => ipcRenderer.invoke('agent:compact', sid),
  /** 上下文账本：下一步发给模型的上下文由哪几块组成 */
  agentContext: (sid: string): Promise<AiResult<AgentLedger>> => ipcRenderer.invoke('agent:context', sid),
  agentConfirm: (id: string, approved: boolean, remember: boolean): Promise<boolean> =>
    ipcRenderer.invoke('agent:confirm', id, approved, remember),
  agentPickFolder: (): Promise<string | null> => ipcRenderer.invoke('agent:pick-folder'),
  agentTakeFocus: (): Promise<string | null> => ipcRenderer.invoke('agent:take-focus'),
  agentRules: (): Promise<AiResult<AgentRuleGroup[]>> => ipcRenderer.invoke('agent:rules'),
  /** 设置 → 手机（局域网）：状态、开关、配对码、删掉一台手机 */
  phoneStatus: (): Promise<AiResult<PhoneStatus>> => ipcRenderer.invoke('phone:status'),
  phoneEnable: (on: boolean): Promise<AiResult<PhoneStatus>> => ipcRenderer.invoke('phone:enable', on),
  phonePair: (): Promise<AiResult<{ code: string; expires: number; seconds: number }>> => ipcRenderer.invoke('phone:pair'),
  phoneForget: (id: string): Promise<AiResult<PhoneStatus>> => ipcRenderer.invoke('phone:forget', id),
  phonePush: (kind: string, url: string): Promise<AiResult<PhoneStatus>> => ipcRenderer.invoke('phone:push', kind, url),
  phonePushTest: (): Promise<AiResult<{ ok: boolean }>> => ipcRenderer.invoke('phone:push-test'),
  /** 日历和邮件：设置页「试试连得上吗」 */
  agendaTest: (what: 'calendar' | 'mail'): Promise<AiResult<{ ok: boolean; count: number; unread?: number }>> =>
    ipcRenderer.invoke('agenda:test', what),
  /** 定时任务（设置 → 编程） */
  schedulesList: (): Promise<AiResult<{ items: ScheduleItem[]; projects: { name: string; path: string }[] }>> =>
    ipcRenderer.invoke('schedules:list'),
  schedulesAdd: (body: ScheduleInput): Promise<AiResult<ScheduleItem>> => ipcRenderer.invoke('schedules:add', body),
  schedulesChange: (id: string, body: Partial<ScheduleInput> & { enabled?: boolean }): Promise<AiResult<ScheduleItem>> =>
    ipcRenderer.invoke('schedules:change', id, body),
  schedulesDelete: (id: string): Promise<AiResult<unknown>> => ipcRenderer.invoke('schedules:delete', id),
  schedulesRun: (id: string): Promise<AiResult<ScheduleItem>> => ipcRenderer.invoke('schedules:run', id),
  /** 「让她操作安卓手机」：状态、开关和选手机、无线调试配对、连接 */
  androidStatus: (): Promise<AiResult<AndroidStatus>> => ipcRenderer.invoke('android:status'),
  androidSet: (body: { enabled?: boolean; serial?: string }): Promise<AiResult<AndroidStatus>> => ipcRenderer.invoke('android:set', body),
  androidPair: (address: string, code: string): Promise<AiResult<AndroidStatus>> => ipcRenderer.invoke('android:pair', address, code),
  androidConnect: (address: string): Promise<AiResult<AndroidStatus>> => ipcRenderer.invoke('android:connect', address),
  agentMcp: (): Promise<AiResult<McpServerInfo[]>> => ipcRenderer.invoke('agent:mcp'),
  agentMcpPreview: (json: string): Promise<AiResult<McpPreviewItem[]>> => ipcRenderer.invoke('agent:mcp:preview', json),
  agentMcpImport: (json: string): Promise<AiResult<McpServerInfo[]>> => ipcRenderer.invoke('agent:mcp:import', json),
  agentMcpRestart: (name: string): Promise<AiResult<McpServerInfo[]>> => ipcRenderer.invoke('agent:mcp:restart', name),
  agentMcpDisable: (name: string, disabled: boolean): Promise<AiResult<McpServerInfo[]>> => ipcRenderer.invoke('agent:mcp:disable', name, disabled),
  agentMcpRemove: (name: string): Promise<AiResult<McpServerInfo[]>> => ipcRenderer.invoke('agent:mcp:remove', name),
  agentMcpForget: (name: string, tool: string): Promise<AiResult<McpServerInfo[]>> => ipcRenderer.invoke('agent:mcp:forget', name, tool),
  // 扩展包（只有主窗口能用）：pick 弹窗选包并检查，返回清单（取消了 data 是 null）
  extList: (): Promise<AiResult<ExtensionList>> => ipcRenderer.invoke('ext:list'),
  extPick: (kind: 'zip' | 'folder'): Promise<AiResult<{ token: string; plan: ExtensionPlan } | null>> => ipcRenderer.invoke('ext:pick', kind),
  /** 拖进来的 zip 或文件夹：路径只能从真的拖放文件里取（页面自己造的 File 没有路径），主进程再核对一遍 */
  extDropFile: (file: File): Promise<AiResult<{ token: string; plan: ExtensionPlan } | null>> =>
    ipcRenderer.invoke('ext:dropped', webUtils.getPathForFile(file)),
  extInstall: (token: string): Promise<AiResult<ExtensionList & { installed: string }>> => ipcRenderer.invoke('ext:install', token),
  extDiscard: (token: string): Promise<AiResult<{ ok: boolean }>> => ipcRenderer.invoke('ext:discard', token),
  extUpdate: (id: string, update: ExtensionUpdate): Promise<AiResult<ExtensionList>> => ipcRenderer.invoke('ext:update', id, update),
  extRemove: (id: string): Promise<AiResult<ExtensionList>> => ipcRenderer.invoke('ext:remove', id),
  // 第二期：桌面伙伴的动作、台词、形象
  extCompanion: (): Promise<AiResult<Companion>> => ipcRenderer.invoke('ext:companion'),
  onExtChanged: (cb: () => void): Unsubscribe => listen('ext:changed', cb),
  extPlay: (name: string): void => ipcRenderer.send('ext:play', name),
  onExtPlay: (cb: (name: string) => void): Unsubscribe => listen('ext:play', cb),
  extUseAvatar: (id: string, name: string): Promise<AiResult<{ ok: boolean }>> => ipcRenderer.invoke('ext:use-avatar', id, name),
  // 第三期：页面、目录
  extOpenPage: (id: string, name: string, title: string): Promise<AiResult<{ ok: boolean }>> => ipcRenderer.invoke('ext:open-page', id, name, title),
  extCatalog: (): Promise<AiResult<CatalogListing>> => ipcRenderer.invoke('ext:catalog'),
  extCatalogSources: (urls: string[]): Promise<AiResult<CatalogListing>> => ipcRenderer.invoke('ext:catalog-sources', urls),
  extCatalogInspect: (catalog: string, id: string): Promise<AiResult<{ token: string; plan: ExtensionPlan }>> =>
    ipcRenderer.invoke('ext:catalog-inspect', catalog, id),
  agentForgetRule: (project: string, command: string): Promise<AiResult<unknown>> => ipcRenderer.invoke('agent:rules:forget', project, command),
  agentScreenshot: (sid: string, name: string): Promise<AiResult<string>> => ipcRenderer.invoke('agent:screenshot', sid, name),
  onAgentEvent: (cb: (sid: string, event: AgentEvent) => void): Unsubscribe => listen('agent:event', cb),
  onAgentStreamEnd: (cb: (sid: string, error?: string) => void): Unsubscribe => listen('agent:stream-end', cb),
  onAgentFocus: (cb: (sid: string) => void): Unsubscribe => listen('agent:focus', cb),
  /** 星图：她在哪个文件上干活（读的星球闪一下，改过的变绿） */
  onWorkbenchActivity: (cb: (a: AgentActivity) => void): Unsubscribe => listen('workbench:activity', cb),
  /** 角色窗口、星图：把任务交给工作窗口（开会话、开始做、打开窗口） */
  agentTask: (task: { text: string; project?: string; cwd?: string }): Promise<AiResult<AgentSessionSummary>> =>
    ipcRenderer.invoke('agent:task', task),
  /** 从任何窗口打开工作窗口（可以指定会话） */
  openAgent: (sid?: string): void => ipcRenderer.send('agent:open', sid),
  // 她的作品、日记（主窗口的作品页用；studioShow 是气泡里点「看看」）
  creationList: (kind: CreationKind): Promise<AiResult<Creation[]>> => ipcRenderer.invoke('creation:list', kind),
  creationStart: (brief: CreationBrief): Promise<AiResult<Creation>> => ipcRenderer.invoke('creation:start', brief),
  creationImageService: (): Promise<AiResult<{ available: boolean }>> => ipcRenderer.invoke('creation:image-service'),
  creationIllustrate: (id: string, scene?: number): Promise<AiResult<Creation>> =>
    ipcRenderer.invoke('creation:illustrate', id, scene),
  creationIllustration: (id: string, asset: string): Promise<AiResult<ArrayBuffer>> =>
    ipcRenderer.invoke('creation:illustration', id, asset),
  creationScene: (id: string, index: number, edit: SceneEdit): Promise<AiResult<Creation>> =>
    ipcRenderer.invoke('creation:scene', id, index, edit),
  creationImage: (name: string, data: ArrayBuffer): Promise<AiResult<ImageAsset>> =>
    ipcRenderer.invoke('creation:image', name, data),
  creationAction: (id: string, action: CreationAction, feedback: string): Promise<AiResult<Creation>> =>
    ipcRenderer.invoke('creation:action', id, action, feedback),
  creationOpen: (id: string, name?: CreationFile): Promise<AiResult<{ ok: boolean }>> => ipcRenderer.invoke('creation:open', id, name),
  creationPreview: (id: string): Promise<AiResult<{ ok: boolean }>> => ipcRenderer.invoke('creation:preview', id),
  studioList: (): Promise<AiResult<Work[]>> => ipcRenderer.invoke('studio:list'),
  studioGet: (id: string): Promise<AiResult<WorkDetail>> => ipcRenderer.invoke('studio:get', id),
  studioDelete: (id: string): Promise<AiResult<{ ok: boolean }>> => ipcRenderer.invoke('studio:delete', id),
  studioOpen: (id: string): Promise<AiResult<{ ok: boolean }>> => ipcRenderer.invoke('studio:open', id),
  studioReveal: (id: string): Promise<AiResult<{ ok: boolean }>> => ipcRenderer.invoke('studio:reveal', id),
  studioNow: (idea?: { title: string; idea: string; kind: 'web' | 'script' }): Promise<AiResult<Work>> =>
    ipcRenderer.invoke('studio:now', idea ?? null),
  studioDiary: (): Promise<AiResult<DiaryEntry[]>> => ipcRenderer.invoke('studio:diary'),
  studioReviews: (): Promise<AiResult<ReviewEntry[]>> => ipcRenderer.invoke('studio:reviews'),
  studioReviewNow: (force = false): Promise<AiResult<ReviewEntry>> => ipcRenderer.invoke('studio:review-now', force),
  studioKnown: (): Promise<{ firstSeen?: string; days: number } | null> => ipcRenderer.invoke('studio:known'),
  studioShow: (id?: string): void => ipcRenderer.send('studio:show', id),

  // 代码库
  codeDocuments: (id: string): Promise<AiResult<ProjectDocuments>> => ipcRenderer.invoke('code:documents', id),
  codeSetDocuments: (id: string, linked: string[]): Promise<AiResult<ProjectDocuments>> => ipcRenderer.invoke('code:set-documents', id, linked),
  codeEvidence: (id: string, body: ProjectEvidenceQuery): Promise<AiResult<ProjectAnswer>> => ipcRenderer.invoke('code:evidence', id, body),
  codeList: (): Promise<AiResult<CodeProject[]>> => ipcRenderer.invoke('code:list'),
  codeFixes: (): Promise<AiResult<FixStats>> => ipcRenderer.invoke('code:fixes'),
  /** 弹出选文件夹的对话框；取消了返回 null */
  codeAdd: (): Promise<AiResult<CodeProject> | null> => ipcRenderer.invoke('code:add'),
  codeRefresh: (id: string): Promise<AiResult<unknown>> => ipcRenderer.invoke('code:refresh', id),
  codeIgnore: (id: string, patterns: string[]): Promise<AiResult<CodeProject>> => ipcRenderer.invoke('code:ignore', id, patterns),
  codeRemove: (id: string): Promise<AiResult<unknown>> => ipcRenderer.invoke('code:remove', id),
  onKnowledgeBusy: (cb: (count: number) => void): Unsubscribe => listen('knowledge:busy', cb),

  // 桌面上的她：全屏时躲开、免打扰、省电、提醒（改偏好、免打扰、删提醒只认主窗口；「过会儿再提醒」只认角色窗口）
  desktopStatus: (): Promise<DesktopStatus | null> => ipcRenderer.invoke('desktop:status'),
  desktopSetPrefs: (prefs: Partial<DesktopPrefs>): Promise<DesktopStatus | null> => ipcRenderer.invoke('desktop:prefs', prefs),
  desktopSetDnd: (on: boolean): Promise<boolean> => ipcRenderer.invoke('desktop:dnd', on),
  reminderDelete: (id: string): Promise<boolean> => ipcRenderer.invoke('reminder:delete', id),
  // 拖给她的文件、剪贴板（只认角色窗口）：路径由 Electron 从拖进来的文件取，读文件只能读刚拖进来、看过一眼的
  pathForFile: (file: File): string => webUtils.getPathForFile(file),
  dropInspect: (paths: string[]): Promise<DropInfo[]> => ipcRenderer.invoke('drop:inspect', paths),
  dropRead: (path: string): Promise<string | null> => ipcRenderer.invoke('drop:read', path),
  dropReadOffice: (path: string): Promise<AiResult<{ text: string }> | null> =>
    ipcRenderer.invoke('drop:read-office', path),
  clipboardText: (): Promise<string> => ipcRenderer.invoke('clipboard:text'),
  /** 右键菜单「看看剪贴板里的报错」 */
  onClipboardAsk: (cb: () => void): Unsubscribe => listen('clipboard:ask', cb),

  /** 让她现在说说今天做了什么（主窗口） */
  desktopReportNow: (): Promise<boolean> => ipcRenderer.invoke('desktop:report-now'),
  discoveryState: (): Promise<AiResult<DiscoveryState>> => ipcRenderer.invoke('discoveries:state'),
  discoveryChange: (source: DiscoverySource, action: DiscoveryAction): Promise<AiResult<DiscoveryState>> =>
    ipcRenderer.invoke('discoveries:change', source, action),
  discoverySave: (rule: DiscoveryRule): Promise<AiResult<DiscoveryState>> => ipcRenderer.invoke('discoveries:save', rule),
  discoveryHistory: (source?: DiscoverySource, before?: string): Promise<AiResult<DiscoveryHistory>> =>
    ipcRenderer.invoke('discoveries:history', source, before),
  discoverySource: (source: DiscoverySource): void => ipcRenderer.send('discoveries:source', source),
  discoveryShown: (id: string): Promise<boolean> => ipcRenderer.invoke('discoveries:shown', id),
  reminderSnooze: (text: string, minutes: number): Promise<boolean> => ipcRenderer.invoke('reminder:snooze', text, minutes),
  onDesktopStatus: (cb: (status: DesktopStatus) => void): Unsubscribe => listen('desktop:status', cb),

  // 主窗口：主进程要它切到某一页（右键菜单、星图、屏幕上的报错这些入口）
  onShellGo: (cb: (route: ShellRoute) => void): Unsubscribe => listen('shell:go', (raw: unknown) => cb(cleanRoute(raw))),
  onPaletteRequest: (cb: () => void): Unsubscribe => listen('shell:palette', cb),
  takePaletteRequest: (): Promise<boolean> => ipcRenderer.invoke('shell:take-palette'),
  paletteShortcutAvailable: (): Promise<boolean> => ipcRenderer.invoke('shell:palette-shortcut'),

  // 设置（主窗口里的设置页）
  openSettings: (section?: SettingsSection): void => ipcRenderer.send('settings:open', section),
  aiSettings: (): Promise<AiResult<AiSettings>> => ipcRenderer.invoke('ai:settings'),
  aiSettingsPut: (update: AiSettingsUpdate): Promise<AiResult<AiSettings>> => ipcRenderer.invoke('ai:settings:put', update),
  aiSettingsTest: (): Promise<AiResult<AiTestResult>> => ipcRenderer.invoke('ai:settings:test'),
  /** 对话的大脑（本机 Agent）有哪些模型 */
  aiBrainModels: (): Promise<AiResult<EngineOption[]>> => ipcRenderer.invoke('ai:brain-models'),
  /** 技能包列表（带上用户的开关）；AI 服务没开时是 null */
  skillsList: (): Promise<SkillInfo[] | null> => ipcRenderer.invoke('skills:list'),
  skillsSet: (id: string, on: boolean): void => ipcRenderer.send('skills:set', id, on),
  modelPath: (): Promise<string | null> => ipcRenderer.invoke('model:path'),
  modelChoose: (): void => ipcRenderer.send('model:choose'),
  /** 换回自带的原创形象 */
  /** 换成自带的形象：default 是默认的日和（没装就是艾拉），aila 是艾拉的原创 VRM */
  modelBuiltin: (which: BuiltinChoice = 'default'): void => ipcRenderer.send('model:builtin', which),
  onModelBuiltin: (cb: (which: BuiltinChoice) => void): Unsubscribe => listen('model:builtin', (which: BuiltinChoice) => cb(which === 'aila' ? 'aila' : 'default')),
  onModelPath: (cb: (path: string | null) => void): Unsubscribe => listen('model:path', cb),
  resetPosition: (): void => ipcRenderer.send('win:reset-position'),
  /** 让她走到屏幕上的某个位置（shared/move.ts 的名字） */
  moveTo: (target: MoveTarget): void => ipcRenderer.send('character:move', target),
  /** 开始走：往右是 1，往左是 -1，竖着走是 0 */
  onWalking: (cb: (dir: number) => void): Unsubscribe => listen('character:walking', cb),
  /** 走到了：target 是这次去的地方（stroll 是自己闲逛） */
  onArrived: (cb: (target: MoveTarget) => void): Unsubscribe => listen('character:arrived', cb),
  /** 模型加载好了来报到；返回 true 表示要出场（先别打招呼，等落地） */
  characterReady: (): Promise<boolean> => ipcRenderer.invoke('character:ready'),
  /** 出场的各段：冒出来、蹲、跳、落地、藏起来（first：第一次见面；quiet：落地时不自己打招呼） */
  onEntrance: (cb: (e: { phase: StagePhase; first: boolean; quiet: boolean }) => void): Unsubscribe => listen('character:entrance', cb),
  /** 开场演出（shared/intro.ts）：她要说的话、做的动作、问借不借鼠标 */
  onIntroCue: (cb: (c: IntroCue) => void): Unsubscribe => listen('intro:cue', cb),
  /** 开场演出：主窗口要画的画面（幻灯片、故障、裂纹、波纹、打字、收尾清单） */
  onIntroScene: (cb: (s: IntroScene) => void): Unsubscribe => listen('intro:scene', cb),
  /** 借不借鼠标：lend / keep */
  introAnswer: (value: 'lend' | 'keep'): void => ipcRenderer.send('intro:answer', value),
  /** 跳过开场演出 */
  introSkip: (): void => ipcRenderer.send('intro:skip'),
  /** 再看一遍开场（设置 → 桌面） */
  introReplay: (): void => ipcRenderer.send('intro:replay'),
  introChecklistStatus: (): Promise<IntroChecklistStatus | null> => ipcRenderer.invoke('intro:checklist-status'),
  introChecklistDismiss: (): Promise<boolean> => ipcRenderer.invoke('intro:checklist-dismiss'),
  /** 在资源管理器里显示 AI 服务的配置、模型、数据文件夹（只认这几个名字，不接受任意路径） */
  revealPath: (key: 'env' | 'models' | 'data' | 'mcp'): void => ipcRenderer.send('ai:reveal', key),

  // 语音开关：角色窗口报告，设置窗口读写
  voiceReport: (prefs: VoicePrefs): void => ipcRenderer.send('voice:state', prefs),
  voiceGet: (): Promise<VoicePrefs> => ipcRenderer.invoke('voice:get'),
  voiceSet: (key: keyof VoicePrefs, on: boolean): void => ipcRenderer.send('voice:set', key, on),
  /** 看屏幕的状态和上次的统计 */
  screenStatus: (): Promise<AiResult<ScreenStatus>> => ipcRenderer.invoke('screen:status'),
  onVoiceState: (cb: (prefs: VoicePrefs) => void): Unsubscribe => listen('voice:state', cb),

  /** 设置窗口里做了某件事，桌面上的她做出反应 */
  onCharacterEvent: (cb: (ev: CharacterEvent) => void): Unsubscribe => listen('character:event', cb)
}

export type AilaApi = typeof api

contextBridge.exposeInMainWorld('aila', api)
