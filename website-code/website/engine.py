"""The diary map program inside the web page. The same files as on the PC do the reading; this only joins them up."""
import gzip
import hashlib
import json
import os
import pathlib
import re
import sqlite3
import sys

APP, FILES, PREVIEWS, DB, BASE = (pathlib.Path(p) for p in ("/app", "/files", "/previews", "/diary.db", "/base.db"))
LISTS = ("names.txt", "skills.txt", "culture.txt", "food.txt", "places/my-trails.csv")
sys.path.insert(0, str(APP))


def _columns(db, table, where="main"):
    return [r[1] for r in db.execute(f"PRAGMA {where}.table_info({table})")]


def _bytes(data):
    return data.to_bytes() if hasattr(data, "to_bytes") else bytes(data)


def pack(path, lists):
    """Everything in a map except the place names that come with the website, as one small file."""
    import diarymap as dm
    slim = pathlib.Path("/slim.db")
    slim.unlink(missing_ok=True)
    dm.connect(slim).close()
    db = dm.connect(path)
    db.execute("PRAGMA foreign_keys=OFF")
    db.execute("ATTACH ? AS slim", (str(slim),))
    db.execute("ATTACH ? AS base", (str(BASE),))
    shipped = "source IN (SELECT DISTINCT source FROM base.places)"
    with db:
        for (table,) in db.execute("SELECT name FROM slim.sqlite_master WHERE type='table'").fetchall():
            cols = ",".join(c for c in _columns(db, table) if c in _columns(db, table, "slim"))  # an older map can have them in another order
            which = {"folders": "0", "seen": "0", "passed": "0", "off": "0", "wanted": "0", "places": f"NOT ifnull({shipped},0)", "names": f"place_id IN (SELECT id FROM main.places WHERE NOT ifnull({shipped},0))"}.get(table, "1")
            db.execute(f"INSERT INTO slim.{table}({cols}) SELECT {cols} FROM main.{table} WHERE {which}")
        db.execute("CREATE TABLE slim.lists(name TEXT PRIMARY KEY, body TEXT)")
        db.executemany("INSERT INTO slim.lists VALUES(?,?)", lists.items())
    db.close()
    data = slim.read_bytes()
    slim.unlink()
    return gzip.compress(data, 6)


def unpack(data):
    """A full map again: the shipped place names, with everything of yours put back in."""
    import diarymap as dm
    slim = pathlib.Path("/slim.db")
    slim.write_bytes(gzip.decompress(data))
    DB.write_bytes(BASE.read_bytes())
    db = dm.connect(DB)
    db.execute("PRAGMA foreign_keys=OFF")
    db.execute("ATTACH ? AS slim", (str(slim),))
    top = db.execute("SELECT ifnull(max(id),0) FROM places").fetchone()[0]
    with db:
        for (table,) in db.execute("SELECT name FROM slim.sqlite_master WHERE type='table' AND name NOT IN ('lists','sqlite_sequence')").fetchall():
            there = _columns(db, table, "slim")
            cols = [c for c in _columns(db, table) if c in there]
            take = [f"{c}+{top}" if (table, c) in (("places", "id"), ("names", "place_id")) else c for c in cols]
            db.execute(f"INSERT OR REPLACE INTO main.{table}({','.join(cols)}) SELECT {','.join(take)} FROM slim.{table}")
        for r in db.execute("SELECT name, body FROM slim.lists").fetchall():
            if r["name"] in LISTS:
                (APP / r["name"]).write_text(r["body"], "utf-8")
    db.close()
    slim.unlink()


def start(data=None):
    """Open the map. The lists must be in place before the other files are loaded, as they are read only once."""
    for p in (FILES, PREVIEWS, APP / "typed", APP / "places"):
        p.mkdir(exist_ok=True)
    for name in LISTS:
        if not (APP / name).exists():
            (APP / name).write_text("name,lat,lon,type,why,picture\n" if name.endswith("csv") else "", "utf-8")
    db = sqlite3.connect(BASE)
    if db.execute("SELECT max(abs(lat))>90 FROM places").fetchone()[0]:  # positions travel as whole numbers, to keep the download small
        db.execute("UPDATE places SET lat=lat/100000.0, lon=lon/100000.0")
        db.execute("INSERT INTO names(key,place_id) SELECT lower(name),id FROM places WHERE id NOT IN (SELECT id FROM odd)")
        db.execute("DROP TABLE odd")
        db.commit()
    db.close()
    if data:
        unpack(_bytes(data))
    else:
        DB.write_bytes(BASE.read_bytes())
    global app, dm, erase, reader, skills, weeks
    import app, diarymap as dm, erase, reader, skills, weeks
    reader.read_jobs = lambda jobs: {j["id"]: RESULTS.get(j["id"], {"error": "This kind of file cannot be read on the website. Save it as PDF or docx"}) for j in jobs}


RESULTS = {}


def save():
    return pack(DB, {n: (APP / n).read_text("utf-8") for n in LISTS})


def everything():
    db = dm.connect(DB)
    try:
        return json.dumps(dict(app.everything(db), folder="", tree=reader.tree(db, FILES), locked=True, folders=[], kinds=sorted(reader.KNOWN - reader.WORD)), ensure_ascii=False)
    finally:
        db.close()


def page_text(number):
    db = dm.connect(DB)
    try:
        rows = db.execute("SELECT date,text,week,note FROM entries WHERE page_id=? ORDER BY id", (int(number),)).fetchall()
        return json.dumps({"text": "\n\n".join(app.page_parts(rows))}, ensure_ascii=False)
    finally:
        db.close()


