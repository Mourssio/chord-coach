"""Chord Coach local server.

Serves the app (index.html), keeps the song library in songs.json, and has
one API route that asks Claude, with web search, for a song's chord chart. Run:  python server.py   then open
http://localhost:8765

Song lookup needs the `anthropic` package and an API key in
ANTHROPIC_API_KEY. Everything else in the app works without it.
"""

import json
import os
import re
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = int(os.environ.get("PORT", "8765"))
ROOT = Path(__file__).resolve().parent

try:
    import anthropic
except ImportError:  # lookup stays off, the rest of the app still runs
    anthropic = None

MODEL = "claude-opus-5-5"
ENV_FILE = ROOT / ".env"


def load_env():
    """Read KEY=value lines from .env next to this file (re-read on each
    request, so a key pasted in later works without a restart)."""
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name, value = name.strip(), value.strip().strip('"').strip("'")
        # a value that isn't an API key would block an `ant auth login`
        # sign-in (keys take priority), so skip it
        if name == "ANTHROPIC_API_KEY" and (not value.startswith("sk-ant-") or len(value) < 60):
            continue
        if value:
            os.environ[name] = value


def has_key() -> bool:
    """True if the SDK has something to sign in with: an API key, a token,
    or a profile saved by `ant auth login`."""
    load_env()
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    return (Path.home() / ".config" / "anthropic").is_dir()

PROMPT = """Find the chords for this song: "{query}"

The person will practise from your chart by ear, against the recording. A
chord that looks plausible but is not in the song costs them more than a gap
does, so report only what a source shows and say plainly what you could not
confirm.

How to search:
1. Search for "<title> <artist> chords". Prefer hand-written sheets (Ultimate
   Guitar, E-Chords, Songsterr and similar). Open the most promising pages
   with web_fetch so you read the chart itself, not just a search snippet, and
   compare sources.
2. If no hand-written sheet exists (common for electronic, hip-hop, or very
   new or obscure tracks), look for Chordify's auto-detected chords
   ("<title> <artist> chordify"). Key sites such as Tunebat or Beatport can
   confirm the key but are not a chord source.
3. Answer with an error only after trying both steps.

What goes in the chart:
- Every chord must appear on a page you read for this song. Do not add,
  complete or correct chords from music theory, from the key, or from memory.
- Keep the source's own sections and their order. If the source gives a chord
  loop with no section names, return one section named "Chords". Do not
  invent an intro, outro, bridge or variation, and do not decide how often
  something repeats unless the source says.
- If sources disagree, use the best-supported version and describe the
  difference in "gaps". Do not blend versions.
- Set "unsure": true on a section whose chords come only from auto-detection,
  or that you could read only in part.
- A key with no chords is an error result, not a chart.

Set "confidence": "high" when hand-written sheets agree, "medium" for one
good hand-written source, "low" when the chords come only from auto-detection.

Answer with ONE JSON object and nothing else:
{{
  "title": "song title",
  "artist": "artist",
  "key": "key the chord shapes are written in, e.g. G; empty if no source gives it",
  "capo": 0,
  "sections": [
    {{"name": "Intro", "lines": ["G D Em C"], "unsure": false}},
    {{"name": "Verse", "lines": ["G D Em C", "G D C C"], "unsure": false}}
  ],
  "confidence": "high",
  "sources": [{{"name": "Ultimate Guitar", "url": "https://..."}}],
  "gaps": "what the sources did not show, or disagree on; empty if nothing",
  "notes": "one or two short sentences on tuning, strumming or feel, if a source gives them"
}}

Format:
- Chords only. Do not include any lyrics.
- One line per musical phrase, chords separated by spaces, in playing order.
  Where the source shows a repeat, write it out in full rather than "x2".
- Standard chord symbols only (G, Em, D/F#, Cadd9, Bm7, Asus4, F#m7b5 ...).
- capo is a whole number; the chords are the shapes played with that capo.
- "sources" lists only the pages whose chords you used.
- If you cannot find chords for the song, answer {{"error": "short reason"}}.
"""

