import os
import time
import random
import requests
from flask import Flask, request, jsonify
from flask_cors import CORS
from ytmusicapi import YTMusic

app = Flask(__name__)
CORS(app)

SOUNDSTAT_KEY = os.environ.get("SOUNDSTAT_API_KEY", "")
JAMENDO_CLIENT_ID = os.environ.get("JAMENDO_CLIENT_ID", "56d30c95")

CACHE_TTL = 1200
RELATED_CACHE = {}
RESOLVE_CACHE = {}
AUDIO_CACHE = {}

AUDIUS_NODES = [
    "https://discoveryprovider.audius.co",
    "https://discoveryprovider2.audius.co",
    "https://discoveryprovider3.audius.co"
]

PIPED_INSTANCES = [
    "https://pipedapi.kavin.rocks",
    "https://pipedapi.adminforge.de",
    "https://pipedapi.leptons.xyz",
    "https://api.piped.private.coffee"
]

INV_INSTANCES = [
    "https://inv.nadeko.net",
    "https://yt.artemislena.eu",
    "https://invidious.nerdvpn.de",
    "https://invidious.jing.rocks"
]

try:
    yt = YTMusic()
except Exception:
    yt = None

def get_cache(store, key):
    item = store.get(key)
    if item and (time.time() - item["ts"]) < CACHE_TTL:
        return item["val"]
    return None

def set_cache(store, key, val):
    if len(store) > 400:
        store.clear()
    store[key] = {"ts": time.time(), "val": val}

@app.after_request
def add_no_cache_headers(response):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    return response

def search_saavn_tracks(query, limit=8):
    out = []
    try:
        r = requests.get(
            "https://saavn.dev/api/search/songs",
            params={"query": query, "limit": limit},
            timeout=3.0
        )
        if r.ok:
            results = ((r.json().get("data") or {}).get("results")) or []
            for item in results:
                dur = int(item.get("duration") or 0)
                if dur < 60:
                    continue
                dls = item.get("downloadUrl") or []
                aud = dls[-1].get("url") if dls else ""
                if not aud:
                    continue
                imgs = item.get("image") or []
                cover = imgs[-1].get("url") if imgs else ""
                primary_artists = ((item.get("artists") or {}).get("primary")) or []
                artist_str = ", ".join([a.get("name", "") for a in primary_artists if a.get("name")]) or "Unknown Artist"
                out.append({
                    "videoId": "",
                    "trackId": f"svn_{item.get('id', '')}",
                    "title": item.get("name", "Unknown"),
                    "artist": artist_str,
                    "duration": f"{dur // 60}:{dur % 60:02d}",
                    "cover": cover,
                    "directAudio": aud
                })
    except Exception:
        pass
    return out

def search_audius_tracks(query, limit=10):
    out = []
    node = random.choice(AUDIUS_NODES)
    try:
        r = requests.get(
            f"{node}/v1/tracks/search",
            params={"query": query, "limit": limit},
            timeout=3.2
        )
        if r.ok:
            for item in r.json().get("data", []):
                tid = item.get("id")
                dur = int(item.get("duration") or 0)
                if not tid or dur < 60:
                    continue
                art = (item.get("artwork") or {}).get("480x480") or (item.get("artwork") or {}).get("150x150") or ""
                out.append({
                    "videoId": "",
                    "trackId": str(tid),
                    "title": item.get("title", "Unknown"),
                    "artist": (item.get("user") or {}).get("name", "Unknown Artist"),
                    "duration": f"{dur // 60}:{dur % 60:02d}",
                    "cover": art,
                    "directAudio": f"{node}/v1/tracks/{tid}/stream"
                })
    except Exception:
        pass
    return out

def search_deezer_metadata(query, limit=15):
    out = []
    try:
        r = requests.get(
            "https://api.deezer.com/search",
            params={"q": query, "limit": limit},
            timeout=3.0
        )
        if r.ok:
            for item in r.json().get("data", []):
                title = item.get("title")
                artist = (item.get("artist") or {}).get("name")
                if not title or not artist:
                    continue
                dur = int(item.get("duration") or 210)
                alb = item.get("album") or {}
                cover = alb.get("cover_xl") or alb.get("cover_big") or alb.get("cover_medium") or ""
                out.append({
                    "videoId": "",
                    "trackId": f"dz_{item.get('id', '')}",
                    "title": title,
                    "artist": artist,
                    "duration": f"{dur // 60}:{dur % 60:02d}",
                    "cover": cover
                })
    except Exception:
        pass
    return out

