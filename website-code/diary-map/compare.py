"""Says what one map has that another does not, so nothing is replaced by surprise:  compare.py PI-MAP PC-MAP"""
import datetime
import os
import sqlite3
import sys


def rows(path, question):
    db = sqlite3.connect(path)
    try:
        return {tuple(r) for r in db.execute(question)}
    except sqlite3.Error:  # an older map without this part
        return set()
    finally:
        db.close()


def differences(old, new):
    """[(what, number only in the old map, examples)]"""
    out = []
    for what, question in (("pages", "SELECT title FROM pages WHERE NOT ifnull(sample,0)"),
                           ("pages typed in or corrected", "SELECT p.title, group_concat(e.text, ' ') FROM pages p JOIN entries e ON e.page_id=p.id WHERE p.edited=1 GROUP BY p.id"),
                           ("check-ins", "SELECT name, date FROM checkins WHERE NOT ifnull(sample,0)"),
                           ("places you confirmed or removed", "SELECT m.name, m.status, p.title FROM mentions m JOIN entries e ON e.id=m.entry_id JOIN pages p ON p.id=e.page_id WHERE m.status IN ('confirmed','ignored')"),
                           ("trails you placed", "SELECT key FROM trails"),
                           ("things learned that you kept or removed", "SELECT name, status FROM skills WHERE status!='suggested'")):
        only = sorted(rows(old, question) - rows(new, question), key=str)
        if only:
            out.append((what, len(only), ", ".join(str(r[0]) for r in only[:5])))
    return out


if __name__ == "__main__":
    print("The Pi's map was last changed on", datetime.datetime.fromtimestamp(os.path.getmtime(sys.argv[1])).strftime("%d %B %Y at %H:%M") + ".")
    found = differences(*sys.argv[1:3])
    for what, n, some in found:
        print(f"  Only on the Pi: {n} {what} ({some})")
    print("If you want to keep those, press Enter below." if found else "It has nothing that the PC's map is missing, so it is safe to type pc.")
