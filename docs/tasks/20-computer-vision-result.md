# 20 看截图操作电脑

分支 `codex/20-computer-vision` 从含 18、19 的 `main` 提交 `abd8224` 开出，并接入本机 Agent 图像输入提交 `569dd8b`。

## 改动

- `aila-ai/app/desktop/images.py` 和 `app/desktop/session.py` 生成长边最多 1280 的图，保留物理像素映射和当轮的最新截图。坐标在准备确认时校验，窗口移位、目标不同、点进遮挡区或跨窗口拖动时拒绝。确认卡标出点击点或起终点，按坐标的操作每次都要确认。
- `aila-ai/app/desktop/windows.ps1` 和 `app/desktop/windows.py` 捕获指定窗口或虚拟桌面。整屏先后复核窗口范围，涂黑受保护、无法核实和含敏感输入的窗口后才发图。拖动留在同一窗口内。按 Esc 或移动鼠标沿用任务 19 的当轮停止机制。
- `aila-ai/app/tools/desktop.py`、`app/tools/__init__.py`、`app/routes/chat.py` 和 `app/persona.py` 接入 `desktop_screenshot`、`desktop_click_at`、`desktop_drag`。Windows 桌面对话开启「操作电脑」且对话端支持图像时才提供这三个工具。系统提示优先使用控件编号。整屏截图需要传 `screen`。`app/locales_en4.py` 补了进度、确认和错误提示的英文。
- `aila-ai/app/agent.py`、`app/brain.py` 和 `app/llm.py` 把工具截图与普通文本分开。优先走已登录 Agent 的 MCP 图像结果。兼容 API 也能用，把最近的截图附到该批工具结果之后。工具图像不进艾拉的对话步骤、记忆和同步记录。
- `aila-ai/tests/test_desktop_vision.py` 覆盖负坐标显示区、缩图、遮挡、工具开关、坐标确认、拖动和兼容 API 分段。

## Windows 验收

- 用户授权后，用已登录的 Antigravity 和 `gemini-4-hydrogen` 收了一张独立 WPF 测试窗口截图。Gemini 通过 `desktop_click_at` 给出了绿色测试块内的坐标，服务生成了标点确认卡。批准后 Windows 操作途中停止，测试窗口没有收到该次点击。
- 在同一个测试程序里离线复验，使用相同的截图、标点确认和 Windows 输入链路。测试窗口收到了点击并写出「CLICKED_GREEN」标记。两段分别验证了模型定位和本机送达，真模型同一轮的完整点击还待复验。
- 实机只测了单窗点击。整屏遮挡、多屏缩放和拖动由测试用例覆盖，尚未用真实多显示器或真实密码管理器窗口复验。

## 自动测试

- Python 1125 通过，4 项因缺少语音模型跳过。坐标、遮挡、模型能力和中英文词条均通过。

- 桌面类型检查通过，Vitest 550 通过、1 项默认跳过。
- Java 32 通过。
