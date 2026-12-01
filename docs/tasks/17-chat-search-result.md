# 17 翻以前的对话交付记录

分支 `codex/17-chat-search` 从 `main` 的 `6bd72d0` 开始。

## 改动

- `aila-desktop/src/main/chatIndex.ts` 和 `main/index.ts` 在本机服务可用时补齐可索引的聊天编号和正文，后续只发送新增、改动和删除。索引请求失败会重试。`main/cloud/account.ts` 读取 15 提供的实时隐私判断，保留原来的历史文件和云同步格式。
- `aila-ai/app/memory/chats.py`、`memory/store.py`、`routes/chat.py` 和 `deps.py` 在单独的本机 `chat-index.sqlite3` 中复用记忆库的全文和向量检索。索引可以从桌面记录重建，损坏时聊天和既有记忆仍可用。
- `aila-ai/app/tools/chat_search.py`、`agent.py`、`persona.py` 和英文词条接入默认开启的 `search_chats`。支持关键词、语义和日期，最多返回五段原话和邻近消息，每句带日期。模型只把旧话当资料。只有命中的片段会作为工具结果发给所选模型。
- `shared/chat.ts`、`shared/steps.ts`、`Conversation.ts`、`ChatHistoryPage.vue` 和桌面英文词条给对话步骤加了原话引用。点击后清除筛选并定位到原消息。

## 验收

- 本机 FastAPI 和已登录的反重力使用独立临时数据。先索引「下周要去杭州出差」，再在没有原话的对话里问目的地和上次日期。反重力调用了 `search_chats`，回答杭州和 11 月 25 日，步骤带回了原消息编号。
- Python 覆盖增量、删除、隐私排除、关键词、语义、日期和索引不可用的回退。桌面单测覆盖增量和隐私筛选。
- 基线三套测试无失败。Python 1077 项通过、4 项缺少语音模型而跳过；桌面类型检查通过，529 项通过、1 项跳过；Java 31 项通过。
- 隔离的 Edge 加载桌面端对话页并点击「查看原话」，已验证滚动到杭州消息并将焦点移到该消息。通过替身提供历史和工具步骤，没有使用个人聊天记录。
- 15 的隐私编号在产生消息的本机保存，云端原有记录格式没有对应的跨设备标记。
