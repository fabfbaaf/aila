/**
 * 资料页的列表：你放进来的资料和她自己整理的记忆笔记分开放。
 * 记忆笔记（AI 服务的 memory/notes.py）是从记忆和经历算出来的，记忆变了会自己重新整理，
 * 所以单独一组、不给删（删了也会再整理出来）；要她忘掉什么，去记忆页删记忆。
 */
import type { KnowledgeDoc } from '../../../shared/cloud'

const PREFIX = '记忆笔记 · '

export function splitKnowledge(docs: KnowledgeDoc[]): { mine: KnowledgeDoc[]; notes: KnowledgeDoc[] } {
  return { mine: docs.filter((d) => !d.memoryNote), notes: docs.filter((d) => d.memoryNote) }
}

/** 「记忆笔记 · 关于你.md」显示成「关于你」 */
export function noteTitle(name: string): string {
  return name.replace(PREFIX, '').replace(/\.md$/, '')
}
