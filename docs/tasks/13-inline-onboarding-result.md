# 13 首次引导结果

## 改动

- `main/intro.ts` 和 `IntroLayer.vue` 移除开场收尾遮罩，演完后发结束事件。`main/index.ts`、`preload/index.ts` 和 `shared/intro.ts` 保存、读取收起状态，重播时重新检查。
- `AgentApp.vue` 的任务空白页显示 `OnboardingChecklist.vue`。在重进任务页、开场结束或服务就绪时检查密钥、项目和任务。完成判断在 `shell/onboarding.ts`，单测在 `onboarding.test.ts`。
- `ChatHistoryPage.vue` 在空白对话页提供去填密钥的入口。英文词条加在 `shared/locales/en11.ts`。

## 验证

- 桌面类型检查和生产构建通过，Vitest 521 项通过、1 项跳过。
- 后台浏览器验证了逐项打勾、填写密钥提示、收起后重载、重播后重现和完成后隐藏。隔离的 Electron 验证了通过真实 IPC 将收起状态写入设置并读回。
- Python 1058 项通过、4 项跳过，Java 31 项通过。三个分支共用同一份 AI 和 Java 代码。Python 重跑时保留了测试进程原有的空 Git 配置值，并让回环请求直连。

## 待验证

完整开场动画在真实桌面上的首启和重播效果。
