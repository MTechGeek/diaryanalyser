"""Reads a folder of mixed files: documents, scans, handwriting, photos, rides and place lists.

On Windows this uses the text reader built into Windows (read.ps1). On the Pi it uses Tesseract, Poppler
and Pillow, which install.sh puts there. Nothing is sent anywhere.
"""
import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile

import diarymap as dm
import erase
import formats
import given
import skills
import weeks

IMAGES = formats.PICTURES
WORD = {".doc"}
PLAIN = {".txt", ".md", ".text", ".log"}
DATA = {".gpx", ".geojson", ".json"}
KNOWN = IMAGES | WORD | PLAIN | DATA | formats.PACKED | formats.SHEETS | formats.MAPS | {".pdf", ".htm", ".html", ".rtf"}
COMMON = set("""the and to of a in was i it for on that with at we my had but is as he she they be this not so up out from
have were me all then went got his her by an are or there day which been when if will just after about back you""".split())
PAGE_WORDS = 12  # a picture with at least this many readable words is treated as a page of writing


# ---------- facts stored inside photos ----------
def _tiff(data):
    """The part of a picture file that holds the camera's notes, or None."""
    if data[:4] in (b"II*\0", b"MM\0*"):
        return data
    for mark, skip in ((b"Exif\0\0", 6), (b"eXIf", 4), (b"EXIF", 8)):
        at = data.find(mark)
        while at >= 0:
            if data[at + skip:at + skip + 4] in (b"II*\0", b"MM\0*"):
                return data[at + skip:]
            at = data.find(mark, at + 1)
    return None


def photo_facts(data):
    """{'date', 'lat', 'lon'} as recorded by the camera. Anything missing or broken is left out."""
    t, facts = _tiff(data), {}
    if not t:
        return facts
    end = "<" if t[:2] == b"II" else ">"

    def table(offset):
        out = {}
        for i in range(struct.unpack_from(end + "H", t, offset)[0]):
            tag, kind, count = struct.unpack_from(end + "HHI", t, offset + 2 + i * 12)
            size = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1}.get(kind, 0) * count
            at = offset + 10 + i * 12
            if size > 4:
                at = struct.unpack_from(end + "I", t, at)[0]
            if kind == 2:
                out[tag] = t[at:at + count].split(b"\0")[0].decode("ascii", "ignore")
            elif kind == 4:
                out[tag] = struct.unpack_from(end + "I", t, at)[0]
            elif kind == 5 and count <= 3:
                n = struct.unpack_from(end + "II" * count, t, at)
                out[tag] = [n[j] / n[j + 1] if n[j + 1] else None for j in range(0, len(n), 2)]
        return out

    try:
        main = table(struct.unpack_from(end + "I", t, 4)[0])
        if 0x8769 in main:
            camera = table(main[0x8769])
            for tag in (0x9003, 0x9004):  # when taken, when digitised; never the last-edited date
                m = re.match(r"(\d{4}):(\d\d):(\d\d)(?: (\d\d:\d\d:\d\d))?", camera.get(tag, ""))
                if m and "date" not in facts:
                    try:
                        facts["date"] = dt.date(*map(int, m.groups()[:3])).isoformat()
                        if m[4]:
                            facts["time"] = f"{facts['date']}T{m[4]}"
                    except ValueError:
                        pass
        if 0x8825 in main:
            gps = table(main[0x8825])
            lat, lon = (sum(v / 60 ** i for i, v in enumerate(gps[tag])) for tag in (2, 4))
            lat, lon = dm._position(-lat if gps.get(1) == "S" else lat, -lon if gps.get(3) == "W" else lon)
            if (lat, lon) != (0, 0):
                facts.update(lat=lat, lon=lon)
    except (struct.error, KeyError, TypeError, ValueError):
        pass
    return facts


CAMERA = re.compile(r"(?<!\d)(?:19|20)\d{6}[-_]?\d{6}|^(?:IMG|PXL|WIN|MVIMG|Screenshot)[-_ ]", re.I)


def name_date(name):
    m = re.search(r"(?<!\d)((?:19|20)\d\d)[-_. ]?(0[1-9]|1[0-2])[-_. ]?(0[1-9]|[12]\d|3[01])(?!\d)", name)
    try:
        return dt.date(*map(int, m.groups())).isoformat() if m else None
    except ValueError:
        return None


# ---------- documents ----------
def windows_read(jobs):
    """Runs read.ps1 on [{'id','type','path','preview'}]. Returns {id: result}."""
    jobs = sorted(jobs, key=lambda j: j["type"] == "word")  # once Word has been used, Windows no longer gives the words in a picture
    with tempfile.TemporaryDirectory() as tmp:
        ask, answer = os.path.join(tmp, "jobs.json"), os.path.join(tmp, "results.jsonl")
        pathlib.Path(ask).write_text(json.dumps(jobs), "ascii")
        problem = ""
        try:
            run = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                                  str(pathlib.Path(__file__).with_name("read.ps1")), ask, answer],
                                 capture_output=True, timeout=1800, stdin=subprocess.DEVNULL,
                                 creationflags=subprocess.CREATE_NO_WINDOW)
            problem = run.stderr.decode("utf-8", "replace").strip()[:300]
        except subprocess.TimeoutExpired:
            problem = "Took too long to read"
        done = {}
        if os.path.exists(answer):
            for line in pathlib.Path(answer).read_text("utf-8").splitlines():
                r = json.loads(line)
                done[r["id"]] = r
    return {j["id"]: done.get(j["id"], {"error": problem or "Could not be read"}) for j in jobs}


# ---------- reading on the Pi ----------
def _run(*command, limit=300):
    """Output of one of the Pi's own programs. Two processor cores at most, so the Pi stays usable."""
    if not shutil.which(command[0]):
        raise ValueError(f"The Pi needs the program '{command[0]}' to read this. Run Move to Pi again to add it")
    try:
        run = subprocess.run(command, capture_output=True, timeout=limit, stdin=subprocess.DEVNULL,
                             env=dict(os.environ, OMP_THREAD_LIMIT="2"))
    except subprocess.TimeoutExpired:
        raise ValueError("Took too long to read") from None
    if run.returncode:
        said = run.stderr.decode("utf-8", "replace").strip()
        raise ValueError("The file has a password" if "password" in said.lower() else "Could not be read: " + said[-200:])
    return run.stdout.decode("utf-8", "replace")


