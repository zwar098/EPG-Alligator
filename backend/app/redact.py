"""Passwords and keys written in addresses, hidden from logs, messages and shared backups."""

from __future__ import annotations

import logging
import re

HIDDEN = "***"
# user:password@ before a host, and ?password=…, &api_key=… after it.
_USERINFO = re.compile(r"(://[^/\s:@?#]*:)[^/\s@]+(?=@)")
_PARAM = re.compile(r"([?&;](?:[\w.-]*[_.-])?(?:pass(?:word|wd|code)?|pwd|(?:access|auth|api)?token|(?:api|access)?key|secret|auth|"
                    r"sig(?:nature)?)=)[^&\s'\"<>#]+", re.I)


def hide(text: str) -> str:
    """The text with the passwords and keys of any address in it replaced by ***."""
    if "://" in text:
        text = _USERINFO.sub(rf"\g<1>{HIDDEN}", text)
    return _PARAM.sub(rf"\g<1>{HIDDEN}", text) if "=" in text else text


_LEFT_OUT = re.compile(r"[:=]" + re.escape(HIDDEN) + r"(?=[@&;#]|$)")


def left_out(address: str) -> bool:
    """Whether it's an address from a file exported without its passwords."""
    return bool(_LEFT_OUT.search(address))


class _Formatter(logging.Formatter):
    """Another formatter's lines, tracebacks included, with passwords hidden."""

    def __init__(self, inner: logging.Formatter):
        super().__init__()
        self.inner = inner

    def format(self, record: logging.LogRecord) -> str:
        return hide(self.inner.format(record))


def protect_logs() -> None:
    """Hide passwords in all that's logged: by the app, and by the web server."""
    for name in ("", "uvicorn", "uvicorn.error", "uvicorn.access"):
        for handler in logging.getLogger(name).handlers:
            if not isinstance(handler.formatter, _Formatter):
                handler.setFormatter(_Formatter(handler.formatter or logging.Formatter()))
