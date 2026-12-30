"""Erasing: when a page or file goes, everything that came only from it goes too."""
import csv
import hashlib
import os
import pathlib
import re
import shutil
import sys
import time

import diarymap as dm

HERE = pathlib.Path(__file__).resolve().parent
LISTS = (".csv", ".tsv", ".xlsx", ".xlsm", ".ods", ".geojson", ".json", ".kml", ".kmz")  # can hold place names


def typed_file(title):
    """Where the typed-in text of a photographed page is kept until the map has read the photo."""
    return HERE / "typed" / (pathlib.PurePath(title).stem + ".txt")


def inside(path, root):
    """Is this file one of those in the folder here? A map moved from another computer has paths that are not."""
    try:
        return pathlib.Path(path).is_absolute() and pathlib.Path(path).is_relative_to(root)
    except (ValueError, OSError):
        return False


def gone(db, folder):
    """Files that were read from the folder, or one you added, and are no longer in it. Nothing is erased until a person says so."""
    roots = [pathlib.Path(p) for p in [folder, *(r["path"] for r in db.execute("SELECT path FROM folders"))]]
    roots = [r for r in roots if r.is_dir()]  # a whole folder can be out of reach, such as on an unplugged drive
    kept = {r[0] for r in db.execute("SELECT doc FROM keep")}
    out = []
    for r in db.execute("SELECT path FROM files ORDER BY path").fetchall():
        if r["path"] not in kept and any(inside(r["path"], root) for root in roots) and not pathlib.Path(r["path"]).exists():
            typed = db.execute("SELECT count(*) FROM pages WHERE source=? AND edited=1", (r["path"],)).fetchone()[0]
            out.append({"doc": r["path"], "name": pathlib.Path(r["path"]).name, "typed": typed})
    return out


def moved(db, old, new):
    """The same file under a new name or in another folder: everything known about it follows."""
    for table, column in (("files", "path"), ("pages", "source"), ("skills", "doc"), ("jobs", "doc"), ("exposed", "doc"), ("came", "doc"), ("keep", "doc")):
        db.execute(f"UPDATE OR REPLACE {table} SET {column}=? WHERE {column}=?", (new, old))
    db.execute("UPDATE OR REPLACE homes SET key=? WHERE key=?", ("doc:" + new, "doc:" + old))
    if pathlib.PurePath(old).suffix.lower() in LISTS:
        db.execute("UPDATE places SET source=? WHERE source=?", (new, old))


def _same(root, path):
    """This file and any exact copies of it in the folder, which would otherwise be read again."""
    digest = lambda p: hashlib.sha256(p.read_bytes()).digest()
    size, want = path.stat().st_size, digest(path)
    return [p for p in root.rglob("*") if p.is_file() and p.stat().st_size == size and digest(p) == want]


def recycle(paths, beside):
    """Send files and folders to the Recycle Bin. Where there is none, as on the Pi, they go to a folder called Erased files next to `beside`."""
    paths = [str(p) for p in paths]
    if not paths:
        return
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes as w

        class Job(ctypes.Structure):
            _fields_ = [("hwnd", w.HWND), ("what", w.UINT), ("source", ctypes.c_void_p), ("to", ctypes.c_void_p), ("flags", w.WORD),
                        ("stopped", w.BOOL), ("names", ctypes.c_void_p), ("title", ctypes.c_void_p)]
        text = "\0".join(paths) + "\0\0"
        names = ctypes.create_unicode_buffer(text, len(text))
        # Delete, but so that it can be undone, without questions. Windows still asks if something is too big for the bin.
        job = Job(None, 3, ctypes.cast(names, ctypes.c_void_p), None, 0x40 | 0x10 | 0x4 | 0x400 | 0x4000, False, None, None)
        ctypes.windll.ole32.CoInitialize(None)
        try:
            failed = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(job))
        finally:
            ctypes.windll.ole32.CoUninitialize()
        if failed or job.stopped or any(os.path.lexists(p) for p in paths):
            raise OSError(0, "a file may be open in another program")
    else:
        to = pathlib.Path(beside).parent / "Erased files" / time.strftime("%Y-%m-%d %H%M%S")
        to.mkdir(parents=True)
        for i, p in enumerate(paths):
            shutil.move(p, to / (pathlib.Path(p).name if not (to / pathlib.Path(p).name).exists() else f"{i} {pathlib.Path(p).name}"))


def erase_folder(db, folder, path, expected=None):
    """Erase a subfolder of the program's own folder, or everything in it: its files, their typed-in text and what they put on the map.

    Returns (how many files, page pictures no longer used). `expected` is how many files the person was told about."""
    import reader
    own = pathlib.Path(folder)
    count = {reader._flat(p): (p, n) for p, n in reader.in_folders(own).items()}
    if reader._flat(path) not in count:
        raise ValueError("That folder is not in the Diary files folder, or has no files in it")
    at, n = count[reader._flat(path)]
    if expected is not None and n != expected:
        raise ValueError(f"The folder has changed: it holds {n} files now. Nothing was erased. Look at the list and press the button again")
    whole = reader._flat(at) == reader._flat(own)
    stems, others = set(), set()
    for top, _, names in os.walk(own):
        for name in names:
            (stems if reader.beneath(top, at) else others).add(pathlib.PurePath(name).stem)
    typed = [t for t in (HERE / "typed" / (s + ".txt") for s in stems - others) if t.exists()]
    pictures = erase(db, folder, [d for d in reader.on_the_map(db) if reader.beneath(d, at)], files_too=False)
    for table in ("off", "wanted"):  # so that a folder made again with the same name is read
        for r in db.execute(f"SELECT path FROM {table}").fetchall():
            if reader.beneath(r[0], at):
                db.execute(f"DELETE FROM {table} WHERE path=?", (r[0],))
    recycle([*([p for p in own.iterdir()] if whole else [at]), *typed], own)  # last, so that if it cannot be done nothing is erased
    return n, pictures


