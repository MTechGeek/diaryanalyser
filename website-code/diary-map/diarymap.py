"""Reads diary text, finds dates and places, and decides where each place is.

Standard library only. Nothing here uses the network.
"""
import csv
import datetime as dt
import difflib
import functools
import io
import json
import math
import os
import pathlib
import re
import sqlite3
import unicodedata
import xml.etree.ElementTree as ET

SCHEMA = """
CREATE TABLE IF NOT EXISTS pages(id INTEGER PRIMARY KEY, title TEXT, sample INTEGER DEFAULT 0,
  kind TEXT DEFAULT 'text', checked INTEGER DEFAULT 1, edited INTEGER DEFAULT 0, image TEXT, source TEXT, facts TEXT);
CREATE TABLE IF NOT EXISTS files(hash TEXT PRIMARY KEY, path TEXT);
CREATE TABLE IF NOT EXISTS entries(id INTEGER PRIMARY KEY, page_id INTEGER REFERENCES pages ON DELETE CASCADE,
  date TEXT, note TEXT, text TEXT, week INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS mentions(id INTEGER PRIMARY KEY, entry_id INTEGER REFERENCES entries ON DELETE CASCADE,
  name TEXT, start INTEGER, len INTEGER, lat REAL, lon REAL, status TEXT, why TEXT, candidates TEXT);
CREATE TABLE IF NOT EXISTS places(id INTEGER PRIMARY KEY, name TEXT, kind TEXT, region TEXT,
  lat REAL, lon REAL, source TEXT);
CREATE TABLE IF NOT EXISTS names(key TEXT, place_id INTEGER REFERENCES places ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS checkins(id INTEGER PRIMARY KEY, date TEXT, name TEXT, key TEXT,
  lat REAL, lon REAL, track TEXT, sample INTEGER DEFAULT 0, near TEXT);
CREATE TABLE IF NOT EXISTS trails(key TEXT PRIMARY KEY, lat REAL, lon REAL);
CREATE TABLE IF NOT EXISTS skills(id INTEGER PRIMARY KEY, doc TEXT, title TEXT, date TEXT, name TEXT, kind TEXT, prefix TEXT,
  count INTEGER, cut TEXT, place TEXT, lat REAL, lon REAL, why TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS known(key TEXT PRIMARY KEY, name TEXT, lat REAL, lon REAL, why TEXT, picture TEXT, state TEXT DEFAULT 'known');
CREATE TABLE IF NOT EXISTS weeks(page_id INTEGER PRIMARY KEY REFERENCES pages ON DELETE CASCADE, start TEXT);
CREATE TABLE IF NOT EXISTS visits(page_id INTEGER REFERENCES pages ON DELETE CASCADE, key TEXT, how TEXT, PRIMARY KEY(page_id, key));
CREATE TABLE IF NOT EXISTS means(page_id INTEGER REFERENCES pages ON DELETE CASCADE, said TEXT, place TEXT);
CREATE TABLE IF NOT EXISTS houses(page_id INTEGER REFERENCES pages ON DELETE CASCADE, name TEXT, place TEXT, since TEXT, until TEXT, guess INTEGER);
CREATE TABLE IF NOT EXISTS ways(page_id INTEGER REFERENCES pages ON DELETE CASCADE, day TEXT, route TEXT);
CREATE TABLE IF NOT EXISTS orders(page_id INTEGER REFERENCES pages ON DELETE CASCADE, day TEXT, places TEXT, PRIMARY KEY(page_id, day));
CREATE TABLE IF NOT EXISTS follows(page_id INTEGER PRIMARY KEY REFERENCES pages ON DELETE CASCADE, after INTEGER REFERENCES pages ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS exposed(doc TEXT, name TEXT, how TEXT, PRIMARY KEY(doc, name));
CREATE TABLE IF NOT EXISTS lived(id INTEGER PRIMARY KEY, name TEXT, lat REAL, lon REAL, since TEXT, until TEXT, wide INTEGER DEFAULT 0, status TEXT, why TEXT);
CREATE TABLE IF NOT EXISTS homes(key TEXT PRIMARY KEY, name TEXT, lat REAL, lon REAL);
CREATE TABLE IF NOT EXISTS came(what TEXT, id TEXT, doc TEXT, PRIMARY KEY(what, id, doc));
CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, name TEXT, role TEXT, kind TEXT, since TEXT, until TEXT, place TEXT, lat REAL, lon REAL,
  why TEXT, doc TEXT, found TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS learnt(page_id INTEGER REFERENCES pages ON DELETE CASCADE, said TEXT, name TEXT, place TEXT);
CREATE TABLE IF NOT EXISTS helped(page_id INTEGER REFERENCES pages ON DELETE CASCADE, said TEXT, name TEXT, place TEXT);
CREATE TABLE IF NOT EXISTS settings(name TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS roles(page_id INTEGER REFERENCES pages ON DELETE CASCADE, line TEXT);
CREATE TABLE IF NOT EXISTS keep(doc TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS folders(path TEXT PRIMARY KEY, kind TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS off(path TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS wanted(path TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS seen(key TEXT PRIMARY KEY, size INTEGER, time INTEGER, hash TEXT);
CREATE TABLE IF NOT EXISTS passed(hash TEXT PRIMARY KEY, folder TEXT, why TEXT);
CREATE INDEX IF NOT EXISTS i_names ON names(key);
CREATE INDEX IF NOT EXISTS i_names_place ON names(place_id);
CREATE INDEX IF NOT EXISTS i_entries ON entries(page_id);
CREATE INDEX IF NOT EXISTS i_mentions ON mentions(entry_id);
CREATE INDEX IF NOT EXISTS i_checkins ON checkins(date);
CREATE INDEX IF NOT EXISTS i_checkins_key ON checkins(key);
"""

RULES = 8  # raise this when places are chosen in a new way, and every map is gone over again at the next start


def connect(path):
    db = sqlite3.connect(path, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA secure_delete=ON")  # what is erased is wiped from the file, not only hidden
    db.executescript(SCHEMA)
    if "near" not in [r["name"] for r in db.execute("PRAGMA table_info(checkins)")]:
        db.execute("ALTER TABLE checkins ADD near TEXT")
    if "week" not in [r["name"] for r in db.execute("PRAGMA table_info(entries)")]:
        db.execute("ALTER TABLE entries ADD week INTEGER DEFAULT 0")
    if "used" not in [r["name"] for r in db.execute("PRAGMA table_info(checkins)")]:
        db.execute("ALTER TABLE checkins ADD used TEXT")
    if "week" not in [r["name"] for r in db.execute("PRAGMA table_info(skills)")]:
        db.execute("ALTER TABLE skills ADD week INTEGER DEFAULT 0")
    have = [r["name"] for r in db.execute("PRAGMA table_info(skills)")]
    for name in ("entry_id INTEGER", "start INTEGER", "len INTEGER", "how TEXT", "flight TEXT", "home INTEGER DEFAULT 0", "job INTEGER", "since TEXT", "until TEXT"):
        if name.split()[0] not in have:
            db.execute("ALTER TABLE skills ADD " + name)
    return db


# ---------- names ----------
WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*")
MAX_WORDS = 6
SHORT = {"mt": "mount", "st": "saint", "chch": "christchurch"}


@functools.lru_cache(maxsize=50000)
def fold(word):
    """Lower case, no macrons, no possessive, Mt = Mount."""
    w = "".join(c for c in unicodedata.normalize("NFKD", word) if not unicodedata.combining(c)).lower()
    w = re.sub(r"['’]s$", "", w).replace("’", "'")
    return SHORT.get(w, w)


def make_key(name):
    return " ".join(fold(w) for w in WORD.findall(name))


def trail_key(name):
    """'Styx Loop' and 'Styx Loop #2' are two trails, so the number is kept."""
    number = re.search(r"#\s*(\d+)", name)
    return make_key(name) + (f" #{number[1]}" if number else "")


def aliases(name):
    """'Lake Tikitapu (Blue Lake)' and 'Aoraki / Mount Cook' can be written either way."""
    parts = [name] + re.split(r"\s*/\s*|\s*[()]\s*", name)
    for p in list(parts):  # University of Adelaide = Adelaide University = Adelaide Uni
        m = re.fullmatch(r"(?:The )?University of ([\w ]+)", p) or re.fullmatch(r"(?:The )?([\w ]+) University", p)
        if m:
            parts += [f"University of {m[1]}", f"{m[1]} University", f"{m[1]} Uni"]
    return {k for k in map(make_key, parts) if len(k) > 2}


# Streets, shops, cafes, halls and the like. Thousands share a name, so they only count close to somewhere you were.
NEARBY = ("Street", "Spot", "Your spot")
NAMES = 2  # raise this when names are filed in a new way, and the lists are loaded again at the next start
STREET = {"saint": "street", "rd": "road", "ave": "avenue", "av": "avenue", "dr": "drive", "tce": "terrace", "cres": "crescent", "pl": "place",
          "ln": "lane", "ct": "court", "hwy": "highway", "pde": "parade", "gr": "grove", "cl": "close"}
SIDE = {"north", "south", "east", "west"}
TAIL = re.compile(r"(?: (?:the|and|n|fish|chips|chip|shop|store|takeaway|takeaways|restaurant|cafe|bar|pub|grill|kitchen|eatery|pizza|pizzeria|bakery|burgers|indian|thai|chinese|"
                  r"kebabs|sushi|coffee|house|dairy|foods?|catering|limited|ltd|new zealand|nz|movie theatres?|cinemas?))+$")


def street_key(key):
    """'warangi saint' (from Warangi St) and 'devon st west' are the streets warangi street and devon street west."""
    words = key.split()
    last = len(words) - (2 if len(words) > 2 and words[-1] in SIDE else 1)
    if last > 0:
        words[last] = STREET.get(words[last], words[last])
    return " ".join(words)


TRAIL_TAIL = re.compile(r"(?: (?:dh|downhill|uphill|upper|lower|track|trail|loop|exit|entry|entrance|access|climb|figure))+$")


def trail_short(key):
    """'Corners - Upper' is written as Corners, and Example Loop as Example Track. Only used on a day of riding beside it."""
    return "~" + TRAIL_TAIL.sub("", key)


def nearby_aliases(name):
    """Marinovich's Seafood Restaurant is also Marinovichs, and Oppies Fish & Chips is also Oppies."""
    out = set()
    for whole in (name, re.sub(r"['’]s\b", "s", name)):
        for k in {make_key(whole), *map(make_key, re.split(r"\s*/\s*|\s*[()]\s*|\s+[-–|@]\s+", whole))}:
            for form in (k, TAIL.sub("", k)):
                if len(form) > 2:
                    out.add(street_key(re.sub(r"^the ", "", form)))
    return out


# ---------- dates ----------
MONTHS = {m: i + 1 for i, m in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split())}
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
_WD = r"(?:(?P<wd>mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,?\s+)?"
_MON = r"(?P<mon>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?"
_YR = r"(?:,?\s+(?P<y>\d{4}|['’]\d\d)\b)?"
DATE_FORMS = [re.compile(r"^\s*" + _WD + p, re.I) for p in (
    r"(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})\b",
    r"(?P<d>\d{1,2})[/.](?P<m>\d{1,2})[/.](?P<y>\d{4}|\d\d)\b",
    r"(?P<d>\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MON + _YR,
    _MON + r"\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?\b" + _YR,
)]


