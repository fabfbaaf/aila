/** 对话的正本留在 HistoryStore。给本机 AI 服务串行推差异，失败留待重试。 */
import type { StoredMessage } from '../shared/cloud'

type IndexedMessage = Pick<StoredMessage, 'id' | 'role' | 'content' | 'createdAt'>
type IndexBatch = { upsert?: IndexedMessage[]; remove?: string[]; keep?: string[] }

/** 聊天索引只允许直接推到本机服务，也不跟随重定向。 */
export function localChatIndexUrl(base: string): URL | null {
  try {
    const url = new URL('/memory/chat-index', base)
    return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password
      && ['127.0.0.1', '[::1]', 'localhost'].includes(url.hostname) ? url : null
  } catch {
    return null
  }
}

export function indexableMessages(history: readonly StoredMessage[], isPrivate: (id: string) => boolean): Map<string, IndexedMessage> {
  const index = new Map<string, IndexedMessage>()
  for (const { id, role, content, createdAt, deleted } of history) {
    if (deleted || isPrivate(id) || !/^[\w-]{1,64}$/.test(id) || !content || !Number.isFinite(Date.parse(createdAt))) continue
    index.set(id, { id, role, content: content.slice(0, 60_000), createdAt })
  }
  return index
}

export function indexBatches(previous: ReadonlyMap<string, IndexedMessage> | null, next: ReadonlyMap<string, IndexedMessage>): IndexBatch[] {
  const remove = previous ? [...previous.keys()].filter((id) => !next.has(id)) : []
  const batches: IndexBatch[] = previous ? (remove.length ? [{ remove }] : []) : [{ keep: [...next.keys()] }]
  const upsert = [...next.values()].filter((m) => {
    const old = previous?.get(m.id)
    return !old || old.content !== m.content || old.createdAt !== m.createdAt || old.role !== m.role
  })
  for (let i = 0; i < upsert.length; i += 100) batches.push({ upsert: upsert.slice(i, i + 100) })
  return batches
}

export class ChatIndexSync {
  private previous: Map<string, IndexedMessage> | null = null
  private pending = false
  private running = false
  private generation = 0
  private retry: ReturnType<typeof setTimeout> | undefined

  constructor(private read: () => Map<string, IndexedMessage>, private push: (batch: IndexBatch) => Promise<void>) {}

  refresh(full = false): void {
    if (full) {
      this.generation++
      this.previous = null
    }
    clearTimeout(this.retry)
    this.pending = true
    if (!this.running) void this.drain()
  }

  private async drain(): Promise<void> {
    this.running = true
    try {
      while (this.pending) {
        this.pending = false
        const generation = this.generation
        const next = this.read()
        for (const batch of indexBatches(this.previous, next)) {
          if (generation !== this.generation) break
          await this.push(batch)
        }
        if (generation === this.generation) this.previous = next
      }
    } catch {
      this.previous = null
      this.retry = setTimeout(() => this.refresh(true), 3000)
      this.retry.unref()
    } finally {
      this.running = false
    }
  }
}
