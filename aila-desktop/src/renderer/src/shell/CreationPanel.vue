<script setup lang="ts">
/** 方案和分镜各自保留历史，共用审稿、生成进度和模型选择控件。 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import type { Creation, CreationAction, CreationFile, CreationKind, CreationStatus } from '../../../shared/creation'
import type { AgentEngine, ModelGroup } from '../../../shared/agent'
import { t } from '../i18n'
import ModelPicker from '../agent/ModelPicker.vue'
import { AILA, engineOf, pickLabel, stillLoading, type ModelPick } from '../agent/models'
import { createAgentSource } from '../agent/source'
import { creationSource as source } from './creationSource'

const props = defineProps<{ kind: CreationKind }>()
const agents = createAgentSource()
const items = ref<Creation[]>([])
const selected = ref('')
const goal = ref('')
const material = ref('')
const frame = ref<'landscape' | 'portrait'>('landscape')
const groups = ref<ModelGroup[]>([])
const pick = ref<ModelPick>(AILA)
const loadingModels = ref(false)
const feedback = ref('')
const busy = ref(false)
const error = ref('')
let alive = true
let poll: ReturnType<typeof setTimeout> | undefined
let modelPoll: ReturnType<typeof setTimeout> | undefined
let offReady: (() => void) | undefined

const item = computed(() => items.value.find((entry) => entry.id === selected.value))
const video = computed(() => props.kind === 'video')
const draft = computed(() => item.value?.draft)
const running = (entry: Creation): boolean => entry.status === 'drafting' || entry.status === 'exporting'
const ready = computed(() => groups.value.some((group) => group.engine === pick.value.engine && group.ready))
const files = computed<CreationFile[]>(() => video.value
  ? ['demo.mp4', 'captions.srt', 'index.html', 'storyboard.json']
  : ['proposal.docx', 'presentation.pptx'])
const statusText = (status: CreationStatus): string => ({
  drafting: t('正在写草稿…'), review: t('等你审稿'), exporting: t('正在制作文件…'),
  done: t('已导出'), error: t('待重试')
})[status]

const fileLabel = (file: CreationFile): string => ({
  'proposal.docx': t('Word 方案'), 'presentation.pptx': t('可编辑 PPT'), 'demo.mp4': t('播放 MP4'),
  'captions.srt': t('SRT 字幕'), 'index.html': t('视频工程 HTML'), 'storyboard.json': t('分镜 JSON')
})[file]

function showError(err: unknown): void {
  error.value = (err instanceof Error && err.message) || t('请求失败')
}

async function refreshModels(force = false): Promise<void> {
  if (!alive || loadingModels.value) return
  clearTimeout(modelPoll)
  loadingModels.value = true
  try {
    const result = await agents.modelGroups?.('task', force)
    if (!alive || !result) return
    groups.value = result
    if (stillLoading(result)) modelPoll = setTimeout(() => void refreshModels(), 1800)
  } catch (err) {
    if (alive) showError(err)
  } finally {
    loadingModels.value = false
  }
}

async function setup(engine: AgentEngine, action: 'install' | 'login'): Promise<void> {
  error.value = ''
  try {
    if (action === 'install') await agents.openInstall?.(engine)
    else await agents.login?.(engine)
    await refreshModels(true)
  } catch (err) {
    showError(err)
  }
}

async function refresh(): Promise<void> {
  clearTimeout(poll)
  try {
    const updated = await source.list(props.kind)
    if (alive && !busy.value) items.value = updated
  } catch (err) {
    if (alive && !busy.value) showError(err)
  } finally {
    if (alive && items.value.some(running)) poll = setTimeout(() => void refresh(), 1600)
  }
}

function select(id: string): void {
  selected.value = id
  feedback.value = ''
  error.value = ''
}

async function run(operation: () => Promise<Creation>): Promise<void> {
  busy.value = true
  error.value = ''
  try {
    const result = await operation()
    const index = items.value.findIndex((entry) => entry.id === result.id)
    if (index === -1) items.value.unshift(result)
    else items.value[index] = result
    selected.value = result.id
    feedback.value = ''
  } catch (err) {
    showError(err)
  } finally {
    busy.value = false
    if (alive && items.value.some(running)) {
      clearTimeout(poll)
      poll = setTimeout(() => void refresh(), 1500)
    }
  }
}

function start(): void {
  if (!ready.value || !goal.value.trim()) return
  void run(() => source.start({
    kind: props.kind, engine: engineOf(pick.value), model: pick.value.value,
    goal: goal.value.trim(), material: material.value.trim(), frame: frame.value
  }))
}

function action(action: CreationAction): void {
  if (!item.value) return
  const id = item.value.id
  void run(() => source.action(id, action, feedback.value.trim()))
}

async function openFile(file?: CreationFile): Promise<void> {
  if (!item.value || !source.open) return
  try {
    await source.open(item.value.id, file)
  } catch (err) {
    showError(err)
  }
}

onMounted(() => {
  void refresh()
  void refreshModels()
  offReady = agents.onServiceReady?.(() => {
    void refresh()
    void refreshModels()
  })
})
onBeforeUnmount(() => {
  alive = false
  clearTimeout(poll)
  clearTimeout(modelPoll)
  offReady?.()
})
</script>

<template>
  <section class="creation" role="tabpanel" :aria-label="video ? t('做演示视频') : t('做方案和 PPT')">
    <div class="columns">
      <aside class="sidebar">
        <button class="primary new" :aria-pressed="!selected" :disabled="busy" @click="select('')">
          {{ video ? t('新建视频') : t('新建方案') }}
        </button>
        <h3>{{ t('制作记录') }}</h3>
        <p v-if="!items.length" class="muted">{{ t('这里会保留每次制作的进度。') }}</p>
        <button v-for="entry in items" :key="entry.id" type="button" class="history"
          :class="{ current: entry.id === selected }" :aria-pressed="entry.id === selected" :disabled="busy"
          @click="select(entry.id)">
          <span>{{ entry.draft?.title ?? entry.brief.goal }}</span>
          <small>{{ statusText(entry.status) }}</small>
        </button>
      </aside>

      <div class="main">
        <p v-if="error" class="error" role="alert">{{ error }}</p>
        <form v-if="!item" class="form" @submit.prevent="start">
          <h2>{{ video ? t('做演示视频') : t('做方案和 PPT') }}</h2>
          <p class="muted">{{ video ? t('审过分镜后，导出带屏幕字幕的文字动效视频。') : t('审过方案和幻灯片大纲后，导出 Word 和可编辑的 PPT。') }}</p>
          <label>
            {{ video ? t('演示什么？') : t('要解决什么问题？') }}
            <textarea v-model="goal" required maxlength="4000" rows="4"
              :placeholder="video ? t('例如：用 30 秒演示订单审核流程。') : t('例如：给团队做一份三周的试点计划，列出验收指标。')" />
          </label>
          <label>
            {{ t('参考资料（可选）') }}
            <textarea v-model="material" maxlength="18000" rows="4" :placeholder="t('把要用的资料、数字或讲解要点贴在这里。')" />
          </label>
          <label v-if="video">
            {{ t('画面比例') }}
            <select v-model="frame">
              <option value="landscape">{{ t('横屏 16:9') }}</option>
              <option value="portrait">{{ t('竖屏 9:16') }}</option>
            </select>
          </label>
          <div class="model-field">
            <span>{{ t('选模型') }}</span>
            <ModelPicker :groups="groups" :value="pick" :loading="loadingModels" inline
              @pick="pick = $event" @refresh="refreshModels(true)" @open="refreshModels()"
              @install="setup($event, 'install')" @login="setup($event, 'login')" />
            <small v-if="!ready && groups.length" class="muted">{{ t('先选一个可用的模型。') }}</small>
          </div>
          <button type="submit" class="primary" :disabled="busy || !ready || !goal.trim()">
            {{ video ? t('写分镜') : t('写方案草稿') }}
          </button>
        </form>

        <article v-else class="detail">
          <header>
            <h2>{{ draft?.title ?? item.brief.goal }}</h2>
            <p class="muted">{{ pickLabel(groups, { engine: item.brief.engine ?? 'aila', value: item.brief.model }) }}</p>
            <p class="status" aria-live="polite">{{ statusText(item.status) }}</p>
            <p v-if="item.error" class="error" role="alert">{{ item.error }}</p>
          </header>
          <template v-if="draft && 'sections' in draft">
            <section>
              <h3>{{ t('方案草稿') }}</h3>
              <p>{{ draft.summary }}</p>
              <div v-for="(section, i) in draft.sections" :key="i" class="draft-block">
                <h4>{{ section.title }}</h4>
                <p>{{ section.text }}</p>
              </div>
            </section>
            <section>
              <h3>{{ t('PPT 大纲') }}</h3>
              <ol>
                <li v-for="(slide, i) in draft.slides" :key="i" class="draft-block">
                  <b>{{ slide.title }}</b>
                  <ul><li v-for="(point, j) in slide.bullets" :key="j">{{ point }}</li></ul>
                  <p v-if="slide.notes" class="muted">{{ slide.notes }}</p>
                </li>
              </ol>
            </section>
          </template>
          <section v-else-if="draft && 'scenes' in draft">
            <h3>{{ t('分镜') }}</h3>
            <ol>
              <li v-for="(scene, i) in draft.scenes" :key="i" class="draft-block">
                <b>{{ scene.title }}</b><small class="muted duration">{{ t('{n} 秒', { n: scene.seconds }) }}</small>
                <p>{{ scene.caption }}</p>
              </li>
            </ol>
          </section>
          <p v-if="video && item.status === 'exporting'" class="muted">{{ t('首次导出需要联网准备本地视频工具。') }}</p>
          <div v-if="running(item)" class="actions">
            <button :disabled="busy" @click="action('stop')">{{ t('停止') }}</button>
          </div>
          <div v-else-if="item.status === 'review' || item.status === 'error'" class="revision">
            <label>{{ t('修改意见（可选）') }}
              <textarea v-model="feedback" maxlength="4000" rows="3" :placeholder="t('哪些地方要改？')" />
            </label>
            <div class="actions">
              <button :disabled="busy" @click="action('revise')">{{ draft ? t('重写草稿') : t('重试生成') }}</button>
              <button v-if="draft" class="primary" :disabled="busy" @click="action('approve')">{{ t('确认并导出') }}</button>
            </div>
          </div>
          <div v-else-if="item.status === 'done'" class="actions">
            <template v-if="source.open">
              <button v-for="file in files.filter((name) => name.endsWith('.docx') || name.endsWith('.pptx') || name.endsWith('.mp4'))"
                :key="file" class="primary" @click="openFile(file)">{{ fileLabel(file) }}</button>
              <button @click="openFile()">{{ t('打开文件夹') }}</button>
            </template>
            <template v-else>
              <a v-for="file in files" :key="file" :href="source.download(item.id, file)" :download="file">{{ file }}</a>
            </template>
          </div>
        </article>
      </div>
    </div>
  </section>
</template>

<style scoped>
.creation { flex: 1; min-height: 0; overflow: auto; }
.columns { display: grid; grid-template-columns: minmax(150px, 220px) minmax(0, 1fr); min-height: 100%; }
.sidebar { border-right: 1px solid var(--ui-line); padding: 18px 12px; }
.sidebar h3 { margin: 23px 0 8px; font-size: .85em; }
.main { padding: 24px clamp(16px, 5vw, 56px); }
.form, .detail { max-width: 760px; margin: 0 auto; display: grid; gap: 17px; }
h2, h3, h4, p { margin: 0; }
p, li { overflow-wrap: anywhere; }
.detail p { white-space: pre-wrap; line-height: 1.55; }
.detail section, .revision { padding: 16px 0; border-top: 1px solid var(--ui-line); }
.detail section h3 { margin-bottom: 12px; }
.draft-block { margin: 13px 0; }
.draft-block p { margin-top: 4px; }
ol, ul { padding-left: 22px; }
.duration { margin-left: 10px; }
.status { color: var(--ui-accent); margin-top: 8px; }
.muted { color: var(--ui-muted); }
.error { color: var(--ui-danger, #ef8c8c); margin-bottom: 10px; }
label, .model-field { display: grid; gap: 6px; min-width: 0; }
.model-field { justify-items: start; }
textarea, select { font: inherit; color: inherit; width: 100%; padding: 9px 10px; box-sizing: border-box;
  background: var(--ui-panel); border: 1px solid var(--ui-line); border-radius: 8px; }
textarea { resize: vertical; line-height: 1.55; }
button, .actions a { font: inherit; color: inherit; cursor: pointer; background: var(--ui-panel); text-decoration: none;
  border: 1px solid var(--ui-line); border-radius: 8px; padding: 8px 12px; }
button:focus-visible, textarea:focus-visible, select:focus-visible, a:focus-visible { outline: 2px solid var(--ui-accent); }
button:disabled { cursor: default; opacity: .55; }
.primary { color: var(--ui-accent); border-color: var(--ui-accent); justify-self: start; }
.new { width: 100%; }
.history { display: grid; gap: 4px; text-align: left; width: 100%; margin-bottom: 5px; background: transparent; }
.history span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.history small { color: var(--ui-muted); }
.current { border-color: var(--ui-accent); }
.actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.revision .actions { margin-top: 10px; }
@media (max-width: 640px) {
  .columns { display: block; }
  .sidebar { border-right: 0; border-bottom: 1px solid var(--ui-line); max-height: 15rem; overflow: auto; }
}
</style>