def read_date(line, year):
    """Returns (iso date or None, note, characters used), or None if the line has no date heading."""
    for form in DATE_FORMS:
        m = form.match(line)
        if not m:
            continue
        g = m.groupdict()
        month = int(g["m"]) if g.get("m") else MONTHS[g["mon"][:3].lower()]
        note, y = "", g.get("y")
        if y:
            y = int(re.sub(r"\D", "", y))
            if y < 100:
                y += 2000 if y <= dt.date.today().year % 100 else 1900
        elif year:
            y, note = year, "Year assumed"
        else:
            return None, "No year on the page", m.end()
        try:
            d = dt.date(y, month, int(g["d"]))
        except ValueError:
            return None, "Date is not possible: " + m.group(0).strip(), m.end()
        if g["wd"] and DAYS[d.weekday()] != g["wd"].lower():
            note = (note + ". " if note else "") + "Weekday does not match the date"
        return d.isoformat(), note, m.end()
    return None


WEEK = "Week written on the page"
WEEK_OF = re.compile(r"^\s*week of\s+(.+)$", re.I)
UNTIL = re.compile(r"^\s*(?:[-–—]+|to|until)\s*(.+)$", re.I)


FIRST_OF = "The first of the days written on the page"


def read_week(line, year):
    """The Monday of a week written as 'Week of 17/2/20' or '24/2/20 - 1/3/20', or None."""
    m = WEEK_OF.match(line)
    first = read_date(m[1] if m else line, year)
    if not first or not first[0]:
        return None
    day = dt.date.fromisoformat(first[0])
    if not m:
        rest = UNTIL.match(line[first[2]:])
        last = rest and read_date(rest[1], day.year)
        if not last or not last[0] or not 1 <= (dt.date.fromisoformat(last[0]) - day).days <= 8 or rest[1][last[2]:].strip(" .:"):
            return None
        if day.weekday() == 6:  # a week written from its Sunday
            day += dt.timedelta(days=1)
    return (day - dt.timedelta(days=day.weekday())).isoformat()


def split_entries(text, year=None, carry=None):
    """A line that starts with a date starts a new entry. Day comes before month.

    `carry` is (date, note) for writing that comes before the first date.
    """
    import story  # it needs this file too
    entries, few = [], {}  # `few` are the headings for two to four days, such as a weekend
    if carry and not year:
        year = int(carry[0][:4])
    for line in text.replace("\r\n", "\n").split("\n"):
        week = read_week(line, year)
        if week:
            year = int(week[:4])
            entries.append([week, WEEK, ""])
            first = read_date(line, year)[0] if not WEEK_OF.match(line) else week
            last = first != week and read_date(UNTIL.match(line[read_date(line, year)[2]:])[1], year)[0]
            if last and (dt.date.fromisoformat(last) - dt.date.fromisoformat(first)).days <= 3:
                few[len(entries) - 1] = first
            continue
        found = read_date(line, year)
        if not found and len(line.strip()) <= 35:
            # A misread weekday ("Sa+mrday 14 March 2015"): look past the first word, but only with a full date.
            rest = line.strip().partition(" ")[2]
            found = read_date(rest, None)
            if found and found[0]:
                line, found = rest, (found[0], "First word of the date was not readable", found[2])
            else:
                found = None
        if found:
            date, note, used = found
            if date:
                year = int(date[:4])
            entries.append([date, note, line[used:].lstrip(" :.-–—,\t") + "\n"])
        elif entries:
            entries[-1][2] += line + "\n"
        elif line.strip():
            entries.append([*(carry or (None, "No date found")), line + "\n"])
    for one, after in zip(entries, entries[1:]):  # "Beach trip" just above the first date of the trip is its title
        title = after[0] and re.search(r"(?:^|\n)[ ]*\n([^\n\-–—•*(]{3,45})\s*$", one[2])
        if title and re.search(r"\b(?:trip|tramp|camp|holiday|weekend|race|ride)\b", title[1], re.I) and one[2][:title.start(1)].strip():
            one[2], after[2] = one[2][:title.start(1)], title[1].strip() + "\n" + after[2]
    for k, first in few.items():  # nothing under it says which day, so it is the first of them, and not the Monday before
        text = entries[k][2]
        if not story.markers(text) and not story.soft_days(text) and not story.written(text, first):
            entries[k][:2] = first, FIRST_OF
    return [(d, n, t.strip()) for d, n, t in entries if t.strip()]


# ---------- matching ----------
NOT_PLACES = set("""the a an i we he she it they my our his her their this that these those and but so or if
in on at to of for from with by up down home work school church hospital day night morning evening today
yesterday tomorrow then there here after before when while monday tuesday wednesday thursday friday saturday
sunday january february march april may june july august september october november december christmas easter
mum dad good great still very no yes not just had was got went rode saw met back over all some one two""".split())
# Towns in New Zealand and Australia that are more often ordinary words or people in a diary.
WORDS = set("""orange young sale bright bluff grange berry snug hay eden emerald penguin prospect meadows casino miles nebo
robe scone capel tara temple speed hope""".split())
PEOPLE = set("""albany clare clive donald douglas franklin gordon griffith harvey heath howard keith lawrence lincoln marian marion
mitchell pearce russell seymour sharon warren wilton florence victor albert george charlotte katherine alice""".split())


