<script setup lang="ts">
/** 方案和分镜各自保留历史，共用审稿、生成进度和模型选择控件。 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { MAX_VIDEO_IMAGE_BYTES, type Creation, type CreationAction, type CreationFile, type CreationKind,
  type CreationStatus, type ImageAsset, type SceneCamera, type SceneEdit, type SceneVisual, type VideoScene } from '../../../shared/creation'
import type { AgentEngine, ModelGroup } from '../../../shared/agent'
import { t } from '../i18n'
import ModelPicker from '../agent/ModelPicker.vue'
import CreationShotImage from './CreationShotImage.vue'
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
const narrated = ref(true)
const research = ref(false)
const imageAvailable = ref(false)
const illustrate = ref(false)
const styleHint = ref('')
const seconds = ref(60)
const images = ref<ImageAsset[]>([])
const uploading = ref(false)
const editing = ref(-1)
const edit = ref<SceneEdit>({ narration: '', caption: '', visual: 'title', labels: [], asset: '' })
const graphicLabels = ref('')
const visuals: Record<SceneVisual, string> = {
  title: '图文', steps: '步骤图', tiles: '文字拼块', quote: '引文'
}
const cameras: Record<SceneCamera, string> = { push: '推进', pull: '拉远', left: '向左横移', right: '向右横移', still: '固定镜头' }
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
const useImages = computed(() => narrated.value && illustrate.value && imageAvailable.value)
const draft = computed(() => item.value?.draft)
const assets = computed(() => [...(item.value?.brief.assets ?? []), ...(item.value?.generated ?? [])])
const pending = computed(() => item.value?.brief.illustrate && draft.value && 'scenes' in draft.value
  ? draft.value.scenes.filter((scene) => scene.image_prompt?.trim() && !scene.asset).length : 0)
const running = (entry: Creation): boolean => entry.status === 'drafting' || entry.status === 'exporting'
  || entry.status === 'preparing-preview' || entry.status === 'analyzing' || entry.status === 'illustrating'
const ready = computed(() => groups.value.some((group) => group.engine === pick.value.engine && group.ready))
const files = computed<CreationFile[]>(() => video.value
  ? ['demo.mp4', 'captions.srt', 'index.html', 'storyboard.json']
  : ['proposal.docx', 'presentation.pptx'])
const statusText = (status: CreationStatus): string => ({
  analyzing: t('正在分析主题和画面风格…'), illustrating: t('正在生成分镜图…'),
  drafting: t('正在写草稿…'), review: t('等你审稿'), exporting: t('正在制作文件…'),
  'preparing-preview': t('正在准备视频预览…'),
  done: t('已导出'), error: t('待重试')
})[status]
const stages = ['主题分析', '文案与分镜', '分镜生图', '配音与剪辑']
const stage = computed(() => {
  if (item.value?.status === 'done') return stages.length
  if (!item.value?.plan) return 0
  if (!draft.value) return 1
  return pending.value || item.value.status === 'illustrating' ? 2 : 3
})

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

async function refreshImageService(): Promise<void> {
  if (!video.value) return
  try {
    imageAvailable.value = (await source.imageService()).available
  } catch {
    imageAvailable.value = false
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
  editing.value = -1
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
  if (!ready.value || !goal.value.trim() || uploading.value) return
  void run(() => source.start({
    kind: props.kind, engine: engineOf(pick.value), model: pick.value.value,
    goal: goal.value.trim(), material: material.value.trim(), frame: frame.value,
    ...(video.value && narrated.value ? { narrated: true, research: research.value, target_seconds: seconds.value,
      assets: images.value, illustrate: useImages.value, style_hint: styleHint.value.trim() } : {})
  }))
}

async function addImages(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  input.value = ''
  if (uploading.value || busy.value || files.length === 0) return
  if (images.value.length + files.length > 8 || files.some((file) => file.size > MAX_VIDEO_IMAGE_BYTES)) {
    error.value = t('最多添加 8 张图片，每张不能超过 12 MB。')
    return
  }
  uploading.value = true
  error.value = ''
  try {
    for (const file of files) {
      const asset = await source.image(file.name, await file.arrayBuffer())
      if (!alive) return
      if (!images.value.some((item) => item.id === asset.id)) images.value.push(asset)
    }
  } catch (err) {
    if (alive) showError(err)
  } finally {
    uploading.value = false
  }
}

function beginEdit(index: number, scene: VideoScene): void {
  editing.value = index
  edit.value = { narration: scene.narration ?? '', caption: scene.caption, visual: scene.visual ?? 'title',
    labels: scene.labels ?? [], asset: scene.asset ?? '', image_prompt: scene.image_prompt ?? '', camera: scene.camera ?? 'push' }
  graphicLabels.value = edit.value.labels.join('\n')
}

async function saveEdit(): Promise<void> {
  if (!item.value) return
  const key = item.value.id
  const index = editing.value
  const data = { ...edit.value, labels: graphicLabels.value.split('\n').map((part) => part.trim()).filter(Boolean) }
  await run(async () => {
    const result = await source.edit(key, index, data)
    editing.value = -1
    return result
  })
}

function action(action: CreationAction): void {
  if (!item.value) return
  const id = item.value.id
  void run(() => source.action(id, action, feedback.value.trim()))
}

function makeImages(scene?: number): void {
  if (!item.value) return
  const id = item.value.id
  void run(() => source.illustrate(id, scene))
}

async function openFile(file?: CreationFile): Promise<void> {
  if (!item.value || !source.open) return
  try {
    await source.open(item.value.id, file)
  } catch (err) {
    showError(err)
  }
}

async function previewVideo(): Promise<void> {
  if (!item.value?.preview) {
    action('preview')
    return
  }
  try {
    await source.preview(item.value.id)
  } catch (err) {
    showError(err)
  }
}

onMounted(() => {
  void refresh()
  void refreshModels()
  void refreshImageService()
  window.addEventListener('focus', refreshImageService)
  offReady = agents.onServiceReady?.(() => {
    void refresh()
    void refreshModels()
    void refreshImageService()
  })
})
onBeforeUnmount(() => {
  alive = false
  clearTimeout(poll)
  clearTimeout(modelPoll)
  window.removeEventListener('focus', refreshImageService)
  offReady?.()
})
</script>

<template>
  <section class="creation" role="tabpanel" :aria-label="video ? t('做视频') : t('做方案和 PPT')">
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
          <h2>{{ video ? t('做视频') : t('做方案和 PPT') }}</h2>
          <p class="muted">{{ video ? t('用主题或讲稿生成分镜，审稿后导出视频。') : t('审过方案和幻灯片大纲后，导出 Word 和可编辑的 PPT。') }}</p>
          <label>
            {{ video ? t('想拍什么？') : t('要解决什么问题？') }}
            <textarea v-model="goal" required maxlength="4000" rows="4"
              :placeholder="video ? t('例如：用 60 秒讲沈括记录的活字印刷。') : t('例如：给团队做一份三周的试点计划，列出验收指标。')" />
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
          <label v-if="video">
            {{ t('制作方式') }}
            <select v-model="narrated">
              <option :value="true">{{ t('旁白视频') }}</option>
              <option :value="false">{{ t('纯图文视频') }}</option>
            </select>
          </label>
          <div v-if="video && narrated" class="video-options">
            <label>
              {{ t('目标时长（秒）') }}
              <input v-model.number="seconds" type="number" min="15" max="180" step="1" required />
            </label>
            <label class="check">
              <input v-model="research" type="checkbox" />
              {{ t('按主题联网查资料') }}
            </label>
            <div class="image-choice">
              <label class="check">
                <input v-model="illustrate" type="checkbox" :disabled="!imageAvailable" />
                {{ t('用 AI 生成分镜图') }}
              </label>
              <button v-if="!imageAvailable" type="button" @click="agents.openSettings()">{{ t('配置生图服务') }}</button>
            </div>
            <label v-if="illustrate && imageAvailable">
              {{ t('想要的画面风格（可选）') }}
              <input v-model="styleHint" maxlength="300" :placeholder="t('例如：水墨绘本、纪录片插画、手绘动画')" />
            </label>
            <label>
              {{ uploading ? t('正在添加图片…') : t('添加本地图片（可选）') }}
              <input type="file" accept="image/jpeg,image/png,image/webp" multiple :disabled="uploading || busy" @change="addImages" />
            </label>
            <ul v-if="images.length" class="asset-list">
              <li v-for="image in images" :key="image.id">
                <span>{{ image.name }}</span>
                <button type="button" :aria-label="t('移除素材 {name}', { name: image.name })"
                  :disabled="uploading || busy" @click="images = images.filter((asset) => asset.id !== image.id)">{{ t('移除') }}</button>
              </li>
            </ul>
          </div>
          <div class="model-field">
            <span>{{ t('选模型') }}</span>
            <ModelPicker :groups="groups" :value="pick" :loading="loadingModels" inline
              @pick="pick = $event" @refresh="refreshModels(true)" @open="refreshModels()"
              @install="setup($event, 'install')" @login="setup($event, 'login')" />
            <small v-if="!ready && groups.length" class="muted">{{ t('先选一个可用的模型。') }}</small>
          </div>
          <button type="submit" class="primary" :disabled="busy || uploading || !ready || !goal.trim()">
            {{ video ? (useImages ? t('开始分析主题') : t('写分镜')) : t('写方案草稿') }}
          </button>
        </form>

        <article v-else class="detail">
          <header>
            <h2>{{ draft?.title ?? item.brief.goal }}</h2>
            <p class="muted">{{ pickLabel(groups, { engine: item.brief.engine ?? 'aila', value: item.brief.model }) }}</p>
            <p class="status" aria-live="polite">{{ statusText(item.status) }}</p>
            <p v-if="item.error" class="error" role="alert">{{ item.error }}</p>
          </header>
          <ol v-if="item.brief.illustrate" class="stages" :aria-label="t('视频制作进度')">
            <li v-for="(name, index) in stages" :key="name" :aria-current="stage === index ? 'step' : undefined"
              :class="{ passed: stage > index }">{{ stage > index ? '✓ ' : '' }}{{ t(name) }}</li>
          </ol>
          <section v-if="item.plan" class="plan">
            <h3>{{ t('主题分析') }}</h3>
            <dl>
              <div><dt>{{ t('切入点') }}</dt><dd>{{ item.plan.angle }}</dd></div>
              <div><dt>{{ t('叙事主线') }}</dt><dd>{{ item.plan.narrative }}</dd></div>
              <div><dt>{{ t('画面风格') }}</dt><dd>{{ item.plan.look }}</dd></div>
              <div><dt>{{ t('分镜间要延续的细节') }}</dt><dd>{{ item.plan.continuity }}</dd></div>
            </dl>
          </section>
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
            <div v-if="item.references?.length" class="source-list">
              <h3>{{ t('资料来源') }}</h3>
              <ul>
                <li v-for="reference in item.references" :key="reference.url">
                  <a :href="reference.url" target="_blank" rel="noopener noreferrer">{{ reference.title || reference.url }}</a>
                </li>
              </ul>
            </div>
            <h3>{{ t('分镜') }}</h3>
            <ol>
              <li v-for="(scene, i) in draft.scenes" :key="i" class="draft-block">
                <b>{{ scene.title }}</b><small class="muted duration">
                  {{ item.brief.narrated ? t('约 {n} 秒', { n: scene.seconds }) : t('{n} 秒', { n: scene.seconds }) }}
                </small>
                <p>{{ scene.caption }}</p>
                <p v-if="scene.narration" class="muted">{{ scene.narration }}</p>
                <button v-if="item.brief.narrated && item.status === 'review' && editing !== i" type="button"
                  :disabled="busy" @click="beginEdit(i, scene)">{{ t('改这一镜') }}</button>
                <form v-if="editing === i && item.status === 'review'" class="scene-edit" @submit.prevent="saveEdit">
                  <label>{{ t('旁白') }}<textarea v-model="edit.narration" required maxlength="280" rows="3" /></label>
                  <label>{{ t('画面说明') }}<input v-model="edit.caption" required maxlength="140" /></label>
                  <label v-if="assets.length">
                    {{ t('画面素材') }}
                    <select v-model="edit.asset">
                      <option value="">{{ t(item.brief.illustrate && edit.image_prompt?.trim() ? '等生图' : '使用内置样式') }}</option>
                      <option v-for="asset in assets" :key="asset.id" :value="asset.id">{{ asset.name }}</option>
                    </select>
                  </label>
                  <label v-if="item.brief.illustrate">
                    {{ t('生图描述（可选）') }}
                    <textarea v-model="edit.image_prompt" maxlength="780" rows="3" :placeholder="t('没有图片时，留空就用内置画面')" />
                  </label>
                  <label v-if="edit.asset || item.brief.illustrate">
                    {{ t('运镜') }}
                    <select v-model="edit.camera">
                      <option v-for="(label, name) in cameras" :key="name" :value="name">{{ t(label) }}</option>
                    </select>
                  </label>
                  <template v-if="!edit.asset">
                    <label>
                      {{ t('画面样式') }}
                      <select v-model="edit.visual">
                        <option v-for="(label, name) in visuals" :key="name" :value="name">{{ t(label) }}</option>
                      </select>
                    </label>
                    <label v-if="edit.visual !== 'title'">
                      {{ t('画面元素（每行一项）') }}
                      <textarea v-model="graphicLabels" maxlength="800" rows="3" />
                    </label>
                  </template>
                  <div class="actions">
                    <button type="submit" class="primary" :disabled="busy">{{ t('保存这一镜') }}</button>
                    <button type="button" :disabled="busy" @click="editing = -1">{{ t('取消') }}</button>
                  </div>
                </form>
                <CreationShotImage v-if="scene.asset" :key="item.id + scene.asset" :id="item.id" :asset="scene.asset" :description="scene.caption" />
                <div v-if="scene.asset && scene.image_prompt && item.brief.illustrate && item.status === 'review' && editing < 0" class="shot-actions">
                  <button type="button" :disabled="busy || !imageAvailable" @click="makeImages(i)">{{ t('重做这镜图') }}</button>
                </div>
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
              <button :disabled="busy || editing >= 0" @click="action('revise')">{{ draft ? t('重写草稿') : t('重试生成') }}</button>
              <button v-if="pending" class="primary" :disabled="busy || editing >= 0 || !imageAvailable" @click="makeImages()">
                {{ t('生成剩余 {n} 张分镜图', { n: pending }) }}
              </button>
              <button v-if="pending && !imageAvailable" type="button" @click="agents.openSettings()">{{ t('配置生图服务') }}</button>
              <button v-if="draft && item.brief.narrated" :disabled="busy || editing >= 0 || pending > 0" @click="previewVideo">
                {{ item.preview ? t('播放视频预览') : t('准备视频预览') }}
              </button>
              <button v-if="draft" class="primary" :disabled="busy || editing >= 0 || pending > 0" @click="action('approve')">{{ t('确认并导出') }}</button>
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
.video-options, .scene-edit { display: grid; gap: 10px; margin: 8px 0; }
.check { display: flex; gap: 8px; align-items: center; }
.image-choice, .stages { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 14px; }
.stages { list-style: none; margin: 0; padding: 0; color: var(--ui-muted); font-size: .88em; }
.stages li { padding: 4px 8px; border-bottom: 2px solid var(--ui-line); }
.stages [aria-current], .stages .passed { color: var(--ui-accent); border-color: var(--ui-accent); }
.plan dl { margin: 0; display: grid; gap: 8px; }
.plan dl div { display: grid; grid-template-columns: minmax(7em, auto) 1fr; gap: 10px; }
.plan dt { color: var(--ui-muted); }
.plan dd { margin: 0; }
.shot-actions { margin-top: 7px; }
.asset-list { margin-block: 0; display: grid; gap: 5px; }
.asset-list li { display: flex; align-items: center; justify-content: space-between; gap: 8px; overflow-wrap: anywhere; }
.source-list { margin-bottom: 18px; }
.source-list a { color: var(--ui-accent); }
textarea, select, input:not([type=file],[type=checkbox]) { font: inherit; color: inherit; width: 100%; padding: 9px 10px; box-sizing: border-box;
  background: var(--ui-panel); border: 1px solid var(--ui-line); border-radius: 8px; }
textarea { resize: vertical; line-height: 1.55; }
button, .actions a { font: inherit; color: inherit; cursor: pointer; background: var(--ui-panel); text-decoration: none;
  border: 1px solid var(--ui-line); border-radius: 8px; padding: 8px 12px; }
button:focus-visible, textarea:focus-visible, select:focus-visible, input:focus-visible, a:focus-visible { outline: 2px solid var(--ui-accent); }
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
