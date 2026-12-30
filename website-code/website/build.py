"""Makes the folder to drag onto Netlify. It holds the program and public place names, and nothing of yours."""
import gzip
import json
import pathlib
import re
import shutil
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
MAP, DROP = HERE.parent / "diary-map", HERE / "Drag this folder"
OUT = DROP / "site"  # what visitors get. The rest of the folder is the part that keeps the locked boxes
sys.dont_write_bytecode = True
sys.path.insert(0, str(MAP))
import diarymap as dm  # noqa: E402

PUBLIC = ("places-nz.csv", "places-au.csv", "trails-nz.csv", "universities.csv", "airports.csv", "spots-nz.csv")
PROGRAM = ("app.py", "diarymap.py", "erase.py", "food.py", "formats.py", "given.py", "reader.py", "skills.py", "story.py", "weeks.py",
           "sample/sample-page.txt", "sample/sample-places.csv", "sample/sample-checkins.csv")

shutil.rmtree(DROP, ignore_errors=True)
OUT.mkdir(parents=True)
page = (MAP / "index.html").read_text("utf-8")
script = re.search(r"<script>\n(.*?)</script>", page, re.S)
page = page.replace(script[0], '<script src="site.js"></script>\n<script src="page.js"></script>')
page = page.replace("</style>", "#door{border:0;height:fit-content;margin:auto;border-radius:8px;padding:24px;max-width:420px}#door::backdrop{background:#dfe6e1}#door form{display:grid;gap:12px}#door h1,#door p{margin:0}#door input[type=password]{display:block;width:100%;box-sizing:border-box;font:inherit;padding:8px;margin-top:4px}\n</style>", 1)
(OUT / "index.html").write_text(page, "utf-8", newline="\n")
(OUT / "page.js").write_text(script[1], "utf-8", newline="\n")
for name in ("site.js", "engine.js"):
    shutil.copyfile(HERE / name, OUT / name)
(DROP / "netlify" / "functions").mkdir(parents=True)
shutil.copyfile(HERE / "store.mjs", DROP / "netlify" / "functions" / "store.mjs")
shutil.copyfile(HERE / "door.mjs", DROP / "door.mjs")
(DROP / "netlify.toml").write_text('[build]\n  publish = "site"\n  command = "echo ready"\n\n[functions]\n  directory = "netlify/functions"\n  node_bundler = "esbuild"\n', "utf-8", newline="\n")
(DROP / "package.json").write_text(json.dumps({"private": True, "type": "module", "dependencies": {"@netlify/blobs": "11.1.15"}}, indent=2) + "\n", "utf-8", newline="\n")
headers = json.loads(re.search(r"export const HEADERS = (\{.*?\n\});", (HERE / "door.mjs").read_text("utf-8"), re.S)[1])
(OUT / "_headers").write_text("/*\n" + "".join(f"  {k}: {v}\n" for k, v in headers.items()), "utf-8", newline="\n")
program = {name: (MAP / name).read_text("utf-8-sig") for name in PROGRAM}
program["engine.py"] = (HERE / "engine.py").read_text("utf-8")
(OUT / "program.json").write_text(json.dumps(program), "ascii")
with tempfile.TemporaryDirectory() as tmp:
    path = pathlib.Path(tmp) / "base.db"
    db = dm.connect(path)
    with db:
        for name in PUBLIC:
            dm.import_places(db, name, (MAP / "places" / name).read_text("utf-8-sig"))
            db.execute("INSERT INTO files VALUES(?,?)", (f"{name} {(MAP / 'places' / name).stat().st_size} v{dm.NAMES}", name))
    db.execute("CREATE INDEX IF NOT EXISTS tmp_names ON names(place_id)")
    drop = db.execute("SELECT name FROM sqlite_master WHERE type='index' AND sql NOT NULL").fetchall()
    db.execute("UPDATE places SET lat=round(lat*100000), lon=round(lon*100000)")  # whole numbers take half the room. engine.start turns them back
    db.execute("CREATE TABLE odd AS SELECT id FROM places p WHERE NOT EXISTS (SELECT 1 FROM names WHERE place_id=p.id AND key=lower(p.name))")
    db.execute("DELETE FROM names WHERE key=(SELECT lower(name) FROM places WHERE id=place_id)")  # engine.start puts these back too
    for (name,) in drop:
        db.execute(f"DROP INDEX {name}")  # a third of the size, and the website makes them again when it opens
    db.commit()
    db.execute("VACUUM")
    db.close()
    (OUT / "places.bin").write_bytes(gzip.compress(path.read_bytes(), 9, mtime=0))
shutil.make_archive(str(HERE / "Or upload this"), "zip", DROP)  # the same thing as one file
for f in sorted(DROP.rglob("*")):
    if f.is_file():
        print(f"{f.stat().st_size / 1e6:6.2f} MB  {f.relative_to(DROP).as_posix()}")