@functools.lru_cache(maxsize=1)
def people():
    """First names, from names.txt and the short list above, as written without accents."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "names.txt")
    lines = []
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig") as f:
            lines = f.read().splitlines()
    return PEOPLE | {fold(w) for line in lines for w in re.split(r"[,\s]+", line.partition("#")[0]) if w}


def is_person(name):
    """'Heath' or 'Heath Brown', but not 'Mount Heath' or 'Russell Street'."""
    words = WORD.findall(name)
    return bool(words) and fold(words[0]) in people()


PERSON_BEFORE = re.compile(r"(?:\b(?:[Mm]e|[Mm]yself|[Mm]um|[Dd]ad) (?:and|&) |\b[A-Z][a-z]+ and (?=me\b))$|\b(?i:with|met|mr|mrs|ms|dr|uncle|aunt|aunty|cousin|friend|named|messaged|texted|rang|phoned|emailed|told|asked|thanked|hugged)\.?\s+(?:[A-Z][\w'’-]+\s+(?:and|&)\s+)?$")
TO_PERSON = re.compile(r"\b(?:talk\w*|spoke|speak\w*|listen\w*|wrote|written|said|sorry|thanks|present|gift|lift|ride|message|text|email|letter|call|visit|heard|hear|news|goodbye|apolog\w+|introduced|gave (?:it|this|that))"
                       r"\s+(?:back\s+)?(?:to|from)\s+$", re.I)
PERSON_AFTER = re.compile(r"^(?:\s+[A-Z][\w'’-]+)?\s+(?:said|says|and I|came|rang|phoned|thinks|thought|told|asked|texted|messaged|laughed|joined|agreed|drove me|gave me|showed me|took me|helped me)\b")


def km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 12742 * math.asin(min(1, math.sqrt(h)))


def spans(text):
    """Every run of 1 to 6 words that starts and ends with a capital: (start, end, key)."""
    words = list(WORD.finditer(text))
    for i, first in enumerate(words):
        if not first.group()[0].isupper():
            continue
        key = ""
        for j in range(i, min(i + MAX_WORDS, len(words))):
            if j > i:
                gap = text[words[j - 1].end():words[j].start()]
                abbreviation = fold(words[j - 1].group()) in SHORT.values()
                if not re.fullmatch(r"\.?\s+" if abbreviation else r"\s+|-", gap):
                    break
            key = (key + " " + fold(words[j].group())).strip()
            if words[j].group()[0].isupper() and not (i == j and key in NOT_PLACES):
                yield first.start(), words[j].end(), key


RANK = {"city": 5, "town": 4, "your check-in": 3, "university": 3, "your place": 3, "your place unsure": 3, "company": 3, "suburb": 2, "locality": 2, "village": 2, "settlement": 2}
PLACE_WORD = re.compile(r"\b(?:at|in|to|from|near|around|via|towards?|through|past|reached|visited|leaving|left)\s+$", re.I)

AND_PLACE = re.compile(r"\b(?:at|in|to|from|via|through) (?:[A-Z]\w+(?: \([^)\n]{1,40}\))?, )*[A-Z]\w+(?: \([^)\n]{1,40}\))? and $")  # "in Mokau (to Gisborne) and Benneydale"


def rank(option):
    return RANK.get((option["kind"] or "").lower(), 1)


def lookup(db, keys):
    """key -> possible places, with near-duplicates of the same place merged."""
    found, keys = {}, list(keys)
    for i in range(0, len(keys), 400):
        chunk = keys[i:i + 400]
        marks = ",".join("?" * len(chunk))
        rows = db.execute(f"""SELECT key, date, name, 'your check-in' kind, '' region, lat, lon FROM checkins
              WHERE key IN ({marks}) AND lat IS NOT NULL UNION ALL
              SELECT n.key, NULL, p.name, p.kind, p.region, p.lat, p.lon FROM names n JOIN places p ON p.id=n.place_id
              WHERE n.key IN ({marks}) AND ifnull(p.kind,'') NOT IN {NEARBY}""", chunk + chunk)
        # Biggest first, so a city is kept over the railway station of the same name beside it.
        for r in sorted(rows, key=rank, reverse=True):
            options = found.setdefault(r["key"], [])
            if not any(km(r, o) < 3 for o in options):
                options.append({k: r[k] for k in ("name", "kind", "region", "lat", "lon")})
    return found


def at_home(place):
    """New Zealand, where most of the diaries are set. A small place elsewhere needs support before it is trusted."""
    return place["lat"] < -29 and (place["lon"] > 165 or place["lon"] < -175)


def support(option, around):
    """How strongly the places from the days around then point at this one: near in distance and near in time count most."""
    return sum(1 / ((1 + a.get("days", 0)) * (1 + km(option, a) / 10)) for a in around if km(option, a) <= 60)


def choose(options, anchors, around=()):
    """Pick one of several same-named places. Returns (option, status, why)."""
    n = f"{len(options)} places have this name"
    best = sorted(options, key=rank, reverse=True)
    yours = [o for o in options if o["kind"] == "Your place"]
    if yours and (support(yours[0], around) or any(km(yours[0], a) <= 60 for a in anchors)):
        return yours[0], "likely", yours[0]["region"]  # a place you have given wins when you were anywhere near it
    if anchors:
        away = lambda o: min(km(o, a) for a in anchors)
        close = sorted((o for o in options if away(o) <= 40), key=rank, reverse=True)
        if close and rank(best[0]) >= 4 and rank(close[0]) < (4 if rank(best[0]) == 5 else 2) and away(close[0]) > 10:
            close = []  # a small place of the same name that happens to be on the way does not beat the city
        if len(close) == 1 or close and rank(close[0]) >= 4 and rank(close[1]) < rank(close[0]):
            return close[0], "likely", f"{n}; this one is {away(close[0]):.0f} km from another place that day"
        if close:
            pick = min((o for o in close if rank(o) == rank(close[0])), key=lambda o: (round(away(o) / 5), -support(o, around)))
            return pick, "check", f"{n}, and more than one is near where you were; this one is the nearest"
    if rank(best[0]) >= 4 and rank(best[1]) < rank(best[0]):
        return best[0], "likely", f"{n}; this is the largest"
    if around:
        near = max(options, key=lambda o: support(o, around))
        if support(near, around):
            return near, "check", f"{n}; this one is nearest to where you were around then"
    return best[0], "check", f"{n} and nothing else that day helps choose"


ROAD_AFTER = re.compile(r"\s+(?:Road|Rd|Street|St|Avenue|Ave|Drive|Dr|Terrace|Tce|Crescent|Cres|Lane|Place|Pl)\b(?!\s+(?!(?:North|South|East|West)\b)[A-Z])")
ROAD_NAME = re.compile(r"\s(?:Road|Rd|Street|St|Avenue|Ave|Drive|Terrace|Crescent|Lane)$")


AS_TRAIL = re.compile(r"\s+(?:Track|Trail|Walk|Walkway|Loop|Circuit)\b")
PIECES = set("road street avenue drive lane terrace crescent art hot reserve track holiday mountain bike top recreation scenic".split())
NOT_SPOTS = set("super italian british federal sky mum mums dad dads indian chinese japanese thai french mexican american english german korean the main national central online".split())
NATURE = {"hill", "stream", "mountain", "feature", "island", "historic site", "ridge", "peak", "spur", "point", "forest", "reserve"}


KIND_WORD = r"(?:Road|Rd|Street|St|Avenue|Ave|Drive|Dr|Terrace|Tce|Crescent|Cres|Lane|Track|Trail|Trails|Walk|Walkway|Loop|Reserve|Park|Domain|Beach|Bay|Lake|Falls|Hut|Lodge|Hotel|Motel|Hostel|Resort|" \
            r"Cafe|Café|Restaurant|Bakery|Brewery|Bar|Diner|Pub|Hall|Stadium|Museum|Gallery|Centre|Center|Theatre|Cinema|Pool|Pools|Aquarium|Zoo|Gardens?|Bridge|Wharf|Lookout|Summit|Airport|Church|Hospital|Library|Station|Mall|Camp|Campground)"
KIND_LAST = re.compile(rf"\b{KIND_WORD}(?: (?:North|South|East|West))?$")
CUE = re.compile(r"\b(?:at|to|from|via|past|near|into|onto|through|called|by|visited|tried(?: out)?|behind|outside|opposite)\s+(?:the\s+|a\s+|our\s+|some\s+)?(?:new\s+|local\s+|old\s+)?[\"“'‘]?$", re.I)
HAD = re.compile(r"\b(?:had|got|ate|ordered|tried|grabbed|bought)\s+(?:some\s+|a\s+)?$", re.I)
MEAL_AT = re.compile(r"\b(?:breakfast|brunch|lunch|dinner|dessert|drinks?|coffees?)\s+(?:at|in|from)\s+(?:the\s+)?$", re.I)
FOR_FOOD = re.compile(r"^[\"”'’]?\s+(?:for|as)\s+(?:a\s+|our\s+|my\s+)?(?:\w+\s+)?(?:breakfast|lunch|dinner|brunch|tea|dessert|takeaways?|coffee|drinks?)\b", re.I)
QUOTED = re.compile(r"[\"“]([^\"“”\n]{3,40})[\"”]")


def wide_spans(text):
    """The capitalised names, and names in quotation marks, which may be in small letters: "rome to paris"."""
    yield from spans(text)
    for m in QUOTED.finditer(text):
        if 2 <= len(WORD.findall(m[1])) <= MAX_WORDS and CUE.search(text[:m.start()]):
            yield m.start(1), m.end(1), make_key(m[1])


def by_person(text, start, end):
    """Is this somebody's name, or somebody's place, as in "at Bob's"?"""
    words = WORD.findall(text[start:end])
    first = fold(words[0])
    known = first in people() or first[-1:] == "s" and first[:-1] in people()
    return known and (len(words) == 1 or len(words) == 2 and not KIND_LAST.search(text[start:end]) and not re.search(r"['’]s$|s$", words[0]))


CHAIN = r"(?:Torpedo(?: ?7)?|Jaycar|The Warehouse|Noel Leeming|Harvey Norman|Kathmandu|Macpac|Rebel Sport|Repco|Supercheap Auto|Domino['’]?s|Caltex|Mobil|KFC|McDonald['’]?s|Subway|Pizza Hut|Burger King|Burger ?Fuel|K-?Mart|Countdown|Pak ?['’]?n ?Save|New World|Mitre 10|Bunnings|Bike Kitchen)"
WAY = r"(?:Track|Trail|Walk|Walkway|Loop|Circuit|Route|track|trail|walk|walkway|loop|carpark|car park)"
REST = re.compile(rf"(?: (?:Top 10|Mountain Bike|MTB|Scenic|Recreation|High))*(?: (?:{KIND_WORD}|{WAY}|{CHAIN}|School|College|University|Uni|Holiday Park|hut|lodge|reserve|school|bridge))+\b(?!['’]s)")
READ_AS = "Read from what the page says about"


def full_name(text, end):
    """Where a name really ends: "Kahui Hut", not "Kahui", even when only Kahui is on the lists."""
    m = REST.match(text, end)
    return m.end() if m else end


def place_named(db, name, near=()):
    """One place by name. "McDonald's, Taumarunui" is the one closest to Taumarunui."""
    name, _, town = name.partition(",")
    rows = [dict(r) for k in {make_key(name), street_key(re.sub("^the ", "", make_key(name)))} for r in db.execute(
        "SELECT p.name, p.kind, p.region, p.lat, p.lon FROM names n JOIN places p ON p.id=n.place_id WHERE n.key=?", (k,))]
    whole = [r for r in rows if make_key(name) in map(make_key, [r["name"], *r["name"].split(" / ")])]
    rows = [r for r in rows if r["kind"].startswith("Your")] or whole or rows
    if town.strip():
        beside = place_named(db, town)
        rows = [r for r in rows if beside and km(r, beside) <= 40]
        return min(rows, key=lambda r: km(r, beside), default=None)
    return max(rows, key=lambda r: (support(r, near), rank(r)), default=None)


def read_as(db, page, text, near):
    """Places the writing means without giving a name the lists know, from the page's own `Means:` lines:
    "the hut" on a page about Example Hut. Each counts once in an entry, where it is first said."""
    out = []
    for r in db.execute("SELECT said, place FROM means WHERE page_id=?", (page,)):
        at = text.find(r["said"])
        spot = place_named(db, r["place"], near) if at >= 0 else None
        if spot and not any(at < m["start"] + m["len"] and m["start"] < at + len(r["said"]) for m in out):
            words = WORD.findall(r["said"])
            whole = words and all(w[0].isupper() or w in ("of", "the", "and", "forest", "loop", "track", "section") for w in words) and words[0][0].isupper()
            name = r["said"] if whole else r["place"].split(",")[0]
            out.append(dict(name=name, start=at, len=len(r["said"]), lat=spot["lat"], lon=spot["lon"], status="check" if spot["kind"].endswith("unsure") else "likely",
                            why=f"{READ_AS} “{r['said']}”: {spot['name'].split(' / ')[0]}" + (f". {spot['region']}" if spot["kind"].startswith("Your") else ""), candidates=[spot]))
    return out


HUT = re.compile(r"\b(?:to|at|in|of|from|near|around|outside|inside|reached|towards?|into|left) (the|our) (hut|lodge|holiday park|campsite|campground)\b(?! (?:tickets?|book))")
LEARNED = pathlib.Path(__file__).resolve().parent / "places" / "learned.csv"


@functools.lru_cache(1)
def learned():
    """[(words, place, a place it must be near, a word the entry must also hold)]: what your corrections showed that certain words mean."""
    if not LEARNED.exists():
        return []
    with open(LEARNED, encoding="utf-8-sig", newline="") as f:
        return [(r["words"], r["place"], r.get("near") or "", r.get("with") or "") for r in csv.DictReader(f) if r.get("words") and r.get("place")]


def carried(db, page, entry, text, date, near):
    """Places the writing means without naming them: from corrections you made on other pages, and "the hut" after a hut named a day or so before."""
    out = []

    def add(at, length, spot, name, why):
        if not any(at < m["start"] + m["len"] and m["start"] < at + length for m in out):
            out.append(dict(name=name, start=at, len=length, lat=spot["lat"], lon=spot["lon"], status="check", why=why, candidates=[dict(spot)]))
    told = [(r["said"], r["place"], "", "") for r in db.execute("SELECT DISTINCT said, place FROM means WHERE page_id!=? AND length(said)>9", (page,)) if not re.fullmatch(r"(?:the|our) [a-z]+", r["said"]) and (re.match(r"(?:at|the|in|on|to|up|down|by|our|met|around)\b", r["said"], re.I) or re.search(r"[A-Z]", r["said"]))]  # "the bridge" means one bridge there and another on the next page
    for said, place, beside, also in [*learned(), *told]:
        m = re.search(r"\b" + re.escape(said) + r"\b", text, re.I)
        if not m or also and not re.search(also, text, re.I) or re.search(r"\b(?:online|zoom|virtual|vertual|cancelled|canceled)\b", text[max(0, m.start() - 60):m.end() + 60], re.I):
            continue
        spot = place_named(db, place, near)
        close = [place_named(db, beside)] if beside else near
        if spot and (beside and any(c and km(c, n) <= 40 for c in close for n in near) or not beside and any(km(spot, n) <= 40 for n in near)):
            add(m.start(), m.end() - m.start(), spot, place.split(",")[0], f"“{text[m.start():m.end()]}” meant {spot['name'].split(' / ')[0]} when you corrected it before")
    m = HUT.search(text)
    if m and date:
        kind = m[2]
        rows = [r for r in db.execute("""SELECT m.*, e.id entry, e.date, e.week, e.text FROM mentions m JOIN entries e ON e.id=m.entry_id
            WHERE m.status!='ignored' AND m.start>=0 AND e.date BETWEEN date(?,'-7 days') AND ? ORDER BY e.date DESC, e.id DESC, m.start DESC""", (date, date)) if
                r["entry"] <= entry and (r["entry"] < entry or r["start"] < m.start()) and (r["week"] or r["date"] >= (dt.date.fromisoformat(date) - dt.timedelta(days=2)).isoformat())
                and re.search(rf"\b{kind}\b", r["name"] + r["text"][r["start"] + r["len"]:r["start"] + r["len"] + len(kind) + 1], re.I) and not only_said(r["text"], r["name"], r["start"])]
        if rows and len({make_key(r["name"]).removesuffix(" " + kind) for r in rows}) == 1:  # with two huts it could be either
            name = rows[0]["name"] if re.search(rf"\b{kind}\b", rows[0]["name"], re.I) else rows[0]["name"] + " " + kind.title()
            add(m.start(1), m.end(2) - m.start(1), {"name": name, "kind": "Hut", "region": "", "lat": rows[0]["lat"], "lon": rows[0]["lon"]}, name, f"“{m[1]} {m[2]}”, after {name} was named shortly before")
    return out


@functools.lru_cache(65536)
def only_said(text, name, start):
    """True where the writing names a place without saying you were there."""
    import story
    return start >= 0 and (story.only_named(text, m := dict(name=name, start=start, len=len(name))) or bool(story.planned(text, m)) or story.earlier(text, m))


def match_nearby(db, text, out, around, leave=()):
    """Streets, shops, cafes and other small spots, each only when it is close to somewhere you were then.
    Takes the places already found, and returns them with these added."""
    refs = [(m, m["start"], 1.0) for m in out if m["start"] >= 0 and m["status"] != "check" and not only_said(text, m["name"], m["start"])] or [(m, m["start"], .5) for m in out if m["start"] >= 0 and not only_said(text, m["name"], m["start"])]
    refs += [(m, m["start"], .3) for m in out if only_said(text, m["name"], m["start"])]  # a plan helps only with what is written beside it
    refs += [(a, None, .05 / (1 + a["days"])) for a in around]
    if not refs:
        return out
    found = {}
    for start, end, key in wide_spans(text):
        key = street_key(re.sub(r"^the ", "", key))
        if key and key not in leave and make_key(text[start:end]) not in leave:
            found.setdefault(key, []).append((start, end))
    keys, rows = list(found), {}
    for i in range(0, len(keys), 400):
        chunk = keys[i:i + 400]
        for r in db.execute(f"""SELECT n.key, p.name, p.kind, p.region, p.lat, p.lon FROM names n JOIN places p ON p.id=n.place_id
                WHERE n.key IN ({",".join("?" * len(chunk))}) AND p.kind IN {NEARBY}""", chunk):
            rows.setdefault(r["key"], []).append({k: r[k] for k in ("name", "kind", "region", "lat", "lon")})

    def weight(option, at):
        """How near it is to where you were, in distance, in the writing and in time. Nothing beyond 15 km, or 60 km for one you gave."""
        most = 60 if option["kind"] == "Your spot" else 15
        return max((w / (1 + (abs(at - s) / 300 if s is not None else 0)) / (1 + km(option, r) / 5) for r, s, w in refs if km(option, r) <= most and (w != .3 or abs(at - s) <= 150)), default=0)

    def found_as_trail(start, end):
        return any(o["kind"] == "Trail" for o in rows.get(make_key(text[start:end]), ()))

    def cued(start, end):
        """Do the words before or after it say it is somewhere you were? A list goes on from the words before its first name."""
        before = re.sub(r"(?:[A-Z][\w'’&-]*(?: (?:the |of )?[A-Z0-9][\w'’&-]*)*(?: \([^()\n]{1,60}\))?(?:, (?:and |then )?| and (?:then )?(?:the )?| then (?:the )?))+$", "", text[max(0, start - 300):start])
        return bool(CUE.search(before) or MEAL_AT.search(before) or HAD.search(before) or FOR_FOOD.match(text[end:]) or re.search(r"\b(?:the|our|my|in|on|of|around|down|up|along|over|round|through|across|accross|by|into|towards?|get|between|did|rode|doing|start(?:ed|ing)?|passed|reached|visited)\s+(?:the |old |new |local )*$", before, re.I))

    def allowed(start, end):
        name, one = text[start:end], len(WORD.findall(text[start:end])) == 1
        if one and fold(name) in NOT_SPOTS or fold(WORD.findall(name)[0]) in PIECES and re.search(r"[A-Z][\w'’-]+\s+$", text[:start]):
            return False
        if not one and not KIND_LAST.search(name) and not REST.match(text, end) and not found_as_trail(start, end) and not cued(start, end) and not any(o["kind"] == "Your spot" for o in rows.get(street_key(re.sub("^the ", "", make_key(name))), ())):
            return False  # The Warehouse and Buzzy Bee in a list of shares or shows
        if by_person(text, start, end) or re.search(r"['’]s$", name) and re.match(r"\s+(?:house|place|car|mum|dad|birthday|parents)\b", text[end:]):
            return False
        after = re.match(r"\s+([A-Z]\w+)", text[end:])
        if after and (one or not re.fullmatch(KIND_WORD, after[1])) or re.search(r"[a-z,]\s+(?!Mt )[A-Z][\w'’-]+\s+$", text[:start]):
            return False  # part of a longer name that is not known
        if one and fold(name) in WORDS and not FOR_FOOD.match(text[end:]):
            return False
        return not one or found_as_trail(start, end) or bool(CUE.search(text[:start]) or MEAL_AT.search(text[:start]) or FOR_FOOD.match(text[end:]) or HAD.search(text[:start]))
    # Trails by a shorter or slightly different name, on a day with at least two others close by.
    trails = [m for m in out if m["start"] >= 0 and any(c["kind"] == "Trail" and km(c, m) < .1 for c in m["candidates"])]
    if len(trails) >= 2:
        for key, at in list(found.items()):
            if key in rows or key in NOT_PLACES or len(key) < 3:
                continue
            for r in db.execute("SELECT p.name, p.kind, p.region, p.lat, p.lon FROM names n JOIN places p ON p.id=n.place_id WHERE n.key=?", (trail_short(key),)):
                if sum(km(r, t) <= 5 for t in trails) >= 2:
                    rows.setdefault(key, []).append({k: r[k] for k in ("name", "kind", "region", "lat", "lon")})
    hits, taken = [], [(m["start"], m["start"] + m["len"], m) for m in out if m["start"] >= 0]
    order = sorted(((s, e, k) for k, at in found.items() for s, e in at), key=lambda x: (x[0] - x[1], x[0]))

    def free(start, end):
        """A longer name takes the place of a shorter one inside it: Riverside Domain, not Riverside."""
        inside = [m for a, b, m in taken if start < b and a < end]
        return all(m["len"] < end - start and m["start"] >= start and m["start"] + m["len"] <= end and not m["why"].startswith("Company") for m in inside), inside

    def take(start, end, pick, status, why, options):
        ok, inside = free(start, end)
        for m in inside:
            if m in out:
                out.remove(m)
        m = dict(name=text[start:end], start=start, len=end - start, lat=pick["lat"], lon=pick["lon"], status=status, why=why, candidates=options)
        taken[:] = [t for t in taken if t[2] not in inside] + [(start, end, m)]
        hits.append(m)
    # "the Springfield KFC" is one shop, in the place that is named with it.
    for start, end, key in order:
        shops = [o for o in rows.get(key, ()) if o["kind"] == "Spot"]
        town = shops and re.fullmatch(CHAIN, text[start:end]) and next((m for m in out if m["start"] >= 0 and m["start"] + m["len"] + 1 == start and text[start - 1] == " "), None)
        if town and not KIND_LAST.search(town["name"]):
            pick = min(shops, key=lambda o: km(o, town))
            if km(pick, town) <= 12:
                take(town["start"], end, pick, "likely", f"On the street map: {pick['name']}, {pick['region']}", [pick])
    for start, end, key in order:
        if key not in rows or any(start < h["start"] + h["len"] and h["start"] < end for h in hits) or not free(start, end)[0] or not allowed(start, end):
            continue
        near = sorted(((weight(o, start), i, o) for i, o in enumerate(rows[key])), key=lambda x: -x[0])
        if len(near) > 1 and near[0][2]["kind"] == "Street":  # streets named in one breath are in one town
            beside = [k for s, e, k in order if abs(s - start) < 160 and k != key and any(o["kind"] == "Street" for o in rows.get(k, ()))]
            near = sorted(((w * (1 + 2 * sum(any(km(o, x) <= 4 for x in rows[k]) for k in set(beside))), i, o) for w, i, o in near), key=lambda x: -x[0])
        near = [o for w, _, o in near if w > 0]
        near = [o for o in near if o["kind"] == "Street"] or near  # Belt Road, before the Belt Road Dairy
        if not near:
            continue
        others = []
        for o in near:
            if all(km(o, x) > .3 for x in others):
                others.append(o)
        pick = others[0]
        kind = {"Street": "A street", "Spot": "On the street map", "Trail": "A trail beside others you did"}.get(pick["kind"])
        why = pick["region"] if pick["kind"] == "Your spot" else f"{kind}: {pick['name']}, {pick['region']}" + (f". {len(others)} with this name are near where you were" if len(others) > 1 and pick["kind"] != "Street" else "")
        single = len(WORD.findall(text[start:end])) == 1
        take(start, end, pick, "check" if len(others) > 1 and pick["kind"] != "Street" or single and pick["kind"] == "Spot" or pick["kind"] == "Trail" else "likely", why, others[:8])
    # A street or a named spot that is spelled a little differently from the map: "Fillford St" for Fulford Street.
    for start, end, key in order:
        if not KIND_LAST.search(text[start:end]) or len(key.split()) < 2 or key in rows or not free(start, end)[0] or not allowed(start, end) or any(start < b and a < end for a, b, _ in taken):
            continue
        ref = max(refs, key=lambda r: r[2] / (1 + (abs(start - r[1]) / 300 if r[1] is not None else 0)))[0]
        close = {}
        for r in db.execute(f"""SELECT n.key, p.name, p.kind, p.region, p.lat, p.lon FROM places p JOIN names n ON n.place_id=p.id
                WHERE p.kind IN {NEARBY} AND p.lat BETWEEN ? AND ? AND p.lon BETWEEN ? AND ?""", (ref["lat"] - .1, ref["lat"] + .1, ref["lon"] - .13, ref["lon"] + .13)):
            if r["key"].split()[-1] == key.split()[-1] and r["key"][:1] == key[:1]:
                close[r["key"]] = {k: r[k] for k in ("name", "kind", "region", "lat", "lon")}
        best = difflib.get_close_matches(key, close, 1, .86)
        if best:
            pick = close[best[0]]
            take(start, end, pick, "check", f"Spelled a little differently on the street map: {pick['name']}, {pick['region']}", [pick])
    return sorted(out + hits, key=lambda m: m["start"])


def not_found(text, taken, leave=(), inside=()):
    """Names in the writing that look like places but are not on the map: [(name, start, length)].
    `inside` holds words already read as food and the like, which are no reason to pass over a longer name: Burger Example."""
    out, used, seen = [], [tuple(t) for t in taken], set()
    for start, end, key in sorted(wide_spans(text), key=lambda s: (s[0] - s[1], s[0])):
        name = text[start:end]
        words = WORD.findall(name)
        if any(a <= start and end <= b for a, b in inside) or any(start < b and a < end for a, b in used) or words[0][0].islower() or any(w[0].islower() and w not in ("of", "the", "de") for w in words):
            continue
        if re.fullmatch(r"[A-Z]{1,6}|(?:Mum|Dad|Venturer)s?|Saturday|Sunday", name):  # initials, such as the name of a school or an exam
            continue
        told = len(words) > 1 and (KIND_LAST.search(name) or re.search(rf"\b{CHAIN}\b", name) and not re.fullmatch(CHAIN, name))
        cue = (CUE.search(text[:start]) or MEAL_AT.search(text[:start])) and not re.match(r"['’]s\b|\s+[A-Z]", text[end:])
        if not told and not cue or words[0].lower() in NOT_PLACES or fold(words[-1]) in NOT_PLACES or key in leave or by_person(text, start, end):
            continue
        if not told and (PERSON_BEFORE.search(text[:start]) or TO_PERSON.search(text[:start]) or re.search(r"\bby\s+$", text[:start]) or any(fold(w) in people() for w in words) or re.search(r"['’]s$", name)):
            continue
        used.append((start, end))
        if key not in seen:
            seen.add(key)
            out.append((name, start, end - start))
    return sorted(out, key=lambda x: x[1])


def usual_area(db, day, own=None):
    """The place most of the writing from the three months around a day is about, or None. That is usually the town you lived in."""
    rows = db.execute("""SELECT m.lat, m.lon, e.id FROM mentions m JOIN entries e ON e.id=m.entry_id JOIN pages p ON p.id=e.page_id
        WHERE p.kind!='photo' AND m.status IN ('matched','likely','confirmed') AND m.start>=0 AND e.id IS NOT ? AND e.date BETWEEN date(?,'-90 days') AND date(?,'+90 days')""", (own, day, day)).fetchall()
    squares = {}
    for r in rows:
        squares.setdefault((round(r["lat"] * 5), round(r["lon"] * 4)), []).append(r)
    if not squares:
        return None
    best = max(squares.values(), key=lambda s: len({r["id"] for r in s}))
    if len({r["id"] for r in best}) < 4:
        return None
    middle = sorted(best, key=lambda r: r["lat"])[len(best) // 2], sorted(best, key=lambda r: r["lon"])[len(best) // 2]
    return {"lat": middle[0]["lat"], "lon": middle[1]["lon"]}


def match_entry(db, date, text, leave=(), week=None, own=None):
    """`leave` holds the names that this page says are not places. `week` is the Monday when only the week is known,
    and `own` is the entry itself, so that its last reading does not vouch for the next."""
    all_spans = list(spans(text))
    known = lookup(db, {k for _, _, k in all_spans})
    # The longest name wins, so "Palmerston North" is never read as "Palmerston".
    hits, used = [], []
    for start, end, key in sorted(all_spans, key=lambda s: (s[0] - s[1], s[0])):
        if key in known and all(end <= a or start >= b for a, b in used):
            used.append((start, end))
            hits.append((start, end, known[key]))
    # "Waipouwerawera Stream Track" is the trail along the stream, when a trail of that name is close to it.
    for n, (start, end, options) in enumerate(hits):
        after = AS_TRAIL.match(text[end:])
        if after and not any(o["kind"] == "Trail" for o in options):
            key = make_key(text[start:end])
            ways = {key, key.rpartition(" ")[0]} - {""}
            trails = [t for found in lookup(db, ways).values() for t in found if t["kind"] == "Trail" and any(km(t, o) <= 15 for o in options)]
            if trails:
                hits[n] = (start, end + after.end(), trails)
    for n, (start, end, options) in enumerate(hits):  # "42 Traverse": a number that is part of the name
        number = re.search(r"(?<![\d/.:-])(\d{1,4}) $", text[:start])
        same = number and [o for o in options if o["name"].lower().startswith(text[number.start(1):end].lower())]
        if same:
            hits[n] = (number.start(1), end, same)
    hits.sort(key=lambda h: h[0])

    def convincing(start, end, options):
        """Thousands of places share a name with an ordinary word or a person, so one word alone needs support."""
        if text[start].isdigit():
            return True
        word, after_place_word = text[start:end], bool(PLACE_WORD.search(text[:start]) or AND_PLACE.search(text[:start]))
        if ROAD_AFTER.match(text[end:]):  # "Calvert Road" says nothing about the town of Calvert, unless you were near it
            return False
        if len(WORD.findall(word)) > 1 or rank(options[0]) >= 3 and (after_place_word or fold(word) not in WORDS):
            return True
        return after_place_word and not re.search(r"['’]s$", word) and rank(options[0]) == 2
    rides = []  # where you are known to have been that day: check-ins, rides and photos
    for r in db.execute("""SELECT name, lat, lon, 'your check-in' what FROM checkins WHERE date=? AND lat IS NOT NULL UNION ALL
            SELECT m.name, m.lat, m.lon, 'a photo taken' FROM mentions m JOIN entries e ON e.id=m.entry_id
            JOIN pages p ON p.id=e.page_id WHERE e.date=? AND p.kind='photo' AND m.status IN ('photo','confirmed')""",
                        (date, date)) if date else ():
        if all(km(r, x) >= 3 for x in rides):
            rides.append(dict(r))

    # Where you were in the days around then. A week counts from its Monday to its Sunday.
    first = date or week
    last = date or week and (dt.date.fromisoformat(week) + dt.timedelta(days=6)).isoformat()
    around = [dict(r) for r in db.execute("""SELECT m.lat, m.lon, min(max(0, julianday(:a)-julianday(e.date), julianday(e.date)-julianday(:b))) days
        FROM mentions m JOIN entries e ON e.id=m.entry_id WHERE m.status IN ('matched','likely','confirmed','photo') AND e.id IS NOT :own
        AND e.date BETWEEN date(:a, '-10 days') AND date(:b, '+10 days') GROUP BY m.lat, m.lon""", dict(a=first, b=last, own=own))] if first else []
    lately = [a for a in around if a["days"] <= 7]
    usual = usual_area(db, first, own) if first else None

    def maybe_person(s, e):
        if PLACE_WORD.search(text[:s]) and not TO_PERSON.search(text[:s]) and not re.match(r"['’]s\b", text[e:]) and not re.search(r"['’]s$", text[s:e]):
            return False
        if " " in text[s:e]:  # "Example Valley Walkway" is a place; "Harry Brown" is only one if it was named as one
            return is_person(text[s:e]) and len(WORD.findall(text[s:e])) == 2 and bool(PERSON_BEFORE.search(text[:s]) or PERSON_AFTER.match(text[e:]))
        after_name = re.search(r"([A-Z][\w'’-]*)\s+$", text[:s])  # a surname, as in "Tom Nelson"
        return bool(PERSON_BEFORE.search(text[:s]) or TO_PERSON.search(text[:s]) or PERSON_AFTER.match(text[e:]) or fold(text[s:e]) in people() or after_name and fold(after_name[1]) in people())

    def surname(s, e):
        """'Exampel Salisbury' in a list of people, where Exampel is not one of the names known."""
        if " " in text[s:e]:
            return False
        m = re.search(r"(?:^|[\n,;:(&)•-]\s*|\b(?:and|with|by|for|Mr|Mrs|Ms|candidate)\s+)([A-Z][a-z'’-]+)(?: [A-Z][a-z'’-]+)?\s$", text[:s])
        return bool(m) and fold(m[1]) not in NOT_PLACES and m[1].lower() not in SIDE | {"new", "old", "upper", "lower", "central", "greater", "mount", "lake", "port", "via", "left", "went", "drove", "stayed", "rode", "back"} \
            and bool(re.match(r"\s*(?:$|[\n,;:()&]|and\b|\d|[a-z]+ed\b)", text[e:]))

    def piece(s, e):
        """'Road Reserve' out of 'Dorset Road Reserve' is not a name by itself."""
        return fold(WORD.findall(text[s:e])[0]) in PIECES and bool(re.search(r"[A-Z][\w'’-]+\s+$", text[:s]))
    hits = [h for h in hits if not surname(h[0], h[1]) and not piece(h[0], h[1])]
    # Somebody named once as a person is that person all through the entry: "Me and Bob ran", then "Bob's leg".
    met = {text[s:e] for s, e, o in hits if " " not in text[s:e] and rank(o[0]) < 4 and re.search(r"\b(?:[Mm]e|[Mm]um|[Dd]ad|[Ww]ith) (?:and |& )?$", text[:s])}
    hits = [h for h in hits if text[h[0]:h[1]].removesuffix("'s").removesuffix("’s") not in met and not (fold(text[h[0]:h[1]]) in NOT_SPOTS and not PLACE_WORD.search(text[:h[0]]))]
    hits = [h for h in hits if make_key(text[h[0]:h[1]]) not in leave and not maybe_person(h[0], h[1])]  # people are never shown on the map
    anchors = [(None, r) for r in rides]  # (which name it came from, where)
    sure = [h for h in hits if convincing(*h)]
    for start, end, options in sure:  # first the places that need no help, then the rest beside them
        if (options[0]["kind"] or "") in ("Company", "Your place unsure"):
            continue  # named in the writing, which does not mean you were there
        if len(options) == 1:
            anchors.append((fold(text[start:end]), options[0]))
        elif not rides and choose(options, [])[1] == "likely":
            anchors.append((fold(text[start:end]), choose(options, [])[0]))
    out, found = [], anchors

    def beside_you(name, where):
        """Is there a street, shop or cafe of this name close to where you were?"""
        return any(km(r, w) <= 15 for r in db.execute(f"SELECT p.lat, p.lon FROM names n JOIN places p ON p.id=n.place_id WHERE n.key=? AND p.kind IN {NEARBY}", (street_key(re.sub("^the ", "", make_key(name))),)) for w in where)
    trails_near = [o[0] for _, _, o in sure if o[0]["kind"] == "Trail"]
    for start, end, options in hits:
        anchors = [a for name, a in found if name != fold(text[start:end])]  # a name cannot vouch for itself
        if (start, end, options) not in sure:
            beside = [o for o in options if anchors and min(km(o, a) for a in anchors) <= 30]
            if not beside or re.search(r"['’]s$", text[start:end]) or fold(text[start:end]) == "new":
                continue
            pick = min(beside, key=lambda o: min(km(o, a) for a in anchors))
            status, why = "check", "One word that could be a place near where you were"
            if len(trails_near) >= 3 and (pick["kind"] or "").lower() in NATURE and min(km(pick, t) for t in trails_near) > 5:
                continue  # a day of trails in one forest: "Corner Face" is not a hill 20 km away
        elif len(options) == 1 or not anchors and rank(options[0]) < 2:
            if rank(options[0]) < 2 and options[0]["kind"] != "Trail" and (around or anchors or usual) and min(km(o, a) for o in options for a in [*anchors, *lately, *([usual] if usual else [])] or [options[0]]) > 60 and beside_you(text[start:end], [*anchors, *lately, *([usual] if usual else [])]):
                continue  # The Redoubt is the bar in the town you were in, not a hill far away
            pick, status, why = (options[0], "matched", "Only one place has this name") if len(options) == 1 else choose(options, anchors, around)
            if rides and min(km(pick, r) for r in rides) > 150:
                status, why = "check", "More than 150 km from your check-ins and photos that day"
        else:
            pick, status, why = choose(options, anchors, around)
            if usual and status == "check" and not anchors and not (around and support(pick, around)):  # nothing that day helps, so the one near where you usually are
                local = [o for o in options if km(o, usual) <= 25]
                if local:
                    pick, why = min(local, key=lambda o: km(o, usual)), f"{len(options)} places have this name; this one is near where you usually were then"
        if ROAD_NAME.search(text[start:end]) and not (pick["kind"] or "").startswith("Your place") and not any(km(pick, a) <= 15 for a in [*anchors, *around]):
            continue  # many towns have a South Road, so it only counts near somewhere you were
        if (start, end, options) in sure and status != "check" and " " not in text[start:end] and rank(pick) < 3 and pick["kind"] != "Trail" and \
                len(lately) >= 3 and min(km(pick, a) for a in [*anchors, *lately]) > 100:
            continue  # "Woodleigh School" beside home is not the village of Woodleigh in another part of the country
        yours = (pick["kind"] or "") in ("Company", "Your place", "Your place unsure")
        if yours and (start, end, options) in sure:
            status, why = "check" if pick["kind"].endswith("unsure") else "likely", pick["region"]
        elif status != "check" and not at_home(pick) and rank(pick) < 4 and not (anchors and min(km(pick, a) for a in anchors) <= 150):
            status, why = "check", "A small place outside New Zealand, with nothing else that day near it"
        shown = [pick] + sorted((o for o in options if o is not pick), key=lambda o: km(o, pick))[:7]
        out.append(dict(name=text[start:end], start=start, len=end - start, lat=pick["lat"], lon=pick["lon"],
                        status=status, why=why, candidates=shown if len(options) > 1 else options))
    told = {(r["page_id"], r["key"]) for r in db.execute("SELECT * FROM visits WHERE how='mention'")}
    been = [dict(r) for r in db.execute("""SELECT m.lat, m.lon, m.name, m.start, e.text, e.page_id, min(max(0, julianday(:a)-julianday(e.date), julianday(e.date)-julianday(:b))) days
        FROM mentions m JOIN entries e ON e.id=m.entry_id WHERE m.status IN ('matched','likely','confirmed','photo') AND e.id IS NOT :own
        AND e.date BETWEEN date(:a, '-10 days') AND date(:b, '+10 days') GROUP BY m.id""", dict(a=first, b=last, own=own))] if first else []
    been = {(r["lat"], r["lon"], r["days"]): r for r in been if (r["page_id"], make_key(r["name"])) not in told and not only_said(r["text"], r["name"], r["start"])}.values()
    if usual:
        been = [*been, dict(usual, days=4 if len(been) < 3 else 12)]  # writing that names no town is mostly about the place you live in
    out = match_nearby(db, text, out, [*(dict(r, days=0) for r in rides), *been], leave)
    if not out:
        for r in rides:
            out.append(dict(name=r["name"], start=-1, len=0, lat=r["lat"], lon=r["lon"], status="checkin",
                            why=f"No place found in the writing; placed at {r['what']} that day", candidates=[]))
    return out


def sound(name):
    """Shaky Peer and Shakee Pear sound the same: the consonants of each word, with doubles taken as one."""
    return " ".join(re.sub(r"(.)\1+", r"\1", re.sub("[aeiouy']", "", w.replace("ck", "k").replace("ph", "f"))) or w[:1] for w in name.split())


def one_apart(a, b):
    """Is one letter added, left out or changed?"""
    if abs(len(a) - len(b)) > 1:
        return False
    n = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return a != b and a[n + (len(a) >= len(b)):] == b[n + (len(b) >= len(a)):]


def misspelled(db, text, found, leave, around):
    """Names still not found that are spelled nearly like a shop, cafe or street close to where you were then."""
    spots = [m for m in found if m["lat"] is not None and m["start"] >= 0] + list(around)
    names = [(n, s, l) for n, s, l in not_found(text, [(m["start"], m["start"] + m["len"]) for m in found if m["start"] >= 0], leave) if len(make_key(n)) >= 5 and not is_person(n) and "\n" not in n]
    out = []
    if not names or not spots:
        return out
    a, b, c, d = min(s["lat"] for s in spots) - .3, max(s["lat"] for s in spots) + .3, min(s["lon"] for s in spots) - .3, max(s["lon"] for s in spots) + .3
    near = {}
    for r in db.execute("SELECT name, kind, region, lat, lon FROM places WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ? AND kind IN ('Spot','Street','Your spot','Your place','Trail')", (a, b, c, d)):
        spot = dict(r)
        if min(km(spot, s) for s in spots) <= 25:
            for key in nearby_aliases(spot["name"]):
                near.setdefault(key, spot)
    for name, start, length in names:
        shop = re.search(rf"\b{CHAIN}\b", name)
        others = [k for k, v in near.items() if shop and v["kind"] in ("Spot", "Your spot") and k.split()[0] == make_key(shop[0]).split()[0]]
        number = re.match(r" ?\d\b", text[start + length:]) if shop else None
        if number:  # Torpedo7
            length += number.end()
            name = text[start:start + length]
        if others and shop[0] != name:  # "Jaycar Hamilton", "the Valley Torpedo7"
            town = lookup(db, {make_key(name.replace(shop[0], " "))}) if name.replace(shop[0], " ").strip() else {}
            towns = [o for v in town.values() for o in v if min(km(o, s) for s in spots) <= 25]
            pick = min((near[k] for k in others), key=lambda o: min(km(o, s) for s in towns or spots))
            out.append(dict(name=name, start=start, len=length, lat=pick["lat"], lon=pick["lon"], status="check", why=f"The {pick['name']} closest to where you were", candidates=[pick]))
            continue
        said = street_key(re.sub("^the ", "", TAIL.sub("", make_key(name))))
        if said in WORDS:
            continue
        longer = [k for k in near if k.startswith(said + " ") or " " in said and k.endswith(" " + said)] if (" " in said and said.split()[0] not in PIECES or len(said) >= 6) and fold(name) not in NOT_SPOTS else []
        if longer:  # Tupare for Tupare Garden, and Govett-Brewster Art Gallery for the one with the Len Lye Centre in its name
            best = [near[k] for k in longer]
            pick = min(best, key=lambda o: min(km(o, s) for s in spots))
            if max(km(pick, o) for o in best) < 1.5:  # several shops along one road do not say which
                out.append(dict(name=name, start=start, len=length, lat=pick["lat"], lon=pick["lon"], status="check", why=f"Short for {pick['name']}, which is close to where you were", candidates=[pick]))
                continue
        like = [k for k in near if one_apart(k, said) and len(said) >= 5 and k[:1] == said[:1] or
                " " in said and sound(k) == sound(said) and len(sound(said).replace(" ", "")) >= 4 and k.count(" ") == said.count(" ")]
        if like:
            pick = near[min(like, key=lambda k: min(km(near[k], s) for s in spots))]
            out.append(dict(name=name, start=start, len=length, lat=pick["lat"], lon=pick["lon"], status="check", why=f"Spelled nearly like {pick['name']}, which is close to where you were", candidates=[pick]))
            continue
        # "Karamea Reserve Track" is by Karamea Street, when a street close by has that name.
        lead = re.match(r"(.{4,}?)(?: (?:road|street|avenue|drive|stream|reserve|scenic|recreation|orchard|domain|track|walkway|walk|link|park|loop))+$", make_key(name))
        streets = [near[k] for k in near if lead and near[k]["kind"] == "Street" and re.fullmatch(re.escape(lead[1]) + r" (?:road|street|avenue|drive|terrace|crescent|lane|place|grove)", k)]
        if streets:
            pick = min(streets, key=lambda o: min(km(o, s) for s in spots))
            out.append(dict(name=name, start=start, len=length, lat=pick["lat"], lon=pick["lon"], status="check", why=f"The lists have no {name}, so it is placed at {pick['name']} close by", candidates=[pick]))
    return out


def save_mentions(db, entry_id, date, text):
    """Rebuild the program's own guesses. Anything a person has decided is kept."""
    db.execute("DELETE FROM mentions WHERE entry_id=? AND status NOT IN ('confirmed','ignored','photo')", (entry_id,))
    kept = [(r["start"], r["start"] + r["len"]) for r in
            db.execute("SELECT start, len FROM mentions WHERE entry_id=?", (entry_id,))]
    week = None
    if not date:
        row = db.execute("SELECT date FROM entries WHERE id=? AND week", (entry_id,)).fetchone()
        week = row and row["date"]
    leave = {r["key"] for r in db.execute("SELECT key FROM visits WHERE how='none' AND page_id=(SELECT page_id FROM entries WHERE id=?)", (entry_id,))}
    page = db.execute("SELECT page_id FROM entries WHERE id=?", (entry_id,)).fetchone()["page_id"]
    found = match_entry(db, date, text, leave, week, entry_id)
    said = read_as(db, page, text, [dict(m, days=0) for m in found])
    found += misspelled(db, text, found + said, leave, db.execute("""SELECT m.lat, m.lon FROM mentions m JOIN entries e ON e.id=m.entry_id WHERE m.lat IS NOT NULL AND e.id!=:own
        AND e.page_id=:page AND m.status IN ('matched','likely','confirmed') AND e.date BETWEEN date(:a,'-1 day') AND date(:a,'+1 day')""", dict(own=entry_id, page=page, a=date or week)).fetchall())
    here = [dict(m) for m in found + said if m["lat"] is not None] or [dict(r) for r in db.execute("""SELECT m.lat, m.lon FROM mentions m JOIN entries e ON e.id=m.entry_id WHERE m.lat IS NOT NULL AND e.id!=:own
        AND m.status IN ('matched','likely','confirmed') AND e.date BETWEEN date(:a,'-1 day') AND date(:a,'+1 day')""", dict(own=entry_id, a=date or week))]
    here += [u] if (u := usual_area(db, date or week, entry_id) if date or week else None) else []
    for m in carried(db, page, entry_id, text, date or week, here):
        if leave & {make_key(m["name"]), make_key(text[m["start"]:m["start"] + m["len"]])}:
            continue
        if not any(m["start"] < x["start"] + x["len"] and x["start"] < m["start"] + m["len"] and (km(m, x) < 2 or x["status"] == "likely" and len(x["name"]) >= m["len"]) for x in found + said):
            found = [x for x in found if not (m["start"] < x["start"] + x["len"] and x["start"] < m["start"] + m["len"])] + [m]
    same = {make_key(r["said"]): m for r in db.execute("SELECT said FROM means WHERE page_id=?", (page,)) for m in said if make_key(m["name"]) == make_key(r["said"])}
    for m in found:  # a name said again in the entry is the same place again
        if m["start"] >= 0 and (s := same.get(make_key(m["name"]))):
            m.update({k: s[k] for k in ("lat", "lon", "status", "why", "candidates")})
    for m in said + [m for m in found if not any(m["start"] < s["start"] + s["len"] and s["start"] < m["start"] + m["len"] for s in said)]:
        if (m["start"] < 0 and kept) or any(m["start"] < e and s < m["start"] + m["len"] for s, e in kept):
            continue
        db.execute("INSERT INTO mentions(entry_id,name,start,len,lat,lon,status,why,candidates) VALUES(?,?,?,?,?,?,?,?,?)",
                   (entry_id, m["name"], m["start"], m["len"], m["lat"], m["lon"], m["status"], m["why"],
                    json.dumps(m["candidates"], ensure_ascii=False)))


