<p align="center"><img src="aila-desktop/build/logo.png" width="128" alt="艾拉"></p>

# 艾拉 · AI 桌面工作台

艾拉把编程助手、桌面伙伴和创作工具放在同一个应用里。你可以在任务页让她改代码、跑测试、安排多个 Agent 分工，也可以在桌面和她聊天、查资料、填表或做方案。

> Aila is an open-source Windows desktop companion and coding workspace with local Agent support, voice, memory and desktop automation.

## 下载艾拉

**[直接下载艾拉 1.0.0 · Windows x64](https://github.com/fabfbaaf/aila/releases/download/v1.0.0/Setup.1.0.0.exe)**

安装包约 428 MB，内置 AI 服务、Live2D 日和和 MeloTTS 语音合成。安装时无需先装 Python 或 Node.js。已安装的版本可以在「设置 → 运行状态 → 检查更新」查看新版。 [发布说明和历史版本](https://github.com/fabfbaaf/aila/releases)

## 功能介绍

| 功能 | 能做什么 |
| --- | --- |
| 编程工作台 | 读代码、改文件、跑命令和测试。任务页和终端共用记录，支持长任务按阶段继续、独立 Git 分支、后台开发服务器和交付验收。 |
| 多 Agent 协作 | 用自己的账号接入本机 Codex、Claude Code、Antigravity 等工具。给前端、后端或审查选不同模型，子任务的进度和结果回到主任务，还能在合并前联合测试。 |
| 项目和资料 | 用代码星图看模块、文件和调用链。按意思搜代码和资料，能导入 PDF、Word、Excel、PPT 和网页，回答时带来源。 |
| 桌面伙伴 | 支持 Live2D、VRM、流式聊天、语音和长期记忆。能记住说过的偏好，也能按你设的规则分享官方模型更新。 |
| 网页和电脑操作 | 在内置浏览器里查资料、操作网页。Windows 上能按控件批量填表并读回核对，截图点击和拖动由你确认。独立紫色指针标出正在操作的位置。 |
| 做方案和视频 | 从材料生成方案、可编辑 PPT 或分镜，能参考导入的 PPT 样例，审稿后导出 Word、PPTX 或 MP4。 |
| 定时与扩展 | 能定时跑任务，可接 MCP 工具、扩展包、日历和只读邮件。同一局域网下，手机浏览器能聊天、看进度和审批普通操作。 |

## 第一次怎么用

1. **安装并打开艾拉。** 下载上述 `.exe`，双击安装，完成后在开始菜单打开「艾拉」。在主窗口进入设置。
2. **接一个模型。** 用自己的 API 时进「设置 → 对话 → 大模型」，填接口地址、模型名和密钥，再测试连接。用已有的 Codex、Claude Code 或反重力账号时，进「设置 → 编程 → 本机 Agent」，检测已安装的工具，按厂商的提示登录，再点「重新检查」。
3. **开第一条编程任务。** 在「项目」里登记一个文件夹，再到「任务 → 新任务」选项目和模型。可以先用只读模式，让艾拉找出代码入口和测试命令。需要改代码时，可选择「先问再改」和「在新分支上做」，完成后打开交付卡看改动与测试。
4. **想聊天或用语音。** 打开「对话」，也可按 `Alt+Shift+A` 叫出桌面上的艾拉。要用唤醒词和本地识别，到「设置 → 语音」下载识别和唤醒模型。

### 常用入口

- 拖文件给艾拉，或者到「资料」导入文件。做方案、PPT 和视频时进「作品」。
- 要操作 Windows 程序，到「设置 → 技能和扩展」开启「操作电脑」。
- 要在手机上用，到「设置 → 手机」开启局域网连接，用手机浏览器打开艾拉给出的地址并配对。通过 Gemini 给本机派工见 [Gemini 接入说明](docs/gemini.md)。
- 更多操作、权限与快捷键见 [完整使用指南](aila-ai/app/guide/guide.md)。

## 开发和部署

| 目录 | 负责什么 |
| --- | --- |
| [`aila-desktop`](aila-desktop/README.md) | Electron + Vue 3 + Three.js 桌面端。说明里有源码启动、Windows 打包和形象配置。 |
| [`aila-ai`](aila-ai/README.md) | Python + FastAPI 本机服务。包含编程运行时、终端版 `aila`、模型、记忆和工具。 |
| [`aila-server`](aila-server/README.md) | 可选的 Java 21 + Spring Boot + PostgreSQL 后端，负责账号和同步。 |

- 代码约定、权限和测试命令见 [AGENTS.md](AGENTS.md)。真机验收流程见 [真实测试计划](docs/real-test-plan.md)。
- 编写技能和 MCP 扩展见 [扩展包开发说明](docs/extensions.md)。部署多设备同步见 [云端部署说明](deploy/server/README.md)。

## 许可证

项目使用 [GPL-3.0](LICENSE)。艾拉原创 VRM 随项目分发。Live2D Cubism Core、日和和各语音、向量及手势模型按各自许可使用，来源见 [桌面端说明](aila-desktop/README.md)。
