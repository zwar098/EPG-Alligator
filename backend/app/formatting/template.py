"""A small template language for programme fields.

    {variable}              insert a value
    {variable|f1|f2:arg}    apply filters left to right
    {a||b}                  the first of a, b that is not empty
    [optional text {var}]   dropped entirely when any variable directly inside is empty
    \\{ \\} \\[ \\] \\\\         literal characters

Example:  "[{se} · ]{sub_title}"  ->  "S02E05 · The Rains of Castamere", or just
"The Rains of Castamere" when there is no episode number.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo


class TemplateError(ValueError):
    pass


# ------------------------------------------------------------------ parsing


@dataclass
class Var:
    """One {...}. `alternatives` are tried in order: {sub_title||matchup}."""

    alternatives: list[tuple[str, list[tuple[str, str | None]]]]

    @property
    def name(self) -> str:
        return self.alternatives[0][0]


@dataclass
class Optional_:
    children: list = field(default_factory=list)


def parse(src: str) -> list:
    nodes, i = _parse(src or "", 0, None)
    return nodes


def _parse(s: str, i: int, close: str | None) -> tuple[list, int]:
    nodes: list = []
    text: list[str] = []

    def flush():
        if text:
            nodes.append("".join(text))
            text.clear()

    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            text.append(s[i + 1])
            i += 2
        elif c == "{":
            end = s.find("}", i)
            if end < 0:
                raise TemplateError("A '{' is never closed")
            flush()
            nodes.append(_parse_var(s[i + 1 : end]))
            i = end + 1
        elif c == "}":
            raise TemplateError("Unexpected '}' (use \\} for a literal brace)")
        elif c == "[":
            flush()
            children, i = _parse(s, i + 1, "]")
            nodes.append(Optional_(children))
        elif c == "]":
            if close != "]":
                raise TemplateError("Unexpected ']' (use \\] for a literal bracket)")
            flush()
            return nodes, i + 1
        else:
            text.append(c)
            i += 1
    if close:
        raise TemplateError("A '[' is never closed")
    flush()
    return nodes, i


def _parse_var(body: str) -> Var:
    alternatives = []
    for alt in body.split("||"):
        parts = [p.strip() for p in alt.split("|")]
        if not parts[0]:
            raise TemplateError("Empty variable name in {…}")
        filters = []
        for p in parts[1:]:
            name, sep, arg = p.partition(":")
            filters.append((name.strip(), arg if sep else None))
        alternatives.append((parts[0], filters))
    return Var(alternatives)


# ------------------------------------------------------------------ filters


def _fold(value: str) -> str:
    return unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")


def _pascal(v: str) -> str:
    return "".join(w.capitalize() for w in re.split(r"[^a-zA-Z0-9]+", _fold(v)) if w)


def _slug(v: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", _fold(v).lower()).strip("-")


DATE_INPUTS = ("%b %d, %Y", "%b %d %Y")  # {played}: "Oct 4, 2026" (in a badge, "Oct 4 2026")


def _date(v, arg, ctx):
    """YYYY-MM-DD string, a date as {played} writes it, or epoch -> formatted date. Anything else
    ("2001", "2015/16") as it is."""
    fmt = arg or "%b %d, %Y"
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v, ctx.tz).strftime(fmt)
    for text, form in ((str(v)[:10], "%Y-%m-%d"), *((str(v).strip(), f) for f in DATE_INPUTS)):
        try:
            return datetime.strptime(text, form).strftime(fmt)
        except ValueError:
            pass
    return str(v)


def _time(v, arg, ctx):
    if not isinstance(v, (int, float)):
        return str(v)
    dt = datetime.fromtimestamp(v, ctx.tz)
    return dt.strftime(arg) if arg else dt.strftime("%I:%M %p").lstrip("0")


def _truncate(v, arg, _ctx):
    n = int(arg or 100)
    s = str(v)
    return s if len(s) <= n else s[: max(n - 1, 0)].rstrip() + "…"


FILTERS: dict[str, Callable] = {
    "lower": lambda v, a, c: str(v).lower(),
    "upper": lambda v, a, c: str(v).upper(),
    "title": lambda v, a, c: re.sub(r"[A-Za-z]+", lambda m: m.group(0)[0].upper() + m.group(0)[1:].lower(), str(v)),
    "pascal": lambda v, a, c: _pascal(str(v)),
    "slug": lambda v, a, c: _slug(str(v)),
    "url": lambda v, a, c: quote(str(v), safe=""),
    "urlencode": lambda v, a, c: quote(str(v), safe=""),
    "pad": lambda v, a, c: str(v).zfill(int(a or 2)),
    "date": _date,
    "time": _time,
    "truncate": _truncate,
    "trim": lambda v, a, c: str(v).strip(),
    "fullteams": lambda v, a, c: c.fullteams(str(v)) if c.fullteams else v,
    "default": lambda v, a, c: v,  # handled specially (applies to empty values)
}

FILTER_HELP = {
    "lower": "lowercase", "upper": "UPPERCASE", "title": "Title Case", "pascal": "PascalCase (DetroitTigers)",
    "slug": "url-slug (detroit-tigers)", "url": "percent-encode for URLs", "pad:2": "zero-pad numbers (05)",
    "date:%b %d, %Y": "format a date", "time:%I:%M %p": "format a time (for start / stop)",
    "truncate:80": "shorten to N characters", "default:text": "use text when the value is empty",
    "fullteams": "the game's teams by their full names (“Nott'm Forest v Brighton” → “Nottingham Forest v Brighton & Hove Albion”)",
}


# ------------------------------------------------------------------ rendering


@dataclass
class RenderContext:
    tz: ZoneInfo = field(default_factory=lambda: ZoneInfo("UTC"))
    fullteams: Callable[[str], str] | None = None  # |fullteams: this listing's teams made full; None: unchanged


def _empty(v) -> bool:
    return v is None or v == "" or v is False or v == []


def _value(var: Var, values: dict, ctx: RenderContext) -> str:
    for name, filters in var.alternatives:
        v = _one_value(name, filters, values, ctx)
        if v:
            return v
    return ""


def _one_value(var_name: str, filters: list, values: dict, ctx: RenderContext) -> str:
    v = values.get(var_name)
    for name, arg in filters:
        if name == "default":
            if _empty(v):
                v = arg or ""
            continue
        if _empty(v):
            return ""
        v = FILTERS[name](v, arg, ctx)
    if _empty(v):
        return ""
    if isinstance(v, list):
        return ", ".join(str(x) for x in v)
    return str(v)


def _render(nodes: list, values: dict, ctx: RenderContext) -> tuple[str, bool]:
    """Returns (text, any_direct_variable_empty)."""
    out, missing = [], False
    for n in nodes:
        if isinstance(n, str):
            out.append(n)
        elif isinstance(n, Var):
            v = _value(n, values, ctx)
            missing = missing or v == ""
            out.append(v)
        else:
            text, inner_missing = _render(n.children, values, ctx)
            if not inner_missing:
                out.append(text)
    return "".join(out), missing


def render(template: str | list, values: dict, ctx: RenderContext | None = None) -> str:
    nodes = parse(template) if isinstance(template, str) else template
    text, _ = _render(nodes, values, ctx or RenderContext())
    return re.sub(r"[ \t]{2,}", " ", text).strip()


def validate(template: str, known_vars: set[str]) -> list[str]:
    """Problems with a template: syntax errors, unknown variables or filters."""
    try:
        nodes = parse(template)
    except TemplateError as exc:
        return [str(exc)]
    problems: list[str] = []

    def walk(ns):
        for n in ns:
            if isinstance(n, Var):
                for name, filters in n.alternatives:
                    if name not in known_vars:
                        problems.append(f"Unknown variable {{{name}}}")
                    for f, _ in filters:
                        if f not in FILTERS:
                            problems.append(f"Unknown filter |{f}")
            elif isinstance(n, Optional_):
                walk(n.children)

    walk(nodes)
    return problems
