# 12 命令面板结果

## 改动

- `shell/palette.ts` 和 `palette.test.ts` 加入任务、项目、预填草稿以及按命中位置和最近更新时间排序。
- `CommandPalette.vue` 延迟 200 毫秒搜任务，丢弃已过期的查询结果。选中条目后由 `ShellApp.vue` 打开任务或预填新任务弹窗。
- `main/index.ts`、`preload/index.ts` 和 `DesktopSection.vue` 接上全局快捷键。注册失败时，「设置 → 桌面」提示仍可在主窗口用 Ctrl+K。英文词条加在 `shared/locales/en2.ts`。

## 验证

- 桌面类型检查和生产构建通过，Vitest 522 项通过、1 项跳过。
- 后台浏览器验证了旧任务搜索和跳转、项目预选、`@shop` 预填以及回车只打开弹窗。隔离的 Electron 验证了快捷键回调会打开尚未启动的主窗口和面板。模拟注册失败时显示了占键提示。
- Python 1058 项通过、4 项跳过，Java 31 项通过。三个分支共用同一份 AI 和 Java 代码。Python 重跑时保留了测试进程原有的空 Git 配置值，并让回环请求直连。

## 待验证

真实 Windows 桌面上的跨应用按键和由其他程序实际占用快捷键的情况。
