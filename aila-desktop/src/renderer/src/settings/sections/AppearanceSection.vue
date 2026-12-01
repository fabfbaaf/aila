<script setup lang="ts">
import { t, localized } from '../../i18n'
import { computed, onMounted, ref } from 'vue'
import { PERSONA_STYLES as PERSONA_STYLES_RAW, type PersonaStyle } from '../../../../shared/settings'
const PERSONA_STYLES = localized(PERSONA_STYLES_RAW)
import { bridge } from '../../platform/bridge'
import { store } from '../store'
import { builtinChoice } from '../../../../shared/model'

const api = bridge!
/** 现在是哪个：默认的日和、艾拉的原创形象，还是自己选的模型（null） */
const builtin = computed(() => builtinChoice(store.modelPath))
const fileName = computed(() => (builtin.value ? '' : store.modelPath?.split(/[\\/]/).pop() ?? ''))

// 性格：存在 AI 服务的设置里（她说话用的提示词在那边），改了从下一句话起生效
const persona = ref<{ style: PersonaStyle; call: string; catchphrase: string; profile?: string } | null>(null)
const call = ref('')
const catchphrase = ref('')
const profile = ref('')
const saved = ref('')
const personaError = ref('')

onMounted(async () => {
  const r = await api.aiSettings()
  if (r.ok && r.data?.persona) {
    persona.value = r.data.persona
    call.value = r.data.persona.call
    catchphrase.value = r.data.persona.catchphrase
    profile.value = r.data.persona.profile ?? ''
  } else if (!r.ok) {
    personaError.value = r.error ?? t('读不到她的设置')
  }
})

async function savePersona(patch: { personaStyle?: PersonaStyle; personaCall?: string; personaCatchphrase?: string; personaProfile?: string }): Promise<void> {
  personaError.value = ''
  const r = await api.aiSettingsPut(patch)
  if (!r.ok || !r.data?.persona) {
    personaError.value = r.error ?? t('没存上')
    return
  }
  persona.value = r.data.persona
  if (patch.personaProfile !== undefined) profile.value = r.data.persona.profile ?? ''
  saved.value = t('存好了，从下一句话开始。')
  window.setTimeout(() => (saved.value = ''), 2500)
}
</script>