def tesseract_words(table):
    """(text, [[word, x, y, w, h]]) from Tesseract's table of words."""
    lines, words = {}, []
    for row in table.splitlines()[1:]:
        c = row.split("\t")
        if len(c) < 12 or c[0] != "5" or float(c[10]) < 30 or not c[11].strip():
            continue
        lines.setdefault(tuple(map(int, c[2:5])), []).append(c[11].strip())
        words.append([c[11].strip(), *map(int, c[6:10])])
    return "\n".join(" ".join(w) for w in lines.values()), words


def _linux_picture(path, preview, tmp, turns=False):
    """Saves the preview, upright and at most 2600 pixels, and reads the writing in it."""
    try:
        from PIL import Image, ImageOps
    except ImportError:
        raise ValueError("The Pi needs python3-pil to read pictures. Run Move to Pi again to add it") from None
    if pathlib.Path(path).suffix.lower() in (".heic", ".heif"):
        copy = os.path.join(tmp, "heic.jpg")
        _run("heif-convert", str(path), copy)
        path = copy
    try:
        with Image.open(path) as im:
            im.draft("RGB", (2600, 2600))  # large camera pictures are opened at a smaller size, to save memory
            im = ImageOps.exif_transpose(im)
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                im = Image.alpha_composite(Image.new("RGBA", im.size, "white"), im)
            im = im.convert("RGB")
            im.thumbnail((2600, 2600))
            im.save(preview, "JPEG", quality=85)
            bigger = min(3, 2600 / max(im.size)) if max(im.size) < 1800 else 1  # small letters read better enlarged
            if bigger > 1:
                im = im.resize([round(n * bigger) for n in im.size], Image.LANCZOS)
            sheet = os.path.join(tmp, "read.png")
            im.save(sheet)
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise ValueError("The picture is damaged or is not what its name says") from None
    text, words = tesseract_words(_run("tesseract", sheet, "-", "tsv"))
    turned = []
    if turns and len(words) < 120:  # little was read: the picture may be sideways, or a map with writing all ways
        for turn in (Image.ROTATE_270, Image.ROTATE_180, Image.ROTATE_90):
            im.transpose(turn).save(sheet)
            turned.append(tesseract_words(_run("tesseract", sheet, "-", "--psm", "11", "tsv"))[0])
    return {"image": os.path.basename(preview), "text": text, "turned": turned,
            "words": [[w, *(n / bigger for n in box)] for w, *box in words]}


def linux_read(jobs):
    """The same as windows_read, using programs from the Pi's own software store."""
    done = {}
    for job in jobs:
        path, preview = os.path.abspath(job["path"]), job["preview"]
        try:
            with tempfile.TemporaryDirectory() as tmp:
                if job["type"] == "word":
                    raise ValueError("The Pi cannot read old doc files. Save it as docx or PDF, or read it on the PC")
                if job["type"] == "image":
                    done[job["id"]] = {"pages": [_linux_picture(path, preview + "-1.jpg", tmp, turns=True)]}
                    continue
                count = re.search(r"^Pages:\s+(\d+)", _run("pdfinfo", path), re.M)
                pages = []
                for n in range(1, int(count[1]) + 1 if count else 1):
                    only = ("-f", str(n), "-l", str(n))
                    text = _run("pdftotext", *only, "-enc", "UTF-8", path, "-").strip("\f\n ")
                    sheet = os.path.join(tmp, "page")
                    _run("pdftoppm", *only, "-singlefile", "-jpeg", "-scale-to", "2600", path, sheet)
                    if len(dm.WORD.findall(text)) >= PAGE_WORDS:  # typed text is exact, so it needs no reading
                        shutil.copyfile(sheet + ".jpg", f"{preview}-{n}.jpg")
                        pages.append({"image": f"{os.path.basename(preview)}-{n}.jpg", "text": text, "words": []})
                    else:
                        pages.append(_linux_picture(sheet + ".jpg", f"{preview}-{n}.jpg", tmp))
                if not pages:
                    raise ValueError("The PDF has no pages")
                done[job["id"]] = {"pages": pages}
        except (ValueError, OSError) as e:
            done[job["id"]] = {"error": str(e)}
    return done


def read_jobs(jobs):
    return windows_read(jobs) if sys.platform == "win32" else linux_read(jobs)


def self_test():
    """Reads the two sample files that come with the program. Returns [(what, True or what went wrong)]."""
    sample, out = pathlib.Path(__file__).with_name("sample"), []
    with tempfile.TemporaryDirectory() as tmp:
        for name, kind in (("printed.png", "image"), ("typed.pdf", "pdf")):
            r = read_jobs([dict(id=name, type=kind, path=str(sample / name), preview=os.path.join(tmp, kind))])[name]
            text = "" if r.get("error") else r["pages"][0]["text"]
            good = "14 March 2015" in text and "Rotorua" in text and os.path.exists(os.path.join(tmp, kind + "-1.jpg"))
            out.append((name, good or r.get("error") or "Read, but the words were wrong"))
    return out


# ---------- Trailforks screenshots ----------
CHECKIN_DATE = re.compile(r"^(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?$", re.I)