def new_page(db, title, **columns):
    columns["title"] = title  # column names come from this program, never from a file
    return db.execute(f"INSERT INTO pages({','.join(columns)}) VALUES({','.join('?' * len(columns))})",
                      list(columns.values())).lastrowid


EVENT = r"(?:tech ?walk\w*|meet-?ups?|conference|workshop|festival|expo|concert|hackathon|networking|parkrun|seminar|open day|career fair|careers fair|group (?:walk|ride|run)|wedding|party)"
EVENT_NAME = re.compile(rf"\b{EVENT}\b", re.I)
EVENT_AFTER = re.compile(rf"^(?:'s|’s)?\s+(?:\w+\s+)?{EVENT}\b", re.I)
EVENT_BEFORE = re.compile(rf"\b{EVENT}\s+(?:was\s+|held\s+)?(?:at|in)\s+(?:the\s+)?$", re.I)


def how_visited(text, m):
    """'event' (with a group), 'alone', or 'mention' (named in the writing, which does not mean you went)."""
    if m["why"].startswith("Company:"):
        return "mention"
    if EVENT_NAME.search(m["name"]):
        return "event"
    if m["start"] >= 0 and (EVENT_AFTER.search(text[m["start"] + m["len"]:][:60]) or EVENT_BEFORE.search(text[:m["start"]][-60:])):
        return "event"
    return "alone"