def picture_of(number):
    db = dm.connect(DB)
    try:
        r = db.execute("SELECT image FROM pages WHERE id=?", (int(number),)).fetchone()
        return r and r["image"]
    finally:
        db.close()


def pictures():
    """The names of every page picture the map uses."""
    db = dm.connect(DB)
    try:
        return json.dumps([r[0] for r in db.execute("SELECT DISTINCT image FROM pages WHERE image IS NOT NULL")])
    finally:
        db.close()


def change(path, body):
    db, b, gone = dm.connect(DB), json.loads(body), []
    try:
        with db:  # all of the change, or none of it
            if path == "/api/erase":
                gone = sorted(erase.erase(db, FILES, [str(d) for d in b["docs"]]))
                n = len(b["docs"])
                result = {"message": f"Erased {n} document{'' if n == 1 else 's'} and everything that came only from {'it' if n == 1 else 'them'}"}
            elif path == "/api/off":  # a folder's worth of files, or all of them
                docs = reader.take_off(db, FILES, None if b.get("all") is True else str(b["path"]), remember=False)
                gone = sorted(erase.erase(db, FILES, docs, files_too=False))
                result = {"message": app.taken_off(len(docs))}
            else:
                result = app.act(db, path, b)
            weeks.apply(db)
            skills.rebuild(db)
        return json.dumps({"ok": result, "gone": gone}, ensure_ascii=False)
    except KeyError as e:
        return json.dumps({"error": f"Missing or unknown: {e}"})
    except (ValueError, TypeError, SyntaxError) as e:
        return json.dumps({"error": str(e)})
    finally:
        db.close()


# ---------- reading new files ----------
def stage(name, where, data):
    """Puts one file where the reader looks. Returns what has to be read from its pictures first."""
    data = _bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    if where == "Typed text":
        (APP / "typed" / (pathlib.PurePath(name.replace("\\", "/")).stem + ".txt")).write_bytes(data)
        return json.dumps({"typed": 1})
    db = dm.connect(DB)
    try:
        if db.execute("SELECT 1 FROM files WHERE hash=?", (digest,)).fetchone():
            return json.dumps({"known": 1})
        taken = {r[0] for r in db.execute("SELECT path FROM files")}
    finally:
        db.close()
    path = FILES / where / reader.save_upload(FILES, name, data, where)
    n = 1
    while str(path) in taken:  # a different file with the same name is already on the map
        n += 1
        path = path.rename(path.with_name(f"{re.sub(r' [(][0-9]+[)]$', '', path.stem)} ({n}){path.suffix}"))
    kind = path.suffix.lower()
    if kind in reader.IMAGES:
        return json.dumps({"jobs": [{"id": digest, "type": "image", "preview": digest[:24], "turn": where != "Diary pages"}]})
    if kind == ".pdf":
        return json.dumps({"jobs": [{"id": digest, "type": "pdf", "preview": digest[:24]}]})
    if kind in reader.formats.PACKED:
        try:
            inner = reader.formats.packed(path)[1]
        except Exception:
            inner = []  # the reader itself will say what is wrong
        jobs = []
        for i, (inside, body) in enumerate(inner):
            (PREVIEWS / f"in{i}").write_bytes(body)
            jobs.append({"id": f"{digest}/{i}", "type": "image", "preview": f"{digest[:24]}-in{i}", "from": f"/previews/in{i}", "turn": True})
        return json.dumps({"jobs": jobs})
    return json.dumps({"jobs": []})


def read(results):
    """Reads everything staged. `results` holds what was read from the pictures."""
    RESULTS.clear()
    for number, r in json.loads(results).items():
        for p in r.get("pages", []):
            if p.get("tsv") is not None:
                p["text"], words = reader.tesseract_words("header\n" + p["tsv"])
                p["words"] = [[w, *(n / p["bigger"] for n in box)] for w, *box in words]
            p["turned"] = [reader.tesseract_words("header\n" + t)[0] for t in p.pop("turns", [])]
        RESULTS[number] = r
    before = app.last_page(DB)[0]
    typed = sorted((APP / "typed").glob("*.txt"))
    added, problems = reader.read_folder(FILES, lambda: dm.connect(DB), app.WRITE, PREVIEWS, lambda *a: None)
    db = dm.connect(DB)
    try:
        used = 0
        for f in typed:
            if db.execute("SELECT 1 FROM pages WHERE title LIKE ? AND image IS NOT NULL", (f.stem + ".%",)).fetchone():
                used += 1
            else:
                problems.append(f"{f.name}: there is no photographed page called {f.stem} on the map")
            f.unlink()
    finally:
        db.close()
    for p in [*FILES.rglob("*"), *PREVIEWS.glob("*")]:
        if p.is_file():
            p.unlink()
    return json.dumps({"added": added + used, "problems": problems, "pages": [i for i in app.last_page(DB)[1] if i > before]}, ensure_ascii=False)


def bring(data, lists):
    """The map made on the PC, ready to be kept here."""
    pathlib.Path("/pc.db").write_bytes(_bytes(data))
    db = sqlite3.connect("/pc.db")
    images = [r[0] for r in db.execute("SELECT DISTINCT image FROM pages WHERE image IS NOT NULL")]
    db.close()
    packed = pack("/pc.db", {k: v for k, v in json.loads(lists).items() if k in LISTS})
    os.unlink("/pc.db")
    return packed, json.dumps(images)