def read_checkins(words):
    """[(date, trail)] from a picture of the Trailforks 'Checkin History' table: trail on the left, date on the right."""
    if not re.search(r"check-?\s?in\s?history", " ".join(w[0] for w in words), re.I):
        return []
    dates = []
    for i, (text, x, y, w, h) in enumerate(words):
        if CHECKIN_DATE.match(text):
            row = sorted((o for o in words if o[1] > x and o[1] < x + 6 * h + w and abs(o[2] + o[4] / 2 - y - h / 2) < h), key=lambda o: o[1])
            found = dm.read_date(" ".join([text] + [o[0] for o in row]), None)
            if found and found[0]:
                dates.append((x, y + h / 2, h, found[0]))
    if not dates:
        return []
    column = min(d[0] for d in dates)
    dates = sorted((d for d in dates if d[0] - column < 3 * d[2]), key=lambda d: d[1])
    gap = min((b[1] - a[1] for a, b in zip(dates, dates[1:])), default=dates[0][2] * 3)
    rows = [[] for _ in dates]
    for word in words:
        middle = word[2] + word[4] / 2
        n = min(range(len(dates)), key=lambda i: abs(dates[i][1] - middle))
        if word[1] + word[3] <= column and abs(dates[n][1] - middle) < gap * 0.6:
            rows[n].append(word)
    out = []
    for (_, _, height, date), found in zip(dates, rows):
        found.sort(key=lambda w: (round((w[2] + w[4] / 2) / height), w[1]))  # a long name can take two lines
        name = " ".join(w[0] for w in found).strip()
        if name and not re.search(r"check-?\s?in\s?history", name, re.I):
            out.append((date, re.sub(r"^TRAIL\s+", "", name)))
    return out


def columns(words):
    """The text of a page with two columns, one column after the other, or None when it has one. LinkedIn's PDF has a column down the left side."""
    if len(words) < 20:
        return None
    left, right = min(w[1] for w in words), max(w[1] + w[3] for w in words)
    edge, best = left, None
    for w in sorted(words, key=lambda w: w[1]):
        if w[1] - edge > (right - left) * .015 and .12 < (w[1] - left) / (right - left) < .8 and (not best or w[1] - edge > best[1] - best[0]):
            best = edge, w[1]
        edge = max(edge, w[1] + w[3])
    if not best:
        return None

    def lines(some):
        out = []
        for w in sorted(some, key=lambda w: w[2] + w[4] / 2):
            middle = w[2] + w[4] / 2
            if out and abs(out[-1][0] - middle) < max(out[-1][1], w[4]) * .5:
                out[-1][2].append(w)
            else:
                out.append([middle, w[4], [w]])
        return [" ".join(w[0] for w in sorted(row, key=lambda w: w[1])) for _, _, row in out]
    parts = [lines([w for w in words if w[1] < best[1]]), lines([w for w in words if w[1] >= best[1]])]
    if any(len(p) < 4 or sum(bool(given.RANGE.search(x)) for x in p) * 3 > len(p) for p in parts):  # too little, or only the dates of a CV
        return None
    return "\n".join(parts[0] + parts[1])


def readable(text):
    """False when the text reader has produced nonsense, as it does with most real handwriting."""
    words = [w.lower() for w in dm.WORD.findall(text)]
    return len(words) < PAGE_WORDS or sum(w in COMMON for w in words) / len(words) >= 0.2


# ---------- the folder ----------
def save_upload(folder, name, data, where=""):
    """Puts a file sent from the browser into the folder. Never replaces a file. Returns the name used."""
    name = re.sub(r"[^\w .()'-]", "_", re.split(r"[\\/]", name)[-1]).strip(". ")
    stem, kind = os.path.splitext(name)
    if kind.lower() not in KNOWN or not stem:
        raise ValueError("This kind of file is not supported")
    if where not in ("", "Diary pages", "Photos"):
        raise ValueError("Unknown folder")
    target = pathlib.Path(folder) / where
    target.mkdir(parents=True, exist_ok=True)
    for n in range(1, 1000):
        path = target / f"{stem[:100]}{f' ({n})' if n > 1 else ''}{kind}"
        try:
            with path.open("xb") as f:
                f.write(data)
            return path.name
        except FileExistsError:
            if path.read_bytes() == data:
                return path.name
    raise ValueError("Too many files have this name")


def best_way_up(page):
    """A picture taken sideways reads as nonsense, so the way up with the most ordinary words is used."""
    score = lambda t: sum(w.lower() in COMMON for w in dm.WORD.findall(t))
    ways = [page.get("text") or "", *page.get("turned", [])]
    best = max(ways, key=score)
    if score(best) > score(ways[0]) + 3:
        return dict(page, text=best, turned=ways)
    return page


def folder_kind(path, root, chosen=""):
    """What you said the folder holds settles what a picture is, then the folder names; anywhere else the program decides."""
    if chosen:
        return "photo" if chosen == "Photos" else "page"
    for name in [*reversed(path.relative_to(root).parts[:-1]), root.name]:  # the folder it is in says more than the ones around that
        kind = named_kind(name)
        if kind:
            return kind
    return None


def named_kind(name):
    """What a folder's own name says its pictures are: "2018 19 Diary" holds pages, "Trip photos" holds photos."""
    if name.lower() == "diary files":  # the program's own folder holds everything
        return None
    return "photo" if re.search(r"(?<![a-z])(?:photos?|pictures|camera roll)(?![a-z])", name, re.I) else "page" if re.search(r"(?<![a-z])(?:diary|diaries|journals?)(?![a-z])", name, re.I) else None


def turn_into(db, folder, kind):
    """Treat every picture that came from a folder as a page of writing, or as a photo, without reading the files again. Returns how many changed.

    A page whose text you or Claude typed stays a page."""
    rows = [r for r in db.execute("SELECT id, source, facts, edited FROM pages WHERE image IS NOT NULL AND source IS NOT NULL AND kind=?", ("photo" if kind == "page" else "page",)).fetchall()
            if pathlib.PurePath(r["source"]).suffix.lower() in IMAGES and beneath(r["source"], folder) and not (kind == "photo" and r["edited"])]
    for r in rows:
        db.execute("UPDATE pages SET kind=?, checked=?, facts=? WHERE id=?", (kind, int(kind == "photo"), json.dumps(dict(json.loads(r["facts"] or "{}"), note=""), ensure_ascii=False), r["id"]))
        build(db, r["id"])
    db.execute("UPDATE folders SET kind=? WHERE path=?", ("Diary pages" if kind == "page" else "Photos", str(folder)))
    return len(rows)


def by_their_names(db):
    """Folders added before the program looked at a folder's own name, such as "2018 19 Diary": their pictures become pages of writing."""
    return sum(turn_into(db, p, "page") for p, chosen in linked(db) if not chosen and named_kind(p.name) == "page")