def mentions_of(db):
    """{entry: [place]} with how each was visited. What you have said about a place wins over the program's reading."""
    import given  # these need this file too, so they are only loaded when used
    import story
    profile = given.profiles(db)  # a LinkedIn profile or CV names places without saying what day you were at them
    said, out = {(r["page_id"], r["key"]): r["how"] for r in db.execute("SELECT * FROM visits")}, {}
    for r in db.execute("SELECT m.*, e.text, e.page_id, e.date, ifnull(p.source,'page '||p.id) doc FROM mentions m JOIN entries e ON e.id=m.entry_id JOIN pages p ON p.id=e.page_id ORDER BY m.start"):
        m = dict(r)
        text, page, raw = m.pop("text"), m.pop("page_id"), m["candidates"] or "[]"
        told, year = said.get((page, make_key(m["name"]))), (m.pop("date") or "")[:4]
        read = (m["why"] or "").startswith(READ_AS)
        if told == "been" or read and not told:  # the page as a whole shows you were there
            told = how_visited(text, m)
        if m.pop("doc") in profile and not told:
            told = "mention"
        m["kinds"] = sorted({c["kind"] for c in json.loads(raw) if c.get("kind") and abs(c["lat"] - m["lat"]) < 1e-6 and abs(c["lon"] - m["lon"]) < 1e-6})
        # Writing about going somewhere, or remembering it, is not being there that day.
        m["time"] = None if told in ("alone", "event") else "earlier" if story.earlier(text, m, year) else "planned" if story.planned(text, m) else None
        m["how"] = told or ("mention" if m["time"] or story.only_named(text, m) else how_visited(text, m))
        # A whole city adds no stop of its own on a day that names somewhere in it
        end = m["start"] + m["len"]
        more = full_name(text, end) if m["start"] >= 0 and not read else end
        if more > end:
            short, m["name"], m["len"] = m["name"], text[m["start"]:more], more - m["start"]
            if not re.fullmatch(rf"(?: {WAY})+", text[end:more]):
                m["status"] = "check" if m["status"] in ("matched", "likely") else m["status"]
                m["why"] += f". The lists have no {m['name']}, so it is placed at {short}"
        m["wide"] = '"City"' in raw and any(c["kind"] == "City" and (c["lat"], c["lon"]) == (m["lat"], m["lon"]) for c in json.loads(raw))
        out.setdefault(m["entry_id"], []).append(m)
    return out


