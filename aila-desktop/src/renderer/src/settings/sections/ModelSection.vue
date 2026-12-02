<script setup lang="ts">
import { lang, t } from '../../i18n'
import { onActivated, ref, watch } from 'vue'
import { CHAT_BRAINS, type AiSettings, type AiSettingsUpdate, type ChatBrain, type VisionMode } from '../../../../shared/settings'
import type { EngineOption, LocalAgentInfo } from '../../../../shared/agent'
import { bridge } from '../../platform/bridge'
import AgendaCard from './AgendaCard.vue'

const api = bridge!
const settings = ref<AiSettings | null>(null)
const offline = ref('')

// 表单：密钥框留空表示不改
const baseUrl = ref('')
const model = ref('')
const vision = ref<VisionMode>('auto')
const coderModel = ref('')
const coderFastModel = ref('')
const coderPlanModel = ref('')
const coderReviewModel = ref('')
const apiKey = ref('')
const provider = ref<'bocha' | 'tavily' | 'none'>('bocha')
const searchKey = ref('')
const imageUrl = ref('')
const imageModel = ref('')
const imageKey = ref('')
const imageReference = ref(false)

const llmMsg = ref<{ ok: boolean; text: string } | null>(null)
const searchMsg = ref<{ ok: boolean; text: string } | null>(null)
const imageMsg = ref<{ ok: boolean; text: string } | null>(null)

// 对话的大脑：填的大模型，或者本机的 Codex / Claude Code（能用的才能选）
const brain = ref<ChatBrain>('')
const brainMsg = ref<{ ok: boolean; text: string } | null>(null)
const localAgents = ref<LocalAgentInfo[]>([])
async function loadAgents(): Promise<void> {
  const res = await api.agentLocal()
  localAgents.value = res.ok && res.data
    ? res.data.filter((a) => (CHAT_BRAINS as readonly string[]).includes(a.id))
    : []
}
// 换了界面语言：本机 Agent 不能用的原因按新语言重新取
watch(lang, () => void loadAgents())
// 选了本机 Agent 当大脑：它有哪些模型（它要先起来，几秒）
const brainModel = ref('')
const brainModels = ref<EngineOption['choices']>([])
const modelsLoading = ref(false)
async function loadBrainModels(): Promise<void> {
  if (!settings.value?.chatBrain) {
    brainModels.value = []
    return
  }
  modelsLoading.value = true
  const res = await api.aiBrainModels()
  modelsLoading.value = false
  const option = res.ok && res.data ? res.data[0] : undefined
  brainModels.value = option?.choices ?? []
  if (!brainModel.value && option) brainModel.value = option.current
  if (!res.ok) brainMsg.value = { ok: false, text: res.error ?? t('没问到它有哪些模型') }
}
async function saveBrain(): Promise<void> {
  const changedEngine = brain.value !== (settings.value?.chatBrain ?? '')
  const ok = await save(changedEngine ? { chatBrain: brain.value, chatBrainModel: '' } : { chatBrainModel: brainModel.value }, brainMsg)
  if (ok && changedEngine) {
    brainModel.value = ''
    void loadBrainModels()
  }
}
const busy = ref(false)

const MODELS = ['deepseek-flash', 'deepseek-v4-pro', 'qwen-plus', 'qwen-max', 'moonshot-v1-8k', 'glm-4-plus']

async function load(): Promise<void> {
  const res = await api.aiSettings()
  if (!res.ok || !res.data) {
    offline.value = res.error ?? t('读不到设置')
    return
  }
  offline.value = ''
  fill(res.data)
  void loadAgents()
  void loadBrainModels()
}

function fill(s: AiSettings): void {
  settings.value = s
  baseUrl.value = s.llm.baseUrl
  model.value = s.llm.model
  vision.value = s.llm.vision ?? 'auto'
  coderModel.value = s.llm.coderModel ?? ''
  coderFastModel.value = s.llm.coderFastModel ?? ''
  coderPlanModel.value = s.llm.coderPlanModel ?? ''
  coderReviewModel.value = s.llm.coderReviewModel ?? ''
  provider.value = s.search.provider
  brain.value = s.chatBrain ?? ''
  brainModel.value = s.chatBrainModel ?? ''
  apiKey.value = ''
  searchKey.value = ''
  imageUrl.value = s.image?.baseUrl ?? ''
  imageModel.value = s.image?.model ?? ''
  imageKey.value = ''
  imageReference.value = s.image?.reference ?? false
}

