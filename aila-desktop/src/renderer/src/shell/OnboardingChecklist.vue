<script setup lang="ts">
/** 任务页空白处的开始清单，重进页面和开场结束时核对实际进度。 */
import { onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from 'vue'
import type { ShellRoute } from '../../../shared/shell'
import { t } from '../i18n'
import { bridge } from '../platform/bridge'
import { onboardingState } from './onboarding'

const props = defineProps<{ empty: boolean }>()
const emit = defineEmits<{ go: [route: ShellRoute]; newTask: [] }>()
const state = ref<ReturnType<typeof onboardingState> | null>(null)
const steps = [
  { id: 'model', label: '填大模型密钥', route: { page: 'settings', section: 'model' } },
  { id: 'project', label: '登记一个项目', route: { page: 'projects', tab: 'list' } },
  { id: 'task', label: '开第一个任务' }
] as const
const offs: Array<() => void> = []
let revision = 0
let activePage = true

async function dismiss(): Promise<void> {
  if (!bridge || !await bridge.introChecklistDismiss()) return
  revision++
  state.value = null
}

async function refresh(): Promise<void> {
  if (!bridge || !activePage) return
  const request = ++revision
  const saved = await bridge.introChecklistStatus()
  if (request !== revision) return
  if (!saved || saved.active || saved.dismissed) {
    state.value = null
    return
  }
  const [settings, projects, tasks] = await Promise.all([bridge.aiSettings(), bridge.codeList(), bridge.agentList('')])
  if (request !== revision) return
  state.value = onboardingState(settings.data?.llm.apiKeySet === true, projects.data?.length ?? 0, tasks.data?.length ?? 0, saved.dismissed)
  if (state.value.complete) await dismiss()
}

onMounted(() => {
  if (!bridge) return
  offs.push(
    bridge.onIntroScene((scene) => {
      if (scene.scene === 'tour') {
        revision++
        state.value = null
      } else if (scene.scene === 'end') void refresh()
    }),
    bridge.onServiceState((next) => {
      if (next.phase === 'ready' || next.phase === 'external') void refresh()
    })
  )
  void refresh()
})
onActivated(() => {
  activePage = true
  void refresh()
})
onDeactivated(() => {
  activePage = false
  revision++
})
onBeforeUnmount(() => {
  revision++
  for (const off of offs) off()
})
watch(() => props.empty, () => void refresh())
</script>

<template>
  <section v-if="empty && state?.show" class="onboarding" :aria-label="t('开始用之前')">
    <header>
      <h3>{{ t('开始用之前') }}</h3>
      <button type="button" class="skip" @click="dismiss">{{ t('先不看') }}</button>
    </header>
    <ul>
      <li v-for="step in steps" :key="step.id">
        <span v-if="state.done[step.id]" class="step done">
          <span role="img" :aria-label="t('已完成')">✓</span>{{ t(step.label) }}
        </span>
        <button v-else type="button" class="step" @click="'route' in step ? emit('go', step.route) : emit('newTask')">
          <span aria-hidden="true">○</span>{{ t(step.label) }}
        </button>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.onboarding {
  width: min(340px, calc(100% - 32px));
  margin: -24px auto 28px;
  padding: 12px 14px;
  border: 1px solid var(--ui-line);
  border-radius: var(--ui-r);
  background: var(--ui-surface);
  text-align: start;
}
header { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
h3 { margin: 0; font-size: 13px; color: var(--ui-text); }
ul { margin: 6px 0 0; padding: 0; list-style: none; }
.step, .skip {
  border: 0;
  border-radius: var(--ui-r-s);
  background: transparent;
  color: var(--ui-text);
  font: inherit;
  font-size: 13px;
}
.step { display: flex; align-items: center; gap: 8px; width: 100%; padding: 5px 6px; text-align: start; }
.step.done, .skip { color: var(--ui-muted); }
.done > span { color: var(--ui-ok); }
.skip { padding: 4px 7px; }
button { cursor: pointer; }
button:hover { background: var(--ui-accent-soft); }
button:focus-visible { outline: 2px solid var(--ui-accent); outline-offset: 1px; }
</style>
