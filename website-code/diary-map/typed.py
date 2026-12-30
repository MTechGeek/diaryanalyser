"""For Claude, reading diary pages that this computer cannot: what still has to be typed in, and saving it.

  typed.py list                       every diary page in order, and whether it has been typed in
  typed.py save PAGE FILE [AFTER]     save the text in FILE as page number PAGE, which follows on from page AFTER

Pages stay under "Check pages" until a person has looked at them. Words that could not be read for certain are written [like this?].
"""
import json
import pathlib
import sys
import urllib.error
import urllib.request

import app
import diarymap as dm
import skills
import weeks

HERE = pathlib.Path(__file__).resolve().parent


def pages(db):
    """Diary pages with a picture, in the order they were photographed, then by name."""
    natural = lambda s: [int(p) if p.isdigit() else p.lower() for p in dm.re.split(r"(\d+)", s)]
    rows = [dict(r) for r in db.execute("""SELECT id, title, source, image, facts, edited, checked, EXISTS(SELECT 1 FROM entries e WHERE e.page_id=pages.id) written
                                          FROM pages WHERE kind='page' AND image IS NOT NULL""")]
    when = lambda r: weeks.shot(r["title"], json.loads(r["facts"] or "{}"))
    return sorted(rows, key=lambda r: (when(r) is None, str(when(r) or ""), natural(r["title"])))


def change(db_path, path, body):
    """Through the map if it is open, so that the two do not get in each other's way."""
    try:
        ask = urllib.request.Request("http://127.0.0.1:8080" + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
        return json.load(urllib.request.urlopen(ask, timeout=120))
    except urllib.error.HTTPError as e:
        raise SystemExit("The map said: " + json.load(e)["error"])
    except urllib.error.URLError:
        db = dm.connect(db_path)
        try:
            with db:
                out = app.act(db, path, body)
                weeks.apply(db)
                skills.rebuild(db)
            return out
        finally:
            db.close()


if __name__ == "__main__":
    if sys.argv[1:2] == ["save"]:
        page, text = int(sys.argv[2]), pathlib.Path(sys.argv[3]).read_text("utf-8-sig")
        change(HERE / "diary.db", "/api/page/text", {"id": page, "text": text, "unsure": True})
        if len(sys.argv) > 4:
            change(HERE / "diary.db", "/api/follows", {"page": page, "after": int(sys.argv[4])})
        print("Saved page", page)
    else:
        db = dm.connect(HERE / "diary.db")
        for r in pages(db):
            print(r["id"], "checked" if r["checked"] else "typed" if r["edited"] else "read here" if r["written"] else "TO DO", r["title"], HERE / "previews" / r["image"], sep=" | ")
        db.close()