<template>
  <h2>{{ t('形象') }}</h2>
  <p class="lead">
    {{ t('她在桌面上的样子和性格。默认是 Live2D 的日和；也可以用艾拉自己的原创 3D 形象，或者换成别的 VRM 模型（VRoid Studio 可以免费捏一个导出）、Live2D 模型（选模型文件夹里的') }} <code>.model3.json</code>{{ t('）。不想让她一直在桌面上，去「桌面」关掉「桌面上显示她」。') }}
  </p>

  <div class="card">
    <div class="row">
      <span class="label">{{ t('现在的模型') }}</span>
      <div>
        <span v-if="builtin === 'default'">{{ t('日和（Live2D 示例模型，默认）') }}</span>
        <span v-else-if="builtin === 'aila'">{{ t('艾拉自己的形象（原创 3D，随程序自带）') }}</span>
        <span v-else>{{ fileName }}</span>
        <span v-if="!builtin" class="hint">{{ store.modelPath }}</span>
      </div>
    </div>
    <div class="actions">
      <button class="btn primary" @click="api.modelChoose()">{{ t('选择模型（VRM 或 Live2D）…') }}</button>
      <button v-if="builtin !== 'default'" class="btn" @click="api.modelBuiltin('default')">{{ t('用日和（默认）') }}</button>
      <button v-if="builtin !== 'aila'" class="btn" @click="api.modelBuiltin('aila')">{{ t('用艾拉自己的形象') }}</button>
      <span class="hint">{{ t('下次启动会自动加载上次选的模型。') }}</span>
    </div>
    <p class="hint">
      {{ t('日和和 Live2D 运行库是 Live2D 公司的（插画、模型 © Live2D Inc.，按它们的许可随安装包分发，见安装目录里的 live2d/NOTICE.txt）。从源码跑时要先在') }} <code>aila-desktop</code> {{ t('里运行') }} <code>npm run setup:live2d</code>{{ t('，没装就用艾拉的形象。Live2D 模型只认 Cubism 3 以后的格式（.model3.json）；挥手、伸懒腰在 Live2D 上只有头和表情的动作。') }}
    </p>
    <p class="hint notice">This content uses sample data owned and copyrighted by Live2D Inc. The sample data are utilized in accordance with terms and conditions set by Live2D Inc. This content itself is created at the author’s sole discretion.</p>
  </div>

  <div class="card">
    <h3>{{ t('性格') }} <span class="state">{{ saved }}</span></h3>
    <p v-if="personaError" class="hint" style="color: var(--ui-bad-text)">{{ personaError }}</p>
    <template v-if="persona">
      <div class="row">
        <span class="label">{{ t('说话风格') }}</span>
        <div>
          <select
            :value="persona.style"
            style="width: 160px"
            @change="(e) => savePersona({ personaStyle: (e.target as HTMLSelectElement).value as PersonaStyle })"
          >
            <option v-for="s in PERSONA_STYLES" :key="s.id" :value="s.id">{{ s.name }}</option>
          </select>
          <span class="hint">{{ PERSONA_STYLES.find((s) => s.id === persona!.style)?.hint }}</span>
        </div>
      </div>
      <div class="row">
        <span class="label">{{ t('怎么叫你') }}</span>
        <div>
          <input v-model="call" maxlength="12" :placeholder="t('不填就叫「你」')" style="width: 160px" @change="savePersona({ personaCall: call })" />
          <span class="hint">{{ t('比如名字、外号。她会自然地用，不会每句都叫。') }}</span>
        </div>
      </div>
      <div class="row">
        <span class="label">{{ t('口头禅') }}</span>
        <div>
          <input v-model="catchphrase" maxlength="12" :placeholder="t('不填就没有')" style="width: 160px" @change="savePersona({ personaCatchphrase: catchphrase })" />
          <span class="hint">{{ t('偶尔在句尾带一句，十句里最多一两句。') }}</span>
        </div>
      </div>
      <div v-if="persona.profile !== undefined" class="row profile-row">
        <span class="label">{{ t('人设补充') }}</span>
        <div class="profile-edit">
          <textarea v-model="profile" rows="3" maxlength="600" :placeholder="t('比如：喜欢猫；怕打雷；累了会说「充电中」。不填就是她本来的样子。')" @change="savePersona({ personaProfile: profile })"></textarea>
          <span class="hint">{{ t('她的性格底子是安静、认真、有点笨拙、喜欢茶。这里写的喜好、习惯、说话方式会加在上面；安全和确认的规则不变。') }}</span>
        </div>
      </div>
      <p class="hint">{{ t('对话、日记、她给自己挑作品点子时都按这里来；编程任务里她还是认真干活的样子。') }}</p>
    </template>
  </div>

  <div class="card">
    <h3>{{ t('位置') }}</h3>
    <p class="hint" style="margin-top: 0">{{ t('按住她可以拖到屏幕上任何地方，靠近边缘会自动贴边。找不到她的时候：') }}</p>
    <div class="actions">
      <button class="btn" @click="api.resetPosition()">{{ t('让她回到右下角') }}</button>
    </div>
  </div>
</template>

<style scoped>
/* 人设补充：整行宽的输入框，提示在下面 */
.profile-row { align-items: flex-start; }
.profile-edit { display: flex; flex: 1; flex-direction: column; gap: 4px; min-width: 0; }
.profile-edit textarea {
  width: 100%;
  max-width: 520px;
  padding: 6px 8px;
  border: 1px solid var(--ui-line);
  border-radius: var(--ui-r-s);
  background: var(--ui-field);
  color: var(--ui-text);
  font: inherit;
  resize: vertical;
}
</style>