@app.route("/api/health")
def health():
    return jsonify({
        "status": "ok",
        "version": "3.0",
        "ytmusicapi": bool(yt),
        "soundstat": bool(SOUNDSTAT_KEY)
    })

@app.route("/api/search")
def search():
    q = (request.args.get("q") or "").strip()
    limit = int(request.args.get("limit") or 24)
    if not q:
        return jsonify({"results": []})

    results = []
    seen = set()

    def add_unique(items):
        for it in items:
            t = (it.get("title") or "").strip()
            a = (it.get("artist") or "").strip()
            if not t:
                continue
            k = f"{t.lower()}::{a.lower()}"
            if k not in seen:
                seen.add(k)
                results.append(it)

    # 1. ytmusicapi (akurat + langsung membawa videoId 11-karakter)
    if yt:
        try:
            raw = yt.search(q, filter="songs", limit=limit)
            yt_items = []
            for s in raw:
                vid = s.get("videoId")
                title = s.get("title")
                if not vid or len(vid) != 11 or not title:
                    continue
                artists = ", ".join([a.get("name", "") for a in (s.get("artists") or []) if a.get("name")]) or "Unknown Artist"
                thumbs = s.get("thumbnails") or []
                cover = thumbs[-1].get("url", "") if thumbs else ""
                yt_items.append({
                    "videoId": vid,
                    "trackId": vid,
                    "title": title,
                    "artist": artists,
                    "duration": s.get("duration") or "3:30",
                    "cover": cover
                })
            add_unique(yt_items)
        except Exception:
            pass

    # 2. Deezer Public API (katalog artis major label lengkap & sampul HD)
    if len(results) < limit:
        add_unique(search_deezer_metadata(q, limit))

    # 3. iTunes Metadata Backup
    if len(results) < limit:
        try:
            ir = requests.get(
                "https://itunes.apple.com/search",
                params={"term": q, "media": "music", "entity": "song", "limit": limit, "country": "ID"},
                timeout=3.0
            )
            if ir.ok:
                it_items = []
                for item in ir.json().get("results", []):
                    ms = int(item.get("trackTimeMillis") or 210000) // 1000
                    it_items.append({
                        "videoId": "",
                        "trackId": f"it_{item.get('trackId', '')}",
                        "title": item.get("trackName", "Unknown"),
                        "artist": item.get("artistName", "Unknown Artist"),
                        "duration": f"{ms // 60}:{ms % 60:02d}",
                        "cover": (item.get("artworkUrl100") or "").replace("100x100bb", "500x500bb")
                    })
                add_unique(it_items)
        except Exception:
            pass

    # 4. JioSaavn & Audius Direct Full Tracks
    if len(results) < limit:
        add_unique(search_saavn_tracks(q, 6))
    if len(results) < limit:
        add_unique(search_audius_tracks(q, 6))

    return jsonify({"source": "v3-unified", "results": results[:limit]})

@app.route("/api/resolve")
def resolve_full_track():
    title = (request.args.get("title") or "").strip()
    artist = (request.args.get("artist") or "").strip()
    vid = (request.args.get("videoId") or "").strip()
    if not title:
        return jsonify({"error": "missing title"}), 400

    cache_key = f"{title.lower()}::{artist.lower()}"
    cached = get_cache(RESOLVE_CACHE, cache_key)
    if cached:
        return jsonify(cached)

    q = f"{title} {artist}".strip()
    t_low = title.lower()
    streams = []
    best_vid = vid if len(vid) == 11 else ""

    # 1. Cek JioSaavn 320kbps Full Track
    for item in search_saavn_tracks(q, 4):
        name = (item.get("title") or "").lower()
        if item.get("directAudio") and (t_low[:4] in name or name[:4] in t_low):
            streams.append({"url": item["directAudio"], "tag": "FULL 320KBPS • SAAVN"})
            break

    # 2. Cek Audius Multi-Node Full Track
    for item in search_audius_tracks(q, 5):
        name = (item.get("title") or "").lower()
        if item.get("directAudio") and (t_low[:4] in name or name[:4] in t_low):
            streams.append({"url": item["directAudio"], "tag": "FULL TRACK • AUDIUS"})
            break

    # 3. Pastikan punya videoId resmi dari ytmusicapi
    if not best_vid and yt:
        try:
            hits = yt.search(q, filter="songs", limit=3)
            for h in hits:
                v = h.get("videoId")
                if v and len(v) == 11:
                    best_vid = v
                    break
        except Exception:
            pass

    # 4. Ekstraksi stream dari Invidious & Piped jika videoId tersedia
    if best_vid:
        inv_pool = list(INV_INSTANCES)
        random.shuffle(inv_pool)
        for base in inv_pool[:2]:
            try:
                r = requests.get(f"{base}/api/v1/videos/{best_vid}", timeout=2.4)
                if r.ok:
                    for f in (r.json().get("adaptiveFormats") or []):
                        mime = f.get("type") or ""
                        if ("audio/mp4" in mime or "audio/webm" in mime) and f.get("url"):
                            streams.append({"url": f["url"], "tag": "FULL AUDIO • STREAM"})
                            break
                if len(streams) >= 2:
                    break
            except Exception:
                continue

        if not streams:
            piped_pool = list(PIPED_INSTANCES)
            random.shuffle(piped_pool)
            for base in piped_pool[:2]:
                try:
                    r = requests.get(f"{base}/streams/{best_vid}", timeout=2.4)
                    if r.ok:
                        for f in (r.json().get("audioStreams") or []):
                            if f.get("url"):
                                streams.append({"url": f["url"], "tag": "FULL AUDIO • HI-FI"})
                                break
                except Exception:
                    continue

    res = {
        "videoId": best_vid,
        "directAudio": streams[0]["url"] if streams else "",
        "streams": streams
    }
    if best_vid or streams:
        set_cache(RESOLVE_CACHE, cache_key, res)
    return jsonify(res)

