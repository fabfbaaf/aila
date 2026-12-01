# 14 「关联 Gemini 对话」只在用得上的地方出现

## 背景

任务页每个任务的标题栏下面都有一个灰色的「关联 Gemini 对话」按钮（`GeminiConversation.vue`），绝大多数任务和 Gemini 没关系，它却占着正文最上面一行；样式也没套上主题（浏览器默认的灰按钮）。页面巡检时它是唯一一个没套主题的按钮。

相关代码：

- `aila-desktop/src/renderer/src/agent/GeminiConversation.vue`（打开、更改关联、解除，表单校验 Gemini 地址），有 `GeminiConversation.test.ts`
- 放置的地方：`agent/AgentApp.vue` 里 `<GeminiConversation v-if="current && source.linkGemini" …>`（标题栏下面）；任务标题栏右边有 `head-actions` 一组按钮，左边列表里每个任务有「改名、删除」的 `…` 菜单（`menu-pop`）
- 任务上的关联地址：`AgentSessionSummary.gemini_url`
- 文档：`docs/gemini.md`

## 要做的

1. 已经关联了的任务：标题栏 `head-actions` 里放一个和旁边按钮一样样式的「Gemini 对话」按钮，点了在浏览器里打开；更改、解除放进它的小菜单
2. 没关联的任务：不在正文里显示任何东西；「关联 Gemini 对话」放进任务的 `…` 菜单（和改名、删除一起），点了在那里弹出现在的地址输入框
3. 样式用主题里的按钮和输入框（参考同一页的 `head-actions`、`menu-pop`）
4. 更新 `docs/gemini.md` 里「点哪里」的说法；英文界面的文字跟着改

## 不要改

- 关联地址的校验规则和保存接口
- 派工网关（`app/gemini.py`）

## 验收

- 没关联的任务正文最上面没有 Gemini 的东西；`…` 菜单里能关联；关联后标题栏出现「Gemini 对话」，能打开、更改、解除
- `GeminiConversation.test.ts`、`AgentApp.test.ts` 里相关的测试跟着改好并通过
- 截图：没关联、已关联两种情况
- `AGENTS.md` 里的测试全过
