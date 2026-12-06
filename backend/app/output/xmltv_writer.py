"""Write the merged guide as an XMLTV file (plain and gzipped)."""

from __future__ import annotations

import gzip
import shutil
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from .. import config


@dataclass
class OutChannel:
    id: str
    name: str
    icon: str | None = None
    number: str | None = None


def xmltv_time(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y%m%d%H%M%S +0000")


def _el(tag: str, text, attrs: dict | None = None) -> str:
    a = "".join(f" {k}={quoteattr(str(v))}" for k, v in (attrs or {}).items() if v is not None)
    return f"    <{tag}{a}>{escape(str(text))}</{tag}>\n"


def programme_xml(channel_id: str, start: int, stop: int, d: dict) -> str:
    """One <programme>, children in the order the XMLTV DTD requires."""
    parts = [f'  <programme start="{xmltv_time(start)}" stop="{xmltv_time(stop)}" channel={quoteattr(channel_id)}>\n']
    parts.append(_el("title", d.get("title") or "To Be Announced"))
    if d.get("sub_title"):
        parts.append(_el("sub-title", d["sub_title"]))
    if d.get("desc"):
        parts.append(_el("desc", d["desc"]))
    credits = d.get("credits") or {}
    if credits:
        parts.append("    <credits>\n")
        for role in ("director", "actor", "writer", "adapter", "producer", "composer", "editor",
                     "presenter", "commentator", "guest"):
            for name in credits.get(role, []):
                parts.append("  " + _el(role, name))
        parts.append("    </credits>\n")
    if d.get("original_air_date"):
        parts.append(_el("date", d["original_air_date"].replace("-", "")))
    elif d.get("year"):
        parts.append(_el("date", d["year"]))
    for c in d.get("categories") or []:
        parts.append(_el("category", c, {"lang": "en"}))
    for k in d.get("keywords") or []:
        parts.append(_el("keyword", k))
    if d.get("language"):
        parts.append(_el("language", d["language"]))
    if d.get("icon"):
        parts.append(f"    <icon src={quoteattr(d['icon'])} />\n")
    if d.get("country"):
        parts.append(_el("country", d["country"]))
    season, episode, part = d.get("season"), d.get("episode"), d.get("part")
    if season or episode:
        ns = f"{season - 1 if season else ''}.{episode - 1 if episode else ''}.{part - 1 if part else ''}"
        parts.append(_el("episode-num", ns, {"system": "xmltv_ns"}))
        onscreen = (f"S{season:02d}" if season else "") + (f"E{episode:02d}" if episode else "")
        parts.append(_el("episode-num", onscreen, {"system": "onscreen"}))
    elif d.get("onscreen"):
        parts.append(_el("episode-num", d["onscreen"], {"system": "onscreen"}))
    if d.get("dd_progid"):
        parts.append(_el("episode-num", d["dd_progid"], {"system": "dd_progid"}))
    if d.get("previously_shown"):
        ps = d.get("previously_shown_date")
        attr = f" start={quoteattr(ps.replace('-', ''))}" if ps else ""
        parts.append(f"    <previously-shown{attr} />\n")
    if d.get("is_premiere"):
        parts.append("    <premiere />\n")
    if d.get("is_new"):
        parts.append("    <new />\n")
    if d.get("is_live"):
        parts.append("    <live />\n")
    if d.get("rating"):
        sys_attr = f" system={quoteattr(d['rating_system'])}" if d.get("rating_system") else ""
        parts.append(f"    <rating{sys_attr}>\n      <value>{escape(d['rating'])}</value>\n    </rating>\n")
    if d.get("star_rating"):
        parts.append(f"    <star-rating>\n      <value>{escape(d['star_rating'])}</value>\n    </star-rating>\n")
    parts.append("  </programme>\n")
    return "".join(parts)


def write_xmltv(channels: list[OutChannel], programmes: Iterable[tuple[str, int, int, dict]],
                out_dir: Path | None = None) -> Path:
    """Write epg.xml and epg.xml.gz atomically. `programmes` yields (channel_id, start, stop, data)."""
    out_dir = out_dir or config.OUTPUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    final = out_dir / "epg.xml"
    tmp = out_dir / "epg.xml.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE tv SYSTEM "xmltv.dtd">\n')
        f.write(f'<tv generator-info-name="epg-alligator {config.APP_VERSION}">\n')
        for ch in channels:
            f.write(f"  <channel id={quoteattr(ch.id)}>\n")
            f.write("  " + _el("display-name", ch.name))
            if ch.number:
                f.write("  " + _el("display-name", ch.number))
            if ch.icon:
                f.write(f"    <icon src={quoteattr(ch.icon)} />\n")
            f.write("  </channel>\n")
        for channel_id, start, stop, data in programmes:
            f.write(programme_xml(channel_id, start, stop, data))
        f.write("</tv>\n")

    gz_tmp = out_dir / "epg.xml.gz.tmp"
    with open(tmp, "rb") as src, gzip.open(gz_tmp, "wb", compresslevel=6) as dst:
        shutil.copyfileobj(src, dst)
    tmp.replace(final)
    gz_tmp.replace(out_dir / "epg.xml.gz")
    return final
