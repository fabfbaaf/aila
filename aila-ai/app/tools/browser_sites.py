"""记住平台的网页入口，并用内置浏览器把登录页交给用户。登录状态由浏览器保存。"""

import json
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..browser import BrowserError, BrowserSession
from ..code.fix import atomic_write
from . import Tool, ToolError

X_NAMES = frozenset({"x", "twitter", "推特"})
X_HOME = "https://x.com/home"
X_LOGIN = "https://x.com/"


def _site_name(args: dict[str, Any]) -> str:
    value = args.get("name", "")
    if not isinstance(value, str) or any(not c.isprintable() for c in value):
        raise ValueError("平台名不能带控制字符，最多 64 个字符。")
    name = value.strip().casefold()
    if len(name) > 64:
        raise ValueError("平台名最多 64 个字符。")
    return name


def _site_url(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("要给平台的 HTTPS 登录地址。")
    url = value.strip()
    if len(url) > 2000 or any(c.isspace() or not c.isprintable() or c in "\\?#" for c in url):
        raise ValueError("用平台的常用登录地址，不要用带参数、验证码或临时口令的一次性链接。")
    try:
        parts = urlsplit(url)
        if parts.scheme == "https" and parts.hostname and parts.port in (None, 443) and "@" not in parts.netloc:
            return url
    except ValueError:
        pass
    raise ValueError("要给平台的 HTTPS 登录地址，网址里不能带账号和密码。")


def browser_site_tool(session: BrowserSession, path: Path) -> Tool:
    def saved_sites() -> dict[str, str]:
        try:
            items = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as err:
            raise ToolError("读不到已保存的平台入口。") from err
        if not isinstance(items, dict):
            raise ToolError("已保存的平台入口格式有误。")
        return items

    def saved_entry(args: dict[str, Any]) -> tuple[str, str]:
        url = _site_url(args.get("url"))
        name = _site_name(args) or _site_name({"name": urlsplit(url).hostname})
        return name, url

    def validate(args: dict[str, Any]) -> str | None:
        if args.keys() - {"action", "name", "url"}:
            return "平台入口只接收操作、平台名和地址，密码或验证码请在网页里输入。"
        try:
            action, name = args.get("action"), _site_name(args)
            if action == "save":
                if saved_entry(args)[0] in X_NAMES:
                    return "X 已有内置登录入口，直接用平台名 X 就可以。"
            elif action == "login" and "url" in args:
                _site_url(args["url"])
            elif action not in ("open", "login") or not name or "url" in args:
                return "要选保存、打开或登录，并给出平台名或相应的登录地址。"
        except ValueError as err:
            return str(err)
        return None

    def needs_confirm(args: dict[str, Any]) -> bool:
        # 记地址要问；直接给了一个地址让你在上面登录也要问：地址可能来自网页里的话，别把钓鱼页当成平台的登录页交给你。
        # 按平台名打开（记的时候确认过的）和内置的 X 不用问
        return args.get("action") == "save" or (args.get("action") == "login" and "url" in args)

    def detail(args: dict[str, Any]) -> str:
        if args.get("action") == "save":
            return "\n".join(saved_entry(args))
        return f"登录地址：{_site_url(args.get('url'))}\n先确认这是你要登录的那个平台，再在页面里输入账号和密码。"

    async def run(args: dict[str, Any]) -> str:
        action, name = args["action"], _site_name(args)
        if action == "save":
            name, url = saved_entry(args)
            sites = saved_sites()
            sites[name] = url
            try:
                atomic_write(path, json.dumps(sites, ensure_ascii=False, indent=2).encode("utf-8"))
            except OSError as err:
                raise ToolError("没能保存平台入口。") from err
            return f"已记住「{name}」的登录入口。以后说平台名就能打开。"

        if "url" in args:
            url = args["url"]
        elif name in X_NAMES:
            url = X_LOGIN if action == "login" else X_HOME
        else:
            url = saved_sites().get(name)
            if not url:
                raise ToolError("还没记过这个平台的入口，把它的登录地址发给我就可以。")
        try:
            url = _site_url(url)
            if action == "login":
                await session.open_for_user(url)
            else:
                return await session.open(url)
        except (ValueError, BrowserError) as err:
            raise ToolError(str(err)) from err
        return "平台页面已交给你。可在页面里登录，完成后关掉手动标签页，我就能用登录后的浏览器继续。"

    return Tool(
        "browser_site",
        "保存用户明确给出的平台入口，或从内置浏览器打开已记住的平台。X 已有入口。"
        "用户说‘登录 X’或需要登录时用 login 把页面交给用户；以后按平台名办事先用 open 复用登录状态。"
        "只有用户要求记住地址才用 save。密码和验证码由用户在网页中输入。",
        {"type": "object", "additionalProperties": False, "properties": {
            "action": {"type": "string", "enum": ["save", "open", "login"]},
            "name": {"type": "string", "description": "平台名，例如 X。保存时不填就用网址的域名。"},
            "url": {"type": "string", "description": "save 用用户提供的 HTTPS 登录地址；login 没有已保存的平台名时也可给地址。"},
        }, "required": ["action"]},
        run, lambda _: "正在处理平台入口", risk="mixed", needs_confirm=needs_confirm,
        action=lambda a: "记住这个平台的登录入口" if a.get("action") == "save" else "打开这个地址给你登录",
        detail=detail, validate=validate,
    )
