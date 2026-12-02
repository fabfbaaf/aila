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
- Gemini 真模型单图验收已获授权。检查时只在本机 Antigravity 的模型选择中发现 Gemini。隔离开发服务的兼容 API 配置为 `deepseek-flash`，且未配置密钥。后续复查时相应端口未运行服务。实际 Gemini 验收待有可用的兼容 API 配置。

本机 Agent 目前通过文字桥接接收 OCR。后续可按各适配器协商的 ACP 图片能力构造图片内容块，有能力时使用图文分段，其他会话继续使用 OCR。
