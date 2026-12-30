"""Diary map web server. Standard library only.

  python3 app.py                      open http://localhost:8080 on this computer
  python3 app.py --host 0.0.0.0       open to the home network (needs DIARYMAP_PASSWORD)
  python3 app.py --sample             load the made-up example first
  python3 app.py --import FOLDER      read every file in a folder, then stop

The page reads the 'Diary files' folder next to this one (change it with --folder).
"""
import argparse
import csv
import datetime
import hmac
import json
import os
import pathlib
import secrets
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import diarymap as dm
import erase
import given
import reader
import skills
import story
import weeks

PLACES = ("places-nz.csv", "places-au.csv", "trails-nz.csv", "universities.csv", "airports.csv", "spots-nz.csv", "my-places.csv")  # see places/SOURCES.txt

HERE = pathlib.Path(__file__).resolve().parent
MAX_BODY = 60 * 1024 * 1024
WRITE = threading.Lock()
JOB = {"running": False, "done": 0, "total": 0, "added": 0, "problems": [], "finished": False, "run": 0, "pages": [], "gone": [], "stop": False, "looking": False}


STAY = 30 * 24 * 3600  # how long a sign-in lasts, in seconds
SIGNED, WRONG, DOOR = {}, [], threading.Lock()  # sign-ins and when they end; times of wrong passwords


def sign_in(password, given, now=None):
    """A new sign-in, None for a wrong password, or False after too many wrong ones."""
    now = now or time.time()
    with DOOR:
        WRONG[:] = [t for t in WRONG if now - t < 900]
        if len(WRONG) >= 10:  # counted for everyone together: through a web link every visitor looks the same from here
            return False
        if not hmac.compare_digest(given.encode(), password.encode()):
            WRONG.append(now)
            return None
        for old in [k for k, end in SIGNED.items() if end < now]:
            del SIGNED[old]
        token = secrets.token_urlsafe(32)
        SIGNED[token] = now + STAY
        return token


def last_page(db_path):
    db = dm.connect(db_path)
    try:
        return db.execute("SELECT ifnull(max(id),0) FROM pages").fetchone()[0], [r[0] for r in db.execute("SELECT id FROM pages ORDER BY id")]
    finally:
        db.close()


def read_files(folder, db_path, asked=True):
    """Read the folder, keeping JOB up to date for the page to show."""
    def report(done, total, problems, added):
        JOB["looking"] = False
        if asked or total:  # an automatic look that finds nothing new leaves the last result on show
            JOB.update(done=done, total=total, problems=list(problems), added=added)
            seen.append(total)
    seen = []
    try:
        before = last_page(db_path)[0]
        reader.read_folder(folder, lambda: dm.connect(db_path), WRITE, pathlib.Path(db_path).with_name("previews"), report, lambda: JOB["stop"], asked)
    except Exception as e:
        JOB["problems"] = JOB["problems"] + [f"Reading stopped: {e}"]
        seen.append(1)
    finally:
        if seen:
            JOB.update(finished=True, run=JOB["run"] + 1, pages=[i for i in last_page(db_path)[1] if i > before])
        look_for_gone(folder, db_path)
        JOB.update(running=False, looking=False)


def look_for_gone(folder, db_path):
    db = dm.connect(db_path)
    try:
        JOB["gone"] = erase.gone(db, folder)
    finally:
        db.close()


def start_reading(folder, db_path, asked):
    with WRITE:
        if JOB["running"]:
            return False
        JOB.update(running=True, stop=False, looking=asked)
    if asked:
        JOB.update(done=0, total=0, added=0, problems=[], finished=False)
    threading.Thread(target=read_files, args=(folder, db_path, asked), daemon=True).start()
    return True


def contents(folder, db_path):
    """What is in the folder and the ones you added now, cheaply: names, sizes and times."""
    db = dm.connect(db_path)
    try:
        return [f[:3] for f in reader.all_files(db, folder)]
    finally:
        db.close()


