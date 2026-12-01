"""Footage sourcing: only streams a campaign brief (or written permission) names.

Flow per source channel:
  1. list recent VODs (yt-dlp --flat-playlist)       -> skip ones already processed
  2. download AUDIO ONLY (small, fast)                -> run highlight detection on it
  3. download only the highlight SECTIONS as video    -> render those
This keeps a 6-hour VOD to a few hundred MB instead of many GB.

Local folders/files are accepted as sources too (useful for testing or for
VOD files a campaign shares in a Drive folder that you sync).
"""
import json, re, shutil, subprocess
from pathlib import Path
from .util import log, ROOT

STATE = ROOT / "state" / "sources.json"


def _state():
    if STATE.exists():
        return json.loads(STATE.read_text())
    return {"processed": []}


def _save(s):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(s, indent=1))


def _ytdlp():
    exe = shutil.which("yt-dlp")
    if not exe:
        raise RuntimeError("yt-dlp not installed (pip install -U 'yt-dlp[default]')")
    return exe


def _kick_vods(slug, limit):
    import requests
    r = requests.get(f"https://kick.com/api/v2/channels/{slug}/videos",
                     headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"}, timeout=30)
    r.raise_for_status()
    out = []
    for v in r.json()[:limit]:
        vid = (v.get("video") or {}).get("uuid") or v.get("uuid")
        if not vid or v.get("is_live"):
            continue  # brief: use the VOD only after the full stream ends
        out.append({"id": f"kick:{vid}", "url": f"https://kick.com/{slug}/videos/{vid}",
                    "hls": v.get("source") or (v.get("video") or {}).get("source") or "",
                    "title": v.get("session_title") or "", "duration": (v.get("duration") or 0) / 1000,
                    "date": (v.get("start_time") or v.get("created_at") or "")[:10]})
    return out


TWITCH_GQL = "https://gql.twitch.tv/gql"
TWITCH_CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"   # Twitch web client id (public; same one yt-dlp uses)


def twitch_top_clips(game, period="LAST_DAY", first=50):
    """Most-viewed viewer-made clips for a game category: viewers clip the funniest moments
    themselves, so this is both the moment finder and the streamer scorer."""
    import requests
    q = ('query($g:String!,$n:Int!){game(name:$g){clips(first:$n,criteria:{period:%s,sort:VIEWS_DESC})'
         '{edges{node{slug title viewCount durationSeconds createdAt language '
         'broadcaster{login displayName}}}}}}' % period)
    r = requests.post(TWITCH_GQL, json={"query": q, "variables": {"g": game, "n": first}},
                      headers={"Client-Id": TWITCH_CLIENT_ID}, timeout=30)
    r.raise_for_status()
    js = r.json()
    if js.get("errors") or not (js.get("data") or {}).get("game"):
        raise RuntimeError(f"twitch gql: {str(js)[:300]}")
    game_ = js["data"]["game"]
    out = []
    for e in ((game_.get("clips") or {}).get("edges") or []):
        n = e["node"]
        b = n.get("broadcaster") or {}
        out.append({"id": "twclip:" + n["slug"], "url": "https://clips.twitch.tv/" + n["slug"],
                    "title": n.get("title", ""), "views": n.get("viewCount", 0),
                    "duration": n.get("durationSeconds"), "date": (n.get("createdAt") or "")[:10],
                    "language": n.get("language"), "login": b.get("login", ""),
                    "streamer": b.get("displayName") or b.get("login", ""), "clip": True})
    return out


def list_vods(url, limit=5):
    """Return [{id, url, title, duration, date}] newest first. Local paths are listed directly."""
    m = re.match(r"https?://(www\.)?kick\.com/([^/]+)/videos/?$", url)
    if m:
        return _kick_vods(m.group(2), limit)
    p = Path(url)
    if p.exists():
        files = [p] if p.is_file() else sorted(p.glob("*.mp4")) + sorted(p.glob("*.mkv"))
        return [{"id": f"local:{f.resolve()}", "url": str(f), "title": f.stem, "duration": None}
                for f in files]
    r = subprocess.run([_ytdlp(), "--flat-playlist", "--playlist-end", str(limit), "-J", url],
                       capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-800:])
    data = json.loads(r.stdout)
    entries = data.get("entries") or [data]
    out = []
    for e in entries:
        if not e:
            continue
        if e.get("live_status") in ("is_live", "is_upcoming"):
            continue
        d = e.get("upload_date") or ""
        out.append({"id": f"{e.get('ie_key') or e.get('extractor_key','')}:{e.get('id')}",
                    "url": e.get("url") or e.get("webpage_url"),
                    "title": e.get("title") or "", "duration": e.get("duration"),
                    "date": f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else ""})
    return out