CACHE_FILE = ROOT / "lookups.json"


def cache_key(query: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", query.lower()).split())


def read_cache() -> dict:
    try:
        return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def find_chords(query: str, fresh: bool = False) -> dict:
    """Cached lookup: a song found once comes back the same, at no cost."""
    key = cache_key(query)
    if not fresh and key in read_cache():
        return {**read_cache()[key], "cached": True}
    result = lookup(query)
    if not result.get("error"):
        cache = read_cache()
        cache[key] = result
        CACHE_FILE.write_text(json.dumps(cache, indent=1), encoding="utf-8")
    return result


SONGS_FILE = ROOT / "songs.json"
SONGS_LOCK = threading.Lock()


def read_songs():
    """The saved song library, or None if nothing has been saved yet."""
    try:
        songs = json.loads(SONGS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return songs if isinstance(songs, list) else None


def write_songs(songs) -> bool:
    """Replace the saved library. Returns False if the list is malformed."""
    ok = isinstance(songs, list) and all(
        isinstance(s, dict) and isinstance(s.get("id"), str) and isinstance(s.get("text"), str)
        for s in songs
    )
    if not ok:
        return False
    with SONGS_LOCK:
        # write beside the file, then swap, so a crash can't leave half a file
        tmp = SONGS_FILE.with_name(SONGS_FILE.name + ".tmp")
        tmp.write_text(json.dumps(songs, indent=1), encoding="utf-8")
        tmp.replace(SONGS_FILE)
    return True


def lookup(query: str) -> dict:
    if anthropic is None:
        return {"error": "Song lookup is off: run  pip install anthropic  and restart the server."}

    if not has_key():
        return {"error": "Not signed in to the Claude API yet: run  ant auth login  in a terminal, or put an API key in .env, then try again."}
    client = anthropic.Anthropic()
    messages = [{"role": "user", "content": PROMPT.format(query=query)}]
    tools = [
        {"type": "web_search_20260209", "name": "web_search", "max_uses": 10},
        # lets Claude open a chord page and read the chart itself
        {"type": "web_fetch_20260209", "name": "web_fetch", "max_uses": 5, "max_content_tokens": 20000},
    ]

    # web search can pause a long turn; send it back to let Claude continue
    for _ in range(4):
        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            output_config={"effort": "medium"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            tools=tools,
            messages=messages,
        )
        if response.stop_reason != "pause_turn":
            break
        messages.append({"role": "assistant", "content": response.content})

    if response.stop_reason == "refusal":
        return {"error": "Claude declined this request."}

    text = "".join(b.text for b in response.content if b.type == "text")
    return clean(parse_json(text))


def clean(result: dict) -> dict:
    """Put the answer's fields in the shapes the page expects."""
    if result.get("error"):
        return result
    result["sections"] = [
        {
            "name": str(sec.get("name") or "Chords"),
            "lines": [str(line) for line in sec["lines"]],
            "unsure": bool(sec.get("unsure")),
        }
        for sec in result.get("sections") or []
        if isinstance(sec, dict) and isinstance(sec.get("lines"), list)
    ]
    result["sources"] = [
        {"name": str(src.get("name") or src["url"]), "url": src["url"]}
        for src in result.get("sources") or []
        if isinstance(src, dict)
        and isinstance(src.get("url"), str)
        and src["url"].startswith(("http://", "https://"))
    ][:8]
    result["gaps"] = str(result.get("gaps") or "")
    return result


def parse_json(text: str) -> dict:
    """Pull the last JSON object out of Claude's answer."""
    text = re.sub(r"```(?:json)?", "", text)
    end = text.rfind("}")
    while end != -1:
        depth = 0
        for start in range(end, -1, -1):
            if text[start] == "}":
                depth += 1
            elif text[start] == "{":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start : end + 1])
                    except json.JSONDecodeError:
                        break
        end = text.rfind("}", 0, end)
    return {"error": "Could not read the chord chart from Claude's answer."}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def end_headers(self):
        # always serve the newest page after an update
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):
        if "/api/" in (str(args[0]) if args else ""):
            super().log_message(fmt, *args)

    def send_json(self, status: int, payload: dict):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def from_own_page(self) -> bool:
        """True only for requests made by this app's own page. Without this,
        any website open in the same browser could call /api/find and run
        paid lookups on the owner's API key."""
        own = {f"localhost:{PORT}", f"127.0.0.1:{PORT}"}
        if self.headers.get("Host", "").lower() not in own:
            return False  # reached under another name (DNS rebinding)
        origin = self.headers.get("Origin")
        if origin is not None and origin.lower() not in {f"http://{h}" for h in own}:
            return False  # sent by a different site
        return self.headers.get("Sec-Fetch-Site", "same-origin") in ("same-origin", "none")

    def do_GET(self):
        if self.path.startswith("/api/") and not self.from_own_page():
            self.send_json(403, {"error": "forbidden"})
            return
        if self.path == "/api/status":
            self.send_json(200, {"sdk": anthropic is not None, "key": has_key()})
            return
        if self.path == "/api/songs":
            self.send_json(200, {"songs": read_songs()})
            return
        # the page is one file; nothing else in the folder is served (not
        # .env with the API key, nor the saved songs and lookups)
        path = self.path.split("?", 1)[0].split("#", 1)[0]
        if path not in ("/", "/index.html"):
            self.send_json(404, {"error": "not found"})
            return
        super().do_GET()

    def do_HEAD(self):
        self.send_error(404)

    def do_POST(self):
        if self.path not in ("/api/find", "/api/songs"):
            self.send_json(404, {"error": "not found"})
            return
        # a JSON content type cannot be sent cross-site without permission
        is_json = self.headers.get("Content-Type", "").split(";")[0].strip().lower() == "application/json"
        if not self.from_own_page() or not is_json:
            self.send_json(403, {"error": "This server only answers its own page."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            limit = 5_000_000 if self.path == "/api/songs" else 10_000
            if not 0 <= length <= limit:
                raise ValueError("request too large")
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("not an object")
        except (ValueError, json.JSONDecodeError):
            self.send_json(400, {"error": "Bad request."})
            return

        if self.path == "/api/songs":
            if write_songs(body.get("songs")):
                self.send_json(200, {"ok": True})
            else:
                self.send_json(400, {"error": "Bad song list."})
            return

        query = str(body.get("query", "")).strip()
        fresh = bool(body.get("fresh"))
        if not query:
            self.send_json(400, {"error": "Type a song name first."})
            return

        try:
            self.send_json(200, find_chords(query[:200], fresh))
        except Exception as e:  # report every API failure to the page as text
            if anthropic is not None and isinstance(e, anthropic.AuthenticationError):
                msg = "The Claude API didn't accept the sign-in. Run  ant auth login  again, or check the API key in .env."
            elif anthropic is not None and isinstance(e, anthropic.RateLimitError):
                msg = "Rate limited by the API. Try again in a minute."
            elif anthropic is not None and isinstance(e, anthropic.APIConnectionError):
                msg = "Could not reach the Claude API. Check your internet connection."
            elif anthropic is not None and isinstance(e, anthropic.APIStatusError):
                msg = f"Claude API error {e.status_code}: {e.message}"
            else:
                msg = f"Lookup failed: {e}"
            self.send_json(502, {"error": msg})


if __name__ == "__main__":
    print(f"Chord Coach running at http://localhost:{PORT}")
    if anthropic is None:
        print("  Song lookup is off (pip install anthropic to turn it on).")
    elif not has_key():
        print("  No API key yet: put ANTHROPIC_API_KEY=... in the .env file to turn on song lookup.")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
