"""每次对话单独跑 Windows UI Automation，命令只通过结构化参数传给固定脚本。"""

import asyncio
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

SCRIPT = Path(__file__).with_name("windows.ps1")
BACKGROUND_FOCUS_CHANGED = "目标应用切到了前台，后台操作已暂停。"


class DesktopUnavailable(Exception):
    pass


class WindowsDesktop:
    def __init__(self) -> None:
        self.process: asyncio.subprocess.Process | None = None
        self.lock = asyncio.Lock()
        self.disconnected = False
        self.on_pointer: Callable[[list[int] | None], None] | None = None

    async def call(self, operation: str, **args: Any) -> Any:
        async with self.lock:
            return await self._call(operation, **args)

    async def _call(self, operation: str, **args: Any) -> Any:
        if self.disconnected:
            raise DesktopUnavailable("Windows 界面助手没有返回，操作已停止。")
        if self.process is None:
            if sys.platform != "win32":
                raise DesktopUnavailable("操作电脑只支持 Windows。")
            executable = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            try:
                self.process = await asyncio.create_subprocess_exec(
                    str(executable), "-NoProfile", "-NonInteractive", "-Sta", "-Command",
                    "& ([ScriptBlock]::Create([IO.File]::ReadAllText($env:AILA_DESKTOP_SCRIPT)))",
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                    creationflags=0x08000000, limit=65 * 1024 * 1024,  # 1600 万物理像素的无损截图传给本机遮罩
                    env={**os.environ, "AILA_DESKTOP_SCRIPT": str(SCRIPT),
                         "AILA_DESKTOP_POINTER_STREAM": "1" if self.on_pointer else "0"},
                )
            except OSError as err:
                raise DesktopUnavailable("启动 Windows 界面助手失败。") from err
        process = self.process
        assert process.stdin is not None and process.stdout is not None
        try:
            async with asyncio.timeout(20):
                process.stdin.write(json.dumps({"op": operation, **args}, ensure_ascii=True).encode("ascii") + b"\n")
                await process.stdin.drain()
                while True:
                    reply = json.loads(await process.stdout.readline())
                    if not isinstance(reply, dict):
                        raise ValueError
                    if "pointer" not in reply:
                        break
                    if self.on_pointer is not None:
                        self.on_pointer(reply["pointer"])
        except asyncio.CancelledError:
            # 没读到返回的那次调用不能留给下一次，否则请求和答复会错位。
            self.disconnected = True
            await self.close()
            raise
        except (ValueError, OSError, TimeoutError) as err:
            self.disconnected = True
            await self.close()
            raise DesktopUnavailable("Windows 界面助手没有返回，操作已停止。") from err
        if not reply.get("ok"):
            if reply.get("reason") == "stopped":
                return {"stopped": True}
            if reply.get("reason") == "focused":
                raise DesktopUnavailable(BACKGROUND_FOCUS_CHANGED)
            raise DesktopUnavailable("目标窗口或控件变了，没能执行。重新查看窗口再试。")
        return reply.get("data")

    async def close(self) -> None:
        process, self.process = self.process, None
        if process is not None and process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()
