"""平台入口让手动登录和后续网页操作沿用同一浏览器。"""

import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app.llm import ToolCall
from app.tools import SkillRegistry
from app.tools.browser import browse_skill


def site_call(action: str, **args: str) -> ToolCall:
    return ToolCall("site", "browser_site", json.dumps({"action": action, **args}))


@pytest.mark.anyio
async def test_x_opens_in_shared_browser_without_saving_credentials(tmp_path: Path) -> None:
    browser = AsyncMock()
    path = tmp_path / "browser-sites.json"
    box = SkillRegistry([browse_skill(browser, path)]).toolbox()
    login = site_call("login", name="X")
    assert box.confirmation(login) is None
    assert "关掉手动标签页" in await box.run(login)
    browser.open_for_user.assert_awaited_once_with("https://x.com/")

    browser.open.return_value = "X 首页"
    assert await box.run(site_call("open", name="推特")) == "X 首页"
    browser.open.assert_awaited_once_with("https://x.com/home")
    assert not path.exists()


@pytest.mark.anyio
async def test_saved_entry_survives_new_toolbox_and_respects_skill_switch(tmp_path: Path) -> None:
    browser = AsyncMock()
    path = tmp_path / "browser-sites.json"
    url = "https://example.org/login"
    registry = SkillRegistry([browse_skill(browser, path)])
    box = registry.toolbox()
    save = site_call("save", name="视频站", url=url)
    confirmation = box.confirmation(save)
    assert confirmation is not None and confirmation.detail == f"视频站\n{url}"
    assert "需要用户确认" in await box.run(save)
    assert not path.exists()
    assert "已记住" in await box.run(save, approved=True)
    assert json.loads(path.read_text(encoding="utf-8")) == {"视频站": url}

    fresh = SkillRegistry([browse_skill(browser, path)]).toolbox()
    browser.open.return_value = "视频站首页"
    assert await fresh.run(site_call("open", name="视频站")) == "视频站首页"
    browser.open.assert_awaited_once_with(url)
    await fresh.run(site_call("login", name="视频站"))
    browser.open_for_user.assert_awaited_once_with(url)
    assert "用户关掉" in await registry.toolbox({"browse": False}).run(site_call("login", name="X"))

    assert "example.org" in await box.run(site_call("save", url=url), approved=True)
    assert await fresh.run(site_call("open", name="EXAMPLE.ORG")) == "视频站首页"
    assert browser.open.await_args.args == (url,)


@pytest.mark.anyio
@pytest.mark.parametrize("url", ["https://user:secret@example.org/login", "https://example.org/login?token=123", "file:///test"])
async def test_secret_or_temporary_urls_are_not_saved_or_opened(url: str, tmp_path: Path) -> None:
    browser = AsyncMock()
    path = tmp_path / "browser-sites.json"
    box = SkillRegistry([browse_skill(browser, path)]).toolbox()
    save = site_call("save", url=url)
    assert box.confirmation(save) is None
    assert "已记住" not in await box.run(save, approved=True)
    assert not path.exists()
    await box.run(site_call("login", url=url))
    browser.open_for_user.assert_not_awaited()


@pytest.mark.anyio
async def test_login_at_a_given_address_asks_first(tmp_path: Path) -> None:
    """直接给地址让你在上面登录：地址可能来自网页里的话，先给你看地址再打开（防钓鱼页）"""
    browser = AsyncMock()
    box = SkillRegistry([browse_skill(browser, tmp_path / "browser-sites.json")]).toolbox()
    login = site_call("login", url="https://accounts.example.com/login")
    ask = box.confirmation(login)
    assert ask is not None and ask.action == "打开这个地址给你登录"
    assert "https://accounts.example.com/login" in ask.detail and "确认这是你要登录的那个平台" in ask.detail
    assert "确认" in await box.run(login)  # 没点头就不执行
    browser.open_for_user.assert_not_awaited()
    await box.run(login, approved=True)
    browser.open_for_user.assert_awaited_once_with("https://accounts.example.com/login")