def orders_of(db):
    """{day: [place]} from the `Order:` lines on the pages, for a day whose wording does not give its order away."""
    out, near = {}, []
    for r in db.execute("SELECT day, places FROM orders ORDER BY day, page_id"):
        near = [dict(m, days=0) for m in db.execute("SELECT m.name, m.lat, m.lon FROM mentions m JOIN entries e ON e.id=m.entry_id WHERE m.lat IS NOT NULL AND e.date BETWEEN date(?,'-6 days') AND ?", (r["day"], r["day"]))]
        only = r["places"].endswith(" only")
        for name in r["places"].removesuffix(" only").split(">"):
            spot = place_named(db, name.strip(), near) or {"lat": None, "lon": None}
            out.setdefault(r["day"], []).append({"name": name.split(",")[0].strip(), "lat": spot["lat"], "lon": spot["lon"], "only": only})
    return out


def add_page(db, title, text, year=None, sample=0):
    return fill_page(db, new_page(db, title, sample=sample), text, year)


def fill_page(db, page, text, year=None, carry=None):
    """(Re)make a page's entries from its text. Decisions about places are kept where the name is still there."""
    decided = [dict(r) for r in db.execute("""SELECT m.*, e.date FROM mentions m JOIN entries e ON e.id=m.entry_id
        WHERE e.page_id=? AND m.status IN ('confirmed','ignored') ORDER BY m.id""", (page,))]
    db.execute("DELETE FROM entries WHERE page_id=?", (page,))
    lines = re.findall(r"^(Only mentioned|Not places?|Been|Means|Order|Way back|Helped|Learned(?=:[^\n]*=|: *none\b)|Home(?=:[^\n]*=)|Role(?=:[^\n]*\|)): *(.+)$", text, re.M)
    if lines:  # what these lines say now takes the place of what they said before
        db.execute("DELETE FROM means WHERE page_id=?", (page,))
        db.execute("DELETE FROM orders WHERE page_id=?", (page,))
        db.execute("DELETE FROM houses WHERE page_id=?", (page,))
        db.execute("DELETE FROM ways WHERE page_id=?", (page,))
        db.execute("DELETE FROM helped WHERE page_id=?", (page,))
        db.execute("DELETE FROM learnt WHERE page_id=?", (page,))
        db.execute("DELETE FROM roles WHERE page_id=?", (page,))
        db.execute("DELETE FROM visits WHERE page_id=? AND how IN ('none','been')", (page,))
    for line, names in lines:  # a game, a book or a plan; a person or a word; or what the page shows without saying it outright
        if line == "Means":
            db.executemany("INSERT INTO means VALUES(?,?,?)", [(page, *(x.strip() for x in pair.split("=", 1))) for pair in names.split(";") if "=" in pair])
            continue
        if line in ("Helped", "Learned"):  # Helped: washed up the dishes = Washed the dishes @ Example Hut; or Helped: none
            for pair in names.split(";"):
                said, _, rest = pair.partition("=")
                name, _, place = rest.partition("@")
                db.execute(f"INSERT INTO {'helped' if line == 'Helped' else 'learnt'} VALUES(?,?,?,?)", (page, said.strip() if name.strip() else "", name.strip(), place.strip()))
            continue
        if line == "Role":  # Role: Secretary at Example Club | volunteer | 2020-03 | | Example Hall
            db.execute("INSERT INTO roles VALUES(?,?)", (page, names.strip()))
            continue
        if line == "Home":  # Home: Flat = Example Road, Springfield from 2015-01-01 until 2016-01-31 guess
            name, _, place = names.partition("=")
            when = dict(re.findall(r"\b(from|until) (\d{4}-\d\d-\d\d)\b", place))
            db.execute("INSERT INTO houses VALUES(?,?,?,?,?,?)", (page, name.strip(), re.split(r"\s+(?:from \d|until \d|guess\s*$)", place)[0].strip(), when.get("from"), when.get("until"), int(bool(re.search(r"\bguess\s*$", place)))))
            continue
        if line == "Way back":  # Way back: 2015-02-01 = Sydney > fly Auckland > fly Wellington
            day = re.match(r"(\d{4}-\d\d-\d\d)\s*=\s*", names)
            db.execute("INSERT INTO ways VALUES(?,?,?)", (page, day and day[1], names[day.end():] if day else names))
            continue
        if line == "Order":  # Order: 2020-07-14 = Horopito > the tunnel > Horopito > Ohakune
            day, _, places = names.partition("=")
            if re.fullmatch(r"\d{4}-\d\d-\d\d", day.strip()):
                db.execute("INSERT OR REPLACE INTO orders VALUES(?,?,?)", (page, day.strip(), places.strip()))
            continue
        for name in filter(str.strip, names.split(",")):
            db.execute("INSERT OR REPLACE INTO visits VALUES(?,?,?)", (page, make_key(name), {"Only mentioned": "mention", "Been": "been"}.get(line, "none")))
    text = re.sub(r"^(?:Only mentioned|Not places?|Been|Means|Order|Way back|Helped|Learned(?=:[^\n]*=|: *none\b)|Home(?=:[^\n]*=)|Role(?=:[^\n]*\|)): *.+\n?", "", text, flags=re.M)
    found = split_entries(text, year, carry)
    for date, note, body in found:
        week = note == WEEK
        eid = db.execute("INSERT INTO entries(page_id,date,note,text,week) VALUES(?,?,?,?,?)", (page, date, "" if week else note, body, 4 * week)).lastrowid
        for d in list(decided):
            at = body.find(d["name"]) if d["start"] >= 0 else -1
            if at < 0 and (d["start"] >= 0 or d["date"] != date):
                continue
            decided.remove(d)
            db.execute("INSERT INTO mentions(entry_id,name,start,len,lat,lon,status,why,candidates) VALUES(?,?,?,?,?,?,?,?,?)",
                       (eid, d["name"], at, d["len"], d["lat"], d["lon"], d["status"], d["why"], d["candidates"]))
        save_mentions(db, eid, None if week else date, body)
    return len(found)


