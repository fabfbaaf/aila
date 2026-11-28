<script setup lang="ts">
/**
 * 右边栏「做出来的」：在任务里直接打开她做出来的东西。
 *
 * - 网址：命令输出里出现过的本机地址，标着现在在不在跑；不是这个任务的端口的标一下（可能是别的任务的页面）
 * - 文件：这个任务新建、改过的网页、图片、PDF、视频、Office 文档
 * - 这个任务分到的端口（起开发服务器用这一段，不和别的任务撞）
 * 点开只把「第几个」交给主进程，地址、路径由服务重新查；网页图片在预览窗口里看，Office 文档用系统里的程序打开。
 * 事件号变了（她跑了命令、改了文件）隔一会儿重新拿一次。
 */
import { onBeforeUnmount, ref, watch } from 'vue'
import { t } from '../i18n'
import type { PreviewList } from '../../../shared/preview'
import type { AgentSource } from './source'
import { fileIcon, fileName, hasPreviews, shortUrl, urlState } from './previews'

const props = defineProps<{
  source: Pick<AgentSource, 'previews' | 'openPreview'>
  sid: string
  /** 最后一个事件号：变了就重新拿 */
  stamp: number
}>()

const emit = defineEmits<{ error: [message: string] }>()

const list = ref<PreviewList | null>(null)
const opening = ref('')
let timer: ReturnType<typeof setTimeout> | undefined
let request = 0

async function load(): Promise<void> {
  const sid = props.sid
  const mine = ++request
  try {
    const next = await props.source.previews(sid)
    if (mine === request && sid === props.sid) list.value = next
  } catch {
    if (mine === request) list.value = null // 旧服务没有这个接口、电脑任务：不显示
  }
}

watch(
  () => [props.sid, props.stamp] as const,
  ([sid], old) => {
    clearTimeout(timer)
    if (!old || old[0] !== sid) {
      list.value = null
      void load()
    } else {
      timer = setTimeout(() => void load(), 1500)
    }
  },
  { immediate: true }
)
onBeforeUnmount(() => clearTimeout(timer))

async function open(kind: 'url' | 'file', index: number): Promise<void> {
  const key = `${kind}${index}`
  if (opening.value) return
  opening.value = key
  try {
    await props.source.openPreview(props.sid, kind, index)
  } catch (err) {
    emit('error', (err as Error).message)
  } finally {
    opening.value = ''
  }
  if (kind === 'url') void load() // 顺便看看还在不在跑
}
</script>

<template>
  <section v-if="hasPreviews(list) || list?.ports" class="previews">
    <h3>
      {{ t('做出来的') }}
      <button class="refresh" @click="load">{{ t('刷新') }}</button>
    </h3>
    <ul v-if="list && hasPreviews(list)" class="items">
      <li v-for="(u, i) in list.urls" :key="'u' + u.port">
        <i :class="['dot', urlState(u)]" :title="urlState(u) === 'live' ? t('在跑') : urlState(u) === 'down' ? t('停了') : ''"></i>
        <button class="link" :disabled="opening === 'url' + i" :title="u.url" @click="open('url', i)">{{ shortUrl(u.url) }}</button>
        <span v-if="list.ports && !u.mine" class="tag" :title="t('不是这个任务分到的端口，打开的可能是别的程序')">{{ t('别的端口') }}</span>
      </li>
      <li v-for="(f, i) in list.files" :key="'f' + f.path">
        <span class="kind">{{ t(fileIcon(f)) }}</span>
        <button class="link" :disabled="opening === 'file' + i" :title="f.path" @click="open('file', i)">{{ fileName(f.path) }}</button>
      </li>
    </ul>
    <p v-else class="dim">{{ t('她起了服务、做了网页或文档，会列在这里，点一下就能打开') }}</p>
    <p v-if="list?.ports" class="dim ports">{{ t('这个任务的端口：{first}～{last}', { first: list.ports.first, last: list.ports.last }) }}</p>
  </section>
</template>

<style scoped>
.previews h3 {
  display: flex;
  align-items: center;
  gap: 6px;
}

.refresh {
  margin-left: auto;
  padding: 2px 4px;
  border: none;
  background: none;
  color: var(--dim);
  font-size: 11px;
  font-weight: 400;
  cursor: pointer;
}

.refresh:hover {
  color: var(--ui-accent-hi);
}

.items {
  margin: 0 0 6px;
  padding: 0;
  list-style: none;
  font-size: 12.5px;
  line-height: 1.8;
}

.items li {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.dot {
  flex: none;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--line-strong);
}

.dot.live {
  background: var(--ok);
}

.kind,
.tag {
  flex: none;
  font-size: 11px;
  color: var(--dim);
}

.tag {
  color: var(--warn);
}

.link {
  min-width: 0;
  overflow: hidden;
  padding: 0;
  border: none;
  background: none;
  color: var(--ui-accent-hi);
  font: inherit;
  font-family: var(--mono, monospace);
  text-align: left;
  text-overflow: ellipsis;
  white-space: nowrap;
  cursor: pointer;
}

.link:hover {
  text-decoration: underline;
}

.dim {
  margin: 0;
  color: var(--dim);
  font-size: 12px;
}

.ports {
  margin-top: 4px;
}
</style>
