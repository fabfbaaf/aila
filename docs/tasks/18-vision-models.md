# 18 能看图的模型就把图给它看

## 背景

现在发给大模型的全是文字：对话框里贴的截图先在本机 OCR 成文字（`aila-ai/app/routes/chat.py` 的 `/chat/ocr`），看屏幕找报错也是 OCR（`app/screen/`）。图里的布局、图表、界面长什么样，模型都不知道。

对话用的大模型可以换：DeepSeek 看不了图，Gemini、GPT、Claude、Qwen-VL 这些能看。这个任务只做「模型层能带图」和「知道哪个模型能看图」，是 [20 看截图操作电脑](20-computer-vision.md) 的前提。

相关代码：`app/llm.py`（`Message = dict[str, Any]`、`OpenAICompatibleModel` 的 `stream` / `complete`）、`app/brain.py`（对话的大脑换成本机 Codex / Claude Code 时）、设置（`app/config.py`、`routes/settings.py`、桌面端「设置 → 对话」）。

## 要做的

1. **消息能带图**：用户消息的 `content` 可以是 OpenAI 格式的分段（文字 + `image_url`，图用 data URL）。`OpenAICompatibleModel` 原样发；图要先缩到长边不超过 1568、转 JPEG 压一下。会话历史里旧的图只留最近 2 张，其余换成「[图片：…OCR 的文字…]」，免得上下文爆掉
2. **能不能看图**：
   - 内置一张表：按模型名认（`gemini-*`、`gpt-4o*` / `gpt-4.1*` / `gpt-5*`、`claude-*`、`qwen*-vl*`、`glm-4v*`……能看；`deepseek-*` 不能），写成纯函数
   - 设置里加「这个模型能看图」三档：自动（按表）/ 能 / 不能，覆盖表的判断
   - 「设置 → 对话」测试连接时，对能看图的模型顺便发一张 8×8 的小图问颜色，答对了显示「能看图」
3. **贴截图**：对话框贴图时，模型能看图就把图本身发过去（OCR 文字也附上，方便检索和记忆）；不能看图照旧只发 OCR 文字
4. 本机 Agent 当对话大脑（`brain.py`）时先不带图，照旧走 OCR，在分支说明里写一句以后怎么接

## 不要改

- 编程 Agent 的模型调用（`app/runtime/`）
- 看屏幕找报错的隐私规则（`screen/capture.py` 只截白名单里的程序）

## 验收

- Python：带图消息的拼装、缩图、旧图换成文字、能不能看图的判断（含设置覆盖）
- 用假模型的测试不连网；真模型（Gemini）贴一张界面截图问「左上角是什么按钮」能答对——**跑真模型前先问用户**
- `AGENTS.md` 里的测试全过

和 [19](19-computer-elements.md) 可以并行。