def locate_checkins(db):
    """Check-ins read from a screenshot have a trail name and a date but no position.

    Uses a position you gave that trail, else a place named inside the trail's name, and says which.
    """
    db.execute("UPDATE checkins SET lat=NULL, lon=NULL, near=NULL WHERE near IS NOT NULL")
    db.execute("""UPDATE checkins SET near='', lat=(SELECT lat FROM trails t WHERE t.key=checkins.key),
                  lon=(SELECT lon FROM trails t WHERE t.key=checkins.key)
                  WHERE lat IS NULL AND key IN (SELECT key FROM trails)""")
    # Trails you have placed, or that came with GPS, also place the same trail on other days.
    db.execute("""UPDATE checkins SET near=name, lat=(SELECT lat FROM checkins c WHERE c.key=checkins.key AND c.near IS NULL AND c.lat IS NOT NULL),
                  lon=(SELECT lon FROM checkins c WHERE c.key=checkins.key AND c.near IS NULL AND c.lat IS NOT NULL)
                  WHERE lat IS NULL AND key IN (SELECT key FROM checkins WHERE near IS NULL AND lat IS NOT NULL)""")
    # A trail whose whole name is known in exactly one place.
    waiting = db.execute("SELECT id, key FROM checkins WHERE lat IS NULL").fetchall()
    known = lookup(db, {r["key"] for r in waiting})
    trails = {r["key"]: [o for o in known.get(r["key"], []) if o["kind"] == "Trail"] for r in waiting}
    sure = {k: o[0] for k, o in trails.items() if len(o) == 1}
    for r in waiting:
        options = trails[r["key"]]
        if len(options) > 1:  # a shared name: take the one in a trail park where you have ridden at least three others
            options = [o for o in options if sum(km(o, s) <= 15 for s in sure.values()) >= 3]
        if len(options) == 1:
            db.execute("UPDATE checkins SET lat=?, lon=?, near=? WHERE id=?",
                       (options[0]["lat"], options[0]["lon"], options[0]["name"], r["id"]))
    days = {}
    for r in db.execute("SELECT id, date, name FROM checkins WHERE lat IS NULL ORDER BY id"):
        days.setdefault(r["date"], []).append(r)
    for date, rows in days.items():
        for m in match_entry(db, date, "\n".join("at " + r["name"].title() for r in rows)):
            if m["start"] >= 0 and m["status"] in ("matched", "likely"):
                at = 0
                for r in rows:
                    if at <= m["start"] < at + len(r["name"]) + 4:
                        db.execute("UPDATE checkins SET lat=?, lon=?, near=? WHERE id=? AND lat IS NULL",
                                   (m["lat"], m["lon"], m["name"], r["id"]))
                    at += len(r["name"]) + 4
    # Trails ticked off on one day are usually together, so the rest of a day goes beside the ones that are known.
    for date in days:
        there = db.execute("SELECT name, near, lat, lon FROM checkins WHERE date=? AND lat IS NOT NULL ORDER BY id", (date,)).fetchall()
        if there and all(km(a, there[0]) <= 10 for a in there):
            db.execute("UPDATE checkins SET lat=?, lon=?, near=? WHERE date=? AND lat IS NULL",
                       (there[0]["lat"], there[0]["lon"], (there[0]["near"] or there[0]["name"]) + ", like other trails that day", date))
    # Last, the general area a person gave for trails that could not be found.
    for r in db.execute("SELECT * FROM homes WHERE key LIKE 'trail:%'").fetchall():
        db.execute("UPDATE checkins SET lat=?, lon=?, near=? WHERE key=? AND lat IS NULL",
                   (r["lat"], r["lon"], r["name"] + ", the area you gave", r["key"][6:]))


