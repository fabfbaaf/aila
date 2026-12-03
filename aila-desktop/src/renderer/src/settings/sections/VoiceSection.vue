<script setup lang="ts">
import { t, lang } from '../../i18n'
import { computed, onActivated, onUnmounted, ref, watch } from 'vue'
import { describeDownload, IDLE_DOWNLOAD, type ModelDownloadState } from '../../../../shared/models'
const describeDownloadL = (s: ModelDownloadState): string => describeDownload(s, lang.value)
import type { AiSettings, AiSettingsUpdate } from '../../../../shared/settings'
import { bridge } from '../../platform/bridge'
import Toggle from '../Toggle.vue'
import { store } from '../store'

const api = bridge!
const settings = ref<AiSettings | null>(null)
const offline = ref('')
const msg = ref<{ ok: boolean; text: string } | null>(null)
const busy = ref(false)

const engine = ref('melo')
const speaker = ref(0)
const speed = ref(1)
const wake = ref(0.25)
const silence = ref(0.4)
const language = ref<'zh' | 'auto'>('zh')
// 别处的语音服务（云端、GPT-SoVITS）：地址、密钥（只写不读，空着就是不改）、模型、音色（GPT-SoVITS 是参考音频路径）、参考音频说的话
const baseUrl = ref('')
const apiKey = ref('')
const model = ref('')
const voiceId = ref('')
const refText = ref('')
const remote = computed(() => settings.value?.voice.ttsEngines.find((e) => e.id === engine.value)?.remote ?? false)

const SAMPLE = '……你好，我是艾拉。今天也请多指教。'

async function load(): Promise<void> {
  const res = await api.aiSettings()
  if (!res.ok || !res.data) {
    offline.value = res.error ?? t('读不到设置')
    return
  }
  offline.value = ''
  fill(res.data)
}

function fill(s: AiSettings): void {
  settings.value = s
  engine.value = s.voice.ttsEngine
  speaker.value = s.voice.ttsSpeaker
  speed.value = s.voice.ttsSpeed
  wake.value = s.voice.wakeThreshold
  silence.value = s.voice.endSilence
  language.value = s.voice.asrLanguage
  baseUrl.value = s.voice.ttsBaseUrl ?? ''
  apiKey.value = ''
  model.value = s.voice.ttsModel ?? ''
  voiceId.value = s.voice.ttsVoice ?? ''
  refText.value = s.voice.ttsRefText ?? ''
}

// 云端和 GPT-SoVITS 共用地址、音色这几项（.env 里只存一套）：换到另一个服务时清空，免得把云端的音色当成参考音频；
// 换回保存着的那个时恢复
watch(engine, (now) => {
  const v = settings.value?.voice
  if (!v || !remote.value) return
  const saved = now === v.ttsEngine
  baseUrl.value = saved ? v.ttsBaseUrl ?? '' : ''
  model.value = saved ? v.ttsModel ?? '' : ''
  voiceId.value = saved ? v.ttsVoice ?? '' : ''
  refText.value = saved ? v.ttsRefText ?? '' : ''
})

/** 硅基流动的 CosyVoice2：填一个能直接用的例子（密钥还要自己填） */
function siliconflowExample(): void {
  baseUrl.value = 'https://api.siliconflow.cn/v1'
  model.value = 'FunAudioLLM/CosyVoice2-0.5B'
  voiceId.value = 'FunAudioLLM/CosyVoice2-0.5B:anna'
}

const changes = computed<AiSettingsUpdate>(() => {
  const v = settings.value?.voice
  if (!v) return {}
  const u: AiSettingsUpdate = {}
  if (engine.value !== v.ttsEngine) u.ttsEngine = engine.value
  if (speaker.value !== v.ttsSpeaker) u.ttsSpeaker = speaker.value
  if (speed.value !== v.ttsSpeed) u.ttsSpeed = speed.value
  if (wake.value !== v.wakeThreshold) u.wakeThreshold = wake.value
  if (silence.value !== v.endSilence) u.endSilence = silence.value
  if (language.value !== v.asrLanguage) u.asrLanguage = language.value
  if (baseUrl.value.trim() !== (v.ttsBaseUrl ?? '')) u.ttsBaseUrl = baseUrl.value.trim()
  if (apiKey.value.trim()) u.ttsApiKey = apiKey.value.trim()
  if (model.value.trim() !== (v.ttsModel ?? '')) u.ttsModel = model.value.trim()
  if (voiceId.value.trim() !== (v.ttsVoice ?? '')) u.ttsVoice = voiceId.value.trim()
  if (refText.value.trim() !== (v.ttsRefText ?? '')) u.ttsRefText = refText.value.trim()
  return u
})
const dirty = computed(() => Object.keys(changes.value).length > 0)

