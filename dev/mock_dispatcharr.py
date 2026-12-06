"""Mock Dispatcharr for local testing (only the endpoints EPG Alligator uses) plus three sample XMLTV feeds."""

import random
import time
from datetime import datetime, timezone

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import Response
from lxml import etree

app = FastAPI()
KEY = "test-key"
H = 3600

CHANNELS = [
    {"id": 1, "uuid": "u1", "name": "ESPN", "channel_number": 206, "channel_group_id": 1, "tvg_id": "ESPN.us", "epg_data_id": None},
    {"id": 2, "uuid": "u2", "name": "US: CNN HD", "channel_number": 202, "channel_group_id": 2, "tvg_id": None, "epg_data_id": None},
    {"id": 3, "uuid": "u3", "name": "HBO East", "channel_number": 501, "channel_group_id": 3, "tvg_id": None, "epg_data_id": 999},
    {"id": 4, "uuid": "u4", "name": "Fox News Channel", "channel_number": 360, "channel_group_id": 2, "tvg_id": None, "epg_data_id": None},
    {"id": 5, "uuid": "u5", "name": "Local Weather", "channel_number": 1000, "channel_group_id": 4, "tvg_id": None, "epg_data_id": None},
]
GROUPS = [{"id": 1, "name": "Sports"}, {"id": 2, "name": "News"}, {"id": 3, "name": "Movies"}, {"id": 4, "name": "Local"}]
SOURCES: dict[int, dict] = {}
EPGDATA: list[dict] = []


def auth(key):
    if key != KEY:
        raise HTTPException(401, "bad key")


@app.get("/api/channels/channels/")
def channels(x_api_key: str | None = Header(None)):
    auth(x_api_key)
    return CHANNELS


@app.get("/api/channels/groups/")
def groups(x_api_key: str | None = Header(None)):
    auth(x_api_key)
    return GROUPS


@app.get("/api/epg/sources/")
def list_sources(x_api_key: str | None = Header(None)):
    auth(x_api_key)
    return list(SOURCES.values())


@app.post("/api/epg/sources/")
async def create_source(req: Request, x_api_key: str | None = Header(None)):
    auth(x_api_key)
    body = await req.json()
    sid = len(SOURCES) + 10
    SOURCES[sid] = {"id": sid, **body, "status": "idle", "updated_at": "0", "last_message": None}
    return SOURCES[sid]


@app.get("/api/epg/sources/{sid}/")
def get_source(sid: int, x_api_key: str | None = Header(None)):
    auth(x_api_key)
    return SOURCES[sid]


@app.patch("/api/epg/sources/{sid}/")
async def patch_source(sid: int, req: Request, x_api_key: str | None = Header(None)):
    auth(x_api_key)
    SOURCES[sid].update(await req.json())
    return SOURCES[sid]


@app.post("/api/epg/import/")
async def import_source(req: Request, x_api_key: str | None = Header(None)):
    auth(x_api_key)
    sid = (await req.json())["id"]
    src = SOURCES[sid]
    r = httpx.get(src["url"], timeout=30)
    tree = etree.fromstring(r.content)
    global EPGDATA
    EPGDATA = [d for d in EPGDATA if d["epg_source"] != sid]
    for i, ch in enumerate(tree.iterfind("channel")):
        EPGDATA.append({"id": sid * 1000 + i, "tvg_id": ch.get("id"), "name": ch.findtext("display-name"), "epg_source": sid})
    src["status"] = "success"
    src["updated_at"] = str(time.time())
    return {"success": True}


@app.get("/api/epg/epgdata/")
def epgdata(x_api_key: str | None = Header(None)):
    auth(x_api_key)
    return EPGDATA


@app.post("/api/channels/channels/batch-set-epg/")
async def batch_set(req: Request, x_api_key: str | None = Header(None)):
    auth(x_api_key)
    for a in (await req.json())["associations"]:
        for ch in CHANNELS:
            if ch["id"] == a["channel_id"]:
                ch["epg_data_id"] = a["epg_data_id"]
    return {"success": True}


# ------------------------------------------------------------------ sample XMLTV feeds


def ts(t):
    return datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y%m%d%H%M%S +0000")