GENERIC = set("track trail walk walkway path road route loop circuit the and of to upper lower north south east west side main mtb access park valley spur ridge hill hills beach river lake forest bush closed open".split())


def map_trails(db, text):
    """Trails named on a map or brochure: [(name, lat, lon)]. The letters are often misread, so near spellings count,
    but only close to a trail whose name was read in full with two telling words, such as Example Valley Walkway."""
    seen = {w for w in map(fold, WORD.findall(text)) if len(w) > 2}
    if len(seen) < 3:
        return []

    @functools.lru_cache(maxsize=None)
    def read(word):
        return word in seen or len(word) > 5 and bool(difflib.get_close_matches(word, seen, 1, 0.85))
    found = []
    for r in db.execute("SELECT name, lat, lon FROM places WHERE kind='Trail'"):
        telling = [w for w in make_key(r["name"]).split() if w not in GENERIC and len(w) > 2]
        if telling and all(map(read, telling)):
            found.append((r["name"], r["lat"], r["lon"], len(telling)))
    seeds = [f for f in found if f[3] > 1]
    spot = lambda f: {"lat": f[1], "lon": f[2]}
    crowd = lambda s: sum(km(spot(s), spot(f)) <= 4 for f in found)
    if not seeds or crowd(max(seeds, key=crowd)) < 3:
        return []
    middle, out = max(seeds, key=crowd), {}
    for f in found:
        if km(spot(middle), spot(f)) <= 4:
            out.setdefault(make_key(f[0]), f[:3])
    return list(out.values())


def add_known(db, name, lat, lon, why, picture=None, doc=None):
    """A trail you know of. If you have checked in on it, it is left out of the "haven't done it" list when shown."""
    db.execute("INSERT OR IGNORE INTO known(key,name,lat,lon,why,picture) VALUES(?,?,?,?,?,?)", (trail_key(name), name, lat, lon, why, picture))
    if doc:
        db.execute("INSERT OR IGNORE INTO came VALUES('known',?,?)", (trail_key(name), doc))


def trails_area(db, name, lat, lon):
    """Every trail that has no position was somewhere around here."""
    lat, lon = _position(lat, lon)
    for r in db.execute("SELECT DISTINCT key FROM checkins WHERE lat IS NULL").fetchall():
        db.execute("INSERT OR REPLACE INTO homes VALUES(?,?,?,?)", ("trail:" + r["key"], name, lat, lon))


def rematch(db, dates=None):
    """Look up the places in the writing again. With `dates` (which may be empty), only what can have changed:
    writing from those days, from days with a check-in that is new or has moved, or that names such a trail."""
    locate_checkins(db)
    where = "ifnull(date,'')||','||ifnull(lat,'')||','||ifnull(lon,'')"
    if dates is not None:
        moved = db.execute(f"SELECT DISTINCT date, key FROM checkins WHERE used IS NOT {where}").fetchall()
        dates = set(dates) | {r["date"] for r in moved}
        names = {r["key"].split(" #")[0] for r in moved}
    db.execute(f"UPDATE checkins SET used={where} WHERE used IS NOT {where}")
    if dates is not None:
        near = {(dt.date.fromisoformat(d) + dt.timedelta(days=n)).isoformat() for d in dates if d for n in range(-16, 11)}
        for r in db.execute("SELECT id,date,text,week FROM entries").fetchall():
            if r["date"] in dates or r["date"] in near and db.execute("SELECT 1 FROM mentions WHERE entry_id=? AND status='check'", (r["id"],)).fetchone() or names and any(n in folded for folded in [make_key(r["text"])] for n in names):
                save_mentions(db, r["id"], None if r["week"] else r["date"], r["text"])
        return
    for r in db.execute("SELECT id,date,text,week FROM entries").fetchall() * 2:  # the second time, every page knows where the others were
        save_mentions(db, r["id"], None if r["week"] else r["date"], r["text"])  # a week is not a day, so that day's rides do not count


# ---------- importing GIS and ride data ----------
def _column(fields, *wanted):
    lower = {(f or "").strip().lower(): f for f in fields}
    return next((lower[w] for w in wanted if w in lower), None)


def _position(lat, lon):
    lat, lon = float(lat), float(lon)
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError
    return lat, lon


def add_place(db, name, kind, region, lat, lon, source):
    pid = db.execute("INSERT INTO places(name,kind,region,lat,lon,source) VALUES(?,?,?,?,?,?)",
                     (name, kind, region, lat, lon, source)).lastrowid
    db.executemany("INSERT INTO names VALUES(?,?)", [(k, pid) for k in (nearby_aliases if kind in NEARBY else aliases)(name)])
    if kind == "Trail":
        db.executemany("INSERT INTO names VALUES(?,?)", [(k, pid) for k in {trail_short(make_key(p)) for w in (name, name.replace("'s", "s")) for p in (w, w.split(" - ")[0])} if len(k) > 3])


def _csv(text, *required):
    rows = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    fields = rows.fieldnames or []
    cols = [_column(fields, *names) for names in required]
    if None in cols:
        need = ", ".join(n[0] for n, c in zip(required, cols) if c is None)
        raise ValueError(f"Could not find a column for: {need}. Columns in the file: {', '.join(map(str, fields))}")
    return rows, fields, cols


LAT = ("lat", "latitude", "crd_latitude", "y")
LON = ("lon", "lng", "long", "longitude", "crd_longitude", "x")


def import_places(db, filename, text, source=None):
    """Place-name CSV, or GeoJSON of points and trails, in latitude/longitude. Returns (added, skipped)."""
    source, added, skipped = source or os.path.basename(filename), 0, 0
    db.execute("DELETE FROM places WHERE source=?", (source,))
    if source != "sample-places.csv":
        db.execute("DELETE FROM places WHERE source='sample-places.csv'")
    if filename.lower().endswith((".geojson", ".json")):
        try:
            features = json.loads(text)["features"]
        except (KeyError, TypeError, ValueError):
            raise ValueError("This is not a map file") from None
        for f in features:
            props, geom = f.get("properties") or {}, f.get("geometry") or {}
            name = next((v for k, v in props.items() if k.lower() in ("name", "title", "trail_name") and v), None)
            point = geom.get("coordinates")
            if point and geom.get("type") != "Point":
                while isinstance(point[0], list) and isinstance(point[0][0], list):
                    point = point[0]
                point = point[len(point) // 2]
            try:
                lat, lon = _position(point[1], point[0])
                add_place(db, str(name or 1 / 0), str(props.get("type") or "map feature"), "", lat, lon, source)
                added += 1
            except (TypeError, ValueError, IndexError, ZeroDivisionError):
                skipped += 1
        return added, skipped
    rows, fields, (name, lat, lon) = _csv(text, ("name", "place", "title"), LAT, LON)
    kind = _column(fields, "feat_type", "type", "kind", "feature_type")
    region = _column(fields, "region", "land_district", "district")
    for r in rows:
        try:
            la, lo = _position(r[lat], r[lon])
            if not r[name]:
                raise ValueError
        except (TypeError, ValueError):
            skipped += 1
            continue
        add_place(db, r[name].strip(), r.get(kind) or "", r.get(region) or "", la, lo, source)
        added += 1
    return added, skipped


def local_date(stamp):
    """GPX times are UTC, so a morning ride in New Zealand carries yesterday's date."""
    t = dt.datetime.fromisoformat(stamp.strip().replace("Z", "+00:00"))
    if t.tzinfo is None:
        t = t.replace(tzinfo=dt.timezone.utc)
    try:
        from zoneinfo import ZoneInfo
        zone = ZoneInfo(os.environ.get("DIARYMAP_TZ", "Pacific/Auckland"))
    except Exception:
        zone = None  # no time zone data: use this computer's own zone
    return t.astimezone(zone).date().isoformat()


def add_checkin(db, date, name, lat, lon, track=None, sample=0, doc="by hand"):
    """Returns 1 if it is new. Every file that names a check-in is kept, so it goes only when the last one is erased."""
    if lat is None:
        same = db.execute("SELECT id FROM checkins WHERE date=? AND name=?", (date, name))
    else:
        same = db.execute("SELECT id FROM checkins WHERE date IS ? AND name=? AND near IS NULL AND abs(lat-?)<1e-4 AND abs(lon-?)<1e-4",
                          (date, name, lat, lon))
    old = same.fetchone()
    number = old["id"] if old else db.execute("INSERT INTO checkins(date,name,key,lat,lon,track,sample) VALUES(?,?,?,?,?,?,?)",
                                              (date, name, trail_key(name), lat, lon, json.dumps(track) if track else None, sample)).lastrowid
    if not sample:
        db.execute("INSERT OR IGNORE INTO came VALUES('checkin',?,?)", (str(number), doc))
    return int(not old)


def pasted_checkins(text):
    """[(date, trail)] from the Trailforks check-in table, copied and pasted: 'Example Track   Aug 17, 2026'."""
    out, waiting = [], ""
    for line in (x.strip() for x in text.splitlines()):
        m = re.search(r"(?:^|\s)(" + _MON + r"\s+\d{1,2},?\s+\d{4})$", line, re.I)
        found = read_date(m.group(1), None) if m else None
        name = (line[:m.start()].strip() or waiting) if m else ""
        if found and found[0] and name:
            out.append((found[0], name))
        waiting = "" if m or re.fullmatch(r"(?i)check-?in history|trail|date|trail\s+date", line) else line
    return out


def import_checkins(db, filename, text, sample=0, doc="by hand"):
    """CSV with date, name, lat, lon columns, or a GPX ride. Returns (added, skipped)."""
    if filename.lower().endswith(".gpx"):
        if "<!DOCTYPE" in text or "<!ENTITY" in text:
            raise ValueError("This GPX file has parts a normal ride file does not have, so it was not read.")
        root = ET.fromstring(text.lstrip("\ufeff").encode("utf-8"))
        for el in root.iter():
            el.tag = el.tag.rsplit("}", 1)[-1]
        points = [p for t in ("trkpt", "rtept", "wpt") for p in root.iter(t)]
        if not points:
            raise ValueError("No GPS points in this file")
        track = [_position(p.get("lat"), p.get("lon")) for p in points]
        name = next((t.findtext("name") for t in root.iter("trk") if t.findtext("name")), None) or \
            os.path.splitext(os.path.basename(filename))[0]
        stamp = next((p.findtext("time") for p in points if p.findtext("time")), None)
        step = max(1, len(track) // 200)
        added = add_checkin(db, local_date(stamp) if stamp else None, name.strip(), *track[0], track=track[::step], sample=sample, doc=doc)
        return added, 1 - added
    rows, _, (date, name, lat, lon) = _csv(text, ("date", "checkin_date", "ride_date", "created"),
                                           ("name", "trail", "title", "location"), LAT, LON)
    added = skipped = 0
    for r in rows:
        found = read_date(r[date] or "", None)
        try:
            la, lo = _position(r[lat], r[lon])
            if not found or not found[0] or not r[name]:
                raise ValueError
        except (TypeError, ValueError):
            skipped += 1
            continue
        ok = add_checkin(db, found[0], r[name].strip(), la, lo, sample=sample, doc=doc)
        added, skipped = added + ok, skipped + 1 - ok
    return added, skipped