def new_vods(campaign, limit=3):
    s = _state()
    found = []
    for src in campaign.get("sources", []):
        try:
            if src["url"].startswith("twitch-top-clips:"):
                rows = twitch_top_clips(src["url"].split(":", 1)[1], src.get("period", "LAST_DAY"))
                rows = [v for v in rows if v["views"] >= src.get("min_views", 0)
                        and (not src.get("languages") or (v.get("language") or "").split("-")[0].lower() in [x.lower() for x in src["languages"]])
                        and v["login"] not in src.get("exclude", [])]
                for v in rows:
                    if v["id"] not in s["processed"]:
                        v["campaign_id"] = campaign["id"]
                        found.append(v)
                continue
            for v in list_vods(src["url"], limit=limit):
                if v["id"] in s["processed"]:
                    continue
                must = [w.lower() for w in src.get("title_must_contain", [])]
                if must and not any(w in (v.get("title") or "").lower() for w in must):
                    continue
                if src.get("date_from") and v.get("date") and v["date"] < src["date_from"]:
                    continue
                if src.get("date_to") and v.get("date") and v["date"] > src["date_to"]:
                    continue
                v["streamer"] = src.get("name", "")
                v["campaign_id"] = campaign["id"]
                found.append(v)
        except Exception as e:
            print(f"[sources] cannot list {src['url']}: {e}")
    return found


def fetch_clip(vod, workdir, tag):
    """Download a whole Twitch clip (they are short, so no sectioning)."""
    out = Path(workdir) / f"{tag}.mp4"
    subprocess.run([_ytdlp(), "-f", "b[height<=1080]/b", "--merge-output-format", "mp4", "-o", str(out),
                    "--no-part", vod["url"]], check=True, timeout=600, capture_output=True)
    return out


def mark_processed(vod_id):
    s = _state()
    if vod_id not in s["processed"]:
        s["processed"].append(vod_id)
        s["processed"] = s["processed"][-500:]
    _save(s)


def _ff(args, timeout):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-user_agent", "Mozilla/5.0"] + args,
                   check=True, timeout=timeout, capture_output=True)


def fetch_audio(vod, workdir):
    """Audio-only copy for detection. Local files are used as-is."""
    if Path(vod["url"]).exists():
        return Path(vod["url"])
    if vod.get("hls"):  # Kick: read the VOD playlist directly
        out = Path(workdir) / "audio.m4a"
        _ff(["-i", vod["hls"], "-vn", "-ac", "1", "-ar", "16000", "-c:a", "aac", "-b:a", "48k", str(out)], 3 * 3600)
        return out
    out = Path(workdir) / (re.sub(r"[^A-Za-z0-9_-]", "_", vod["id"])[:60] + ".m4a")
    subprocess.run([_ytdlp(), "-f", "ba[ext=m4a]/ba/b", "-o", str(out), "--no-part",
                    "--retries", "5", vod["url"]], check=True, timeout=3600,
                   capture_output=True)
    if not out.exists():  # some extractors pick another extension
        cands = list(Path(workdir).glob(out.stem + ".*"))
        if not cands:
            raise RuntimeError("audio download produced no file")
        out = cands[0]
    return out


def fetch_section(vod, start, end, workdir, tag):
    """Video for one highlight window. Local files are cut with ffmpeg."""
    out = Path(workdir) / f"{tag}.mp4"
    if vod.get("hls"):
        _ff(["-ss", f"{start:.2f}", "-i", vod["hls"], "-t", f"{end - start:.2f}",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-c:a", "aac", str(out)], 1800)
        return out
    if Path(vod["url"]).exists():
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.2f}", "-to", f"{end:.2f}",
                        "-i", vod["url"], "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
                        "-c:a", "aac", str(out)], check=True)
        return out
    subprocess.run([_ytdlp(), "-f", "bv*[height<=1080]+ba/b[height<=1080]/b",
                    "--download-sections", f"*{start:.1f}-{end:.1f}", "--force-keyframes-at-cuts",
                    "--merge-output-format", "mp4", "-o", str(out), "--no-part", vod["url"]],
                   check=True, timeout=1800, capture_output=True)
    return out


def _offsets(obj, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("content_offset_seconds", "contentOffsetSeconds") and isinstance(v, (int, float)):
                out.append(float(v))
            else:
                _offsets(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _offsets(v, out)


def fetch_chat(vod, workdir):
    """Twitch chat replay timestamps (strongest highlight signal). None if unavailable."""
    if "twitch.tv" not in (vod.get("url") or ""):
        return None
    try:
        base = Path(workdir) / "chat"
        subprocess.run([_ytdlp(), "--skip-download", "--write-subs", "--sub-langs", "rechat",
                        "-o", str(base), vod["url"]], timeout=900, capture_output=True)
        files = list(Path(workdir).glob("chat*.json"))
        if not files:
            return None
        offs = []
        _offsets(json.loads(files[0].read_text()), offs)
        return offs or None
    except Exception:
        return None
