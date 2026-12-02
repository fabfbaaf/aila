# 18 对话模型视觉输入交付记录

分支 `codex/18-vision-models` 从 `main` 的 `6bd72d0` 开出，随后合入 `2e1edf9`。

## 改动

- `aila-ai/app/vision.py` 处理文字和 `image_url` 分段，识别模型名称与设置覆盖，生成长边不超过 1568 像素的 JPEG。按时间只向模型带最近两张图，更早的图保留 `[图片：…]` 与 OCR 文字。
- `aila-ai/app/routes/chat.py` 在粘贴截图时本机识字，看图模式同时生成待发送的缩图。消息发出后才调模型。记忆检索、提取和摘要使用文字。
- `aila-ai/app/config.py`、`app/llm.py`、`app/routes/settings.py` 和 `app/locales_en4.py` 加入自动、开启、关闭三档，以及连接测试里的 8×8 随机颜色识别。
- `aila-desktop/src/main/ai.ts`、`src/main/index.ts`、`src/preload/index.ts` 和 `src/shared/chat.ts` 贯通截图预处理和发送。`src/renderer/src/shell/ChatHistoryPage.vue` 可预览和移除待发截图。`src/renderer/src/App.vue`、`src/renderer/src/chat/Conversation.ts` 在当前会话保留最近两张图片数据，本地对话历史和云同步只保留文字。重启后可以继续查 OCR 记录。
- `aila-desktop/src/renderer/src/settings/sections/ModelSection.vue`、`src/shared/settings.ts`、`src/shared/locales/en.ts` 和 `src/shared/locales/enVision.ts` 加入视觉能力设置及反馈。
- `aila-ai/tests/test_vision.py`、`tests/test_settings.py` 和 `aila-desktop/src/renderer/src/chat/Conversation.test.ts` 覆盖图片消息、缩图、历史换成 OCR、模型能力覆盖、颜色探针及桌面发送格式。用正式 OpenAI 客户端和模拟 HTTP 响应验证了从粘贴到发送的链路。
- 合入任务 15 后，截图消息保留「这段对话不记」及原消息编号。摘要跳过标记为不记的消息。`aila-ai/tests/test_memory_tools.py` 和 `aila-desktop/src/renderer/src/chat/Conversation.test.ts` 覆盖截图与隐私标记一起传输。

## 验收

- Python `pytest -q -p no:cacheprovider` 1097 通过、4 跳过。跳过的是缺少语音模型的用例。
- 桌面端 `npm.cmd run typecheck` 通过，Vitest 533 通过、1 跳过。
- 在 Windows 的隐藏 Electron 测试窗口运行实际对话页，用本机替身模拟截图预处理。验证了粘贴后能显示预览，移除后不能发送空消息，再粘贴可以发送图片和 OCR。
- Java `mvnw.cmd test` 31 通过。合入 `2e1edf9` 前后已核对服务端文件一致。

## 本机 Agent 发图

后续分支 `codex/agent-vision` 基于已经集成 16、17、18、19、21 的 `ec77b65`。这版使用用户已经登录的 Agent 来理解截图。

- `aila-ai/app/brain.py` 读取 ACP 握手的 `promptCapabilities.image`，声明支持时发图块和 OCR。续聊只发新消息，重开 ACP 会话时补最近的图。能力未声明或关闭时只发 OCR。动作为艾拉自己的工具和权限流程负责。[ACP 能力声明](https://agentclientprotocol.com/protocol/v1/initialization)
- `aila-ai/app/routes/chat.py`、`aila-ai/app/vision.py` 在粘贴时本地预处理。还未握手时先预览，用户发出后才打开 Agent 并决定是否发图。兼容 API 仍用原有设置。OCR、记忆和同步都走既有的文字处理。
- `aila-ai/tests/test_brain.py`、`aila-ai/tests/test_vision.py` 覆盖能力声明为支持、不支持和省略时的行为，以及无 API Key 时的截图预处理、两图上限和会话复用。

### 本机 Agent 验收

- Windows 上用现有登录的 Antigravity 选 `gemini-4-hydrogen`，从 `/chat/ocr` 和 `/chat` 发一张获授权的合成界面图。没有配置直接 API 的 Key，测试图 OCR 留空。Gemini 从左上角蓝色按钮读出「ORBIT 731」。
- Python 1113 通过、10 跳过（本地向量和语音模型未安装到测试工作区）。桌面端类型检查通过，Vitest 550 通过、1 跳过。Java 全部 32 项通过。
- Codex、Claude Code 的真实模型发图尚未实测。主动截取当前桌面并用图操作仍由任务 20 实现。
