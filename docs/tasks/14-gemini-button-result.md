# 14 Gemini 按钮结果

## 改动

- `AgentApp.vue` 把已关联的入口放到标题栏，把未关联的入口放到对应任务的「…」菜单。
- `GeminiConversation.vue` 使用主题样式，标题栏直接打开原对话，旁边的菜单负责更改和解除。关联表单沿用现有校验和接口。
- 更新 `docs/gemini.md`、`shared/locales/en7.ts`、`GeminiConversation.test.ts` 和 `AgentApp.test.ts`。

## 验证

- 桌面类型检查和生产构建通过，Vitest 519 项通过、1 项跳过。
- 后台浏览器用测试任务验证了关联、打开、更改和解除。交付截图为 `14-gemini-unlinked.png` 和 `14-gemini-linked.png`。
- Python 1058 项通过、4 项跳过，Java 31 项通过。三个分支共用同一份 AI 和 Java 代码。Python 重跑时保留了测试进程原有的空 Git 配置值，并让回环请求直连。

## 待验证

打开原对话使用测试替身验证调用，以真实 Gemini 登录态打开对话可在使用时检查。