def add_picture(db, title, facts, result, kind, **source):
    """A photo goes on the map by its GPS. A page of writing is placed by what it says."""
    text = result.get("text") or ""
    words, note = len(dm.WORD.findall(text)), ""
    profile = given.is_profile(text)
    if profile:  # a screenshot of LinkedIn or a CV: lists of jobs, with few ordinary words and no diary dates
        kind = "page"
    if kind is None:
        # A camera picture of a sign or brochure has writing but no diary date, so the camera's own date is the useful one.
        dated = any(d for d, _, _ in dm.split_entries(text))
        kind = "page" if words >= PAGE_WORDS and (dated or not facts.get("date")) else "photo"
        if kind == "photo" and words >= 3:
            note = "Has some writing on it. Is it a photo or a diary page?"
    few = words < PAGE_WORDS and kind == "page" and result.get("words")  # a handful of letters read from a picture of a page
    if not readable(text) and not profile or few and not any(w.lower() in COMMON for w in dm.WORD.findall(text)) and not any(d for d, _, _ in dm.split_entries(text)):
        text = ""
    if kind == "photo":  # a photographed map or brochure: trails you know of, not ones you have done
        for name, lat, lon in dm.map_trails(db, "\n".join([result.get("text") or "", *result.get("turned", [])])):
            dm.add_known(db, name, lat, lon, f"Read on the picture {title}", title, doc=source.get("source"))
    facts = dict(facts, draft=text, name_date=name_date(source.get("source") or title), note=note)
    page = dm.new_page(db, title, kind=kind, checked=int(kind == "photo" or profile), image=result.get("image"),
                       facts=json.dumps(facts, ensure_ascii=False), **source)
    build(db, page)
    return page


def build(db, page, text=None, carry=None):
    """(Re)make the entries of one picture page or photo."""
    row = db.execute("SELECT * FROM pages WHERE id=?", (page,)).fetchone()
    facts = json.loads(row["facts"] or "{}")
    if row["kind"] == "photo":
        db.execute("DELETE FROM entries WHERE page_id=?", (page,))
        date, note = facts.get("date"), facts.get("note") or ""
        if not date and facts.get("name_date"):
            date, note = facts["name_date"], (note + " Date taken from the file name").strip()
        elif not date:
            note = (note + " The photo has no date").strip()
        eid = db.execute("INSERT INTO entries(page_id,date,note,text) VALUES(?,?,?,'')", (page, date, note)).lastrowid
        if "lat" in facts:
            db.execute("""INSERT INTO mentions(entry_id,name,start,len,lat,lon,status,why,candidates)
                          VALUES(?,?,-1,0,?,?,'photo','GPS position stored in the photo','[]')""",
                       (eid, row["title"], facts["lat"], facts["lon"]))
        else:
            dm.save_mentions(db, eid, date, "")
            if not db.execute("SELECT 1 FROM mentions WHERE entry_id=?", (eid,)).fetchone():
                seen = [m for m in dm.match_entry(db, None, facts.get("draft") or "") if m["status"] != "check"][:3]
                for m in seen:
                    db.execute("""INSERT INTO mentions(entry_id,name,start,len,lat,lon,status,why,candidates)
                                  VALUES(?,?,-1,0,?,?,'check','Name read in the picture. The photo has no GPS position',?)""",
                               (eid, m["name"], m["lat"], m["lon"], json.dumps(m["candidates"], ensure_ascii=False)))
        return None
    # A camera's own file name says when the page was photographed, not when it was written.
    if carry is None and facts.get("name_date") and not CAMERA.search(row["title"]) and not given.is_profile(facts.get("draft") or ""):
        carry = (facts["name_date"], "Date taken from the file name")
    return dm.fill_page(db, page, facts.get("draft", "") if text is None else text, carry=carry)


def add_data(db, path, text, kind):
    """Rides, check-ins and place lists that were dropped in the same folder."""
    name = path.stem + kind
    if kind == ".gpx":
        return dm.import_checkins(db, name, text, doc=str(path))
    if kind == ".csv":
        try:
            return dm.import_checkins(db, name, text, doc=str(path))
        except ValueError:
            pass
    return dm.import_places(db, name, text, source=str(path))


# ---------- folders anywhere on the computer ----------
SKIP = {"node_modules", "__pycache__", "venv", "site-packages", "appdata", "windows", "program files", "program files (x86)", "programdata", "$recycle.bin", "system volume information"}
OWN = pathlib.Path(__file__).resolve().parent
OURS = [OWN, OWN.parent / "website", OWN.parent / "handwriting-reader"] if OWN.parent.name else []  # the program itself is not part of the diary
SMALL = 8 * 1024  # a picture under this is an icon or a button, not a photo
MOST = 200000


def linked(db):
    """[(folder, what its pictures are)]: the folders you added, read where they are."""
    return [(pathlib.Path(r["path"]), r["kind"] or "") for r in db.execute("SELECT path, kind FROM folders ORDER BY path")]


def _under(path, folder):
    path, folder = os.path.normcase(str(path)), os.path.normcase(str(folder))
    return path == folder or path.startswith(folder.rstrip("\\/") + os.sep)


def walk(root, leave=(), over=None, added=True):
    """[(path, size, time)] of the files in a folder and all its subfolders that can be read. `over` collects what is passed over.

    `added` is for a folder you linked, where programs' own folders, hidden ones and icons are left out as well."""
    out, waiting, met = [], [str(root)], 0
    leave = [os.path.normcase(str(p)) for p in leave]
    note = lambda why, name: over is not None and over.setdefault(why, []).append(name)
    while waiting:
        try:
            with os.scandir(waiting.pop()) as inside:
                items = list(inside)
        except OSError:
            note("could not be opened", "a folder")
            continue
        for e in items:
            met += 1
            if met > MOST:
                raise ValueError("That folder has too much in it. Choose a smaller folder inside it")
            try:
                s = e.stat(follow_symlinks=False)
                marks = getattr(s, "st_file_attributes", 0)
                if e.is_symlink() or getattr(s, "st_reparse_tag", 0) == 0xA0000003:  # a shortcut to somewhere else, which could go round in circles
                    continue
                if e.is_dir(follow_symlinks=False):
                    if os.path.normcase(e.path) not in leave and not (added and (e.name.startswith(".") or e.name.lower() in SKIP or marks & 2)):
                        waiting.append(e.path)
                    continue
                kind = os.path.splitext(e.name)[1].lower()
                if not e.is_file(follow_symlinks=False) or e.name.startswith((".", "~$")) or e.name.lower() in ("thumbs.db", "desktop.ini") or kind in (".crdownload", ".part", ".tmp"):
                    continue
                if kind not in KNOWN:
                    note(kind or "no type", e.name)
                elif marks & 0x401000:
                    note("only online", e.name)
                elif added and kind in IMAGES and s.st_size < SMALL:
                    note("tiny", e.name)
                elif s.st_size:
                    out.append((e.path, s.st_size, s.st_mtime_ns))
            except OSError as x:
                note(x.strerror or "could not be opened", e.name)
    return out


