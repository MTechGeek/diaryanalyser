"""Pages photographed together, and whether they are probably from one week of writing.

Photos taken seconds apart show one sitting, not one week. So the guess is only made when the writing gives
nothing against it, and a person can always set the week by hand.
"""
import datetime as dt
import json
import re

import diarymap as dm
import story

GAP = 60  # seconds between one photo and the next
EXACT, GUESS, YOURS, FOLLOWS, WRITTEN = 0, 1, 2, 3, 4  # entries.week: a real date, the program's guess, the week you gave, worked out from the page before, a week written on the page
UNDATED = "No date found"
CARRIED = "Taken as the same day the page before it ends on"
# A weekday at the start of a line, standing alone or followed by a mark: "Monday", "- Tues: went ..."
HEADER = re.compile(r"^\s*[-–—*]?\s*(mon|tue|wed|thu|fri|sat|sun)(?:day|s|sday|nesday|rs|rsday|urday)?\s*(?:$|[-:.,–—])", re.I | re.M)


def shot(title, facts):
    """When the page was photographed, to the second, or None."""
    m = re.search(r"(?<!\d)((?:19|20)\d{6})[-_]?(\d{6})(?!\d{4})", title)
    for text, form in ((facts.get("time"), "%Y-%m-%dT%H:%M:%S"), (m and m[1] + m[2], "%Y%m%d%H%M%S")):
        try:
            if text:
                return dt.datetime.strptime(text, form)
        except ValueError:
            pass
    return None


def monday(date):
    d = dt.date.fromisoformat(date)
    return (d - dt.timedelta(days=d.weekday())).isoformat()


def judge(entries):
    """('same' | 'unsure', reason, date in that week or None) for the pages of one sitting, in order."""
    if any(not e for e in entries):
        return "unsure", "Some of these pages have not been typed in yet, so their dates are not known", None
    rows = [r for e in entries for r in e]
    dates = sorted(r["date"] for r in rows if r["date"] and not r["week"])
    if any("not possible" in (r["note"] or "") or "No year" in (r["note"] or "") for r in rows):
        return "unsure", "A date on these pages could not be worked out", None
    if dates and monday(dates[0]) != monday(dates[-1]):
        return "unsure", "The dates written on these pages are from more than one week", None
    days = [dm.DAYS.index(m[1].lower()) for r in rows for m in HEADER.finditer(r["text"])]
    if sum((b - a) % 7 or 7 for a, b in zip(days, days[1:])) >= 7:
        return "unsure", "The weekday headings run past one week", None
    return "same", "Photographed within a minute of each other, and nothing written on them says otherwise", dates[0] if dates else None


def groups(db):
    """Every set of two or more diary pages photographed one straight after another."""
    shots = []
    for r in db.execute("SELECT id, title, facts FROM pages WHERE kind='page' AND image IS NOT NULL"):
        when = shot(r["title"], json.loads(r["facts"] or "{}"))
        if when:
            shots.append((when, r["id"], r["title"]))
    chains = []
    for s in sorted(shots):
        if chains and (s[0] - chains[-1][-1][0]).total_seconds() <= GAP:
            chains[-1].append(s)
        else:
            chains.append([s])
    out, said = [], {r["page_id"]: r["start"] for r in db.execute("SELECT * FROM weeks")}
    after = {r["page_id"] for r in db.execute("SELECT page_id FROM follows")}
    for chain in chains:
        if len(chain) < 2 or all(c[1] in after for c in chain[1:]):  # their order is known, so there is nothing to ask
            continue
        ids = [c[1] for c in chain]
        entries = [db.execute("SELECT date, note, text, week FROM entries WHERE page_id=? ORDER BY id", (i,)).fetchall() for i in ids]
        state, why, date = judge(entries)
        if all(i in said for i in ids):
            state = "yours"
        out.append({"pages": ids, "titles": [c[2] for c in chain], "state": state, "why": why, "week": monday(date) if date else None})
    return out


def carry(db, page, before, how, week=None):
    """Date a page with no date of its own from the page before it: its day names carry on from that page's last day."""
    rows = db.execute("SELECT date, text, week FROM entries WHERE page_id=? ORDER BY id", (before,)).fetchall() if before else []
    last = story.last_day(rows)
    first = db.execute("SELECT text FROM entries WHERE page_id=? AND date IS NULL AND note=? ORDER BY id", (page, UNDATED)).fetchone()
    if first and (last or week):
        sure = [r["date"] for r in rows if r["date"] and (r["week"] == EXACT)]
        if how == FOLLOWS and last in sure and not story.markers(first["text"]):  # it simply runs on from a dated day
            db.execute("UPDATE entries SET date=?, note=?, week=0 WHERE page_id=? AND date IS NULL AND note=?", (last, CARRIED, page, UNDATED))
            return
        start = monday(story.carry_on(first["text"], last)) if last else week
        db.execute("UPDATE entries SET date=?, note='', week=? WHERE page_id=? AND date IS NULL AND note=?", (start, how, page, UNDATED))


def follow(db, page, after):
    """A person says this page comes straight after another one."""
    db.execute("DELETE FROM follows WHERE page_id=?", (page,))
    if after:
        at, seen = after, {page}
        while at:
            if at in seen:
                raise ValueError("Those pages would follow each other in a circle")
            seen.add(at)
            row = db.execute("SELECT after FROM follows WHERE page_id=?", (at,)).fetchone()
            at = row and row["after"]
        db.execute("DELETE FROM weeks WHERE page_id=?", (page,))
        db.execute("INSERT INTO follows VALUES(?,?)", (page, after))


def apply(db):
    """Give undated writing its week: first the weeks a person set, then the guesses. Safe to repeat."""
    before = {r["id"]: (r["date"], r["week"]) for r in db.execute("SELECT id, date, week FROM entries WHERE week NOT IN (0,4) OR note=?", (CARRIED,))}
    db.execute("UPDATE entries SET date=NULL, note=?, week=0 WHERE week NOT IN (0,4) OR note=?", (UNDATED, CARRIED))
    said = db.execute("SELECT page_id, start FROM weeks").fetchall()
    for r in said:
        if r["start"]:
            db.execute("UPDATE entries SET date=?, note='', week=? WHERE page_id=? AND date IS NULL", (r["start"], YOURS, r["page_id"]))
    done = {r["page_id"] for r in said}
    after = {r["page_id"]: r["after"] for r in db.execute("SELECT * FROM follows")}
    for g in groups(db):
        if g["state"] == "same" and g["week"]:
            for previous, i in zip([None, *g["pages"]], g["pages"]):
                if i not in done and i not in after:
                    carry(db, i, previous, GUESS, g["week"])
    waiting = {i for i in after if i not in done}
    for i in list(waiting):  # a page can follow one that itself follows another, so the first in line goes first
        line = []
        while i in waiting:
            waiting.discard(i)
            line.append(i)
            i = after[i]
        for i in reversed(line):
            carry(db, i, after[i], FOLLOWS)
    for r in db.execute("SELECT id, date, text, week FROM entries").fetchall():
        if (r["date"], r["week"]) != before.get(r["id"], (r["date"], 0)):
            dm.save_mentions(db, r["id"], None if r["week"] else r["date"], r["text"])


def choose(db, pages, date):
    """A person says these pages are from the week of `date`, or (no date) that they do not belong together."""
    start = monday(date) if date else ""
    for p in pages:
        db.execute("INSERT OR REPLACE INTO weeks VALUES(?,?)", (int(p), start))
        db.execute("DELETE FROM follows WHERE page_id=?", (int(p),))
