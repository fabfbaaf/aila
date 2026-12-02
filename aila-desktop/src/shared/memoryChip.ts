/**
 * 对话里她当场记住、忘掉的一件事（aila-ai 的 tools/memory.py 推来的 memory 事件）：
 * 检查好变成记忆操作，对话里显示成「记下了：……」，能撤销到原来的版本。
 *
 * 主进程执行、记下撤销用的操作；渲染层只拿到显示的文字和一个撤销编号，交不进来别的操作。
 */
import { cleanMemoryEdit, MEMORY_MAX, type MemoryOp, type StoredMemory } from './cloud'

/** AI 服务推来的操作：加和改照记忆页的规则检查，删只要一个编号 */
export function cleanChatMemoryOp(raw: unknown): MemoryOp | null {
  if (!raw || typeof raw !== 'object') return null
  const r = raw as Record<string, unknown>
  if (r.op === 'delete') return typeof r.id === 'string' && r.id && r.id.length <= 64 ? { op: 'delete', id: r.id } : null
  const op = cleanMemoryEdit(r)
  return typeof op === 'string' ? null : op
}

const clip = (s: string): string => (s.length > MEMORY_MAX ? s.slice(0, MEMORY_MAX - 1) + '…' : s)

/** 对话里显示的那一条。before：改、删之前的那条 */
export function memoryLabel(op: MemoryOp, before: StoredMemory | null): string {
  if (op.op === 'add') return clip(`记下了：${op.content}`)
  if (op.op === 'update') return clip(`改了：${op.content}`)
  return clip(`忘掉了：${before?.content ?? '一件事'}`)
}