@app.route("/api/related")
def related():
    vid = (request.args.get("videoId") or "").strip()
    q = (request.args.get("q") or "").strip()
    cache_key = vid or q.lower()
    cached = get_cache(RELATED_CACHE, cache_key)
    if cached:
        items = list(cached)
        random.shuffle(items)
        return jsonify({"source": "cache", "results": items})

    if SOUNDSTAT_KEY and q:
        try:
            sr = requests.get(
                "https://soundstat.info/api/v1/tracks",
                params={"q": q, "limit": 1},
                headers={"X-API-Key": SOUNDSTAT_KEY},
                timeout=3.0
            )
            if sr.ok:
                items = sr.json().get("tracks") or sr.json().get("results") or []
                if items and items[0].get("id"):
                    tid = items[0]["id"]
                    rr = requests.get(
                        f"https://soundstat.info/api/v1/tracks/{tid}/recommendations",
                        params={"limit": 18},
                        headers={"X-API-Key": SOUNDSTAT_KEY},
                        timeout=3.0
                    )
                    if rr.ok:
                        rec_list = rr.json().get("tracks") or rr.json().get("recommendations") or []
                        parsed_ss = []
                        for t in rec_list:
                            title = t.get("name") or t.get("title")
                            artists = ", ".join([a.get("name", "") for a in (t.get("artists") or [])]) or t.get("artist", "")
                            if title:
                                parsed_ss.append({
                                    "videoId": "",
                                    "trackId": str(t.get("id", "")),
                                    "title": title,
                                    "artist": artists or "Unknown Artist",
                                    "duration": "3:30",
                                    "cover": t.get("image") or t.get("cover") or ""
                                })
                        if parsed_ss:
                            set_cache(RELATED_CACHE, cache_key, parsed_ss)
                            return jsonify({"source": "soundstat", "results": parsed_ss})
        except Exception:
            pass

    if yt and vid and len(vid) == 11:
        try:
            watch = yt.get_watch_playlist(videoId=vid, limit=18)
            tracks = watch.get("tracks") or []
            parsed = []
            for t in tracks[1:]:
                tvid = t.get("videoId")
                if not tvid:
                    continue
                artists = ", ".join([a.get("name", "") for a in (t.get("artists") or []) if a.get("name")]) or "Unknown Artist"
                thumbs = t.get("thumbnail") or []
                cover = thumbs[-1].get("url", "") if thumbs else ""
                parsed.append({
                    "videoId": tvid,
                    "trackId": tvid,
                    "title": t.get("title", "Unknown"),
                    "artist": artists,
                    "duration": t.get("length") or "3:30",
                    "cover": cover
                })
            if parsed:
                set_cache(RELATED_CACHE, cache_key, parsed)
                return jsonify({"source": "ytmusicapi", "results": parsed})
        except Exception:
            pass

    fb = search_deezer_metadata(q or "global top hits 2026", 16) or search_saavn_tracks(q or "top hits", 16)
    return jsonify({"source": "fallback", "results": fb})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