async function save(): Promise<void> {
  busy.value = true
  const res = await api.aiSettingsPut(changes.value)
  busy.value = false
  if (res.ok && res.data) {
    fill(res.data)
    msg.value = { ok: true, text: t('已保存。换了声音要等几秒重新加载') }
  } else {
    msg.value = { ok: false, text: res.error ?? t('没有保存成功') }
  }
}

/** 用现在保存的设置念一句给你听（新设置要先保存，加载好之后再试） */
async function listen(): Promise<void> {
  // 试听：用不了要告诉你为什么（模型没加载好、云端密钥不对、GPT-SoVITS 没开……），不悄悄跳过
  const res = await api.previewVoice(t(SAMPLE))
  if (!res.ok) {
    msg.value = { ok: false, text: t('试听失败：{why}', { why: res.error ?? t('语音合成还没准备好（刚换了声音的话等几秒再试）') }) }
    return
  }
  if (!res.audio) return
  try {
    const ctx = new AudioContext()
    const source = ctx.createBufferSource()
    source.buffer = await ctx.decodeAudioData(res.audio)
    source.connect(ctx.destination)
    source.onended = () => void ctx.close()
    source.start()
  } catch {
    msg.value = { ok: false, text: t('试听失败：返回的声音放不出来') }
  }
}

/** 下载语音模型（安装包不带模型）：进度从主进程推过来 */
const download = ref<ModelDownloadState>(IDLE_DOWNLOAD)
const missing = computed(() => settings.value?.voice.modelsMissing ?? [])
const importing = computed(() => !!download.value.importing)
const showDownload = computed(() => missing.value.length > 0 || (!importing.value && (download.value.running || download.value.finished || !!download.value.error)))
const percent = computed(() => (download.value.totalMb ? Math.min(100, Math.round((download.value.doneMb / download.value.totalMb) * 100)) : 0))
// 浏览器里调试（npm run dev:web）没有桌面能力：不订阅
const stopModels = bridge?.onModelsState((s) => {
  const wasRunning = download.value.running
  download.value = s
  if (wasRunning && !s.running && s.finished) void load() // 下完、服务重启好了：重新读一遍「还缺哪些」
})
onUnmounted(() => stopModels?.())

async function startDownload(): Promise<void> {
  const res = await api.modelsDownload()
  if (!res.ok) download.value = { ...IDLE_DOWNLOAD, error: res.error ?? t('没开始下载') }
}

/** 导入别处下好的模型：选文件、文件夹的弹窗在主进程，进度和下载一样推过来 */
async function importModels(kind: 'file' | 'folder'): Promise<void> {
  const res = await api.modelsImport(kind)
  if (!res.ok) download.value = { ...IDLE_DOWNLOAD, importing: true, error: res.error ?? t('没开始导入') }
}

onActivated(async () => {
  await load()
  const s = await bridge?.modelsStatus()
  if (s) download.value = s
})
</script>

