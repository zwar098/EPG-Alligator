"""game-thumbs artwork URLs built from parts (the URL builder on the Formats page).

Games, Events and Classics each keep an `art` setup: the image (thumb, cover or logo), where the
league and teams come from, and the image's options. Automatic uses `{thumb_path}`: the league and
teams checked with game-thumbs (the right team, else the teams' own league; just the league's
picture when the teams aren't known or would show the wrong team). Otherwise each part is a
template ("{league}", "{away_team}", or plain text like "nfl"), encoded for the URL here.

The result is a path like "nfl/Bills/Chiefs/thumb.png?logo=true&fallback=true": the game-thumbs
address from Format settings goes in front (Formatter.art_url). `art` None means the type writes its own
Artwork URL template instead.
"""

from __future__ import annotations

import copy
from typing import Any
from urllib.parse import quote

from .template import RenderContext, render, validate

IMAGES = ("thumb", "cover", "logo")

# The setup the templates had before the builder: the matchup thumb, checked, with the league's
# logo and fallback art for teams game-thumbs doesn't know.
DEFAULT_ART: dict[str, Any] = {
    "image": "thumb",
    "auto": True,
    "league": "{league}",
    "team1": "{away_team}",
    "team2": "{home_team}",
    "params": {"logo": True, "fallback": True},
}

_BOOL = (True, False)
# Each option: the images it's for and its allowed values (None: any text, a template). In the
# order they go into the URL. game-thumbs' own default applies to an option left out.
PARAMS: dict[str, dict[str, Any]] = {
    "aspect": {"thumb": ("4-3", "16-9", "1-1"), "cover": ("3-4", "9-16", "1-1")},
    "style": {"thumb": (1, 2, 3, 4, 5, 6, 98, 99), "cover": (1, 2, 3, 4, 5, 6, 98, 99), "logo": (1, 2, 3, 4, 5, 6)},
    "logo": {"thumb": _BOOL, "cover": _BOOL, "logo": _BOOL},
    "badge": {"thumb": None, "cover": None, "logo": None},
    "mode": {"thumb": ("name", "default"), "cover": ("name", "default"), "logo": ("name", "default")},
    "size": {"logo": (256, 512, 1024, 2048)},
    "trim": {"logo": _BOOL},
    "variant": {"logo": ("light", "dark")},
    "fallback": {"thumb": _BOOL, "cover": _BOOL, "logo": _BOOL},
}
PART_KEYS = ("league", "team1", "team2")


def default_art() -> dict:
    return copy.deepcopy(DEFAULT_ART)


def normalize(art: Any) -> dict | None:
    """A stored setup with every key present; options for another image are dropped."""
    if not isinstance(art, dict):
        return None
    out = default_art()
    image = art.get("image")
    out["image"] = image if image in IMAGES else "thumb"
    out["auto"] = bool(art.get("auto", True))
    for k in PART_KEYS:
        if isinstance(art.get(k), str):
            out[k] = art[k]
    params = art.get("params") if isinstance(art.get("params"), dict) else {}
    out["params"] = {k: v for k, v in params.items()
                     if k in PARAMS and out["image"] in PARAMS[k] and v is not None and v != ""}
    return out


def problems(art: dict | None, known_vars: set[str]) -> list[str]:
    if art is None:
        return []
    found = []
    image = art.get("image")
    if image not in IMAGES:
        found.append(f"image must be one of {', '.join(IMAGES)}")
        return found
    if not art.get("auto"):
        if not (art.get("league") or "").strip():
            found.append("the league is needed when it isn't automatic")
        for k in PART_KEYS:
            found += [f"{k}: {p}" for p in validate(art.get(k) or "", known_vars)]
    for k, v in (art.get("params") or {}).items():
        allowed = PARAMS.get(k, {})
        if image not in allowed:
            found.append(f"{k} isn't an option for {image} images")
        elif allowed[image] is None:
            found += [f"{k}: {p}" for p in validate(str(v), known_vars)]
        elif v not in allowed[image] or isinstance(v, bool) != isinstance(allowed[image][0], bool):
            found.append(f"{k} must be one of {', '.join(str(a).lower() for a in allowed[image])}")
    return found


def _part(template: str, values: dict, ctx: RenderContext | None) -> str:
    return " ".join(render(template or "", values, ctx).split())


def build(art: dict, values: dict, ctx: RenderContext | None = None) -> str | None:
    """The path and query for one listing (no address in front), or None with nothing to show."""
    if art.get("auto"):
        path = values.get("thumb_path")
    else:
        league = _part(art.get("league"), values, ctx).strip("/")
        if not league:
            return None
        teams = [t for t in (_part(art.get(k), values, ctx) for k in ("team1", "team2")) if t]
        path = "/".join([quote(league, safe="/."), *(quote(t, safe="") for t in teams)])
    if not path:
        return None
    image = art.get("image") if art.get("image") in IMAGES else "thumb"
    query = []
    params = art.get("params") or {}
    for k, allowed in PARAMS.items():
        v = params.get(k)
        if v is None or v == "" or image not in allowed:
            continue
        if isinstance(v, bool):
            v = "true" if v else "false"
        elif allowed[image] is None:
            # A badge: "HD,PLAYOFFS@tr"; "#" would end the URL. Commas split badges, so a value's own
            # ({played}: "Oct 4, 2026") are dropped; those typed in the template still split.
            plain = {k: x.replace(",", "") if isinstance(x, str) else x for k, x in values.items()}
            # A badge whose text came out empty is left out: "#{away_rank}@tl" for an unranked team.
            text = ",".join(b for b in _part(str(v), plain, ctx).split(",") if b.split("@")[0].strip(" #"))
            v = quote(text, safe=",@")
            if not v:
                continue
        query.append(f"{k}={v}")
    return f"{path}/{image}.png" + (f"?{'&'.join(query)}" if query else "")