async function save(update: AiSettingsUpdate, msg: typeof llmMsg): Promise<boolean> {
  busy.value = true
  const res = await api.aiSettingsPut(update)
  busy.value = false
  if (!res.ok || !res.data) {
    msg.value = { ok: false, text: res.error ?? t('没有保存成功') }
    return false
  }
  fill(res.data)
  msg.value = { ok: true, text: t('已保存，马上生效') }
  return true
}

async function saveLlm(): Promise<void> {
  const update: AiSettingsUpdate = {
    llmBaseUrl: baseUrl.value.trim(),
    llmModel: model.value.trim(),
    llmVision: vision.value,
    coderModel: coderModel.value.trim(),
    coderFastModel: coderFastModel.value.trim(),
    coderPlanModel: coderPlanModel.value.trim(),
    coderReviewModel: coderReviewModel.value.trim()
  }
  if (apiKey.value.trim()) update.llmApiKey = apiKey.value.trim()
  if (await save(update, llmMsg)) await test()
}

async function clearKey(): Promise<void> {
  await save({ llmApiKey: '' }, llmMsg)
  llmMsg.value = { ok: true, text: t('密钥已清除，现在用的是内置的假模型') }
}

async function test(): Promise<void> {
  busy.value = true
  llmMsg.value = { ok: true, text: t('正在测试……') }
  const res = await api.aiSettingsTest()
  busy.value = false
  if (!res.ok || !res.data) {
    llmMsg.value = { ok: false, text: res.error ?? t('测试失败') }
    return
  }
  const result = res.data.vision === undefined ? '' : res.data.vision ? t('能看图') : t('识图测试未通过')
  llmMsg.value = { ok: res.data.ok, text: [res.data.message, result].filter(Boolean).join(' · ') }
}

async function saveSearch(): Promise<void> {
  const update: AiSettingsUpdate = { searchProvider: provider.value }
  if (searchKey.value.trim()) update.searchApiKey = searchKey.value.trim()
  await save(update, searchMsg)
}

async function saveImage(): Promise<void> {
  const update: AiSettingsUpdate = {
    imageBaseUrl: imageUrl.value.trim(), imageModel: imageModel.value.trim(), imageReference: imageReference.value
  }
  if (imageKey.value.trim()) update.imageApiKey = imageKey.value.trim()
  await save(update, imageMsg)
}

async function clearImageKey(): Promise<void> {
  await save({ imageApiKey: '' }, imageMsg)
}

onActivated(load) // 第一次显示和每次切回来都会触发（KeepAlive）
</script>