def passed_over(over):
    """What was not read, in plain words, without naming hundreds of files."""
    out = []
    for why, names in sorted(over.items(), key=lambda o: -len(o[1])):
        many = len(names) > 3
        if why == "tiny":
            out.append(f"{len(names)} tiny picture{'s' * (len(names) > 1)} passed over, such as icons")
        elif why == "only online":
            out.append((f"{len(names)} files are" if many else ", ".join(names) + ":") + " only in OneDrive's online storage. Choose Always keep on this device in File Explorer, then press Read new files")
        elif why.startswith(".") or why == "no type":
            out += [f"{len(names)} {why.lstrip('.')} files: this kind of file is not supported" if why != "no type" else f"{len(names)} files with no type in their name"] if many else \
                [f"{n}: this kind of file is not supported" for n in names]
        else:
            out += [f"{len(names)} files or folders: {why}"] if many else [f"{n}: {why}" for n in names]
    return out


def all_files(db, folder, over=None):
    """[(path, size, time, its folder, what its pictures are)] from the program's own folder and every folder you added."""
    own, extra = pathlib.Path(folder), linked(db)
    out = [(*f, own, "") for f in walk(own, [p for p, _ in extra], over, added=False)] if own.is_dir() else []
    for root, kind in extra:
        if root.is_dir():
            out += [(*f, root, kind) for f in walk(root, [own, *OURS, *(p for p, _ in extra if p != root)], over)]
    out = _left_in(db, out)
    return sorted(out, key=lambda f: pathlib.Path(f[0]))


# ---------- folders taken off the map ----------
def _flat(path):
    """A path in one form, whichever computer it was written on."""
    flat = str(path).replace("\\", "/").rstrip("/")
    return flat.lower() if re.match(r"[A-Za-z]:|//", flat) else flat


def beneath(path, folder):
    path, folder = _flat(path), _flat(folder)
    return path == folder or path.startswith(folder + "/")


def _parent(path):
    return str(path)[:max(str(path).rfind("/"), str(path).rfind("\\"), 0)]


def _left_in(db, files):
    """Without those in folders taken off the map. A folder you added counts by itself, and so does a file sent with Add files."""
    off = [r[0] for r in db.execute("SELECT path FROM off")]
    if not off:
        return files
    wanted = {_flat(r[0]) for r in db.execute("SELECT path FROM wanted")}
    return [f for f in files if _flat(f[0]) in wanted or not any(beneath(f[0], o) and beneath(o, f[3]) for o in off)]


def on_the_map(db):
    """The files the map uses now. The lists that come with the program have no folder in their name."""
    return [r[0] for r in db.execute("SELECT path FROM files UNION SELECT source FROM pages WHERE source IS NOT NULL") if _parent(r[0])]


def in_folders(root):
    """{folder: how many files are in it and the folders inside it}, for the program's own folder. Shortcuts to other places are left alone."""
    count, waiting, root = {}, [(str(root), ())], str(root)
    while waiting:
        at, above = waiting.pop()
        try:
            with os.scandir(at) as inside:
                items = list(inside)
        except OSError:
            continue
        above += (at,)
        for e in items:
            s = e.stat(follow_symlinks=False)
            if e.is_symlink() or getattr(s, "st_reparse_tag", 0) == 0xA0000003:
                continue
            if e.is_dir(follow_symlinks=False):
                waiting.append((e.path, above))
            elif e.name.lower() not in ("thumbs.db", "desktop.ini"):
                for a in above:
                    count[a] = count.get(a, 0) + 1
    return count


def tree(db, folder, disk=False):
    """[{path, name, depth, files, off, here}]: each folder and subfolder that is on the map or was taken off it, with how many files it gave.

    With `disk`, also those in the program's own folder that hold files. `here` is how many can be erased from it."""
    here = {_flat(k): (k, n) for k, n in in_folders(folder).items()} if disk else {}
    docs, off = on_the_map(db), {_flat(r[0]): r[0] for r in db.execute("SELECT path FROM off")}
    tops = {_flat(p): str(p) for p in [folder, *(p for p, _ in linked(db))] if str(p)}
    count, shown = {}, dict(off)
    holders = {_flat(_parent(d)): _parent(d) for d in docs}
    for d in docs:
        at = _parent(d)
        top = max((t for t in tops if beneath(at, t)), key=len, default=None)
        if top is None:  # from another computer: the highest of the folders its files were in
            top = min((h for h in holders if beneath(at, h)), key=len)
        while True:
            count[_flat(at)] = count.get(_flat(at), 0) + 1
            shown.setdefault(_flat(at), at)
            if _flat(at) == top:
                break
            at = _parent(at)
    for k, (path, _) in here.items():
        shown.setdefault(k, path)
    out = []
    for key in sorted(shown, key=lambda k: k.split("/")):
        above = [k for k in shown if k != key and beneath(key, k)]
        out.append({"path": shown[key], "name": re.split(r"[\\/]", shown[key])[-1] or shown[key], "depth": len(above), "files": count.get(key, 0), "off": key in off, "here": here.get(key, ("", 0))[1]})
    return out


