<script setup lang="ts">
/**
 * 一轮做完后的「改了哪些文件」：只列文件名和加减行数，不铺代码；点哪个文件就弹出这一轮对它的改动（diff）。
 *
 * diff 来自这一轮改文件工具的结果（fold.ts 的 TurnFile），不用 Git，也就不管项目是不是 Git 仓库。
 * 想看整个任务相对开始时的改动，去右边的交付卡。
 */
import { computed, nextTick, ref } from 'vue'
import { t } from '../i18n'
import type { TurnFile } from './fold'

const props = defineProps<{ files: TurnFile[] }>()

const dialog = ref<HTMLDialogElement | null>(null)
const picked = ref<TurnFile | null>(null)
const name = (path: string): string => path.split(/[\\/]/).pop() || path

const lines = computed(() =>
  (picked.value?.diffs ?? []).flatMap((diff, i) => [...(i ? ['…'] : []), ...diff.split('\n').filter((l, j, a) => l || j < a.length - 1)])
)

function lineClass(line: string): string {
  if (line.startsWith('+++') || line.startsWith('---')) return 'head'
  if (line.startsWith('+')) return 'add'
  if (line.startsWith('-')) return 'del'
  if (line.startsWith('@@') || line === '…') return 'hunk'
  return ''
}

async function show(file: TurnFile): Promise<void> {
  picked.value = file
  await nextTick()
  dialog.value?.showModal()
}
</script>

<template>
  <ul class="files" :aria-label="t('这一轮改了的文件')">
    <li v-for="f in props.files" :key="f.path">
      <button type="button" class="file" :title="t('{path}：点开看这一轮的改动', { path: f.path })" @click="show(f)">
        <span class="name">{{ name(f.path) }}</span>
        <span v-if="f.created" class="new">{{ t('新建') }}</span>
        <span v-if="f.added" class="plus">+{{ f.added }}</span>
        <span v-if="f.deleted" class="minus">−{{ f.deleted }}</span>
      </button>
    </li>
  </ul>
  <dialog ref="dialog" class="file-dialog" :aria-label="picked?.path" @click.self="dialog?.close()">
    <template v-if="picked">
      <header>
        <b>{{ picked.path }}</b>
        <span v-if="picked.added" class="plus">+{{ picked.added }}</span>
        <span v-if="picked.deleted" class="minus">−{{ picked.deleted }}</span>
        <span class="spacer"></span>
        <button type="button" class="x" :aria-label="t('关上')" @click="dialog?.close()">✕</button>
      </header>
      <pre v-if="lines.length" class="diff"><span v-for="(line, i) in lines" :key="i" :class="lineClass(line)">{{ line || ' ' }}
</span></pre>
      <p v-else class="empty">{{ t('这次改动没有留下 diff（比如整个文件重写）：去右边的交付卡看整个任务的改动。') }}</p>
    </template>
  </dialog>
</template>

<style scoped>
.files {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  width: 100%;
  margin: 0;
  padding: 0;
  list-style: none;
}

.file {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  padding: 2px 10px;
  border: 1px solid var(--ui-line);
  border-radius: 999px;
  background: var(--ui-panel);
  color: var(--ui-text);
  font: 12.5px/1.6 var(--ui-mono);
  cursor: pointer;
}

.file:hover,
.file:focus-visible {
  border-color: var(--ui-accent-line, var(--ui-accent));
}

.new {
  color: var(--ui-accent);
  font-family: var(--ui-font);
  font-size: 11px;
}

.plus { color: var(--ui-diff-add, #86efac); }
.minus { color: var(--ui-diff-del, #fca5a5); }

.file-dialog {
  box-sizing: border-box;
  width: min(900px, 94vw);
  max-height: 84vh;
  padding: 0;
  border: 1px solid var(--ui-line-strong, var(--ui-line));
  border-radius: var(--ui-r);
  background: var(--ui-raised, var(--ui-panel));
  color: var(--ui-text);
  box-shadow: var(--ui-shadow);
}

.file-dialog::backdrop {
  background: rgba(0, 0, 0, 0.45);
}

.file-dialog header {
  display: flex;
  align-items: baseline;
  gap: 10px;
  padding: 12px 16px;
  border-bottom: 1px solid var(--ui-line);
  font-size: 13px;
}

.file-dialog header b {
  font-family: var(--ui-mono);
  overflow-wrap: anywhere;
}

.spacer { flex: 1; }

.x {
  padding: 2px 8px;
  border: 0;
  background: none;
  color: var(--ui-text-2, var(--ui-text));
  cursor: pointer;
}

.diff {
  margin: 0;
  padding: 10px 0;
  max-height: calc(84vh - 60px);
  overflow: auto;
  font: 12px/1.55 var(--ui-mono);
}

.diff span {
  display: block;
  padding: 0 16px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.diff .add { color: var(--ui-diff-add, #86efac); background: var(--ui-diff-add-bg, rgba(34, 197, 94, 0.12)); }
.diff .del { color: var(--ui-diff-del, #fca5a5); background: var(--ui-diff-del-bg, rgba(239, 68, 68, 0.12)); }
.diff .hunk { color: var(--ui-diff-hunk, #7dd3fc); }
.diff .head { color: var(--ui-text-2, var(--ui-text)); }

.empty {
  margin: 0;
  padding: 16px;
  color: var(--ui-text-2, var(--ui-text));
  font-size: 13px;
}
</style>
