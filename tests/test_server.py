"""Tests for server.py. Run:  python -m unittest discover -s tests -v

Nothing here calls the Claude API or touches your real songs, lookups or
.env: the lookup is replaced by a stand-in and every file lives in a
temporary folder.
"""

import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server  # noqa: E402

FAKE_KEY = "sk-ant-" + "x" * 80  # right shape, not a real key
CHART = {"title": "Song", "artist": "Band", "sections": [{"name": "Verse", "lines": ["G D"]}]}


class TempFiles(unittest.TestCase):
    """Points the server's data files at an empty temporary folder."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        for name, file in (("SONGS_FILE", "songs.json"), ("CACHE_FILE", "lookups.json"), ("ENV_FILE", ".env")):
            patch = mock.patch.object(server, name, self.dir / file)
            patch.start()
            self.addCleanup(patch.stop)


class ParseJson(unittest.TestCase):
    def test_plain_object(self):
        self.assertEqual(server.parse_json('{"title": "X"}'), {"title": "X"})

    def test_object_inside_prose_and_code_fence(self):
        text = 'Here is the chart:\n```json\n{"title": "X", "sections": [{"name": "A", "lines": ["C G"]}]}\n```\nEnjoy!'
        self.assertEqual(server.parse_json(text)["sections"][0]["lines"], ["C G"])

    def test_last_object_wins(self):
        self.assertEqual(server.parse_json('{"draft": 1} then {"final": 2}'), {"final": 2})

    def test_no_json_gives_an_error(self):
        for text in ("", "no chords found", "{broken"):
            self.assertIn("error", server.parse_json(text), text)


class Clean(unittest.TestCase):
    def test_sections_get_the_shape_the_page_expects(self):
        out = server.clean({"sections": [{"lines": ["C G", 5], "unsure": 1}, "junk", {"name": "B"}]})
        self.assertEqual(out["sections"], [{"name": "Chords", "lines": ["C G", "5"], "unsure": True}])

    def test_only_web_links_are_kept_as_sources(self):
        out = server.clean({"sections": [], "sources": [
            {"name": "UG", "url": "https://example.com/tab"},
            {"url": "http://example.org"},
            {"name": "bad", "url": "javascript:alert(1)"},
            {"name": "no url"}, "junk", {"url": 5},
        ]})
        self.assertEqual(out["sources"], [
            {"name": "UG", "url": "https://example.com/tab"},
            {"name": "http://example.org", "url": "http://example.org"},
        ])

    def test_missing_fields_are_filled_and_errors_pass_through(self):
        self.assertEqual(server.clean({})["gaps"], "")
        self.assertEqual(server.clean({"error": "not found"}), {"error": "not found"})


class CacheKey(unittest.TestCase):
    def test_same_song_typed_differently_gets_one_key(self):
        keys = {server.cache_key(q) for q in ("Truisms 4 Dummies", "  truisms 4 dummies!! ", "TRUISMS  4-Dummies")}
        self.assertEqual(keys, {"truisms 4 dummies"})


class LookupCache(TempFiles):
    def test_second_search_is_served_from_the_file(self):
        with mock.patch.object(server, "lookup", return_value=dict(CHART)) as lookup:
            first = server.find_chords("Song Band")
            again = server.find_chords("song, band!")
        self.assertEqual(lookup.call_count, 1)
        self.assertNotIn("cached", first)
        self.assertTrue(again["cached"])
        self.assertEqual(again["sections"], CHART["sections"])

    def test_fresh_search_asks_again_and_replaces_the_saved_copy(self):
        newer = {**CHART, "title": "Song (new)"}
        with mock.patch.object(server, "lookup", side_effect=[dict(CHART), newer]) as lookup:
            server.find_chords("song")
            server.find_chords("song", fresh=True)
            self.assertEqual(server.find_chords("song")["title"], "Song (new)")
        self.assertEqual(lookup.call_count, 2)

    def test_failed_lookups_are_not_saved(self):
        with mock.patch.object(server, "lookup", return_value={"error": "nope"}) as lookup:
            server.find_chords("song")
            server.find_chords("song")
        self.assertEqual(lookup.call_count, 2)
        self.assertFalse(server.CACHE_FILE.exists())

    def test_a_damaged_cache_file_is_treated_as_empty(self):
        server.CACHE_FILE.write_text("{not json", encoding="utf-8")
        self.assertEqual(server.read_cache(), {})


class SongsFile(TempFiles):
    def test_nothing_saved_yet(self):
        self.assertIsNone(server.read_songs())

    def test_save_and_read_back(self):
        songs = [{"id": "s1", "title": "Héllo", "text": "[A]\nC G"}]
        self.assertTrue(server.write_songs(songs))
        self.assertEqual(server.read_songs(), songs)
        self.assertEqual([p.name for p in self.dir.iterdir()], ["songs.json"])  # no temp file left behind

    def test_malformed_lists_are_refused_and_keep_the_old_file(self):
        good = [{"id": "s1", "text": "C"}]
        server.write_songs(good)
        for bad in (None, "x", {"id": "s1"}, [{"id": 1, "text": "C"}], [{"id": "s1"}], ["song"]):
            self.assertFalse(server.write_songs(bad), repr(bad))
        self.assertEqual(server.read_songs(), good)

    def test_a_damaged_file_reads_as_nothing_saved(self):
        server.SONGS_FILE.write_text('{"not": "a list"}', encoding="utf-8")
        self.assertIsNone(server.read_songs())


class EnvFile(TempFiles):
    def load(self, text):
        server.ENV_FILE.write_text(text, encoding="utf-8")
        with mock.patch.dict(os.environ, {}, clear=True):
            server.load_env()
            return dict(os.environ)

    def test_reads_a_key(self):
        self.assertEqual(self.load(f"# comment\n\nANTHROPIC_API_KEY={FAKE_KEY}\n")["ANTHROPIC_API_KEY"], FAKE_KEY)

    def test_strips_quotes_and_spaces(self):
        self.assertEqual(self.load(f'ANTHROPIC_API_KEY = "{FAKE_KEY}" \n')["ANTHROPIC_API_KEY"], FAKE_KEY)

    def test_ignores_values_that_are_not_keys(self):
        for value in ("", "paste-key-here", "sk-ant-short", "sk-ant-api03-abc...xyz"):
            self.assertNotIn("ANTHROPIC_API_KEY", self.load(f"ANTHROPIC_API_KEY={value}\n"), value)

    def test_no_env_file_is_fine(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            server.load_env()
            self.assertEqual(dict(os.environ), {})


class Http(TempFiles):
    """Runs the real request handler on a spare port."""

    def setUp(self):
        super().setUp()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.port = self.httpd.server_address[1]
        quiet = (server.Handler, "log_message", lambda *args: None)  # keep test output readable
        for target, name, value in ((server, "PORT", self.port), (server, "has_key", lambda: True), quiet):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def request(self, method, path, body=None, headers=None, content_type="application/json"):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        send = dict(headers or {})
        if body is not None:
            body = body if isinstance(body, (bytes, str)) else json.dumps(body)
            if content_type:
                send.setdefault("Content-Type", content_type)
        conn.request(method, path, body=body, headers=send)
        response = conn.getresponse()
        raw = response.read()
        try:
            return response.status, json.loads(raw)
        except ValueError:
            return response.status, raw

    # --- the page, and nothing else from the folder ---

    def test_serves_the_page(self):
        for path in ("/", "/index.html", "/?v=2"):
            status, body = self.request("GET", path)
            self.assertEqual(status, 200, path)
            self.assertIn(b"Chord Coach", body)

    def test_serves_no_other_file(self):
        for path in ("/.env", "/server.py", "/songs.json", "/lookups.json", "/README.md",
                     "/.git/config", "/tests/test_server.py", "/..%2f.env", "/index.html/../.env"):
            self.assertEqual(self.request("GET", path)[0], 404, path)
        self.assertEqual(self.request("HEAD", "/.env")[0], 404)

    # --- only the app's own page may use the API ---

    OUTSIDERS = (
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
        {"Host": "evil.example:8765"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
    )

    def test_status_for_the_own_page(self):
        own = {"Origin": f"http://localhost:{self.port}", "Host": f"localhost:{self.port}", "Sec-Fetch-Site": "same-origin"}
        self.assertEqual(self.request("GET", "/api/status", headers=own), (200, {"sdk": server.anthropic is not None, "key": True}))

    def test_other_sites_are_refused(self):
        with mock.patch.object(server, "find_chords") as find:
            for headers in self.OUTSIDERS:
                self.assertEqual(self.request("GET", "/api/status", headers=headers)[0], 403, headers)
                self.assertEqual(self.request("GET", "/api/songs", headers=headers)[0], 403, headers)
                self.assertEqual(self.request("POST", "/api/songs", {"songs": []}, headers)[0], 403, headers)
                self.assertEqual(self.request("POST", "/api/find", {"query": "x"}, headers)[0], 403, headers)
        find.assert_not_called()
        self.assertIsNone(server.read_songs())

    def test_posts_must_be_json(self):
        # a web form on another site can only send these content types
        with mock.patch.object(server, "find_chords") as find:
            for kind in ("text/plain", "application/x-www-form-urlencoded", None):
                self.assertEqual(self.request("POST", "/api/find", '{"query": "x"}', content_type=kind)[0], 403, kind)
        find.assert_not_called()

    # --- song library ---

    def test_songs_round_trip(self):
        self.assertEqual(self.request("GET", "/api/songs"), (200, {"songs": None}))
        songs = [{"id": "s1", "title": "A", "text": "C G"}]
        self.assertEqual(self.request("POST", "/api/songs", {"songs": songs}), (200, {"ok": True}))
        self.assertEqual(self.request("GET", "/api/songs"), (200, {"songs": songs}))

    def test_bad_song_saves_are_refused(self):
        for body in ({"songs": "x"}, {"songs": [{"id": 1}]}, {}):
            self.assertEqual(self.request("POST", "/api/songs", body)[0], 400, body)
        for body in ("[1, 2]", "{not json"):
            self.assertEqual(self.request("POST", "/api/songs", body)[0], 400, body)
        self.assertIsNone(server.read_songs())

    # --- lookup ---

    def test_find_passes_the_query_on(self):
        with mock.patch.object(server, "find_chords", return_value=dict(CHART)) as find:
            self.assertEqual(self.request("POST", "/api/find", {"query": "  Song Band ", "fresh": True}), (200, CHART))
        find.assert_called_once_with("Song Band", True)

    def test_find_needs_a_song_name(self):
        with mock.patch.object(server, "find_chords") as find:
            for body in ({"query": "   "}, {}):
                self.assertEqual(self.request("POST", "/api/find", body)[0], 400, body)
        find.assert_not_called()

    def test_find_refuses_oversized_requests(self):
        with mock.patch.object(server, "find_chords") as find:
            self.assertEqual(self.request("POST", "/api/find", {"query": "x" * 20_000})[0], 400)
        find.assert_not_called()

    def test_long_queries_are_cut_to_200_characters(self):
        with mock.patch.object(server, "find_chords", return_value=dict(CHART)) as find:
            self.request("POST", "/api/find", {"query": "y" * 500})
        self.assertEqual(find.call_args.args[0], "y" * 200)

    def test_lookup_failures_come_back_as_readable_errors(self):
        with mock.patch.object(server, "find_chords", side_effect=RuntimeError("boom")):
            status, body = self.request("POST", "/api/find", {"query": "song"})
        self.assertEqual(status, 502)
        self.assertEqual(body, {"error": "Lookup failed: boom"})

    def test_unknown_post_route(self):
        self.assertEqual(self.request("POST", "/api/other", {})[0], 404)


if __name__ == "__main__":
    unittest.main()
