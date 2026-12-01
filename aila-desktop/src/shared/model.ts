/**
 * 她的形象：VRM 模型（一个 .vrm 文件）或者 Live2D 模型（一个 .model3.json 加同一个文件夹里的贴图、动作、物理……）。
 * 主进程读文件（渲染层碰不到磁盘），把内容交给角色窗口。
 */

/** Live2D 模型文件夹里的文件：path 是带文件夹名的相对路径（比如 hiyori/hiyori.model3.json） */
export interface ModelFiles {
  entry: string
  files: { path: string; data: ArrayBuffer }[]
}

export type LoadedModel = { kind: 'vrm'; data: ArrayBuffer } | { kind: 'live2d'; model: ModelFiles }

/** 一个 Live2D 模型最多读多少文件、多大（官方示例模型几 MB 到几十 MB） */
export const LIVE2D_MAX_FILES = 500
export const LIVE2D_MAX_BYTES = 200 * 1024 * 1024

export type ModelKind = 'vrm' | 'live2d'

/** 按文件名认模型种类；都不是返回 null */
export function modelKind(path: string): ModelKind | null {
  const p = path.toLowerCase()
  if (p.endsWith('.vrm')) return 'vrm'
  if (p.endsWith('.model3.json')) return 'live2d'
  return null
}

/** 模型文件夹里的一个文件 → 带文件夹名的相对路径（统一用 /）；跑到文件夹外面的（..）返回 null */
export function relativeModelPath(folderName: string, rel: string): string | null {
  const parts = rel.replace(/\\/g, '/').split('/').filter(Boolean)
  if (parts.some((p) => p === '..') || parts.length === 0) return null
  return [folderName, ...parts].join('/')
}

// ---------- 自带的形象 ----------

/**
 * 设置里没选过模型（modelPath 是空的）就是默认形象：日和（Live2D 官方免费素材，打包时由 npm run setup:live2d 放进
 * public/live2d/hiyori/）；没装（比如从源码跑、没跑那一步）就用艾拉自己的原创 VRM（public/avatar/aila.vrm）。
 * 想一直用艾拉的原创形象：modelPath 记成 BUILTIN_AILA。
 */
export const BUILTIN_AILA = 'builtin:aila'
export const BUNDLED_LIVE2D = { folder: 'hiyori', entry: 'Hiyori.model3.json' } as const
export type BuiltinChoice = 'default' | 'aila'

/** 设置里记的路径是不是自带的形象：'default'（没选过）、'aila'（艾拉原创），用户自己选的文件返回 null */
export function builtinChoice(modelPath: string | null | undefined): BuiltinChoice | null {
  if (!modelPath) return 'default'
  return modelPath === BUILTIN_AILA ? 'aila' : null
}

/** model3.json 里引用到的文件（贴图、动作、物理、表情……）：去重，只要文件夹里面的相对路径 */
export function live2dReferences(model3: unknown): string[] {
  const refs = (model3 as { FileReferences?: Record<string, unknown> } | null)?.FileReferences
  if (!refs || typeof refs !== 'object') return []
  const out: string[] = []
  const add = (v: unknown): void => {
    if (typeof v !== 'string' || !v) return
    const clean = relativeModelPath('x', v)
    if (clean) out.push(clean.slice(2))
  }
  for (const key of ['Moc', 'Physics', 'Pose', 'UserData', 'DisplayInfo']) add(refs[key])
  if (Array.isArray(refs.Textures)) refs.Textures.forEach(add)
  if (Array.isArray(refs.Expressions)) for (const e of refs.Expressions) add((e as { File?: unknown })?.File)
  if (refs.Motions && typeof refs.Motions === 'object') {
    for (const group of Object.values(refs.Motions as Record<string, unknown>)) {
      if (!Array.isArray(group)) continue
      for (const m of group) {
        add((m as { File?: unknown })?.File)
        add((m as { Sound?: unknown })?.Sound)
      }
    }
  }
  return [...new Set(out)]
}
