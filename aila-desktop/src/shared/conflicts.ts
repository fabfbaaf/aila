/**
 * 并行任务的冲突预警（接口 GET /agent/conflicts，aila-ai 的 runtime/conflicts.py）：
 * 合并之前就看出来会不会对不上，规则和合并时一样——分支改过的文件在你的项目里也变了，就会被拦下。
 */

export interface ConflictWarning {
  /** yours：你的项目里这些文件也变了；task：和另一个任务改了同一些文件 */
  kind: 'yours' | 'task'
  files: string[]
  count: number
  /** kind=task：另一个任务的编号和名字 */
  with?: string
  title?: string
}

export type ConflictMap = Record<string, ConflictWarning[]>

/** 接口返回的东西像不像样（主进程转发前看一眼，不认识的丢掉） */
export function cleanConflicts(raw: unknown): ConflictMap {
  const out: ConflictMap = {}
  if (!raw || typeof raw !== 'object') return out
  for (const [sid, list] of Object.entries(raw as Record<string, unknown>)) {
    if (!Array.isArray(list)) continue
    const ok = list.filter(
      (w): w is ConflictWarning =>
        !!w && typeof w === 'object' && (w.kind === 'yours' || w.kind === 'task') &&
        Array.isArray(w.files) && w.files.every((f: unknown) => typeof f === 'string') && Number.isInteger(w.count)
    )
    if (ok.length) out[sid] = ok
  }
  return out
}
