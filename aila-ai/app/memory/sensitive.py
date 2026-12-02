"""不进记忆的内容：证件号、银行卡号、手机号、验证码、密码和密钥。

由代码判断，不靠提示词：后台整理记忆（extract.py）和对话里的 remember 工具（tools/memory.py）都先过这一道。
宁可错拦（比如「用户在学密码学」也不记），不能漏：这些东西一旦进了记忆，就会跟着同步到云端、出现在每次对话里。
"""

import re

# 按顺序判断：18 位身份证号也像银行卡号，先认成证件号
RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("证件号", re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)|身份证|护照号|社保号")),
    ("密钥", re.compile(r"(?<![A-Za-z0-9])(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}"
                       r"|密钥|私钥|api[ _-]?key|access[ _-]?key", re.IGNORECASE)),
    ("银行卡号", re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)|银行卡|信用卡|卡号|cvv", re.IGNORECASE)),
    ("手机号", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")),
    ("验证码", re.compile(r"验证码|校验码|动态码|动态口令|\botp\b", re.IGNORECASE)),
    ("密码", re.compile(r"密码|口令|password|passwd|\bpin\b", re.IGNORECASE)),
    ("一长串数字", re.compile(r"\d{11,}")),
)


# 合成一条：只要知道「有没有」的地方（对话摘要、主动分享）用它
SENSITIVE = re.compile("|".join(f"(?:{p.pattern})" for _, p in RULES), re.IGNORECASE)


def sensitive_reason(text: str) -> str | None:
    """像是不该记的东西就返回是哪一类（「银行卡号」），不像返回 None"""
    for name, pattern in RULES:
        if pattern.search(text):
            return name
    return None