<template>
  <h2>{{ t('语音') }}</h2>
  <p class="lead">
    {{ settings?.voice.ttsEngines.find((e) => e.id === settings?.voice.ttsEngine)?.remote
      ? t('她什么时候听、怎么说话。听你说话在这台电脑上处理；她的声音用的是别处的语音服务，要说的话会发过去。')
      : t('她什么时候听、怎么说话。声音和识别都在这台电脑上处理，不会上传。') }}
  </p>

  <div class="card">
    <h3>{{ t('开关') }}</h3>
    <div class="row">
      <span class="label">{{ t('语音唤醒') }}</span>
      <div>
        <Toggle :model-value="store.voice.wake" @update:model-value="(v) => api.voiceSet('wake', v)" />
        <span class="hint">{{ t('打开后麦克风一直开着，等你说「你好艾拉」。每台电脑单独决定。') }}</span>
      </div>
    </div>
    <div class="row">
      <span class="label">{{ t('出声说话') }}</span>
      <div>
        <Toggle :model-value="store.voice.speak" @update:model-value="(v) => api.voiceSet('speak', v)" />
        <span class="hint">{{ t('关掉后她只打字。登录后会跟着账号同步。') }}</span>
      </div>
    </div>
  </div>

  <div v-if="offline" class="offline">
    {{ offline }}{{ t('（声音和识别的设置要 AI 服务开着才能改）') }}
    <button class="link" @click="load">{{ t('重试') }}</button>
  </div>

  <template v-else-if="settings">
    <div v-if="showDownload" class="card">
      <h3>{{ t('语音模型') }}</h3>
      <div class="row">
        <span class="label">{{ missing.length ? t('还没下载') : t('下载') }}</span>
        <div>
          <span class="hint">
            {{ t('唤醒、听写、说话都要语音模型，约 460MB，从 sherpa-onnx 的 GitHub 发布页下载，放在这台电脑上。下载好以后 AI 服务会自动重启一次。') }}
          </span>
          <div v-if="!importing && download.running && !download.finished" class="bar"><div :style="{ width: `${percent}%` }"></div></div>
          <div v-if="!importing && describeDownloadL(download)" class="hint" :class="{ error: !!download.error }">{{ describeDownloadL(download) }}</div>
          <button v-if="missing.length && !download.running" class="btn" @click="startDownload">
            {{ download.error ? t('再试一次') : t('下载语音模型') }}
          </button>
        </div>
      </div>
    </div>

    <div class="card">
      <h3>{{ t('导入语音模型') }}</h3>
      <div class="row">
        <span class="label">{{ t('从文件导入') }}</span>
        <div>
          <span class="hint">
            {{ t('GitHub 下不动的话，可以从别处拿到上面那几个模型的压缩包（.tar.bz2）或解压好的文件夹，导进来就不用下载。别的 sherpa-onnx 语音合成模型（VITS、Kokoro、Matcha）导进来是一个新的声音，在下面「语音引擎」里选。装之前她会先试念一句，念不出来的不装。') }}
          </span>
          <div class="import-buttons">
            <button class="btn" :disabled="download.running" @click="importModels('file')">{{ t('选压缩包…') }}</button>
            <button class="btn" :disabled="download.running" @click="importModels('folder')">{{ t('选文件夹…') }}</button>
          </div>
          <div v-if="importing && describeDownloadL(download)" class="hint" :class="{ error: !!download.error }">{{ describeDownloadL(download) }}</div>
        </div>
      </div>
    </div>

    <div class="card">
      <h3>{{ t('她的声音') }}</h3>
      <div class="row">
        <span class="label">{{ t('语音引擎') }}</span>
        <div>
          <select v-model="engine">
            <option v-for="e in settings.voice.ttsEngines" :key="e.id" :value="e.id" :disabled="!e.installed">
              {{ t(e.name) }}{{ e.installed ? '' : t('（模型没下载）') }}
            </option>
          </select>
          <span v-if="remote" class="hint warn">{{ t('用别处的语音服务时，她要说的每句话都会发给这个服务去合成。') }}</span>
        </div>
      </div>
      <template v-if="remote">
        <div class="row">
          <span class="label">{{ t('地址') }}</span>
          <div>
            <input v-model="baseUrl" class="wide" :placeholder="engine === 'cloud' ? 'https://api.siliconflow.cn/v1' : 'http://127.0.0.1:9880'" />
            <span class="hint">{{ engine === 'cloud' ? t('OpenAI 兼容的接口地址，一般以 /v1 结尾。') : t('GPT-SoVITS 的 api_v2 地址（python api_v2.py 起的服务，默认 9880 端口）。') }}</span>
          </div>
        </div>
        <template v-if="engine === 'cloud'">
          <div class="row">
            <span class="label">{{ t('密钥') }}</span>
            <div>
              <input v-model="apiKey" class="wide" type="password" autocomplete="off"
                :placeholder="settings.voice.ttsApiKeySet ? t('已填，留空不改') : t('还没填')" />
            </div>
          </div>
          <div class="row">
            <span class="label">{{ t('模型') }}</span>
            <input v-model="model" class="wide" placeholder="FunAudioLLM/CosyVoice2-0.5B" />
          </div>
          <div class="row">
            <span class="label">{{ t('音色') }}</span>
            <div>
              <input v-model="voiceId" class="wide" placeholder="FunAudioLLM/CosyVoice2-0.5B:anna" />
              <span class="hint">
                {{ t('硅基流动的预置音色写成「模型:音色名」（anna、bella、claire、diana 是女声）；上传一段声音克隆以后拿到的音色编号也填在这里。') }}
                <button class="link" @click="siliconflowExample">{{ t('用硅基流动的例子填') }}</button>
              </span>
            </div>
          </div>
        </template>
        <template v-else>
          <div class="row">
            <span class="label">{{ t('参考音频') }}</span>
            <div>
              <input v-model="voiceId" class="wide" placeholder="D:\voices\aila.wav" />
              <span class="hint">{{ t('GPT-SoVITS 那台电脑上的路径。3–10 秒、说话清楚、没有背景音乐的一段，她就用这个声音说话。') }}</span>
            </div>
          </div>
          <div class="row">
            <span class="label">{{ t('参考音频说的话') }}</span>
            <input v-model="refText" class="wide" :placeholder="t('这段音频里说的原话')" />
          </div>
        </template>
      </template>
      <div v-if="engine === 'kokoro' || engine.startsWith('voice:')" class="row">
        <span class="label">{{ t('音色编号') }}</span>
        <div>
          <input v-model.number="speaker" type="number" min="0" :max="engine === 'kokoro' ? 102 : 200" style="width: 100px" />
          <span class="hint">{{ engine === 'kokoro' ? t('Kokoro 有 103 种音色，3–57 号大多是中文女声。') : t('一个模型里有好几个人的声音时才用得上，从 0 号开始。') }}</span>
        </div>
      </div>
      <div class="row">
        <span class="label">{{ t('语速') }}</span>
        <div>
          <input v-model.number="speed" type="range" min="0.7" max="1.5" step="0.05" />
          <span class="value">{{ t('{n} 倍', { n: speed.toFixed(2) }) }}</span>
        </div>
      </div>
    </div>

    <div class="card">
      <h3>{{ t('听你说话') }}</h3>
      <div class="row">
        <span class="label">{{ t('唤醒灵敏度') }}</span>
        <div>
          <input v-model.number="wake" type="range" min="0.1" max="0.5" step="0.01" />
          <span class="value">{{ wake.toFixed(2) }}</span>
          <span class="hint">{{ t('越小越容易被叫醒，也越容易误唤醒；叫了几次都没反应就往小调。') }}</span>
        </div>
      </div>
      <div class="row">
        <span class="label">{{ t('停顿多久算说完') }}</span>
        <div>
          <input v-model.number="silence" type="range" min="0.25" max="1" step="0.05" />
          <span class="value">{{ t('{n} 秒', { n: silence.toFixed(2) }) }}</span>
          <span class="hint">{{ t('太短会把一句话切断，太长她反应慢。说话习惯慢的话调大一点。') }}</span>
        </div>
      </div>
      <div class="row">
        <span class="label">{{ t('识别语种') }}</span>
        <select v-model="language">
          <option value="zh">{{ t('中文（中英混着说也能认，短句更准）') }}</option>
          <option value="auto">{{ t('自动判断（经常说别的语言时用）') }}</option>
        </select>
      </div>
    </div>

    <div class="actions">
      <button class="btn primary" :disabled="busy || !dirty" @click="save">{{ t('保存') }}</button>
      <button class="btn" @click="listen">{{ t('试听') }}</button>
      <span v-if="msg" class="msg" :class="msg.ok ? 'ok' : 'error'">{{ msg.text }}</span>
    </div>
  </template>
</template>

<style scoped>
.value {
  margin-left: 10px;
  color: var(--label);
}

.bar {
  height: 6px;
  margin: 8px 0 4px;
  border-radius: 3px;
  background: var(--line, rgba(127, 127, 127, 0.25));
  overflow: hidden;
}

.bar > div {
  height: 100%;
  background: var(--accent, #a78bfa);
  transition: width 0.3s;
}

.hint.warn {
  color: var(--warning, #d97706);
}

input.wide {
  width: min(100%, 360px);
}

.import-buttons {
  display: flex;
  gap: 8px;
  margin-top: 8px;
}

.hint.error {
  color: var(--danger, #e5484d);
}
</style>
