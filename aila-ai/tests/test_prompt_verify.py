"""编程 Agent 的验证要和改动相称：小改动不起服务器预览，验证手段起不来就说明，不反复换法子（真模型实测时改一行 HTML 要了 6 次许可去起服务器）"""
from app.runtime.prompt import SYSTEM_PROMPT


def test_verification_is_proportional() -> None:
    assert "验证要和改动相称" in SYSTEM_PROMPT
    assert "改了网页就用 browser_open" not in SYSTEM_PROMPT  # 以前不分大小都要开浏览器看


def test_does_not_keep_trying_to_start_tools() -> None:
    assert "不要一个个换端口、换法子去试" in SYSTEM_PROMPT
