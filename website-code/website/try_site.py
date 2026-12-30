"""Try the website on this computer only, before anything goes online: py -3 try_site.py, then open http://localhost:8099

The host's part (door.mjs) runs inside the test page, using a small database file here in place of Netlify's storage.
"""
import hashlib
import json
import pathlib
import re
import sqlite3
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = pathlib.Path(__file__).resolve().parent
SITE = HERE / "Drag this folder" / "site"
DB = sqlite3.connect(sys.argv[1] if len(sys.argv) > 1 else ":memory:", check_same_thread=False, isolation_level=None)
DB.execute("CREATE TABLE IF NOT EXISTS box(k TEXT PRIMARY KEY, body TEXT, etag TEXT)")
LOCK = threading.Lock()
HEADERS = json.loads(re.search(r"export const HEADERS = (\{.*?\n\});", (HERE / "door.mjs").read_text("utf-8"), re.S)[1])
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8", ".json": "application/json"}
TRY = """
const web = window.fetch.bind(window), door = import('/door.mjs');
const op = async o => (await web('/box', { method: 'POST', body: JSON.stringify(o) })).json();
const box = { // answers the way Netlify Blobs does
  get: async k => (await op({ do: 'get', k }))?.data ?? null,
  getWithMetadata: k => op({ do: 'get', k }),
  set: (k, body, o = {}) => op({ do: 'set', k, body, match: o.onlyIfMatch, fresh: !!o.onlyIfNew }),
  delete: async k => { await op({ do: 'delete', k }) },
  list: async ({ prefix = '' } = {}) => ({ blobs: await op({ do: 'list', k: prefix }), directories: [] })
};
window.fetch = async (p, o) => typeof p == 'string' && p.startsWith('/store/') ? (await door).serve(new Request(p, o), box, '127.0.0.1') : web(p, o);
"""


def use_box(o):
    k, do = o["k"], o["do"]
    if do == "get":
        r = DB.execute("SELECT body,etag FROM box WHERE k=?", (k,)).fetchone()
        return r and {"data": r[0], "etag": r[1], "metadata": {}}
    if do == "list":
        return [{"key": a, "etag": b} for a, b in DB.execute("SELECT k,etag FROM box WHERE substr(k,1,?)=? ORDER BY k", (len(k), k))]
    if do == "delete":
        DB.execute("DELETE FROM box WHERE k=?", (k,))
        return None
    was = DB.execute("SELECT etag FROM box WHERE k=?", (k,)).fetchone()
    if (o["fresh"] and was) or (o.get("match") and (not was or was[0] != o["match"])):
        return {"modified": False}
    etag = hashlib.md5(o["body"].encode()).hexdigest()
    DB.execute("INSERT OR REPLACE INTO box VALUES(?,?,?)", (k, o["body"], etag))
    return {"modified": True, "etag": etag}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, kind):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in HEADERS.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        name = self.path.split("?")[0].strip("/") or "index.html"
        path = SITE / name
        if name == "try.js":
            return self.send(200, TRY.encode(), TYPES[".js"])
        if name == "door.mjs":
            path = HERE / name
        if name.startswith("made-up/"):  # test files only
            path = HERE / name
        if ("/" in name and not name.startswith("made-up/")) or ".." in name or not path.is_file():
            return self.send(404, b"Not found", "text/plain")
        body = path.read_bytes()
        if name == "index.html":
            body = body.replace(b'<script src="site.js">', b'<script src="try.js"></script>\n<script src="site.js">')
        self.send(200, body, TYPES.get(path.suffix, "application/octet-stream"))

    def do_POST(self):
        if self.path != "/box":
            return self.send(404, b"Not found", "text/plain")
        o = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        with LOCK:
            out = use_box(o)
        self.send(200, json.dumps(out).encode(), "application/json")


print("Open http://localhost:8099", flush=True)
ThreadingHTTPServer(("127.0.0.1", 8099), Handler).serve_forever()