def take_off(db, folder, path=None, remember=True):
    """The files to erase from the map when a folder, or every folder, is taken off it. The files themselves are never touched.

    `remember` keeps the folder off until it is used again. The website has no folders to look in, so there is nothing to keep off."""
    if path is not None and not any(_flat(path) == _flat(t["path"]) for t in tree(db, folder)):
        raise ValueError("That folder is not on the list")
    docs = [d for d in on_the_map(db) if path is None or beneath(d, path)]
    if remember:
        roots = [str(p) for p, _ in linked(db)]
        for p in [path, *(r for r in roots if beneath(r, path))] if path is not None else [str(folder), *roots]:
            db.execute("DELETE FROM off WHERE path=?", (p,))
            for r in db.execute("SELECT path FROM off").fetchall():
                if beneath(r[0], p) and r[0] not in roots:
                    db.execute("DELETE FROM off WHERE path=?", (r[0],))
            for r in db.execute("SELECT path FROM wanted").fetchall():
                if beneath(r[0], p):
                    db.execute("DELETE FROM wanted WHERE path=?", (r[0],))
            db.execute("INSERT INTO off VALUES(?)", (p,))
    return docs


def use_again(db, path=None):
    for r in db.execute("SELECT path FROM off").fetchall():
        if path is None or beneath(r[0], path):
            db.execute("DELETE FROM off WHERE path=?", (r[0],))


def want(db, path):
    """A file sent with Add files is read even if its folder was taken off the map."""
    if any(beneath(path, r[0]) for r in db.execute("SELECT path FROM off")):
        db.execute("INSERT OR IGNORE INTO wanted VALUES(?)", (str(path),))


def may_add(db, folder, path):
    """The folder to link, or an error that says why it cannot be."""
    root = pathlib.Path(str(path).strip().strip('"')).expanduser()
    if not str(path).strip() or not root.is_absolute() or not root.is_dir():
        raise ValueError("That folder was not found. Copy its address from the bar at the top of File Explorer")
    root = root.resolve()
    if root.parent == root:
        raise ValueError("That is a whole drive. Choose a folder on it")
    if {root.parts[1].lower(), root.name.lower()} & SKIP or any(_under(root, p) for p in OURS):
        raise ValueError("That folder belongs to Windows or a program, not to your diary")
    if _under(root, pathlib.Path(folder).resolve()):
        raise ValueError("That folder is already read, because it is inside the Diary files folder")
    if any(os.path.normcase(str(p)) == os.path.normcase(str(root)) for p, _ in linked(db)):
        raise ValueError("That folder has been added already")
    return root


def look(db, folder, path):
    """What adding a folder would read, before anything is read."""
    root, over = may_add(db, folder, path), {}
    own = pathlib.Path(folder).resolve()
    files = walk(root, [own, *OURS, *(p for p, _ in linked(db))], over)
    have = {os.path.normcase(r["path"]) for r in db.execute("SELECT path FROM files")}
    fresh = [f for f in files if os.path.normcase(f[0]) not in have]
    kinds = {}
    for p, _, _ in fresh:
        kind = os.path.splitext(p)[1].lower()
        name = "pictures" if kind in IMAGES else "PDFs" if kind == ".pdf" else "spreadsheets and lists" if kind in formats.SHEETS else \
            "rides and maps" if kind in DATA or kind in formats.MAPS else "emails" if kind == ".eml" else "documents"
        kinds[name] = kinds.get(name, 0) + 1
    slow = kinds.get("pictures", 0) + kinds.get("PDFs", 0)
    return {"path": str(root), "files": len(fresh), "already": len(files) - len(fresh), "kinds": sorted(kinds.items(), key=lambda k: -k[1]),
            "over": passed_over(over), "minutes": round(slow * 2.2 / 60), "room": slow}  # about 2 seconds and 1 MB of preview for each picture


def add_folder(db, folder, path, kind=""):
    if kind not in ("", "Diary pages", "Photos"):
        raise ValueError("Unknown choice")
    root = may_add(db, folder, path)
    db.execute("INSERT INTO folders VALUES(?,?)", (str(root), kind))
    use_again(db, root)
    for r in db.execute("SELECT hash, folder FROM passed").fetchall():  # asked for again, so what was erased or failed gets another go
        if _under(r["folder"], root) or _under(root, r["folder"]):
            db.execute("DELETE FROM passed WHERE hash=?", (r["hash"],))
    return root


def files_from(db, root):
    """The documents on the map that came from a folder you added, not counting another added folder inside it."""
    others = [p for p, _ in linked(db) if p != pathlib.Path(root) and _under(p, root)]
    return [r["path"] for r in db.execute("SELECT path FROM files ORDER BY path") if _under(r["path"], root) and not any(_under(r["path"], o) for o in others)]


