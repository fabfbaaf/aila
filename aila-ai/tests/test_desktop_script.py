"""Windows 界面助手（app/desktop/windows.ps1）里的 C# 能编译过。

真的去点、去拖要动测试机的鼠标，不在这里做；这里只把脚本空跑一遍（没有输入就退出），
C# 写错了 Add-Type 会在标准错误里报编译错误。以前没有这一项，C# 改错了要到真去操作电脑时才发现。
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.desktop.windows import SCRIPT


@pytest.mark.skipif(sys.platform != "win32", reason="只在 Windows 上有")
def test_desktop_helper_compiles() -> None:
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    done = subprocess.run(
        [str(powershell), "-NoProfile", "-NonInteractive", "-Sta", "-Command",
         "& ([ScriptBlock]::Create([IO.File]::ReadAllText($env:AILA_DESKTOP_SCRIPT)))"],
        stdin=subprocess.DEVNULL, capture_output=True, timeout=120,
        env={**os.environ, "AILA_DESKTOP_SCRIPT": str(SCRIPT), "AILA_DESKTOP_POINTER_STREAM": "1"},
    )
    errors = done.stderr.decode("utf-8", "replace")
    assert done.returncode == 0 and not errors.strip(), errors