def erase(db, folder, docs, files_too=True):
    """Erase what came from these documents, and their files in the folder. Returns the page pictures no longer used.

    Without `files_too` no file is touched, so that a folder taken off the map can be used again later."""
    root, pictures, dates, wide = pathlib.Path(folder), set(), set(), False
    files = []
    for doc in docs:
        number = re.fullmatch(r"page (\d+)", doc)
        where, value = ("id", int(number[1])) if number else ("source", doc)
        pages = db.execute(f"SELECT id, title, image FROM pages WHERE {where}=?", (value,)).fetchall()
        if files_too and not number and inside(doc, root) and pathlib.Path(doc).is_file():
            files += _same(root, pathlib.Path(doc))
        for p in pages:
            pictures.add(p["image"])
            files += [t for t in [typed_file(p["title"])] if files_too and t.exists()]
            dates |= {r["date"] for r in db.execute("SELECT date FROM entries WHERE page_id=?", (p["id"],))}
        db.execute(f"DELETE FROM pages WHERE {where}=?", (value,))  # takes its writing, places, visits and weeks with it
        for p in pages:  # a home you moved or gave dates, but that only this page named
            for h in db.execute("SELECT id, name FROM lived WHERE why=?", (f"Named as your home in {p['title']}",)).fetchall():
                other = db.execute("SELECT p.title FROM entries e JOIN pages p ON p.id=e.page_id WHERE instr(lower(e.text), lower(?)) LIMIT 1", (h["name"],)).fetchone()
                if other:
                    db.execute("UPDATE lived SET why=? WHERE id=?", (f"Named as your home in {other['title']}", h["id"]))
                else:
                    db.execute("DELETE FROM lived WHERE id=?", (h["id"],))
        mine = db.execute("SELECT what, id FROM came WHERE doc=?", (doc,)).fetchall()
        db.execute("DELETE FROM came WHERE doc=?", (doc,))
        for r in mine:
            if not db.execute("SELECT 1 FROM came WHERE what=? AND id=?", (r["what"], r["id"])).fetchone():  # nothing else says so
                table, column = {"checkin": ("checkins", "id"), "known": ("known", "key")}[r["what"]]
                db.execute(f"DELETE FROM {table} WHERE {column}=?", (r["id"],))
                wide = True
        if not number and pathlib.PurePath(doc).suffix.lower() in LISTS:
            name = re.split(r"[\\/]", doc)[-1]  # how an older version kept it
            ours = db.execute("SELECT 1 FROM files WHERE path=?", (name,)).fetchone()  # one of the lists that come with the program
            wide = db.execute("DELETE FROM places WHERE source IN (?,?)", (doc, doc if ours else name)).rowcount > 0 or wide
        if files_too and db.execute("SELECT 1 FROM folders").fetchone():  # its file stays where it is in a folder you added, so it must not come back by itself
            db.execute("INSERT OR REPLACE INTO passed SELECT hash, ?, 'erased' FROM files WHERE path=?", (str(pathlib.PurePath(doc).parent), doc))
        db.execute("DELETE FROM files WHERE path=?", (doc,))
        db.execute("DELETE FROM exposed WHERE doc=?", (doc,))
        db.execute("DELETE FROM jobs WHERE doc=?", (doc,))  # one that another document names too is found there again
        db.execute("DELETE FROM keep WHERE doc=?", (doc,))
        db.execute("DELETE FROM homes WHERE key=?", ("doc:" + doc,))
    # Positions you gave trails that no check-in names any more. The ones in my-trails.csv are a list to look things up in.
    listed = HERE / "places" / "my-trails.csv"
    known = {dm.trail_key(r["name"]) for r in csv.DictReader(listed.read_text("utf-8").splitlines())} if listed.exists() else set()
    for r in db.execute("SELECT key FROM trails WHERE key NOT IN (SELECT key FROM checkins)").fetchall():
        if r["key"] not in known:
            db.execute("DELETE FROM trails WHERE key=?", (r["key"],))
    db.execute("DELETE FROM homes WHERE key LIKE 'trail:%' AND substr(key,7) NOT IN (SELECT key FROM checkins)")
    dm.rematch(db, None if wide else dates)
    for path in files:  # last, so that if a file cannot be deleted nothing is erased
        path.unlink(missing_ok=True)
    used = {r[0] for r in db.execute("SELECT image FROM pages WHERE image IS NOT NULL")}
    return {p for p in pictures if p} - used


def from_before(db):
    """Maps made before this was kept: work out which file each check-in and known trail came from."""
    db.execute("""INSERT OR IGNORE INTO came SELECT 'known', k.key, p.source FROM known k JOIN pages p ON p.title=k.picture
                  WHERE p.source IS NOT NULL AND k.key NOT IN (SELECT id FROM came WHERE what='known')""")
    waiting = db.execute("SELECT id FROM checkins WHERE NOT ifnull(sample,0) AND CAST(id AS TEXT) NOT IN (SELECT id FROM came WHERE what='checkin')").fetchall()
    if waiting:
        lists = [r["path"] for r in db.execute("SELECT path FROM files WHERE path NOT IN (SELECT source FROM pages WHERE source IS NOT NULL)") if re.search(r"[\\/]", r["path"])]
        for r in waiting:  # with more than one possible file it is not known, so they are kept until removed by hand
            db.execute("INSERT INTO came VALUES('checkin',?,?)", (str(r["id"]), lists[0] if len(lists) == 1 else "not known"))
