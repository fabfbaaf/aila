# 任务说明

## 待做（Codex）

分三条线，线和线之间互不依赖，可以各开一个分支并行做。很多任务都会改 `shared/locales/` 的英文词条和系统提示词（`aila-ai/app/persona.py`），合并时两边都留；系统提示词只加不改，攒在一次提交里（前缀缓存）。

**长期记忆**（参考 Claude 的记忆：当场记、看得见、能撤销，过时的留历史，能翻以前的对话）

- [16 记忆留历史、定期整理](16-memory-history.md)：15 已经做完，可以开始（先看 [15 的结果](15-remember-in-chat-result.md)：记忆操作、撤销、`main/offRecord.ts` 怎么接的）
- [17 翻以前的对话](17-chat-search.md)：聊天记录建索引、`search_chats` 工具。「这段不记」时说的话在 `main/offRecord.ts` 里有编号，索引要跳过

**对话里直接操作电脑**

- [18 能看图的模型就把图给它看](18-vision-models.md)：消息带图、认出哪个模型能看图
- [19 按界面元素点（什么模型都能用）](19-computer-elements.md)：UI Automation + OCR 兜底，确认带截图、碰不得的窗口、Esc 停下；和 18 并行
- [20 看截图点（能看图的模型）](20-computer-vision.md)：**等 18 和 19 都合并后再做**

**她自己**

- [21 日和的表情、动作和口型对上她的标签](21-hiyori-motions.md)

要用真的大模型跑的（18、20 里写了），先问用户。

## 已完成

- [15 对话里当场记住、忘掉](15-remember-in-chat.md)（[结果](15-remember-in-chat-result.md)）、[22 人格评测加上多轮对话](22-persona-multiturn.md)（[结果](22-persona-multiturn-result.md)）：Claude 做的；22 的真模型前后对比还没跑
- [12 命令面板能找任务和项目](12-palette-search.md)（[结果](12-palette-search-result.md)）、[13 首次引导不挡操作](13-inline-onboarding.md)（[结果](13-inline-onboarding-result.md)）、[14 「关联 Gemini 对话」入口](14-gemini-button.md)（[结果](14-gemini-button-result.md)）：都已合并；12 的跨应用快捷键还要在真机上看

## 待验收

[06 Windows 安装包](06-installer.md)已合并，待在干净的 Windows 用户或虚拟机中安装、启动并卸载。打包命令见[桌面端 README](../../aila-desktop/README.md)，验收步骤见[真机测试计划](../real-test-plan.md)第 19 节。

## 已归档

任务 01–05、07–11 及 B（长任务）的说明和验收记录可在[归档前的仓库版本](https://github.com/fabfbaaf/aila/tree/e0d4b210e4eced9d77aeb099f54be5bb9b009758/docs/tasks)查看。当前用法见[产品使用指南](../../aila-ai/app/guide/guide.md)，尚需实机验证的流程见[真机测试计划](../real-test-plan.md)。

新任务从最新的 `main` 开自己的分支，先读仓库根目录的 [AGENTS.md](../../AGENTS.md)，交付时写明改动、测试结果和待验证项。
