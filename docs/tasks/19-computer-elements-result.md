# 19 对话里按界面元素操作电脑

分支 `codex/19-computer-elements` 从 `main` 的 `6bd72d0` 开出，随后合入 `2e1edf9`。保留任务 15 的记忆事件和撤销，以及桌面操作的当轮停止逻辑。

## 改动

- `aila-ai/app/desktop/` 和 `aila-ai/app/tools/desktop.py` 新增「操作电脑」技能。它默认关闭，只在 Windows 桌面对话里提供六个工具。每次返回最多 80 个编号元素，优先列可见、可用的控件。UI Automation 没有给出可操作元素时，用现有本地 OCR 找文字框。
- `aila-ai/app/agent.py`、`app/tools/__init__.py`、`app/deps.py`、`app/routes/chat.py` 和 `app/phone/gateway.py` 接入确认、当轮停止和本机操作记录。每次确认由工具生成目标和窗口截图。启动应用时显示开始菜单的注册项，应用启动前没有目标窗口。用户选择「这个窗口里接下来都不用问」后，当轮对同一窗口的低风险操作可以继续，提交、保存、发送等动作仍需确认。
- `aila-ai/app/screen/ocr.py` 复用 OCR 的文字框，`app/persona.py` 追加工具说明，`app/locales_en4.py` 更新英文文案。Windows 助手复用系统自带的 PowerShell、.NET UI Automation 和 WinForms，无需额外安装 Python 的 UIA 包，原因已写入 `requirements.txt`，打包脚本包含助手文件。
- `aila-desktop/src/main/index.ts`、`src/preload/index.ts`、共享聊天类型、两处对话确认界面和技能设置页支持本地截图、窗口许可和最近 30 条操作记录。截图只进入本机待确认事件，输入文字不会写入操作记录。
- `aila-ai/tests/test_desktop_elements.py` 使用假 Windows 层覆盖元素排序、受保护窗口、确认数据、窗口许可和停止。原有 `computer_command`、`computer_task`、`browser_*` 实现未修改。

## Windows 实机

- 用真实开始菜单项启动过记事本。记事本恢复了用户原有标签，所以该窗口未读、未输入、未关闭。
- 在另建且按进程唯一匹配的 WPF 编辑器中，真实 UI Automation 识别出了编辑框，预览图片正确圈出输入区域。输入「你好」并从测试编辑器核实文字，编辑器没有保存文档。用户按下物理 Esc 后，继续写入的请求被拒绝。实机发现拦截后的请求会多记一条日志，已补停止检查，自动化测试验证只留下此前的动作。
- 用自建的「密码管理器测试」窗口验证了拒绝发生在读取控件、截图或操作之前。使用 OCR 对另一个自建编辑器做了文字读取验证。
- 在隔离的 Electron 窗口加载实际对话页，用测试编辑器的截图和模拟待确认事件验证图片显示、当前窗口许可和拒绝按钮。测试使用替身通信，点击只记录确认参数。
- 尚未在 Windows 记事本空白页复验完整链路，尚未通过 Electron 对话界面从真实模型发起确认并一路验收到写入，也未用真实密码管理器、真实账号或支付窗口测试。
- Windows 设置主程序的窗口标题无法可靠区分普通设置和账户、安全项，目前整个程序都被挡住。键盘、提交和坐标点击需要 Windows 允许目标成为前台。无法确认前台时，操作会停在该步。

## 测试

- 合入 `2e1edf9` 后，Python 全量为 1096 通过、4 跳过。跳过的用例需要下载语音模型。本次测试进程设置本机地址直连，并显式传递子进程环境，避免 Windows 丢弃 Git 测试使用的空环境变量。
- 桌面端 `npm.cmd run typecheck` 通过。`npx.cmd vitest run` 为 532 通过、1 跳过。跳过的是需要外部服务的同步端到端测试。
- 服务端 `mvnw.cmd test` 为 31 通过、0 失败。合入前后已核对服务端文件一致。