SHOWS = {
    "sports": [("SportsCenter", None), ("NFL Live", None), ("College Football", "Alabama at Georgia"), ("NBA Basketball", "Lakers at Celtics"), ("First Take", None)],
    "news": [("Anderson Cooper 360", None), ("The Situation Room", None), ("CNN Newsroom", None), ("Erin Burnett OutFront", None)],
    "movies": [("Dune: Part Two", None), ("Oppenheimer", None), ("The Last of Us", "Long, Long Time"), ("House of the Dragon", "The Heirs of the Dragon")],
    "fox": [("The Five", None), ("Special Report", None), ("Hannity", None), ("Fox & Friends", None)],
}


def schedule(kind, seed):
    rnd = random.Random(seed)
    base = int(time.time()) // H * H - 6 * H
    t, out = base, []
    while t < base + 60 * H:
        title, sub = rnd.choice(SHOWS[kind])
        dur = rnd.choice([1, 1, 2]) * H if kind != "news" else H
        out.append((t, t + dur, title, sub))
        t += dur
    return out


def feed(variant: str) -> str:
    # Same underlying schedule per channel; each source differs in ids, detail and mistakes.
    ids = {
        "a": {"sports": "ESPN.us", "news": "CNN.us", "movies": "HBO.us", "fox": "FoxNews.us"},
        "b": {"sports": "espn-hd", "news": "cnn-hd", "movies": "hbo-east", "fox": "fnc"},
        "c": {"sports": "I206.espn", "news": "I202.cnn", "movies": "I501.hbo", "fox": "I360.fnc"},
    }[variant]
    names = {"sports": "ESPN", "news": "CNN", "movies": "HBO", "fox": "Fox News"}
    parts = ['<?xml version="1.0" encoding="UTF-8"?><tv>']
    for kind, cid in ids.items():
        label = names[kind] + (" HD" if variant == "b" else "")
        parts.append(f'<channel id="{cid}"><display-name>{label}</display-name><icon src="https://picsum.photos/seed/{cid}/80/50"/></channel>')
    for kind, cid in ids.items():
        for n, (s, e, title, sub) in enumerate(schedule(kind, kind)):
            if variant == "a" and kind == "sports" and n == 5:
                continue  # gap in source A
            if variant == "a" and kind == "news" and n == 8:
                title = "Wrong Listing"  # A disagrees; B and C agree
            x = f"<title>{title}</title>"
            if variant == "b":
                if sub:
                    x += f"<sub-title>{sub}</sub-title>"
                x += f"<desc>{title}: full description from source B.</desc>"
                if kind == "movies" and sub:
                    x += '<episode-num system="onscreen">S01E03</episode-num>'
                x += f"<category>{'Sports' if kind == 'sports' else 'News' if kind in ('news', 'fox') else 'Drama'}</category>"
            if variant == "c":
                x += "<desc>Short.</desc>"
                if kind == "sports" and sub:
                    x += "<live/>"
                    x += f'<icon src="https://picsum.photos/seed/{n}/300/200"/>'
                if kind == "movies":
                    x += "<date>20230721</date>"
            parts.append(f'<programme start="{ts(s)}" stop="{ts(e)}" channel="{cid}">{x}</programme>')
    parts.append("</tv>")
    return "".join(parts)


@app.get("/xmltv/{name}.xml")
def xmltv(name: str):
    if name == "down":
        raise HTTPException(503, "down")
    return Response(feed(name), media_type="application/xml")


# ------------------------------------------------------------------ stand-in for game-thumbs


@app.get("/thumbs/{league}/{away}/{home}/thumb.png")
def fake_thumb(league: str, away: str, home: str):
    """A placeholder image shaped like a game-thumbs matchup thumbnail."""
    from html import escape

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="1440" height="1080" viewBox="0 0 1440 1080">
<rect width="1440" height="1080" fill="#1d3557"/><rect x="720" width="720" height="1080" fill="#e63946"/>
<text x="360" y="560" font-size="96" fill="white" text-anchor="middle" font-family="sans-serif">{escape(away)}</text>
<text x="1080" y="560" font-size="96" fill="white" text-anchor="middle" font-family="sans-serif">{escape(home)}</text>
<text x="720" y="980" font-size="72" fill="white" text-anchor="middle" font-family="sans-serif">{escape(league.upper())}</text>
</svg>"""
    return Response(svg, media_type="image/svg+xml")