def file_hash(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _groups(todo):
    """Small groups, so progress shows and one bad file costs little. A long PDF goes by itself."""
    step, group = 8 if sys.platform == "win32" else 1, []
    for item in todo:
        long = item[0].suffix.lower() == ".pdf" and item[2] > 3_000_000
        if group and (long or len(group) >= step):
            yield group
            group = []
        group.append(item)
        if long:
            yield group
            group = []
    if group:
        yield group


def _open(path, digest, previews):
    """What is in one file, and the pictures in it that still have to be read."""
    kind, jobs = path.suffix.lower(), []
    if kind in IMAGES or kind in WORD or kind == ".pdf":
        return None, [dict(id=digest, path=str(path), preview=str(previews / digest[:24]), type="image" if kind in IMAGES else "word" if kind in WORD else "pdf")]
    if kind in formats.PACKED:
        text, pictures, date = formats.packed(path)
        r = {"text": text, "pictures": [], "date": date}
        for i, (name, data) in enumerate(pictures):
            copy = previews / f"{digest[:24]}-in{i}{pathlib.PurePath(name).suffix.lower()}"
            copy.write_bytes(data)
            r["pictures"].append((copy, photo_facts(data)))
            jobs.append(dict(id=f"{digest}/{i}", path=str(copy), preview=str(copy.with_suffix("")), type="image"))
        return r, jobs
    if kind in formats.SHEETS:
        return {"rows": formats.rows(path)}, jobs
    if kind in formats.MAPS:
        text, as_kind = formats.map_file(path)
        return {"text": text, "as": as_kind}, jobs
    data = path.read_bytes()
    return {"text": formats.rich_text(data) if kind == ".rtf" else formats.web_page(formats.plain(data)) if kind in (".htm", ".html") else formats.plain(data)}, jobs


DAMAGED = "The file is damaged or is not what its name says"


def read_folder(folder, open_db, lock, previews, report, stop=lambda: False, again=True):
    """Reads every file not seen before, here and in the folders you added. `report(done, total, problems, added)` is called as it goes.

    `again` tries files that could not be read last time once more."""
    own = pathlib.Path(folder)
    previews = pathlib.Path(previews)
    previews.mkdir(exist_ok=True)
    db = open_db()
    over, problems, added = {}, [], 0
    try:
        known = {r["hash"]: r["path"] for r in db.execute("SELECT hash,path FROM files")}
        old = {p: h for h, p in known.items()}
        before_now = {r["key"]: r for r in db.execute("SELECT * FROM seen")}
        passed = {r["hash"]: r["why"] for r in db.execute("SELECT * FROM passed")}
        todo, new = [], []
        for name, size, when, root, chosen in all_files(db, folder, over):
            if stop():
                break
            path, key = pathlib.Path(name), hashlib.sha256(name.encode("utf-8", "surrogatepass")).hexdigest()[:32]  # so no file name is left behind
            was = before_now.get(key)
            if was and (was["size"], was["time"]) == (size, when):
                digest = was["hash"]
            else:
                try:
                    digest = file_hash(path)
                except OSError as e:
                    problems.append(f"{path.name}: {e.strerror}")
                    continue
                new.append((key, size, when, digest))
            before = known.get(digest)
            if before and before != name and re.search(r"[\\/]", before) and not os.path.exists(before):  # moved or renamed, not new
                with lock, db:
                    erase.moved(db, before, name)
                known[digest] = name
                old.pop(before, None)
                old[name] = digest
            if digest not in known and not (passed.get(digest) == "erased" and root != own) and (again or passed.get(digest) in (None, "erased")):
                known[digest] = name
                todo.append((path, digest, size, root, chosen))
        problems = passed_over(over) + problems
        report(0, len(todo), problems, added)
        with lock, db:
            db.executemany("INSERT OR REPLACE INTO seen VALUES(?,?,?,?)", new)
            if use_typed(db):
                weeks.apply(db)
                skills.rebuild(db)
        if not todo:
            return added, problems
        places = db.execute("SELECT count(*), max(id) FROM places").fetchone()[:]
        newest = db.execute("SELECT ifnull(max(id),0) FROM pages").fetchone()[0]
        done = 0
        for group in _groups(todo):
            if stop():
                problems.append(f"Stopped with {len(todo) - done} file{'' if len(todo) - done == 1 else 's'} still to read. Press Read new files to carry on")
                break
            jobs, ready = [], {}
            for path, digest, *_ in group:
                try:
                    ready[digest], more = _open(path, digest, previews)
                    jobs += more
                except Exception as e:  # any file at all can be in a folder, so nothing in one may stop the rest
                    ready[digest] = {"error": str(e) if type(e) is ValueError else (e.strerror if isinstance(e, OSError) else None) or DAMAGED}
            results = read_jobs(jobs) if jobs else {}
            for path, digest, _, root, chosen in group:
                r = results.get(digest) or ready[digest] or {"error": DAMAGED}
                why = None
                try:
                    with lock, db:  # all of a file, or none of it
                        if r.get("error"):
                            raise ValueError(DAMAGED if re.search("HRESULT|0x8", r["error"]) else r["error"])
                        if str(path) in old and path.suffix.lower() not in DATA:
                            if db.execute("SELECT 1 FROM pages WHERE source=? AND edited=1", (str(path),)).fetchone():
                                raise ValueError("The file changed, but you have corrected its text here, so your version was kept")
                            db.execute("DELETE FROM pages WHERE source=?", (str(path),))
                        note = _add(db, path, folder_kind(path, root, chosen), r, results, digest)
                        added += 1
                        db.execute("DELETE FROM files WHERE path=?", (str(path),))
                        db.execute("INSERT INTO files(hash,path) VALUES(?,?)", (digest, str(path)))
                        db.execute("DELETE FROM passed WHERE hash=?", (digest,))
                    if note:
                        problems.append(f"{path.name}: {note}")
                except ValueError as e:
                    why = str(e)
                except Exception as e:
                    print(f"{path.suffix} file not read: {type(e).__name__}: {e}", flush=True)  # for finding faults in the program
                    why = DAMAGED
                if why:
                    problems.append(f"{path.name}: {why}")
                    with lock, db:
                        db.execute("INSERT OR REPLACE INTO passed VALUES(?,?,?)", (digest, str(root), why))
                for copy, _ in r.get("pictures", []):
                    copy.unlink(missing_ok=True)
                done += 1
                report(done, len(todo), problems, added)
        with lock, db:
            # Photos and rides read late can help pages read early. New place names can change any page.
            new = {r[0] for r in db.execute("""SELECT e.date FROM entries e JOIN pages p ON p.id=e.page_id
                                               WHERE p.kind='photo' AND p.id>?""", (newest,))}
            dm.rematch(db, None if db.execute("SELECT count(*), max(id) FROM places").fetchone()[:] != places else new)
            use_typed(db)
            weeks.apply(db)
            skills.rebuild(db)
        report(done, len(todo), problems, added)
    finally:
        db.close()
    return added, problems


def use_typed(db):
    """Put in the text that Claude typed for photographed pages. A page you have checked or changed yourself is left alone."""
    before, used = None, 0
    if not (erase.HERE / "typed").is_dir():
        return 0
    for file in sorted((erase.HERE / "typed").glob("*.txt")):  # named after the photos, so in the order they were taken
        row = next((r for r in db.execute("SELECT id, title, facts, checked, edited FROM pages WHERE title LIKE ? AND image IS NOT NULL", (file.stem + ".%",))
                    if pathlib.PurePath(r["title"]).stem == file.stem), None)
        if not row:
            before = None
            continue
        data, facts = file.read_bytes(), json.loads(row["facts"] or "{}")
        stamp = hashlib.sha256(data).hexdigest()
        if facts.get("typed") != stamp and not (row["edited"] and row["checked"]) and not (row["edited"] and "typed" not in facts):
            db.execute("UPDATE pages SET kind='page', checked=0, edited=1, facts=? WHERE id=?", (json.dumps(dict(facts, typed=stamp), ensure_ascii=False), row["id"]))
            dm.fill_page(db, row["id"], data.decode("utf-8-sig"))
            if before and not db.execute("SELECT 1 FROM weeks WHERE page_id=?", (row["id"],)).fetchone():
                db.execute("INSERT OR IGNORE INTO follows VALUES(?,?)", (row["id"], before))
            used += 1
        before = row["id"]
    return used


LONG = 400000  # letters: a few hundred pages of writing


WEB = re.compile(r"https?://|\bwww\.|\w\.(?:com|co\.nz|org|net|govt\.nz)(?:/|\b)", re.I)


def only_named(db, page, always=False):
    """The places on a web page or in an email are only mentioned until you say you went, unless it reads like your own diary."""
    text = " ".join(r[0] for r in db.execute("SELECT text FROM entries WHERE page_id=?", (page,)))
    words = [w.lower() for w in dm.WORD.findall(text)]
    if not always and sum(w in ("i", "we", "my", "our", "me", "us") for w in words) >= max(3, len(words) * .03) and db.execute("SELECT 1 FROM entries WHERE page_id=? AND date IS NOT NULL", (page,)).fetchone():
        return
    for m in db.execute("SELECT DISTINCT m.name FROM mentions m JOIN entries e ON e.id=m.entry_id WHERE e.page_id=?", (page,)).fetchall():
        db.execute("INSERT OR IGNORE INTO visits VALUES(?,?,'mention')", (page, dm.make_key(m["name"])))


def _add(db, path, what, r, results, digest):
    """Puts one file on the map. Returns anything about it worth saying."""
    kind, source, note = path.suffix.lower(), {"source": str(path)}, None
    if kind in DATA or r.get("as"):
        got, skipped = add_data(db, path, r["text"], r.get("as") or kind)
        if not got and not skipped:
            raise ValueError("Nothing usable was found in it")
        return None
    profile = given.from_table(r["rows"], path.name) if "rows" in r else None
    if profile:  # Positions.csv and the like, from a LinkedIn data download
        r = {"text": profile}
    if "rows" in r:  # a list of rides or places if it has positions, otherwise writing with a line for each row
        try:
            got, skipped = add_data(db, path, formats.as_csv(r["rows"]), ".csv")
            if got or skipped and db.execute("SELECT 1 FROM came WHERE doc=?", (str(path),)).fetchone():
                return None
        except ValueError:
            pass
        r["text"] = formats.as_text(r["rows"], lambda c: (dm.read_date(c, None) or (None,))[0] and len(c) <= 25)
        if len(r["rows"]) >= formats.ROWS:
            note = f"only the first {formats.ROWS} rows were read"
    if kind in IMAGES:
        rides = read_checkins(r["pages"][0].get("words") or [])
        if rides:
            for date, trail in rides:
                dm.add_checkin(db, date, trail, None, None, doc=str(path))
            return None
        seen = best_way_up(r["pages"][0])
        if given.is_profile(seen.get("text") or ""):
            seen = dict(seen, text=columns(seen.get("words") or []) or seen["text"])
        page = add_picture(db, path.name, photo_facts(path.read_bytes()), seen, what, **source)
        if not what and (path.name.lower().startswith("screenshot") or WEB.search(r["pages"][0].get("text") or "")):
            only_named(db, page)
        return None
    if kind == ".pdf":
        carry = None
        # In a printed document, a page of only graphs or code is not handwriting waiting to be typed in.
        whole = "\n".join(p["text"] for p in r["pages"])
        profile = given.is_profile(whole)
        if profile:
            whole = "\n".join(columns(p.get("words") or []) or p["text"] for p in r["pages"])
            add_picture(db, path.name, {}, dict(r["pages"][0], text=whole), "page", **source)
            return None
        printed = any(len(dm.WORD.findall(p["text"])) >= PAGE_WORDS and readable(p["text"]) for p in r["pages"])
        for i, p in enumerate(r["pages"]):
            title = path.name if len(r["pages"]) == 1 else f"{path.name}, page {i + 1}"
            page = add_picture(db, title, {}, p, "page", **source)
            if i:
                build(db, page, carry=carry)
            if printed:
                db.execute("UPDATE pages SET checked=1 WHERE id=?", (page,))
            last = db.execute("SELECT date FROM entries WHERE page_id=? ORDER BY id DESC", (page,)).fetchone()
            if last and last["date"]:
                carry = (last["date"], "Date carried over from the page before")
        return None
    made = 0
    text = r["text"].replace("\0", "")
    if len(text) > LONG:
        text, note = text[:LONG], "it is very long, so only the first part was read"
    rides = dm.pasted_checkins(text)
    if len(rides) > 1 and len(rides) * 3 >= len([x for x in text.splitlines() if x.strip()]):
        for date, trail in rides:
            dm.add_checkin(db, date, trail, None, None, doc=str(path))
        return note
    if text.strip():
        page = dm.new_page(db, path.name, **source)
        day = None if given.is_profile(text) else name_date(path.name)
        dm.fill_page(db, page, text, carry=(day, "Date taken from the file name") if day else (r["date"], "Date the email was sent") if r.get("date") else None)
        if kind == ".eml":  # an email names places for many reasons, such as an address under the sender's name
            only_named(db, page, True)
        elif kind in (".htm", ".html", ".mht", ".mhtml"):
            only_named(db, page)
        made = 1
    for i, (copy, facts) in enumerate(r.get("pictures", [])):
        seen = results[f"{digest}/{i}"]
        if not seen.get("error"):
            add_picture(db, f"{path.name}, picture {i + 1}", facts, seen["pages"][0], None, **source)
            made = 1
    if not made:
        raise ValueError("There is no writing in it")
    return note