<template>
  <h2>{{ t('对话') }}</h2>
  <p class="lead">{{ t('她用哪个大模型思考、用什么搜索引擎上网。保存后立刻生效，不用重启。') }}</p>

  <div v-if="offline" class="offline">
    {{ offline }}
    <button class="link" @click="load">{{ t('重试') }}</button>
  </div>

  <template v-else-if="settings">
    <div class="card">
      <h3>{{ t('大模型') }}</h3>
      <div class="row">
        <span class="label">{{ t('服务地址') }}</span>
        <div>
          <input v-model="baseUrl" type="text" spellcheck="false" />
          <span class="hint">{{ t('兼容 OpenAI 接口的都可以：DeepSeek、通义千问、Kimi、智谱……') }}</span>
        </div>
      </div>
      <div class="row">
        <span class="label">{{ t('模型') }}</span>
        <div>
          <input v-model="model" type="text" list="aila-models" spellcheck="false" />
          <datalist id="aila-models">
            <option v-for="m in MODELS" :key="m" :value="m" />
          </datalist>
        </div>
      </div>
      <div class="row">
        <label class="label" for="aila-model-vision">{{ t('这个模型能看图') }}</label>
        <div>
          <select id="aila-model-vision" v-model="vision">
            <option value="auto">{{ t('自动（按模型名识别）') }}</option>
            <option value="on">{{ t('能看图') }}</option>
            <option value="off">{{ t('不能看图') }}</option>
          </select>
          <span class="hint">{{ t('能看图时，发送截图会把图交给上面填的模型。本机 Agent 仍只收识别的文字。') }}</span>
        </div>
      </div>
      <div class="row">
        <span class="label">{{ t('编程用的模型') }}</span>
        <div>
          <input v-model="coderModel" type="text" list="aila-models" spellcheck="false" :placeholder="t('留空 = 和上面一样')" />
          <span class="hint">{{ t('任务页和终端里的 aila 用它。写代码可以换一个更强的模型，聊天还用便宜的') }}</span>
        </div>
      </div>
      <div class="row">
        <span class="label">{{ t('查资料用的模型') }}</span>
        <div>
          <input v-model="coderFastModel" type="text" list="aila-models" spellcheck="false" :placeholder="t('留空 = 和编程用的一样')" />
          <span class="hint">{{ t('她派助手去翻代码、查问题时用。只读不改，用便宜快的就够了') }}</span>
        </div>
      </div>
      <div class="row">
        <span class="label">{{ t('出方案用的模型') }}</span>
        <div>
          <input v-model="coderPlanModel" type="text" list="aila-models" spellcheck="false" :placeholder="t('留空 = 和编程用的一样')" />
          <span class="hint">{{ t('「出方案」那一轮用：想得深一点的推理模型合适；按计划一阶段一阶段做时还用编程的模型') }}</span>
        </div>
      </div>
      <div class="row">
        <span class="label">{{ t('审查用的模型') }}</span>
        <div>
          <input v-model="coderReviewModel" type="text" list="aila-models" spellcheck="false" :placeholder="t('留空 = 和编程用的一样')" />
          <span class="hint">{{ t('/review 那一轮用：换一家模型来审，更容易看出写代码的那个看漏的地方') }}</span>
        </div>
      </div>
      <div class="row">
        <span class="label">{{ t('密钥') }}</span>
        <div>
          <input
            v-model="apiKey"
            type="password"
            autocomplete="off"
            :placeholder="settings.llm.apiKeySet ? t('已设置（不显示）。要换就填新的') : t('还没有设置——不填的话她只会几句固定回复')"
          />
          <span class="hint">
            {{ t('只保存在这台电脑的 aila-ai/.env 里，界面上不会再显示出来。') }}
            <button v-if="settings.llm.apiKeySet" class="link" @click="clearKey">{{ t('清除密钥') }}</button>
          </span>
        </div>
      </div>
      <div class="actions">
        <button class="btn primary" :disabled="busy" @click="saveLlm">{{ t('保存并测试') }}</button>
        <button class="btn" :disabled="busy" @click="test">{{ t('测试连接') }}</button>
        <span v-if="llmMsg" class="msg" role="status" :class="llmMsg.ok ? 'ok' : 'error'">{{ llmMsg.text }}</span>
      </div>
    </div>

    <div v-if="settings.chatBrain !== undefined" class="card">
      <h3>{{ t('对话的大脑') }}</h3>
      <p class="hint">{{ t('平时聊天由谁来想：上面填的大模型，或者这台电脑上的 Codex、Claude Code、Antigravity、CodeBuddy（用你自己的账号和额度）。人格、记忆、表情、语音、提醒这些工具都照旧；整理记忆、写摘要还用上面的大模型。') }}</p>
      <div class="row">
        <span class="label">{{ t('大脑') }}</span>
        <select v-model="brain">
          <option value="">{{ t('上面填的大模型') }}</option>
          <option v-for="a in localAgents" :key="a.id" :value="a.id" :disabled="!a.ready && brain !== a.id">
            {{ a.ready ? t('本机的 {name}', { name: a.title }) : t('本机的 {name}（{why}）', { name: a.title, why: a.problem }) }}
          </option>
        </select>
      </div>
      <div v-if="brain && brain === settings.chatBrain" class="row">
        <span class="label">{{ t('模型') }}</span>
        <select v-model="brainModel" :disabled="modelsLoading || !brainModels.length">
          <option v-if="!brainModels.length" value="">{{ modelsLoading ? t('正在问它有哪些模型…') : t('它的默认') }}</option>
          <option v-for="c in brainModels" :key="c.value" :value="c.value">{{ c.name }}</option>
        </select>
      </div>
      <p v-if="brain" class="hint">{{ t('本机 Agent 每说一句要几秒钟，比上面的大模型慢；语音第一句也会晚一点出来。') }}</p>
      <div class="actions">
        <button class="btn primary" :disabled="busy || (brain === (settings.chatBrain ?? '') && brainModel === (settings.chatBrainModel ?? ''))" @click="saveBrain">{{ t('保存') }}</button>
        <span v-if="brainMsg" class="msg" :class="brainMsg.ok ? 'ok' : 'error'">{{ brainMsg.text }}</span>
      </div>
    </div>

    <div class="card">
      <h3>{{ t('联网搜索') }}</h3>
      <div class="row">
        <span class="label">{{ t('搜索服务') }}</span>
        <select v-model="provider">
          <option value="bocha">{{ t('博查（国内，中文结果好）') }}</option>
          <option value="tavily">{{ t('Tavily（海外，每月 1000 次免费）') }}</option>
          <option value="none">{{ t('不用（只读你给的链接）') }}</option>
        </select>
      </div>
      <div v-if="provider !== 'none'" class="row">
        <span class="label">{{ t('密钥') }}</span>
        <input
          v-model="searchKey"
          type="password"
          autocomplete="off"
          :placeholder="settings.search.apiKeySet ? t('已设置（不显示）。要换就填新的') : t('可以不填：不填时读必应的搜索结果页，偶尔不稳')"
        />
      </div>
      <div class="actions">
        <button class="btn primary" :disabled="busy" @click="saveSearch">{{ t('保存') }}</button>
        <span v-if="searchMsg" class="msg" :class="searchMsg.ok ? 'ok' : 'error'">{{ searchMsg.text }}</span>
      </div>
    </div>

    <div v-if="settings.image" class="card">
      <h3>{{ t('分镜生图服务') }}</h3>
      <p class="hint">{{ t('填写兼容 OpenAI Images 接口的服务地址和模型。地址留空会关闭生图。') }}</p>
      <div class="row">
        <label class="label" for="aila-image-url">{{ t('服务地址') }}</label>
        <input id="aila-image-url" v-model="imageUrl" type="text" maxlength="300" spellcheck="false" placeholder="https://api.openai.com/v1" />
      </div>
      <div class="row">
        <label class="label" for="aila-image-model">{{ t('模型') }}</label>
        <input id="aila-image-model" v-model="imageModel" type="text" maxlength="100" spellcheck="false" />
      </div>
      <div class="row">
        <label class="label" for="aila-image-key">{{ t('密钥') }}</label>
        <div>
          <input id="aila-image-key" v-model="imageKey" type="password" autocomplete="off" maxlength="300"
            :placeholder="settings.image.apiKeySet ? t('已设置（不显示）。要换就填新的') : ''" />
          <button v-if="settings.image.apiKeySet" class="link" :disabled="busy" @click="clearImageKey">{{ t('清除密钥') }}</button>
        </div>
      </div>
      <div class="row">
        <label class="label" for="aila-image-reference">{{ t('用首图统一后续镜头（服务需支持参考图）') }}</label>
        <input id="aila-image-reference" v-model="imageReference" type="checkbox" />
      </div>
      <div class="actions">
        <button class="btn primary" :disabled="busy" @click="saveImage">{{ t('保存') }}</button>
        <span v-if="imageMsg" class="msg" role="status" :class="imageMsg.ok ? 'ok' : 'error'">{{ imageMsg.text }}</span>
      </div>
    </div>

    <AgendaCard />
  </template>
</template>