def pick_folder():
    """Windows' own window for choosing a folder. It opens on this computer, so only the map on this computer can ask for it."""
    ask = ("import tkinter as tk, tkinter.filedialog as f, sys; w = tk.Tk(); w.withdraw(); w.attributes('-topmost', True); w.update(); "
           "sys.stdout.reconfigure(encoding='utf-8'); print(f.askdirectory(parent=w, title='Choose a folder to add to your diary map', mustexist=True))")
    try:
        run = subprocess.run([sys.executable, "-c", ask], capture_output=True, timeout=900, stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        run = None
    if not run or run.returncode:
        raise ValueError("The window for choosing a folder could not open. Type or paste the folder's address instead")
    return run.stdout.decode("utf-8").strip()


def watch(folder, db_path, every=2):
    """Read new files by themselves, once they have stopped changing (a copy or download may take a while)."""
    read = last = None
    while True:
        began = time.time()
        try:
            now = contents(folder, db_path)
            if now == last and now != read and start_reading(folder, db_path, False):
                read = now
            last = now
        except Exception:  # a drive pulled out or the map being busy: look again next time
            pass
        time.sleep(max(every, 20 * (time.time() - began)))  # a big folder on a slow card is looked at less often


def load_places(db):
    """The place names that come with the program: once, or again if a list is newer."""
    changed = False
    for name in PLACES:
        path = HERE / "places" / name
        if path.exists():
            stamp = f"{name} {path.stat().st_size} v{dm.NAMES}"
            if not db.execute("SELECT 1 FROM files WHERE hash=?", (stamp,)).fetchone():
                print("Loading", name, flush=True)
                dm.import_places(db, name, path.read_text("utf-8-sig"))
                db.execute("DELETE FROM files WHERE path=?", (name,))
                db.execute("INSERT INTO files VALUES(?,?)", (stamp, name))
                changed = True
    for r in db.execute("SELECT id, name FROM checkins WHERE name LIKE '%#%' AND key NOT LIKE '%#%'").fetchall():
        db.execute("UPDATE checkins SET key=? WHERE id=?", (dm.trail_key(r["name"]), r["id"]))  # from an older version
    mine = HERE / "places" / "my-trails.csv"
    if mine.exists():
        stamp = f"my-trails.csv {mine.stat().st_size}"
        if not db.execute("SELECT 1 FROM files WHERE hash=?", (stamp,)).fetchone():
            for r in csv.DictReader(mine.read_text("utf-8").splitlines()):
                if r["type"] == "known":
                    page = db.execute("SELECT source FROM pages WHERE title=?", (r["picture"],)).fetchone()
                    if page:  # once its picture is erased, these stay away too
                        dm.add_known(db, r["name"], float(r["lat"]), float(r["lon"]), r["why"], r["picture"], doc=page["source"])
                else:  # a place you gave a trail yourself is kept
                    db.execute("INSERT OR IGNORE INTO trails VALUES(?,?,?)", (dm.trail_key(r["name"]), float(r["lat"]), float(r["lon"])))
            db.execute("DELETE FROM files WHERE path='my-trails.csv'")
            db.execute("INSERT INTO files VALUES(?,'my-trails.csv')", (stamp,))
            changed = True
    if not db.execute("SELECT 1 FROM files WHERE path='courses.csv'").fetchone():  # once, so your own choices stay
        for r in csv.DictReader((HERE / "places" / "courses.csv").read_text("utf-8").splitlines()):
            db.execute("INSERT OR IGNORE INTO homes VALUES(?,?,?,?)", (r["prefix"], r["name"], float(r["lat"]), float(r["lon"])))
        db.execute("INSERT INTO files VALUES('courses.csv','courses.csv')")
        changed = True
    lived = HERE / "places" / "my-homes.csv"
    if lived.exists() and not db.execute("SELECT 1 FROM files WHERE path='my-homes.csv'").fetchone():  # once, so your own changes stay
        for r in csv.DictReader(lived.read_text("utf-8-sig").splitlines()):
            db.execute("INSERT INTO lived(name,lat,lon,since,until,status,why) VALUES(?,?,?,?,?,'yours',?)",
                       (r["name"], float(r["lat"]), float(r["lon"]), r["since"] or None, r["until"] or None, r["why"]))
        db.execute("INSERT INTO files VALUES('my-homes.csv','my-homes.csv')")
    erase.from_before(db)
    turned = reader.by_their_names(db)
    rules = f"rules {dm.RULES}"
    if changed or turned or not db.execute("SELECT 1 FROM files WHERE hash=?", (rules,)).fetchone():  # the program reads places in a new way
        db.execute("DELETE FROM files WHERE path='rules'")
        db.execute("INSERT INTO files VALUES(?,'rules')", (rules,))
        dm.rematch(db)
    reader.use_typed(db)
    weeks.apply(db)
    skills.rebuild(db)  # skills.txt may have been edited


def picture_path(db_path, name):
    """Pictures sit beside the database, so both can be moved to another computer together."""
    return pathlib.Path(db_path).with_name("previews") / pathlib.Path(name).name


def load_sample(db):
    if db.execute("SELECT 1 FROM pages WHERE sample=1").fetchone():
        return
    folder = HERE / "sample"
    if not db.execute("SELECT 1 FROM places").fetchone():
        dm.import_places(db, "sample-places.csv", (folder / "sample-places.csv").read_text("utf-8"))
    dm.import_checkins(db, "sample-checkins.csv", (folder / "sample-checkins.csv").read_text("utf-8"), sample=1)
    dm.add_page(db, "MADE-UP SAMPLE PAGE", (folder / "sample-page.txt").read_text("utf-8"), sample=1)


def everything(db):
    mentions, airports, lived = dm.mentions_of(db), story.main_airports(db), story.homes(db)
    entries = [dict(r, mentions=mentions.get(r["id"], [])) for r in db.execute(
        """SELECT e.*, p.title page, p.source, p.sample, p.kind, p.checked, p.image IS NOT NULL picture
           FROM entries e JOIN pages p ON p.id=e.page_id ORDER BY e.date IS NULL, e.date, e.page_id, e.id""")]
    follows, ends = {r["page_id"]: r["after"] for r in db.execute("SELECT * FROM follows")}, {}
    for e in entries:
        e["parts"] = story.days(e["text"], e["date"], e["week"])
        if e["week"] and (before := ends.get(follows.get(e["page_id"]))):
            e["parts"] = story.over_the_leaf(e["text"], e["parts"], before)
        ends[e["page_id"]] = max((d for _, d, _ in e["parts"] if d), default=None) if e["kind"] == "page" else None
        e["flights"] = story.flights(e["text"], e["mentions"], airports) if e["date"] else []
        e["doc"] = e.pop("source") or f"page {e['page_id']}"
        for m in e["mentions"]:
            m["day"], m["about"] = story.day_at(e["parts"], max(0, m["start"]))
    items = [dict(r) for r in db.execute("SELECT * FROM skills WHERE status!='removed' ORDER BY kind='skill', kind, name, date")]
    jobs, work, hidden = given.jobs(db), given.shown(db), {}
    if not work:
        items, jobs, hidden = given.without_work(db, entries, items, jobs)
    checkins = [dict(r, track=json.loads(r["track"]) if r["track"] else None)
                for r in db.execute("SELECT id,date,name,lat,lon,track,sample,near FROM checkins ORDER BY date")]
    stops = story.journey(entries, checkins, lived, dm.orders_of(db), airports, story.ways_back(db))
    parts = {e["id"]: e["parts"] for e in entries}
    for s in items:  # the day each one belongs to, so that they can be played in order
        if s["since"]:  # done some time in a job, so it is put at the start of it
            s["day"], s["about"] = given.first_day(s["since"]), True
            continue
        s["day"], s["about"] = story.day_at(parts[s["entry_id"]], max(0, s["start"] or 0)) if s["entry_id"] in parts else (s["date"], False)
    leave = hidden
    for r in db.execute("SELECT page_id, key FROM visits WHERE how='none'"):
        leave.setdefault(r["page_id"], set()).add(r["key"])
    found = {}
    for s in items:
        if s["entry_id"] and s["start"] is not None and s["len"]:
            found.setdefault(s["entry_id"], []).append((s["start"], s["start"] + s["len"]))
    for e in entries:  # names that look like places but were not found, so that nothing is missed without a word
        taken = [(m["start"], m["start"] + m["len"]) for m in e["mentions"] if m["start"] >= 0]
        e["lost"] = dm.not_found(e["text"], taken, leave.get(e["page_id"], ()), found.get(e["id"], ())) if e["kind"] in ("page", "text") else []
        for f in e["flights"]:
            f.pop("used")
        for m in e["mentions"]:  # only sent when there is a choice to make, to keep the page light
            choice = json.loads(m["candidates"] or "[]")
            m["candidates"] = choice if len(choice) > 1 else []
    return {"entries": entries, "checkins": checkins, "stops": stops, "homes": [{k: v for k, v in h.items() if k != "turns"} for h in lived], "jobs": jobs, "work": work,
            "follows": {r["page_id"]: r["after"] for r in db.execute("SELECT * FROM follows")},
            "together": weeks.groups(db),
            "known": [dict(r) for r in db.execute("""SELECT k.*, p.id page_id, p.title page FROM known k
                LEFT JOIN pages p ON p.id=(SELECT min(id) FROM pages WHERE title=k.picture AND image IS NOT NULL)
                WHERE k.state='known' AND k.key NOT IN (SELECT key FROM checkins) ORDER BY k.name""")],
            "skills": items, "kinds": sorted(reader.KNOWN),
            "folders": [{"path": str(p), "kind": k, "files": len(reader.files_from(db, p)), "there": p.is_dir()} for p, k in reader.linked(db)],
            "pages": [dict(r) for r in db.execute("SELECT id,title,sample,kind,checked,image IS NOT NULL picture FROM pages ORDER BY id")],
            "added": [dict(r) for r in db.execute("""SELECT ifnull(source,'page '||id) doc, min(title) title, count(*) pages, max(edited) typed FROM pages GROUP BY 1
                UNION ALL SELECT path, path, 0, 0 FROM files WHERE path NOT IN (SELECT source FROM pages WHERE source IS NOT NULL)
                AND (instr(path,'/') OR instr(path,char(92))) ORDER BY 2""")],
            "places": db.execute("SELECT count(*) FROM places").fetchone()[0],
            "sample_places": bool(db.execute("SELECT 1 FROM places WHERE source='sample-places.csv'").fetchone())}


def page_parts(rows):
    """The text of a page rebuilt from its entries, with each date back on its own line."""
    return [("Week of " * (e["week"] == weeks.WRITTEN) + e["date"] + "\n" if e["date"] and e["week"] in (0, weeks.WRITTEN) and e["note"] != weeks.CARRIED else "") + e["text"] for e in rows]


def learn(db, name, lat, lon):
    """Remember where you said a name is, and look again at the other pages that use it."""
    db.execute("DELETE FROM places WHERE source='added by you' AND name=?", (name,))
    dm.add_place(db, name, "Your spot", "A place you added yourself", lat, lon, "added by you")
    for r in [r for r in db.execute("SELECT id,date,text,week FROM entries").fetchall() if name in r["text"]]:
        dm.save_mentions(db, r["id"], None if r["week"] else r["date"], r["text"])


def act(db, path, b):
    """Every change the page can make."""
    if path == "/api/page":
        n = dm.add_page(db, str(b.get("title") or "Untitled page")[:200], str(b["text"]), int(b["year"]) if b.get("year") else None)
        if not n:
            raise ValueError("There was no writing in that page")
        return {"message": f"Added {n} diary entries"}
    if path in ("/api/places", "/api/checkins"):
        fn = dm.import_places if path == "/api/places" else dm.import_checkins
        added, skipped = fn(db, str(b["filename"]), str(b["text"]))
        dm.rematch(db, None if path == "/api/places" else ())
        return {"message": f"Added {added}, skipped {skipped}"}
    if path == "/api/checkins/paste":
        found = dm.pasted_checkins(str(b["text"]))
        if not found:
            raise ValueError("No check-ins found. Each line needs a trail name and a date such as Aug 17, 2026")
        added = sum(dm.add_checkin(db, date, trail, None, None) for date, trail in found)
        dm.rematch(db, ())
        return {"message": f"Added {added} check-ins, skipped {len(found) - added} already here"}
    if path == "/api/trail":  # where a trail is; used for every check-in on it
        lat, lon = dm._position(b["lat"], b["lon"])
        db.execute("INSERT OR REPLACE INTO trails VALUES(?,?,?)", (dm.trail_key(str(b["name"])), lat, lon))
        dm.rematch(db, ())
        return {}
    if path == "/api/known":
        if b.get("state") not in ("done", "removed"):
            raise ValueError("Unknown choice")
        db.execute("UPDATE known SET state=? WHERE key=?", (b["state"], str(b["key"])))
        return {}
    if path == "/api/trails/area":
        dm.trails_area(db, str(b["name"])[:200], b["lat"], b["lon"])
        dm.rematch(db, ())
        return {}
    if path == "/api/mention":  # a person's decision about one place
        if b.get("ignore"):
            db.execute("UPDATE mentions SET status='ignored', why='You said this is not a place' WHERE id=?", (int(b["id"]),))
        else:
            lat, lon = dm._position(b["lat"], b["lon"])
            db.execute("UPDATE mentions SET status='confirmed', why='Confirmed by you', lat=?, lon=? WHERE id=?", (lat, lon, int(b["id"])))
            m = db.execute("SELECT name, start FROM mentions WHERE id=?", (int(b["id"]),)).fetchone()
            if m and m["start"] >= 0 and not any(dm.km({"lat": lat, "lon": lon}, r) < .05 for r in db.execute("SELECT lat, lon FROM places WHERE name=?", (m["name"],))):
                learn(db, m["name"], lat, lon)  # a place the lists did not have under that name
        return {}
    if path == "/api/mention/add":
        lat, lon = dm._position(b["lat"], b["lon"])
        name, start = str(b["name"])[:200], int(b.get("start", -1))
        db.execute("INSERT INTO mentions(entry_id,name,start,len,lat,lon,status,why,candidates) VALUES(?,?,?,?,?,?,'confirmed','Added by you','[]')",
                   (int(b["entry_id"]), name, start, len(name) if start >= 0 else 0, lat, lon))
        if start >= 0:  # a name from the writing: other pages that use it get it too, when you were near there
            learn(db, name, lat, lon)
        return {}
    if path == "/api/lost":  # a name on one page that is not a place
        db.execute("INSERT OR REPLACE INTO visits VALUES(?,?,'none')", (int(b["page_id"]), dm.make_key(str(b["name"]))))
        return {}
    if path == "/api/entry/date":
        date = datetime.date.fromisoformat(str(b["date"])).isoformat()
        db.execute("UPDATE entries SET date=?, note='', week=0 WHERE id=?", (date, int(b["id"])))
        row = db.execute("SELECT text FROM entries WHERE id=?", (int(b["id"]),)).fetchone()
        if row:
            dm.save_mentions(db, int(b["id"]), date, row["text"])
        return {}
    if path == "/api/week":
        if b.get("entry_id"):  # this entry has a date that should only have been a week
            db.execute("UPDATE entries SET date=NULL, note=?, week=0 WHERE id=?", (weeks.UNDATED, int(b["entry_id"])))
        weeks.choose(db, b["pages"], str(b.get("date") or ""))
        return {"message": "Saved. You can change it at any time"}
    if path == "/api/follows":  # this page comes straight after another, so its days carry on from it
        if b.get("pages"):  # a run of pages in order, each following the one before
            for before, page in zip(b["pages"], b["pages"][1:]):
                weeks.follow(db, int(page), int(before))
            return {"message": "Saved. Pages with no date now carry on from the page before"}
        weeks.follow(db, int(b["page"]), int(b["after"]) if b.get("after") else None)
        return {"message": "Saved. Its dates now follow from the other page" if b.get("after") else "Saved"}
    if path == "/api/home":
        if b.get("remove"):
            db.execute("UPDATE lived SET status='removed' WHERE id=?", (int(b["id"]),))
            return {}
        when = [datetime.date.fromisoformat(str(b[k])).isoformat() if b.get(k) else None for k in ("since", "until")]
        if when[0] and when[1] and when[0] >= when[1]:
            raise ValueError("The date you left must be after the date you moved in")
        lat, lon = dm._position(b["lat"], b["lon"]) if b.get("lat") is not None else (None, None)
        name = str(b["name"]).strip()[:200]
        if not name:
            raise ValueError("Give the home a name")
        if b.get("id"):
            db.execute("UPDATE lived SET name=?, lat=?, lon=?, since=?, until=?, wide=0, status='yours' WHERE id=?", (name, lat, lon, *when, int(b["id"])))
        else:
            db.execute("INSERT INTO lived(name,lat,lon,since,until,status,why) VALUES(?,?,?,?,?,'yours','Added by you')", (name, lat, lon, *when))
        return {}
    if path == "/api/work":  # show work from documents that are not the diary, such as a profile, or leave it out
        db.execute("INSERT OR REPLACE INTO settings VALUES('work',?)", ("on" if b.get("on") is True else "off",))
        skills.rebuild(db)
        return {}
    if path == "/api/workplace":  # a place you worked, volunteered or studied
        if b.get("remove"):
            db.execute("UPDATE jobs SET status='removed' WHERE id=?", (int(b["id"]),))
            return {}
        when = [given.month(b.get(k)) for k in ("since", "until")]
        for k, d in zip(("since", "until"), when):
            if b.get(k) and not d:
                raise ValueError("Write the date as a month and year, such as Mar 2022, or only a year")
        if when[0] and when[1] and when[1] < when[0][:len(when[1])]:
            raise ValueError("The end must be after the start")
        name = str(b.get("name") or "").strip()[:200]
        if not name:
            raise ValueError("Give the workplace a name")
        if b.get("kind") not in given.KINDS:
            raise ValueError("Unknown choice")
        lat, lon = dm._position(b["lat"], b["lon"]) if b.get("lat") is not None else (None, None)
        row = (name, str(b.get("role") or "").strip()[:200], b["kind"], *when, lat, lon)
        if b.get("id"):
            db.execute("UPDATE jobs SET name=?, role=?, kind=?, since=?, until=?, lat=?, lon=?, why='Corrected by you', status='yours' WHERE id=?", (*row, int(b["id"])))
            db.execute("UPDATE skills SET since=?, until=? WHERE job=? AND since IS NOT NULL", (*when, int(b["id"])))
        else:
            db.execute("INSERT INTO jobs(name,role,kind,since,until,lat,lon,why,doc,status) VALUES(?,?,?,?,?,?,?,'Added by you','by hand','yours')", row)
        return {}
    if path == "/api/how":  # had it, watched it or only mentioned it
        if b.get("how") not in ("did", "mention"):
            raise ValueError("Unknown choice")
        r = db.execute("SELECT doc, name FROM skills WHERE id=?", (int(b["id"]),)).fetchone()
        if not r:
            raise ValueError("That is no longer here")
        db.execute("INSERT OR REPLACE INTO exposed VALUES(?,?,?)", (r["doc"], r["name"], b["how"]))
        return {}
    if path == "/api/visit":
        if b.get("how") not in ("alone", "event", "mention"):
            raise ValueError("Unknown choice")
        r = db.execute("SELECT m.name, e.page_id FROM mentions m JOIN entries e ON e.id=m.entry_id WHERE m.id=?", (int(b["id"]),)).fetchone()
        if not r:
            raise ValueError("That place is no longer here")
        db.execute("INSERT OR REPLACE INTO visits VALUES(?,?,?)", (r["page_id"], dm.make_key(r["name"]), b["how"]))
        return {}
    if path == "/api/page/text":  # a person has read the page and corrected the text
        page = int(b["id"])
        row = db.execute("SELECT kind, image FROM pages WHERE id=?", (page,)).fetchone()
        if not row or row["kind"] == "photo":
            raise ValueError("That page has no text to change")
        first = db.execute("SELECT date, note, week FROM entries WHERE page_id=? ORDER BY id", (page,)).fetchone()
        carry = (first["date"], first["note"]) if first and first["date"] and not first["week"] and first["note"] != weeks.CARRIED else None
        dm.fill_page(db, page, str(b["text"]), carry=carry)
        db.execute("UPDATE pages SET checked=?, edited=1 WHERE id=?", (int(not b.get("unsure")), page))  # typed by Claude: a person still checks it
        return {}
    if path == "/api/page/kind":
        page, kind = int(b["id"]), str(b["kind"])
        row = db.execute("SELECT facts FROM pages WHERE id=? AND image IS NOT NULL", (page,)).fetchone()
        if kind not in ("page", "photo") or not row:
            raise ValueError("Only a picture can be changed this way")
        facts = dict(json.loads(row["facts"] or "{}"), note="")
        db.execute("UPDATE pages SET kind=?, checked=?, edited=1, facts=? WHERE id=?",
                   (kind, int(kind == "photo"), json.dumps(facts, ensure_ascii=False), page))
        before = [r[0] for r in db.execute("SELECT date FROM entries WHERE page_id=?", (page,))]
        reader.build(db, page)
        dm.rematch(db, before + [r[0] for r in db.execute("SELECT date FROM entries WHERE page_id=?", (page,))])
        return {}
    if path == "/api/folder-kind":  # a whole folder of pictures at once
        folder, kind = str(b["path"]), str(b["kind"])
        if kind not in ("page", "photo") or not any(str(p) == folder for p, _ in reader.linked(db)):
            raise ValueError("That folder is not on the list")
        if JOB["running"]:
            raise ValueError("Files are being read. Try again when that has finished")
        n = reader.turn_into(db, folder, kind)
        dm.rematch(db)
        return {"message": f"{n} picture{'' if n == 1 else 's'} now {'a diary page' if n == 1 else 'diary pages'}, waiting under Check pages for their writing" if kind == "page" else f"{n} picture{'' if n == 1 else 's'} now on the map as photo{'' if n == 1 else 's'}"}
    if path == "/api/keep":  # files that have left the folder, but should stay on the map
        db.executemany("INSERT OR IGNORE INTO keep VALUES(?)", [(str(d),) for d in b["docs"]])
        return {"message": "Kept on the map"}
    if path == "/api/skill":
        if b.get("remove") and db.execute("DELETE FROM skills WHERE id=? AND doc=?", (int(b["id"]), skills.BY_HAND)).rowcount:
            return {}
        db.execute("UPDATE skills SET status=? WHERE id=?", ("removed" if b.get("remove") else "kept", int(b["id"])))
        return {}
    if path == "/api/skill/place":
        skills.place(db, int(b["id"]), str(b.get("name") or ""), b["lat"], b["lon"])
        return {}
    if path == "/api/skill/add":
        date = datetime.date.fromisoformat(str(b["date"])).isoformat() if b.get("date") else None
        skills.add(db, str(b["name"]), str(b.get("place") or ""), date, b.get("lat"), b.get("lon"), b["kind"] if b.get("kind") in ("culture", "food", "gave") else "skill", int(b["job"]) if b.get("job") else None)
        return {}
    if path == "/api/sample":
        load_sample(db)
        return {}
    if path == "/api/sample/delete":
        db.execute("DELETE FROM pages WHERE sample=1")
        db.execute("DELETE FROM checkins WHERE sample=1")
        db.execute("DELETE FROM places WHERE source='sample-places.csv'")
        dm.rematch(db)
        return {}
    raise KeyError(path)


class Handler(BaseHTTPRequestHandler):
    db_path = password = folder = None
    timeout = 60  # a visitor who stops sending is dropped

    def log_message(self, *a):  # keep diary activity out of the system log
        pass

    def send(self, code, body, kind="application/json", cookie=None):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        # The map-picture service gets this site's address only, never the page or its text.
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        # The browser itself refuses to send anything anywhere but here, whatever is on the page.
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline' https://unpkg.com; style-src 'unsafe-inline' https://unpkg.com; "
                         "img-src 'self' data: https://tile.openstreetmap.org; connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        if cookie is not None:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            self.send_header("Set-Cookie", f"diarymap={cookie}; Path=/; HttpOnly; SameSite=Strict; Max-Age={STAY if cookie else 0}" +
                             ("; Secure" if host.endswith(".ts.net") else ""))  # there it only ever arrives encrypted
        self.end_headers()
        self.wfile.write(data)

    def allowed(self):
        if self.password is None:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            if host in ("localhost", "127.0.0.1"):
                return True
            self.send(403, {"error": "Open this at http://localhost"})
            return False
        if SIGNED.get(self.token(), 0) > time.time():
            return True
        if self.command == "GET" and self.path == "/":
            self.send(200, (HERE / "signin.html").read_bytes(), "text/html")
        else:
            self.close_connection = True
            self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 100000))  # hanging up mid-message can lose the answer
            self.send(401, {"error": "Please sign in again"})
        return False

    def token(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == "diarymap":
                return value
        return ""

    def door(self):
        """Signing in, which has to work before you are signed in."""
        size = int(self.headers.get("Content-Length") or 0)
        if self.headers.get_content_type() != "application/json" or not 0 < size < 2000:
            return self.send(400, {"error": "Not understood"})
        try:
            given = str(json.loads(self.rfile.read(size))["password"])
        except (ValueError, TypeError, KeyError):
            return self.send(400, {"error": "Not understood"})
        token = sign_in(self.password, given)
        if token:
            return self.send(200, {}, cookie=token)
        if token is None:
            return self.send(403, {"error": "That password is not right"})
        self.send(429, {"error": "Too many wrong passwords. Wait 15 minutes, then try again"})

    def do_GET(self):
        if not self.allowed():
            return
        if self.path == "/":
            self.send(200, (HERE / "index.html").read_bytes(), "text/html")
        elif self.path == "/api/all":
            db = dm.connect(self.db_path)
            try:
                self.send(200, dict(everything(db), folder=str(self.folder), tree=reader.tree(db, self.folder, disk=True), bin=sys.platform == "win32", job=JOB, locked=bool(self.password)))
            finally:
                db.close()
        elif self.path == "/api/job":
            self.send(200, JOB)
        elif self.path.startswith(("/image/", "/api/text/")):
            db = dm.connect(self.db_path)
            try:
                number = self.path.rsplit("/", 1)[1]
                row = db.execute("SELECT * FROM pages WHERE id=?", (int(number) if number.isdecimal() else 0,)).fetchone()
                if row and self.path.startswith("/api/text/"):
                    parts = page_parts(db.execute("SELECT date,text,week,note FROM entries WHERE page_id=? ORDER BY id", (row["id"],)))
                    self.send(200, {"text": "\n\n".join(parts)})
                elif row and row["image"] and picture_path(self.db_path, row["image"]).exists():
                    self.send(200, picture_path(self.db_path, row["image"]).read_bytes(), "image/jpeg")
                else:
                    self.send(404, {"error": "Not found"})
            finally:
                db.close()
        else:
            self.send(404, {"error": "Not found"})

    def upload(self):
        """One file, sent as it is, with its name in a header. Other websites cannot send that header here."""
        size = int(self.headers.get("Content-Length") or 0)
        if not self.headers.get("X-File-Name") or size <= 0:
            return self.send(400, {"error": "The file is empty"})
        data = self.rfile.read(size)
        if len(data) < size:  # the connection dropped part way: keep nothing, the page sends it again
            self.close_connection = True
            return
        try:
            where = self.headers.get("X-File-Where") or ""
            with WRITE:  # so that it is not looked at before it is known to be wanted
                name = reader.save_upload(self.folder, urllib.parse.unquote(self.headers["X-File-Name"]), data, where)
                db = dm.connect(self.db_path)
                try:
                    with db:
                        reader.want(db, pathlib.Path(self.folder) / where / name)
                finally:
                    db.close()
            self.send(200, {"name": name})
        except (ValueError, OSError) as e:
            self.send(400, {"error": str(e)})

    def do_POST(self):
        if self.path == "/api/signin" and self.password is not None:
            return self.door()
        if not self.allowed():
            return
        if self.path == "/api/upload" and int(self.headers.get("Content-Length") or 0) <= MAX_BODY:
            return self.upload()
        # Other websites cannot send this content type here without the browser asking first.
        if self.headers.get_content_type() != "application/json":
            return self.send(415, {"error": "JSON only"})
        size = int(self.headers.get("Content-Length") or 0)
        if size > MAX_BODY:
            self.close_connection = True
            return self.send(413, {"error": "File is too large (60 MB limit)"})
        raw = self.rfile.read(size)
        if self.path == "/api/read":
            start_reading(self.folder, self.db_path, True)
            return self.send(200, {})
        if self.path == "/api/signout":
            SIGNED.pop(self.token(), None)
            return self.send(200, {}, cookie="")
        if self.path == "/api/stop":
            JOB["stop"] = True
            return self.send(200, {})
        if self.path.startswith("/api/folder/"):
            return self.linking(raw)
        with WRITE:
            if self.path in ("/api/erase", "/api/off", "/api/folder-erase"):
                return self.erase(raw)
            if self.path == "/api/on":  # use a folder again: its files are read again
                if JOB["running"]:
                    return self.send(400, {"error": "Files are being read. Try again when that has finished"})
                db = dm.connect(self.db_path)
                try:
                    with db:
                        reader.use_again(db, json.loads(raw).get("path"))
                finally:
                    db.close()
                return self.send(200, {})
            db = dm.connect(self.db_path)
            try:
                with db:  # all of the change, or none of it
                    result = act(db, self.path, json.loads(raw))
                    weeks.apply(db)
                    skills.rebuild(db)
                self.send(200, result)
            except KeyError as e:
                self.send(400, {"error": f"Missing or unknown: {e}"})
            except (ValueError, TypeError, SyntaxError) as e:
                self.send(400, {"error": str(e)})
            finally:
                db.close()
        if self.path == "/api/keep":
            look_for_gone(self.folder, self.db_path)

    def linking(self, raw):
        """Adding a folder on this computer, to be read where it is. Never over the network: a visitor must not be able to look around the computer."""
        if self.password is not None:
            return self.send(403, {"error": "Folders can only be added this way on the computer the map runs on"})
        what, db = self.path.rsplit("/", 1)[1], dm.connect(self.db_path)
        try:
            b = json.loads(raw or b"{}")
            if what == "pick":
                return self.send(200, {"path": pick_folder()})
            if what == "look":
                return self.send(200, reader.look(db, self.folder, b["path"]))
            if what == "add":
                with WRITE, db:
                    reader.add_folder(db, self.folder, b["path"], str(b.get("kind") or ""))
                start_reading(self.folder, self.db_path, True)  # if something is being read, this folder is next
                return self.send(200, {})
            if what == "remove":
                root = next((p for p, _ in reader.linked(db) if str(p) == str(b["path"])), None)
                if not root:
                    raise ValueError("That folder is not on the list")
                if JOB["running"]:
                    raise ValueError("Files are being read. Press Stop reading first, or wait until it has finished")
                docs = reader.files_from(db, root)
                with WRITE, db:
                    db.execute("DELETE FROM folders WHERE path=?", (str(root),))
                    reader.use_again(db, root)  # it is not looked in any more, so there is nothing to keep off
                look_for_gone(self.folder, self.db_path)
                return self.send(200, {"docs": docs, "message": "That folder is no longer read"})
            raise ValueError("Unknown choice")
        except (ValueError, TypeError, KeyError, OSError) as e:
            self.send(400, {"error": str(e)})
        finally:
            db.close()

    def erase(self, raw):
        """Erase whole documents. Runs while nothing else can change the map."""
        if JOB["running"]:
            return self.send(400, {"error": "Files are being read. Try again when that has finished"})
        db = dm.connect(self.db_path)
        try:
            b, off = json.loads(raw), self.path == "/api/off"
            with db:
                if self.path == "/api/folder-erase":
                    n, pictures = erase.erase_folder(db, self.folder, str(b["path"]), int(b["files"]))
                    message = f"Erased {n} file{'' if n == 1 else 's'} and everything that came only from {'it' if n == 1 else 'them'}. {'The files are in the Recycle Bin' if sys.platform == 'win32' else 'The files were moved to the folder Erased files'}"
                    docs = None
                else:
                    docs = reader.take_off(db, self.folder, None if b.get("all") is True else str(b["path"])) if off else [str(d) for d in b["docs"]]
                    pictures = erase.erase(db, self.folder, docs, files_too=not off)
                weeks.apply(db)
                skills.rebuild(db)
            for name in pictures:
                picture_path(self.db_path, name).unlink(missing_ok=True)
            db.execute("VACUUM")
            JOB.update(problems=[], pages=[], gone=erase.gone(db, self.folder))
            if docs is None:
                for name in ("Diary pages", "Photos"):
                    (pathlib.Path(self.folder) / name).mkdir(parents=True, exist_ok=True)
                return self.send(200, {"message": message})
            self.send(200, {"message": taken_off(len(docs))} if off else {"message": f"Erased {len(docs)} document{'' if len(docs) == 1 else 's'} and everything that came only from {'it' if len(docs) == 1 else 'them'}"})
        except OSError as e:
            self.send(400, {"error": f"Nothing was erased, because a file could not be deleted: {e.strerror}"})
        except (ValueError, TypeError, KeyError) as e:
            self.send(400, {"error": str(e)})
        finally:
            db.close()


def taken_off(n):
    return f"Taken off the map: everything that came only from {n} file{'' if n == 1 else 's'}. The files themselves were not touched"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--db", default=str(HERE / "diary.db"))
    ap.add_argument("--sample", action="store_true")
    ap.add_argument("--open", action="store_true", help="open the map in the web browser")
    ap.add_argument("--import", dest="read")
    ap.add_argument("--test-reading", action="store_true", help="check that pictures and PDFs can be read here")
    ap.add_argument("--folder", default=str(HERE.parent / "Diary files"))
    a = ap.parse_args()
    if a.test_reading:
        results = reader.self_test()
        for name, how in results:
            print(f"  {name}: {'works' if how is True else how}")
        sys.exit(any(how is not True for _, how in results))
    db = dm.connect(a.db)
    try:
        os.chmod(a.db, 0o600)
    except OSError:
        pass
    with db:
        load_places(db)
        if a.sample:
            load_sample(db)
    db.close()
    if a.read:
        read_files(a.read, a.db)
        print(f"Read {JOB['added']} files", *JOB["problems"], sep="\n")
        return
    for name in ("Diary pages", "Photos"):
        (pathlib.Path(a.folder) / name).mkdir(parents=True, exist_ok=True)
    Handler.folder, Handler.db_path, Handler.password = a.folder, a.db, os.environ.get("DIARYMAP_PASSWORD") or None
    if a.host not in ("127.0.0.1", "localhost") and not Handler.password:
        sys.exit("Set DIARYMAP_PASSWORD before opening the diary to the network.")
    print(f"Diary map is running on http://{a.host}:{a.port}", flush=True)
    server = ThreadingHTTPServer((a.host, a.port), Handler)
    threading.Thread(target=watch, args=(a.folder, a.db), daemon=True).start()
    if a.open:
        webbrowser.open(f"http://localhost:{a.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
