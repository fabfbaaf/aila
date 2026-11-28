<script setup lang="ts">
/** 任务页关联 Gemini 原对话，地址保存在本机任务记录里。 */
import { nextTick, ref } from 'vue'
import { geminiConversationUrl } from '../../../shared/gemini'
import { t } from '../i18n'

const props = defineProps<{
  url?: string | null
  save: (url: string | null) => Promise<void>
  openExternal?: (url: string) => Promise<boolean>
}>()

const editing = ref(false)
const busy = ref(false)
const input = ref<HTMLInputElement | null>(null)
const draft = ref('')
const error = ref('')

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
    await props.save(checked)
    editing.value = false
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
  <div class="gemini-conversation">
    <form v-if="editing" @submit.prevent="save(draft)" @keydown.stop>
      <label for="gemini-link">{{ t('Gemini 原对话链接') }}</label>
      <input id="gemini-link" ref="input" v-model="draft" type="url" maxlength="512"
        :aria-invalid="!!error" :aria-describedby="error ? 'gemini-link-error' : undefined"
        :disabled="busy" required />
      <button type="submit" :disabled="busy">{{ busy ? t('保存中…') : t('保存') }}</button>
      <button type="button" :disabled="busy" @click="editing = false; error = ''">{{ t('取消') }}</button>
      <button v-if="url" type="button" :disabled="busy" @click="save(null)">{{ t('解除关联') }}</button>
    </form>
    <template v-else>
      <button v-if="url" type="button" @click="open">{{ t('打开 Gemini 对话') }}</button>
      <button type="button" @click="edit">{{ url ? t('更改关联') : t('关联 Gemini 对话') }}</button>
    </template>
    <p v-if="error" id="gemini-link-error" role="alert">{{ error }}</p>
  </div>
</template>

<style scoped>
.gemini-conversation { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; padding: 4px 0 12px; }
form { display: flex; flex: 1; gap: 8px; flex-wrap: wrap; align-items: center; }
input { min-width: min(100%, 16rem); flex: 1; font: inherit; }
button, input { min-height: 32px; }
p { margin: 4px 0; flex-basis: 100%; }
</style>
