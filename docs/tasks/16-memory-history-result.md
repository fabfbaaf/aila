# 16 记忆留历史、定期整理

分支 `codex/16-memory-history`，基于已合入 15 的 `main`（`2e1edf9`）。

## 做了什么

- 改记忆时保留原内容、类型、过期时间和换掉的时间。艾拉在对话中或后台忘记的内容移到「以前的」。在记忆页删除会移除正文、版本和整理快照。
- 普通对话的现有回想规则只处理当前记忆。明确问及过去时，相关旧版本和归档内容单独放进 `<背景>`，带日期和历史标记。
- 桌面空闲两分钟且没有正在进行的对话时，会触发每天一次的整理，每次最多归档 20 条。在写入记忆前先保存快照，重启后能继续未完成的写入。记忆页可以查看最近一次整理的内容和原因，并一键撤销仍处于该版本的记录。
- 未配置大模型时只归档已经过期和内容完全相同的记录。真实模型可以另外建议等义去重和处理矛盾，验证通过后保留较新版本。

## 文件

- AI 服务：`aila-ai/app/memory/{maintenance,recall,store}.py`、`aila-ai/app/routes/chat.py`、`aila-ai/app/phone/gateway.py`。覆盖在 `aila-ai/tests/{test_chat,test_memory_maintenance}.py`。
- 桌面存储、同步和每日整理：`aila-desktop/src/main/index.ts`、`aila-desktop/src/main/cloud/{account,api,keeper,maintenance,memories,sync}.ts`。覆盖在 `aila-desktop/src/main/cloud/{maintenance,memories}.test.ts` 和 `aila-desktop/src/main/rememberInChat.test.ts`。
- 桌面界面和桥接：`aila-desktop/src/preload/index.ts`、`aila-desktop/src/renderer/src/settings/store.ts`、`aila-desktop/src/renderer/src/settings/sections/{MemorySection,MemoryVersions}.vue`、`aila-desktop/src/renderer/src/shell/{ChatHistoryPage.vue,palette.ts}`、`aila-desktop/src/shared/{cloud,memoryChip,locales/en15}.ts`。
- 云端：`aila-server/src/main/java/com/aila/server/sync/{SyncDtos,SyncService}.java`、`aila-server/src/main/resources/db/migration/V3__memory_history.sql`、`aila-server/src/test/java/com/aila/server/sync/MemorySyncTest.java`。

## 升级和兼容

- Flyway V3 为 `memories` 增加 `history`（旧行默认 `[]`）和可空的 `archived_at`。原有记录升级后是当前记忆，保留原 ID、正文和同步序号。本机旧 JSON 读入时按相同规则处理。升级前已经覆盖或删除的内容无法补回。
- 云端继续接收旧客户端请求。缺少新字段的更新会保留云端已有的历史和归档状态。新客户端发送版本列表及归档时间，跨设备拉取时会收到这两个字段。旧客户端仍按原界面展示记忆，升级后才能查看和筛掉归档项。
- 每条记忆保留最近 50 个旧版本。最近一次整理的快照保存在本机 `memory-maintenance.json` 中，记忆历史和归档状态随设备同步。整批撤销从原整理设备发起，撤销生效后会继续同步。

## 测试

- Python 全套 `pytest -q -p no:cacheprovider` 1086 通过，4 个因本机缺少语音模型跳过。整理、对话背景和记忆库单独验证 14 通过。全套测试进程设了本机地址免代理，并把子进程环境变量转成普通字典供 Windows Git 使用，测试临时目录放在工作树外。
- 桌面 `npm.cmd run typecheck` 通过，`npx.cmd vitest run` 536 通过，1 个按仓库默认跳过（需独立启动同步服务器）。
- 云端 `mvnw.cmd test` 32 通过。内嵌 PostgreSQL 执行 Flyway V1 到 V3，覆盖新旧请求格式、历史和归档恢复、永久删除。

- 在隔离的 Windows Electron 窗口打开实际记忆页，用合成数据和替身通信验证展开历史版本和归档列表、点击撤销后归档项回到当前记忆。

自动化验收使用假模型或剧本模型。真实模型对语义重复和矛盾的判断、两台物理设备升级后的同步尚未实测。
