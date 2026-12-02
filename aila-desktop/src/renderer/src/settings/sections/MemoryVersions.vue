<script setup lang="ts">
// 当前和已归档的记忆共用同一个旧版本列表，最新版本在前。
import type { MemoryVersion } from '../../../../shared/cloud'
import { t, dateText } from '../../i18n'

defineProps<{ versions?: MemoryVersion[] }>()
</script>

<template>
  <details v-if="versions?.length" class="versions">
    <summary>{{ t('历史版本（{n}）', { n: versions.length }) }}</summary>
    <ul>
      <li v-for="(version, i) in [...versions].reverse()" :key="i">
        {{ version.content }}
        <span>{{ t('{date} 换掉', { date: dateText(new Date(version.replacedAt)) }) }}</span>
      </li>
    </ul>
  </details>
</template>

<style scoped>
.versions {
  margin-top: 4px;
  font-size: 12.5px;
}

.versions summary {
  cursor: pointer;
  color: var(--muted);
}

.versions ul {
  margin: 6px 0 2px;
  padding-left: 20px;
}

.versions span {
  margin-left: 6px;
  color: var(--muted);
}
</style>
