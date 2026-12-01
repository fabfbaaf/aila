<script setup lang="ts">
/** 任务标题栏打开已有的 Gemini 对话，未关联时从任务菜单填写原对话地址。 */
import { nextTick, onMounted, onUnmounted, ref, useId } from 'vue'
import { geminiConversationUrl } from '../../../shared/gemini'
import { t } from '../i18n'
import Icon from '../theme/Icon.vue'

const props = defineProps<{
  sid: string
  url?: string | null
  save: (sid: string, url: string | null) => Promise<void>
  openExternal?: (url: string) => Promise<boolean>
}>()

const editing = ref(false)
const menuOpen = ref(false)
const busy = ref(false)
const root = ref<HTMLElement | null>(null)
const trigger = ref<HTMLButtonElement | null>(null)
const input = ref<HTMLInputElement | null>(null)
const draft = ref('')
const error = ref('')
const inputId = useId()
const errorId = `${inputId}-error`

function close(restoreFocus = false): void {
  if (busy.value) return
  editing.value = false
  menuOpen.value = false
  error.value = ''
  if (restoreFocus) void nextTick(() => trigger.value?.focus())
}

function closeOutside(event: PointerEvent): void {
  if (!root.value?.contains(event.target as Node | null)) close()
}

onMounted(() => window.addEventListener('pointerdown', closeOutside))
onUnmounted(() => window.removeEventListener('pointerdown', closeOutside))

async function edit(): Promise<void> {
  draft.value = props.url ?? ''
  error.value = ''
  editing.value = true
  await nextTick()
  input.value?.focus()
}

async function save(url: string | null): Promise<void> {
  error.value = ''
  const checked = url === null ? null : geminiConversationUrl(url)
  if (url !== null && !checked) {
    error.value = t('要填 Gemini 原对话的地址，从浏览器地址栏复制。')
    return
  }
  busy.value = true
  try {
    await props.save(props.sid, checked)
    editing.value = false
    menuOpen.value = false
    void nextTick(() => trigger.value?.focus())
  } catch (err) {
    error.value = (err as Error).message
  } finally {
    busy.value = false
  }
}

async function open(): Promise<void> {
  const url = props.url && geminiConversationUrl(props.url)
  if (!url) return
  error.value = ''
  try {
    if (props.openExternal) {
      if (!await props.openExternal(url)) error.value = t('打开 Gemini 对话失败。')
    }
    else window.open(url, '_blank', 'noopener,noreferrer')
  } catch (err) {
    error.value = (err as Error).message
  }
}
</script>

<template>
  <div ref="root" class="gemini-conversation" :class="{ linked: url }" @keydown.esc.prevent.stop="close(true)">
    <template v-if="url">
      <button class="head-button" type="button" :title="t('打开 Gemini 对话')" @click="open">{{ t('Gemini 对话') }}</button>
      <button ref="trigger" class="head-button options" type="button" :aria-label="t('Gemini 对话选项')"
        :title="t('Gemini 对话选项')" :aria-expanded="menuOpen || editing" :disabled="busy"
        @click="menuOpen || editing ? close() : (menuOpen = true)">
        <Icon name="more" :size="15" />
      </button>
    </template>
    <button v-else-if="!editing" ref="trigger" class="menu-button" type="button" role="menuitem" @click="edit">
      {{ t('关联 Gemini 对话') }}
    </button>
    <div v-if="editing || menuOpen || error" :class="{ 'gemini-pop': url }">
      <form v-if="editing" @submit.prevent="save(draft)" @keydown.stop @keydown.esc.prevent="close(true)">
        <label :for="inputId">{{ t('Gemini 原对话链接') }}</label>
        <input :id="inputId" ref="input" v-model="draft" type="url" maxlength="512"
          :aria-invalid="!!error" :aria-describedby="error ? errorId : undefined"
          :disabled="busy" required />
        <div class="form-actions">
          <button class="head-button" type="submit" :disabled="busy">{{ busy ? t('保存中…') : t('保存') }}</button>
          <button class="head-button" type="button" :disabled="busy" @click="close(true)">{{ t('取消') }}</button>
        </div>
      </form>
      <template v-else-if="menuOpen">
        <button type="button" class="menu-button" :disabled="busy" @click="edit">{{ t('更改关联') }}</button>
        <button type="button" class="menu-button danger" :disabled="busy" @click="save(null)">{{ t('解除关联') }}</button>
      </template>
      <p v-if="error" :id="errorId" role="alert">{{ error }}</p>
    </div>
  </div>
</template>

<style scoped>
.linked { display: flex; gap: 4px; align-items: center; position: relative; }
.head-button {
  padding: 5px 9px;
  border: 1px solid var(--ui-line-strong);
  border-radius: var(--ui-r-s);
  background: var(--ui-surface);
  color: var(--ui-text);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}
.options { display: grid; place-items: center; padding: 5px 7px; }
.head-button:hover, .menu-button:hover { background: var(--ui-accent-soft); }
.gemini-pop {
  position: absolute;
  right: 0;
  top: calc(100% + 4px);
  z-index: 20;
  min-width: 130px;
  padding: 4px;
  border: 1px solid var(--ui-line-strong);
  border-radius: var(--ui-r);
  background: var(--ui-surface);
  box-shadow: var(--ui-shadow);
}
.menu-button {
  display: block;
  width: 100%;
  padding: 7px 10px;
  border: 0;
  border-radius: var(--ui-r-s);
  color: var(--ui-text);
  background: transparent;
  text-align: start;
  font: inherit;
  font-size: 13px;
  cursor: pointer;
}
.danger { color: var(--ui-bad); }
form { display: grid; gap: 6px; width: 216px; padding: 5px; font-size: 12px; }
input {
  width: 100%;
  min-height: 32px;
  padding: 5px 8px;
  border: 1px solid var(--ui-line-strong);
  border-radius: var(--ui-r-s);
  background: var(--ui-bg);
  color: var(--ui-text);
  font: inherit;
}
.form-actions { display: flex; gap: 6px; }
p { margin: 4px; max-width: 216px; white-space: normal; font-size: 12px; color: var(--ui-bad); }
</style>
