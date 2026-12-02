<script setup lang="ts">
/** 用隔离的主进程取本机素材，换镜头时释放预览地址。 */
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { creationSource } from './creationSource'
import { t } from '../i18n'

const props = defineProps<{ id: string; asset: string; description: string }>()
const url = ref('')
const failed = ref(false)
let mounted = true

function release(address: string): void {
  if (address.startsWith('blob:')) URL.revokeObjectURL(address)
}

onMounted(async () => {
  try {
    const address = await creationSource.illustration(props.id, props.asset)
    if (mounted) url.value = address
    else release(address)
  } catch {
    failed.value = true
  }
})
onBeforeUnmount(() => {
  mounted = false
  release(url.value)
})
</script>

<template>
  <img v-if="url && !failed" :src="url" :alt="description" loading="lazy" @error="failed = true" />
  <small v-else-if="failed">{{ t('分镜图预览加载失败') }}</small>
</template>

<style scoped>
img { display: block; max-width: min(100%, 320px); max-height: 240px; margin-top: 8px; border-radius: 8px; }
small { color: var(--ui-muted); }
</style>
