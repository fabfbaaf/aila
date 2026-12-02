# 21 日和的表情、动作和口型结果

`codex/21-hiyori-motions` 从 `main` 的 `6bd72d0` 开出。

## 改动

- `avatar/hiyoriParams.ts` 给默认日和增加表情和动作映射。开心用笑眼、上扬嘴角和脸红，难过用低眉、下弯嘴角，惊讶用抬眉和睁大眼，放松用半闭眼和轻微笑意。自然表情是回到基线。口型把五个发音强度映射到日和的嘴形和开口，压住响声的最大开度，停顿时闭合。
- `App.vue` 从 `BUNDLED_LIVE2D` 加载自带日和时启用这套映射。`Live2DAvatar.ts`、`avatar/types.ts` 和 `Behavior.ts` 传递标签。挥手使用原动作 `Hiyori_m06` 的抬手阶段，伸展使用 `Hiyori_m08`，点头、摇头、歪头、思考和鞠躬使用行为系统的姿态。VRM 和其他 Live2D 模型沿用现有映射。
- `avatar/hiyoriParams.test.ts` 覆盖表情差异、眨眼、口型的幅度和闭合、动作选取和参数姿态。

项目安装脚本校验了 18 个官方源文件。`Hiyori.model3.json` 的 `Idle` 组是 `m01`、`m02`、`m03`、`m05` 至 `m10`，`TapBody` 组是 `m04`。面部参数包括 `ParamEyeLOpen`、`ParamEyeROpen`、两眼的微笑参数、眉毛高度与形状、`ParamCheek`、`ParamMouthForm` 和 `ParamMouthOpenY`。此外还有头部与身体转角、视线、手臂、手型和服饰物理参数。原始模型和动作文件保持原样。

## 真机画面

用本机 Windows 的隔离 Electron 窗口渲染实际 Live2D 形象，通过开发入口逐个触发表情和动作，再播放 5.10 秒的离线中文语音并采样。截图画面使用近景或全身构图，语音测试为静音播放。

![日和的五个表情](21-hiyori-proof/expressions.jpg)

![日和的七个动作](21-hiyori-proof/gestures.jpg)

![日和在发声和停声后的口型](21-hiyori-proof/speech.jpg)

开心的笑眼和脸红、惊讶的睁眼、歪头和挥手比较清楚。难过和放松在近景能看出差别，桌面缩小后仍比较轻。挥手是抬手转腕，幅度来自模型现有的动作。口型在首个非零发声采样后约 56 毫秒达到 0.05，最后一个非零发声采样后约 84 毫秒闭合，开口峰值约 0.63。这里只测了一段语音，长句、语速和不同 TTS 音色的观感还需观察。

> This content uses sample data owned and copyrighted by Live2D Inc. The sample data are utilized in accordance with terms and conditions set by Live2D Inc. This content itself is created at the author’s sole discretion.

[Live2D 示例数据使用条件](https://www.live2d.com/eula/live2d-sample-model-terms_en.html)

## 自动测试

- Python `pytest -q -p no:cacheprovider` 1074 项通过、4 项因缺少语音模型跳过。
- 桌面 `npm.cmd run typecheck` 通过，`npx.cmd vitest run` 535 项通过、1 项跳过。
- Java `mvnw.cmd test` 31 项通过。
