"""Finds courses, skills, things learned, food, culture (films, music, books) and what you did for others, and links each to a place.

These are topics the writing mentions, so each one is a suggestion until a person keeps it.
"""
import datetime as dt
import functools
import json
import pathlib
import re

import diarymap as dm
import food
import given
import story

LIST = pathlib.Path(__file__).resolve().with_name("skills.txt")
CULTURE = LIST.with_name("culture.txt")
BY_HAND = "by hand"
COURSE = re.compile(r"\b([A-Z]{4})[ -]?(\d{3})\b")  # ENEL445
NOT_COURSE = {"IEEE", "ISBN", "ISSN", "HTTP", "PAGE", "ROOM", "YEAR", "JUNE", "JULY", "UNIT", "ANZS", "NZBN"}
LEARNED = re.compile(r"\b(?:[Ll]earn(?:ed|t)|[Tt]aught (?:me|us|myself)|practi[sc]ed how|show(?:ed|n) (?:me|us) how)\s+(?:how\s+)?to\s+"
                     r"([a-z][\w'’-]*(?:\s+(?!(?:and|but|with|at|in|from|on|so|then|today|this|when|while|because)\b)[a-z][\w'’-]*){0,4})")
# What someone was shown, told or did for the first time, up to the first stop or joining word.
_STOP = r"(?!(?:and|but|that|which|who|when|while|so|then|because|today|yesterday|at|if)\b)"
_WHAT = rf"((?:{_STOP}[\w'’-]+)(?:\s+{_STOP}[\w'’-]+){{0,7}})"
MORE = [(name, re.compile(rf"\b{cue}\s+{_WHAT}", re.I)) for name, cue in (
    ("Learned about", r"(?:learn(?:ed|t)|found out|taught (?:me|us)|told (?:me|us))\s+(?:a lot |more |all )?about"),
    ("Learned that", r"(?:learn(?:ed|t)|found out|discovered)\s+that"),
    ("Learned how", r"(?:learn(?:ed|t)|found out|discovered|saw)\s+how(?!\s+to\b)"),
    ("Shown", r"(?:(?:took|walked|talked)\s+(?:me|us)\s+through|show(?:ed|n)\s+(?:me|us)(?!\s+how\b))"),
    ("Saw", r"(?:went|got|able) to see"),
    ("First", r"my first(?: ever(?: time)?| time)"))]

# Other ways of saying it: a first time, a knack, a lesson, an award, something invented.
_DONE = r"(?:did|do|had|went to|attended|tried|tryed|started|got|took|joined|finished)"
WAYS = [(name, re.compile(rx, re.I)) for name, rx in (
    ("First time: {}", r"\b((?!(?:saw|seen|met|see|it|this|that|was|is|been|there|out|up|visited|left|arrived)\b)[a-z][\w'’-]*(?:[ ]+(?!(?:and|but|then|which|where|when|because|so|it|that|this|there)\b)[\w'’-]+){1,7})[ ]+for (?:the|my) first time\b(?!\s+(?:in|since|all)\b)"),
    ("{}", rf"\bgot the hang of (?:the |a |an )?{_WHAT}"),
    ("{}", rf"\b(?:figured|worked|sussed) out ((?:how|why)\b(?:[ ]+{_STOP}[\w'’-]+){{1,7}})"),
    ("Need to {}", rf"\b(?:realised|realized|learnt|learned) (?:that )?(?:I|you|we) (?:had|have|need|needed) to {_WHAT}"),
    ("Practising {}", rf"\b(?:practi[sc]ed|pratised|rehearsed) (?:the |our |my )?{_WHAT}"),
    ("Relearning {}", rf"\bre-?learn(?:ed|t) (?:to |how to |the )?{_WHAT}"),
    ("Inventing {}", rf"\b(?:invented|programmed|coded) (?:my own |our own |a |an )?{_WHAT}"),
    ("{} project", r"\bfinished (?:off )?(?:my|our) ((?:[\w'’-]+ ){1,4})project\b"),
    ("{}", r"\b(?:got|received|recieved|earned|earnt|passed|achieved|acheived) (?:my|a|an|the) ((?:(?!and\b)[\w'’&-]+ ){1,3}(?:award|badge|certificate|diploma|licen[cs]e))\b"),
    ("{}", rf"\b{_DONE} (?:a |an |the |my |our |some )?(?:\w+ hour )?((?:(?!(?:no|only|to|of|on|in|for|and|a|the|her|his|their|week|last|next|first|second|other)\b)[a-z]+ ){{1,2}}(?:lessons?|tuition|workshop|training session|practi[sc]e))\b"))]
COURSE_DAYS = re.compile(r"\b((?:[a-z][\w-]* )?(?:workshop|course|training))\b", re.I)  # "Wifi workshop: First day: (basics and safety)"
DAY_TOPICS = re.compile(r"\b(?:first|second|third|fourth|fifth|sixth|last) day\b[^:(\n]{0,25}:?[ ]*\(([^)\n]{4,160})", re.I)


def ways(text):
    """[(name, start, end)] of things learned that are said in some other way than "learned to"."""
    out = []
    for form, pattern in WAYS:
        for m in pattern.finditer(text):
            _, a, b = story.sentence(text, m.start())
            before = text[a:m.start()]
            if NOT_YET.search(before) or story.someone_else(text, m.start()):
                continue
            if form.startswith("First time"):  # the words must start where the clause does: "Saw a whale for the first time" is not a skill
                last = re.search(r"([\w'’-]+)\s+$", before)
                if last and last[1].lower() not in ("i", "we", "me", "and", "then", "also", "just", "finally") or re.search(r"\bwas\b|^(?:all|to)\b", m[1]):
                    continue
            what = re.sub(r"\s+", " ", re.sub(r"^(?:(?:I|we|me|also|then|had|have|still|got to|managed to|did(?= \w+ \w))\s+)+", "", m[1], flags=re.I)).strip()
            what = re.sub(r"\s+(?:at|in|on|for|with|to|of|the|a|an|by|from|per)$", "", what)
            if len(what) > 2 and what.lower() not in ("it", "that", "this", "one", "some"):
                if not before.strip(" -(*"):
                    what = what[:1].lower() + what[1:]  # only a capital because it starts the sentence
                if any(w[0].isupper() and not w.isupper() and dm.fold(w) not in PEOPLES and dm.fold(w) not in LIKE_NAMES for w in dm.WORD.findall(what)):
                    continue  # probably about a person
                name = form.format(what)
                out.append((name[:1].upper() + name[1:], m.start(1), m.end(1)))
    for c in COURSE_DAYS.finditer(text):
        end = c.end()
        for m in DAY_TOPICS.finditer(text, c.end(), c.end() + 1500):
            if m.start() - end > 500:
                break
            end = m.end()
            at = m.start(1)
            for part in re.split(r"(,\s*|\.\s.*$|\s+and\s+(?=\w+ing\b))", m[1]):
                said = part.strip(" .")
                if part and not re.match(r",|\.\s|\s+and\s", part) and 0 < len(said.split()) <= 8 and said[:1].islower():
                    out.append((f"{c[1][:1].upper()}{c[1][1:]}: {said}", at, at + len(part)))
                at += len(part)
    return out


NOT_YET = re.compile(r"\b(?:not|never|want(?:ed)? to|will|should|would|could|going to|hope to|plan(?:ned|ning)? to|need(?:ed)? to|forgot|missed|no)\b|n['’]t\b", re.I)

# ---------- culture ----------
_KIND = {"film": "film", "movie": "film", "documentary": "documentary", "album": "music", "song": "music", "band": "music", "concert": "music",
         "gig": "music", "book": "book", "novel": "book", "series": "series", "show": "show", "podcast": "podcast", "musical": "musical",
         "anime": "anime", "video game": "video game"}
_TYPES = "|".join(_KIND)
_CAP = r"[A-Z0-9][\w'’&-]*"
_TITLE = rf"{_CAP}(?::?\s+(?:(?:of|the|and|a|an|to|is)\s+)*{_CAP}){{0,7}}"
_NAMED = rf"(?:[\"“](?P<q>[^\"”\n]{{2,60}})[\"”]|(?P<t>{_TITLE}))"
WATCH = {"watch": "film or show", "liste": "music", "readi": "book", "read": "book", "binge": "series", "strea": "film or show"}
CULTURE_CUES = [
    re.compile(rf"{_NAMED}\s+(?P<k>{_TYPES})s?\b"),                                                      # Mortal Kombat film
    re.compile(rf"\b(?P<k>{_TYPES})\s+(?:called|named)?\s*{_NAMED}(?:(?<=[\"”])|(?=\s*(?:[.,;:!?)\n-]|$|with\b|at\b|on\b|in\b|and\b)))"),  # the film Dune
    re.compile(rf"\b(?P<v>[Ww]atch(?:ed|ing)|[Ll]isten(?:ed|ing) to|[Rr]ead(?:ing)?|[Bb]inged|[Ss]treamed)\s+(?:the\s+)?{_NAMED}"),
    re.compile(rf"{_NAMED}[^.!?\n]{{0,30}}[.!?]\s+(?:I\s+)?(?:really\s+)?(?:loved|enjoyed|liked|hated)\s+(?P<v>watching|listening|reading)(?:\s+to)?\s+(?:that|it|this)\b"),
    re.compile(rf"(?:^|[.!?\n]\s*|\s[-–—]\s+){_NAMED}\s+(?=on (?:the|my|our) (?:plane|flight)\b)(?P<p>)"),
    re.compile(rf"\b(?P<c>[Cc]hannel|[Pp]odcast)s?\s+like\s+{_NAMED}")]
NOT_TITLE = dm.NOT_PLACES | set("""another this that my our first new great old last next each every me him them i i'm facebook youtube netflix
watched watching read reading listened saw seen loved then also met went""".split())

PEOPLES = set("""maori pasifika english french german spanish italian greek roman chinese japanese korean indian thai australian
aboriginal zealand new european african american asian python java excel matlab arduino linux windows raspberry pi""".split())

LIKE_NAMES = {"scout", "scouts", "silver", "gold", "bronze", "english", "maths", "science"}  # often written with a capital, and never a person

ONLINE = re.compile(r"\((?:channel|podcast)\)$")  # found on the internet, wherever you happened to be
UNIVERSITY = re.compile(r"\b(?:uni|university|polytechnic|institute of technology|ara institute)\b", re.I)


def terms(path=LIST):
    """[(name, pattern)] from skills.txt: 'Name = another way to write it, another'."""
    out = []
    for line in pathlib.Path(path).read_text("utf-8-sig").splitlines():
        name, _, others = line.partition("#")[0].partition("=")
        ways = [w.strip() for w in [name, *others.split(",")] if w.strip()]
        if ways:
            # Capitals such as MPC must match exactly; ordinary words may be written with any capitals.
            looks = [re.sub(r"\s*\(.*\)$", "", w) for w in ways]  # "Hotpot (food)" is written "hotpot"
            parts = [re.sub(r"(?:\\ |\\-|\s|-)+", r"[\\s-]+", re.escape(w)) for w in looks]
            parts = [p if w[:3].isupper() else f"(?i:{p}s?)" for p, w in zip(parts, ways)]
            out.append((ways[0], re.compile(r"(?<!\w)(?:" + "|".join(parts) + r")(?!\w)")))
    return out


@functools.lru_cache(maxsize=1)
def _terms():
    return terms()


@functools.lru_cache(maxsize=1)
def _culture():
    return terms(CULTURE) if CULTURE.exists() else []


DID = re.compile(r"\b(?:watch(?:ed|ing)|saw|seen|went to|going through|listen(?:ed|ing) to|read(?!y)|reading|finished|played|binged|streamed|attended|visited|performed|celebrated|joined|toured)\b", re.I)
NOT_DONE = re.compile(r"\b(?:not|never|want(?:ed)? to|going to (?:watch|see|read)|should|will|trailer|advert\w*|poster|recommended|instead of|hope to|without)\b|n['’]t\b", re.I)
AFTERWARDS = re.compile(r"\s*(?:-\s*)?(?:I\s+|we\s+)?(?:really\s+)?(?:loved|enjoyed|liked|hated)\s+(?:watching|listening|reading|it|that|the (?:film|movie|book|show|concert|album))\b", re.I)


def taken_in(text, start, end):
    """'did' if the writing says you watched, heard, read or went to it yourself, else 'mention'."""
    i, a, b = story.sentence(text, start)
    before, rows = text[a:start], story.sentences(text)
    if NOT_DONE.search(before):
        return "mention"
    done = [m for m in DID.finditer(before) if not story.someone_else(text, a + m.start())]
    if done or i + 1 < len(rows) and AFTERWARDS.match(text[slice(*rows[i + 1])]):
        return "did"
    if DID.search(before):
        return "mention"
    # A title by itself with "on the plane" says what you had on; anything else is only a mention.
    return "did" if not before.strip(" -–—,") and story.ON_PLANE.search(text[end:b]) else "mention"


def culture(text):
    """[(name with what it is, start, end, 'did' or 'mention')]: films, music, books and so on that the writing names."""
    out = {}
    for cue in CULTURE_CUES:
        for m in cue.finditer(text):
            g = m.groupdict()
            title, at = (g["q"], m.start("q")) if g["q"] else (g["t"], m.start("t"))
            if not g["q"]:
                words = title.split()
                while words and words[0].lower() in NOT_TITLE - {"the", "a", "an"}:
                    words.pop(0)
                while words and words[0].lower() in ("the", "a", "an") and g.get("k") and m.start("k") > at:
                    words.pop(0)  # "the Six60 concert"
                title = " ".join(words).rstrip("'’-:")
                if not words or all(w.lower() in NOT_TITLE for w in words) or title.replace(" ", "").isdigit():
                    continue
                at = max(at, text.find(words[0], at))
            if g.get("k") == "series" and re.search(r"\b(?:Taylor|Fourier|Maclaurin|Laurent|Power|Time|World)$", title):
                continue  # mathematics or sport
            if g.get("v") and not g["q"] and dm.is_person(title) and (" " not in title or re.match(r"\s+(?:talk|speak|play|sing|tell|and|with|about|go|do|try|run|race|present|perform)", text[m.end():])):
                continue  # "listened to Sarah" is about a person
            what = _KIND[g["k"]] if g.get("k") else g["c"].lower() if g.get("c") else WATCH[g["v"].lower()[:5]] if g.get("v") else "film or show"
            how = taken_in(text, at, at + len(title))
            if g.get("c") and re.search(r"\bhear(?:ing|d)\b", text[story.sentence(text, at)[1]:at], re.I) and not story.someone_else(text, at):
                how = "did"  # "hearing about it on channels like TLDR"
            old = next((n for n in out if n.rsplit(" (", 1)[0].lower() == title.lower()), None)
            if not old:
                out[f"{title} ({what})"] = [at, at + len(title), how]
            elif how == "did" and out[old][2] != "did":
                out[old] = [at, at + len(title), how]  # mentioned first, watched later
    for name, pattern in _culture():
        for m in pattern.finditer(text):
            how = taken_in(text, m.start(), m.end())
            if name not in out or how == "did" and out[name][2] != "did":
                out[name] = [m.start(), m.end(), how]
    return [(n, *v) for n, v in out.items()]


@functools.lru_cache(maxsize=20000)
def seek(text):
    """[(name, kind, prefix, [(start, end)], how)] in one piece of writing. Remembered, so a small change is quick on the Pi."""
    found = {}
    for m in COURSE.finditer(text):
        if m[1] not in NOT_COURSE:
            found.setdefault(m[1] + m[2], ("course", m[1], [], "did"))[2].append(m.span())
    for name, pattern in _terms():
        at = [m.span() for m in pattern.finditer(text)]
        if at:
            found[name] = ("skill", None, at, "did")
    for m in LEARNED.finditer(text):
        found.setdefault("Learned to " + re.sub(r"\s+", " ", m[1]), ("learned", None, [], "did"))[2].append(m.span())
    for label, pattern in MORE:
        for m in pattern.finditer(text):
            what = re.sub(r"^(?:the|a|an|some|his|her|their)\s+", "", re.sub(r"\s+", " ", m[1]), flags=re.I)
            if what.isupper() and len(what) > 5:
                what = what.lower()
            if re.match(r"(?:(?:it|this|that|them|him|her)$|\d)", what, re.I) or label == "Shown" and re.match(r"(?:in|on|around|round|that|up)\b", what, re.I):
                continue
            if label in ("Shown", "Saw") and not what[:1].islower():  # a person or a place, not a subject
                continue
            if any(w[0].isupper() and not w.isupper() and dm.fold(w) not in PEOPLES for w in dm.WORD.findall(what)):
                continue  # probably about a person, so it stays in the page
            found.setdefault(f"{label} {what}", ("learned", None, [], "did"))[2].append(m.span())
    for name, start, end in ways(text):
        if not any(k == "learned" and any(a < end and start < b for a, b in at) for k, _, at, _ in found.values()):
            found.setdefault(name, ("learned", None, [], "did"))[2].append((start, end))
    for name, start, end, how in culture(text):
        found.setdefault(name, ("culture", None, [(start, end)], how))
    out = [(name, *f) for name, f in found.items()]
    meals = {}
    for name, how, start, end in food.find(text):
        old = meals.get(name)
        if old:
            old[3].append((start, end))
        if not old or how == "did" and old[4] != "did":  # the time you had it is the one that is shown
            meals[name] = (name, "food", None, [(start, end)] + (old[3] if old else []), how)
    return out + list(meals.values())


def _spots(rows, text_at, mentions, homes):
    """Where you were at each point of the writing: [{at, name, lat, lon, day, home, end}], places you went to only."""
    out = []
    for r in rows:
        shift, parts = text_at[r["id"]], r["parts"]
        went = story.visited({"mentions": mentions.get(r["id"], [])})
        for m in mentions.get(r["id"], []):  # a whole city still says where you ate: "ate them by the Springfield lake"
            if m["how"] != "mention" and not any(m is o for o in went):
                out.append({"at": shift + max(0, m["start"]), "end": shift + max(0, m["start"]) + m["len"], "name": m["name"], "lat": m["lat"], "lon": m["lon"],
                            "day": story.day_at(parts, max(0, m["start"]))[0], "home": False, "town": True, "only_town": True, "sells": True})
        for m in went:
            out.append({"at": shift + max(0, m["start"]), "end": shift + max(0, m["start"]) + m["len"], "name": m["name"], "lat": m["lat"], "lon": m["lon"],
                        "day": story.day_at(parts, max(0, m["start"]))[0], "home": False, "town": bool(story._town(m)), "sells": bool({"City", "Town", "Village", "Suburb"} & set(m.get("kinds", ()))), "eatery": eatery(m)})
        out.sort(key=lambda s: s["at"])
        for h in story.GOT_HOME.finditer(r["text"]):
            if story.someone_else(r["text"], h.start()):
                continue
            day, at = story.day_at(parts, h.start())[0], shift + h.start()
            near = [s for s in out if s["at"] <= at] or out
            home = story.home_on(homes, day, near[-1]) if near else None
            if home:
                out.append({"at": at, "end": at, "name": "Home, " + home["name"], "lat": home["lat"], "lon": home["lon"], "day": day, "home": True})
                out.sort(key=lambda s: s["at"])
    return out


BOUGHT = re.compile(r"\b(?:take ?a?ways?|chinese|indian|thai|fish (?:and|&|n) chips|(?:hot )?chips|pizzas?|burgers?|kebabs?|sushi|curry|butter chicken|kfc|mcdonalds?)\b", re.I)
# "my 2015 winning speech", "a speech I gave in 2015": it belongs to that year, whenever it was written down.
THAT_YEAR = re.compile(r"\b(?:my|our|the|in|back in|from|during) ((?:19|20)\d\d)\b(?![/-]\d)")


def from_year(text, start, end, date, name=""):
    """The earlier year something was done in, when the words say so, or None."""
    if not date:
        return None
    _, a, b = story.sentence(text, start)
    said = [m for m in THAT_YEAR.finditer(text, max(a, start - 12), min(b, end + 10)) if m.end() > start - 2 or not text[m.end():start].strip()]
    year = said[0][1] if said else (re.search(r"\bin ((?:19|20)\d\d)$", name) or [0, None])[1]
    return year if year and year < date[:4] else None


LEFT_FROM = re.compile(r"\b(?:walked|walk|drove|biked|cycled|left|came|went|bussed|caught [\w ]{1,20})\b[^.]{0,25}?\b(?:from\s+)?(?:the\s+)?$", re.I)


def _where(text, start, end, kind, spots, day, around=None):
    """The place something was eaten, watched or heard: (name, lat, lon, why) or None."""
    i, a, b = story.sentence(text, start)
    every = spots
    spots = [s for s in every if not s.get("only_town")]
    here = [s for s in spots if a <= s["at"] < b and not s["home"]]
    ate = [s for s in every if end <= s["at"] < b and not s["home"] and re.search(r"\b(?:ate|eaten|eat|had)\b[^.]{0,20}\b(?:at|in|by|near|beside)\s+(?:the\s+)?$", text[end:s["at"]])] if kind == "food" else []
    if ate:
        return ate[0]["name"], ate[0]["lat"], ate[0]["lon"], f"You wrote that you ate it at {ate[0]['name']}"
    beside = [s for s in here if s["at"] >= end and re.search(r"\b(?:at|in|from|by|near)\s+(?:the\s+)?$", text[end:s["at"]])] or [s for s in here if s["at"] < start][-1:]
    before = [s for s in spots if s["at"] <= start]
    pick, why = None, "Named beside {}"
    if beside:
        pick = beside[0]
    elif re.search(r"\bthere\b", text[end:b]) and [s for s in before if not s["home"]]:
        pick = [s for s in before if not s["home"]][-1]
        why = "You wrote \"there\" after {}"
    elif kind == "food":
        for a2, b2 in story.sentences(text)[i + 1:i + 3]:
            left = [s for s in spots if a2 <= s["at"] < b2 and not s["home"] and s["day"] == day and re.search(r"\bfrom\s+(?:the\s+)?$", text[a2:s["at"]]) and LEFT_FROM.search(text[a2:s["at"]])]
            if left:
                pick, why = left[0], "A guess: you wrote that you left from {} afterwards"
                break
        same = [s for s in before if s["day"] == day]
        if not pick and same:
            pick, why = same[-1], "A guess: {} is the last place you named before it that day"
            if BOUGHT.search(text[start:end]) and not pick.get("eatery") and not pick.get("sells"):  # takeaways are not sold on a bike trail or in a park
                near = [s for s in every if s["at"] <= start and s["day"] == day and s.get("sells") and dm.km(s, pick) < 40]
                if near:
                    pick, why = near[-1], "A guess: you bought it, and {} is the town you were in that day"
                elif around and (likely := around()) and dm.km({"lat": likely[1], "lon": likely[2]}, pick) < 130:
                    return *likely[:3], f"A guess: you bought it, and {likely[3]} is the town you were around then"
    elif before and start - before[-1]["at"] <= 250:  # a film can come up anywhere, so only a place named just before it counts
        pick = before[-1]
    return pick and pick["name"] and (pick["name"], pick["lat"], pick["lon"], why.format(pick["name"]))


# ---------- meals out ----------
EATERY = {"restaurant", "cafe", "fast food", "bakery", "pub", "bar", "food court", "ice cream", "pastry", "deli", "biergarten"}
EATS = re.compile(r"\b(?:caf[eé]|restaurants?|takeaways?|bakery|eatery|diner|pizzeria|pizza|pasta|burgers?|sushi|bistro|fish (?:&|and) chips|bar and|brewery|brewing|tavern|kebabs?|noodles?|grill|steakhouse|coffee|baking|bakehouse|roastery)\b", re.I)
NOT_EATEN = re.compile(r"\b(?:(?:did|could|would)(?:n['’]?t| not) (?:eat|have|get|order|go|stop|stay|find)|decided not|(?:had|have|took|having) a (?:quick )?look at|(?:was|were|is|had) (?:all )?(?:closed|shut|fully booked|booked out)|"
                       r"(?:walked|drove|rode|biked|went) (?:past|by)|too (?:full|busy)|no (?:tables?|seats?|room)\b|without eating|"
                       r"(?:worked|working|works|job|interview|volunteer\w*) (?:at|for)|(?:(?<!like we )(?<!like I )would (?:normally|usually)|next to|across from|opposite|outside|beside|near|cues?|queues?)\b)", re.I)
WHICH = re.compile(r"\b(breakfast|brunch|lunch|dinner)\b", re.I)


def eatery(m):
    """Is this place somewhere to eat? Known from the street map, from your own list, or from its name."""
    for c in json.loads(m["candidates"] or "[]"):
        if abs(c["lat"] - m["lat"]) < 1e-6 and abs(c["lon"] - m["lon"]) < 1e-6:
            what = (c.get("region") or "")
            if (c.get("kind") or "").startswith("Your"):
                return bool(EATS.search(c["name"] + " " + what.split(".")[0]))
            return c.get("kind") == "Spot" and what.split(",")[0].lower() in EATERY
    return bool(EATS.search(m["name"]))


def meal_at(text, m):
    """'Dinner at Schnapps' for a place to eat that you went to, or None where the writing says you did not eat there."""
    _, a, b = story.sentence(text, m["start"])
    end = m["start"] + m["len"]
    if re.search(NOT_EATEN.pattern.rsplit("|(?:(?<!like", 1)[0] + ")", text[a:b], re.I) or NOT_EATEN.search(text[max(a, m["start"] - 60):m["start"]]):
        return None
    if story.someone_else(text, m["start"]) and not re.search(r"\b(?:I|we|me|us|our|my)\b", text[a:m["start"]], re.I):
        return None
    meals = [(min(abs(a + w.start() - end), abs(m["start"] - a - w.end())), w[1]) for w in WHICH.finditer(text[a:b])]
    near = min(meals, default=(999, ""))
    return (near[1].capitalize() if near[0] <= 40 else "Meal") + " at " + m["name"]


ON_SCREEN = re.compile(r"\((?:film|film or show|documentary|series|show|anime)\)$")


def town(towns, been, lived, day, week):
    """The town or city you were most likely in on a day, from where you were that day and the ones beside it.

    With nothing written then, it is the town you were around most in the two months either side, so a trip before or after does not count."""
    if not day:
        return None
    first = dt.date.fromisoformat(day)
    last = first + dt.timedelta(days=6 if week else 0)
    near = []
    for d, spot in been:
        days = max(0, (first - d).days, (d - last).days)
        if days <= 60:
            near.append(dict(spot, days=days))
    if not near:
        return None
    near = [n for n in near if n["days"] <= (0 if week else 1)] or [dict(n, days=0) for n in near]
    best = max(towns, key=lambda t: dm.support(t, near) * (1.5 if t["kind"] == "City" else 1), default=None)
    if not best or not dm.support(best, near):
        return None
    home = story.home_on(lived, day, best)
    return (home and "Home, " + home["name"] or best["name"], (home or best)["lat"], (home or best)["lon"], best["name"])


def rebuild(db):
    """Make the suggestions again. Anything a person kept, removed or placed stays as it is."""
    story.find_homes(db)
    profiles = given.find_jobs(db)
    work = given.jobs(db)
    helped = {}  # what a page's own `Helped:` lines say you did. They take the place of what the program would find on it
    for r in db.execute("SELECT * FROM helped"):
        helped.setdefault(r["page_id"], []).append(r)
    learnt = {}  # and its `Learned:` lines
    for r in db.execute("SELECT * FROM learnt"):
        learnt.setdefault(r["page_id"], []).append(r)
    lived, airports = story.homes(db), story.main_airports(db)
    homes = {r["key"]: r for r in db.execute("SELECT * FROM homes")}
    told = {(r["doc"], r["name"]): r["how"] for r in db.execute("SELECT * FROM exposed")}
    every = dm.mentions_of(db)
    out_to_eat = {i: [m for m in rows if m["how"] != "mention" and m["status"] != "ignored" and m["start"] >= 0 and eatery(m)] for i, rows in every.items()}
    kept_out = {}
    for r in db.execute("SELECT page_id, key FROM visits WHERE how IN ('mention','none')"):
        kept_out.setdefault(r["page_id"], set()).add(r["key"])
    places = {i: [m for m in rows if m["how"] != "mention" and m["status"] in ("matched", "likely", "confirmed", "checkin", "photo") and
                  not m["why"].startswith("Company:")] for i, rows in every.items()}
    towns = [dict(r) for r in db.execute("SELECT name, kind, lat, lon FROM places WHERE kind IN ('City','Town')")]
    been = []  # (day, place) of everything you went to
    for r in db.execute("SELECT id, date, text, week FROM entries WHERE date IS NOT NULL").fetchall():
        parts = story.days(r["text"], r["date"], r["week"])
        been += [(dt.date.fromisoformat(story.day_at(parts, max(0, m["start"]))[0]), {"lat": m["lat"], "lon": m["lon"]}) for m in places.get(r["id"], [])]
    been += [(dt.date.fromisoformat(r["date"]), {"lat": r["lat"], "lon": r["lon"]}) for r in db.execute("SELECT date, lat, lon FROM checkins WHERE date IS NOT NULL AND lat IS NOT NULL")]
    # One unit is one day in one document. Pages with no date, such as a report, are taken together.
    units = {}
    for r in db.execute("""SELECT e.id, e.date, e.text, e.week, p.id page, p.title, p.source, p.checked, p.kind, p.facts FROM entries e
                           JOIN pages p ON p.id=e.page_id ORDER BY p.id, e.id"""):
        r = dict(r)
        r["written"] = r["kind"] != "photo"
        if not r["written"]:  # the words read in the photo, such as a sign or a poster
            r["text"] = json.loads(r["facts"] or "{}").get("draft") or ""
        r["parts"] = story.days(r["text"], r["date"], r["week"])
        doc = r["source"] or f"page {r['page']}"
        units.setdefault((doc, r["date"] or ""), []).append(r)
    docs = {doc for doc, _ in units}
    db.execute("DELETE FROM skills WHERE status='suggested'")
    for r in db.execute("SELECT id, doc FROM skills").fetchall():
        if r["doc"] not in docs and r["doc"] != BY_HAND:
            db.execute("DELETE FROM skills WHERE id=?", (r["id"],))
    decided, adrift = {}, {}
    for r in db.execute("SELECT id, doc, date, name FROM skills"):
        decided[r["doc"], r["date"] or "", r["name"]] = r["id"]
        if (r["doc"], r["date"] or "") not in units:  # the writing has been given another date since
            adrift[r["doc"], r["name"]] = r["id"]
    for (doc, date), rows in units.items():
        text, near, text_at, flown = "", [], {}, []
        for r in rows:
            text_at[r["id"]] = len(text)
            for m in places.get(r["id"], []):
                # A report names places for many reasons, so with no date only a university counts.
                if date or UNIVERSITY.search(m["name"]):
                    near.append((len(text) + max(0, m["start"]), m["name"], m["lat"], m["lon"], f"Named beside {m['name']}"))
            if date and r["written"]:
                flown += [dict(f, at=len(text) + f["at"]) for f in story.flights(r["text"], every.get(r["id"], []), airports)]
            text += r["text"] + "\n\n"
        found, at_place, done, told_at = list(seek(text)), {}, set(), {}
        if any(r["page"] in learnt for r in rows):
            found = [f for f in found if f[1] != "learned"]
        for r in rows:
            if doc in profiles or not r["written"]:
                continue
            for h in learnt.get(r["page"], ()):  # what the page's own `Learned:` lines say
                at = r["text"].find(h["said"]) if h["said"] else -1
                if at >= 0 and ("learned", h["name"]) not in done:
                    done.add(("learned", h["name"]))
                    told_at["learned", h["name"]] = h["place"]
                    span = (text_at[r["id"]] + at, text_at[r["id"]] + at + len(h["said"]))
                    found = [f for f in found if not (f[1] in ("skill", "learned") and f[0] != h["name"] and (f[0].lower() in h["name"].lower() or all(a < span[1] and span[0] < b for a, b in f[3])))]
                    found.append((h["name"], "learned", None, [span], "did"))
            if r["page"] not in helped:
                found += [(n, "gave", None, [(text_at[r["id"]] + a, text_at[r["id"]] + b)], "did") for n, a, b in given.find(r["text"]) if n not in done]
                done |= {n for n, *_ in given.find(r["text"])}
            for h in helped.get(r["page"], ()):
                at = r["text"].find(h["said"]) if h["said"] else -1
                if at >= 0 and h["name"] not in done:
                    done.add(h["name"])
                    at_place[h["name"]] = h["place"]
                    found.append((h["name"], "gave", None, [(text_at[r["id"]] + at, text_at[r["id"]] + at + len(h["said"]))], "did"))
        spots = _spots(rows, text_at, places, lived) if date and any(kind in ("food", "culture", "gave", "learned") for _, kind, *_ in found) else []
        for _, _, prefix, at, _ in found:
            home = homes.get(prefix) if prefix else None
            if home:
                near += [(n, home["name"], home["lat"], home["lon"], f"{prefix} courses are set to {home['name']}") for n, _ in at]
        near.sort(key=lambda n: n[0])
        title = re.split(r"[\\/]", doc)[-1] if rows[0]["source"] else rows[0]["title"]
        whole = homes.get("doc:" + doc)
        tables = [dict(m, at=text_at[r["id"]] + m["start"], row=r, day=story.day_at(r["parts"], m["start"])[0]) for r in rows if r["written"] for m in out_to_eat.get(r["id"], [])]
        eaten = set()  # which of them already have something you say you had there
        for name, kind, prefix, at, how in found:
            start, end = at[0]
            row = [r for r in rows if text_at[r["id"]] <= start][-1]
            local = start - text_at[row["id"]]
            table = next((t for t in tables if t["at"] < end and start < t["at"] + t["len"]), None) if kind == "food" else None  # "Got Pizza Hut": the food is the place
            if kind == "food" and all(any(m["start"] >= 0 and text_at[r["id"]] + m["start"] <= x and y <= text_at[r["id"]] + m["start"] + m["len"] and not eatery(m) for r in rows for m in every.get(r["id"], [])) for x, y in at):
                continue  # Apple Pie and Fudge are trails there, not something to eat
            if kind == "food" and food.SHOP.match(name) and dm.make_key(text[start:end]) in kept_out.get(row["page"], ()):
                how = "mention"
            how = told.get((doc, name), how)
            if kind == "food" and how == "mention" and not date:
                continue  # a food word in a report is not about a meal
            day = story.day_at(row["parts"], local)[0]
            link = dict(entry_id=row["id"], start=local if row["written"] else -1, len=end - start, how=how, week=rows[0]["week"], date=date or None)
            job = where = None
            if kind == "gave":
                hint = at_place.get(name)
                if hint in ("Home", "Mum's", "Dad's", "?"):
                    where = _told(db, hint, spots, lived, day)
                else:
                    job, where = _gave(db, work, hint, text, start, end, spots, day)
            link["job"] = job and job["id"]
            year = from_year(text, start, end, date, name) if kind in ("gave", "learned") else None
            number = decided.get((doc, date, name)) or adrift.pop((doc, name), None)
            if number:
                db.execute("UPDATE skills SET job=:job, entry_id=:entry_id, start=:start, len=:len, how=:how, week=:week, date=:date WHERE id=:id", dict(link, id=number))
                continue
            _, a, b = story.sentence(text, start)
            flight = None
            home = homes.get(prefix) if prefix else None
            if home:
                where = (home["name"], home["lat"], home["lon"], f"{prefix} courses are set to {home['name']}")
            elif kind == "learned" and told_at.get(("learned", name)):
                where = _told(db, told_at["learned", name], spots, lived, day)
            elif kind == "gave":
                where = where or ((whole["name"], whole["lat"], whole["lon"], "You placed this document here") if whole else (None, None, None, "Nothing in the writing says where"))
            elif kind == "culture" and ONLINE.search(name):
                where = ("Online", None, None, "It is online, so it has no place on the map")
            elif kind in ("food", "culture") and story.ON_PLANE.search(text[a:b]) and flown:
                f = min(flown, key=lambda f: abs(f["at"] - start))
                flight = json.dumps({"name": f["name"], "from": [f["from"]["lat"], f["from"]["lon"]], "to": [f["to"]["lat"], f["to"]["lon"]]}, ensure_ascii=False)
                where = ("Flight, " + f["name"], f["to"]["lat"], f["to"]["lon"], "You wrote that this was on the plane")
            else:
                if table:
                    where = (table["name"], table["lat"], table["lon"], f"You wrote that you went to {table['name']}")
                elif kind in ("food", "culture"):
                    where = _where(text, start, end, kind, spots, day, lambda: town(towns, been, lived, day, 0))
                    if kind == "food" and not (where and where[3].startswith(("Named", "You wrote"))):  # the last place to eat, before the last place of any kind
                        last = [t for t in tables if t["day"] == day and 0 <= start - t["at"] <= 260]
                        where = (last[-1]["name"], last[-1]["lat"], last[-1]["lon"], f"A guess: {last[-1]['name']} is the last place to eat you named before it") if last else where
                else:
                    before = [n for n in near if n[0] <= start]
                    pick = before[-1] if before else near[0] if near else None
                    where = pick and pick[1:]
                if not where and not whole and kind == "culture" and how == "did" and ON_SCREEN.search(name):
                    likely = town(towns, been, lived, day, rows[0]["week"])
                    where = likely and (*likely[:3], f"Assumed: nothing says where, and you were around {likely[3]} at the time")
                where = where or ((whole["name"], whole["lat"], whole["lon"], "You placed this document here") if whole
                                  else (None, None, None, "Nothing in the writing says where"))
            if kind == "food" and how == "did" and where[1] is not None:
                eaten |= {t["at"] for t in tables if t["day"] == day and dm.km(t, {"lat": where[1], "lon": where[2]}) < .05}
            cut = text[max(0, start - 60):start + 100]
            db.execute("""INSERT INTO skills(doc,title,date,week,name,kind,prefix,count,cut,place,lat,lon,why,flight,entry_id,start,len,how,home,job,status)
                          VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'suggested')""",
                       (doc, title, date or None, rows[0]["week"], name, kind, prefix, len(at), re.sub(r"\s+", " ", cut).strip(), *where, flight,
                        link["entry_id"], link["start"], link["len"], how, int(str(where[0]).startswith("Home, ")), link["job"]))
            if year:  # shown under the year it was done, and still linked to the page that tells it
                db.execute("UPDATE skills SET date=NULL, since=?, until=? WHERE id=last_insert_rowid()", (year, year))
        for t in tables if date else ():  # you went there, so you ate there, unless the writing says you did not
            name = meal_at(t["row"]["text"], t) if t["at"] not in eaten else None
            if not name:
                continue
            eaten |= {o["at"] for o in tables if o["day"] == t["day"] and dm.km(o, t) < .05}
            how = told.get((doc, name), "did")
            number = decided.pop((doc, date, name), None) or adrift.pop((doc, name), None)
            if number:
                db.execute("UPDATE skills SET entry_id=?, start=?, len=0, how=?, week=?, date=? WHERE id=?", (t["row"]["id"], t["start"], how, rows[0]["week"], date, number))
                continue
            db.execute("""INSERT INTO skills(doc,title,date,week,name,kind,count,cut,place,lat,lon,why,entry_id,start,len,how,home,status)
                          VALUES(?,?,?,?,?,'food',1,?,?,?,?,?,?,?,0,?,0,'suggested')""",
                       (doc, title, date, rows[0]["week"], name, re.sub(r"\s+", " ", text[max(0, t["at"] - 60):t["at"] + 100]).strip(), t["name"], t["lat"], t["lon"],
                        "Assumed: you went to this place to eat, and nothing says you didn't eat there", t["row"]["id"], t["start"], how))


    seen = set()
    for doc, said in profiles.items():
        _from_profile(db, doc, said, told, decided, seen)
    spot = {j["id"]: j for j in given.jobs(db)}
    for r in db.execute("SELECT id, job, why FROM skills WHERE job IS NOT NULL AND ifnull(why,'')!='Placed by you'").fetchall():  # what you did at a workplace moves with it
        j = spot.get(r["job"])
        if j:
            db.execute("UPDATE skills SET place=?, lat=?, lon=? WHERE id=?", (j["name"], j["lat"], j["lon"], r["id"]))
        else:
            db.execute("UPDATE skills SET job=NULL WHERE id=?", (r["id"],))


def _told(db, hint, spots, lived, day):
    """(name, lat, lon, why) for the place on a `Learned:` line. "Home" is where you lived then, and "?" is nowhere the page says."""
    if hint == "Online":
        return "Online", None, None, "It was online, so it has no place on the map"
    if hint in ("Home", "Mum's", "Dad's"):
        near = [h for h in reversed(lived) if h["lat"] is not None]
        home = next((h for h in (story.home_on([dict(x, turns=None) for x in near if x["name"].startswith(hint)] if hint != "Home" else lived, day, h) for h in near) if h), None)
        return ("Home, " + home["name"], home["lat"], home["lon"], "You were at home, from what the page says") if home else (None, None, None, "Nothing in the writing says where")
    if hint == "?":
        return None, None, None, "Nothing in the writing says where"
    spot = dm.place_named(db, hint, [dict(s, days=0) for s in spots])
    return (spot["name"].split(" / ")[0], spot["lat"], spot["lon"], "From what the page says") if spot else (hint.split(",")[0], None, None, "The lists do not have this place")


def _gave(db, work, hint, text, start, end, spots, day):
    """The workplace something was done for, and where: (job or None, (name, lat, lon, why) or None)."""
    if hint == "Online":
        return None, ("Online", None, None, "It was done online, so it has no place on the map")
    where = None
    if hint:
        job = next((j for j in work if given.key(j["name"]) == given.key(hint) and (not day or not j["since"] or j["since"] <= day[:len(j["since"])])), None)
        if not job:
            spot = dm.place_named(db, hint, [dict(s, days=0) for s in spots])
            where = (spot["name"].split(" / ")[0], spot["lat"], spot["lon"], "From what the page says") if spot else (hint, None, None, "The lists do not have this place")
    else:
        where = _where(text, start, end, "gave", spots, day)
        job = given.job_for(work, text, start, end, day, where and where[0])
    return job, (job["name"], job["lat"], job["lon"], f"You did this at {job['name']}") if job else where


def _from_profile(db, doc, said, told, decided, seen):
    """What a LinkedIn profile or CV says you did in each job, and the skills it lists."""
    entry = lambda at: [(e, at - off) for off, e in said["at"] if off <= at][-1]

    def put(name, kind, a, b, job):
        same = (name.lower(), job and job["id"])
        if same in seen and (doc, "", name) not in decided:
            return  # another picture or file of the same profile already says it
        seen.add(same)
        eid, local = entry(a)
        how = told.get((doc, name), "did")
        link = dict(entry_id=eid, start=local, len=b - a, how=how, job=job and job["id"], since=job and job["since"], until=job and job["until"])
        number = decided.get((doc, "", name))
        if number:
            db.execute("UPDATE skills SET entry_id=:entry_id, start=:start, len=:len, how=:how, job=:job, since=:since, until=:until WHERE id=:id", dict(link, id=number))
            return
        db.execute("""INSERT INTO skills(doc,title,name,kind,count,cut,why,entry_id,start,len,how,job,since,until,home,week,status)
                      VALUES(:doc,:title,:name,:kind,1,:cut,:why,:entry_id,:start,:len,:how,:job,:since,:until,0,0,'suggested')""",
                   dict(link, doc=doc, title=said["title"], name=name, kind=kind, cut=re.sub(r"\s+", " ", said["text"][max(0, a - 40):b + 40]).strip(),
                        why=f"Your profile says this under {job['name']}" if job else "Listed as a skill on your profile. It does not say where"))
    now = {j["id"]: j for j in given.jobs(db)}  # with the dates as you have corrected them
    mine = [dict(j, name=now[j["id"]]["name"], since=now[j["id"]]["since"], until=now[j["id"]]["until"]) for j in said["jobs"] if j["id"] in now]
    offset = {e: off for off, e in said["at"]}
    for r in db.execute("SELECT id, entry_id, start FROM skills WHERE doc=? AND status='suggested' AND kind IN ('skill','learned','course')", (doc,)).fetchall():
        at = offset.get(r["entry_id"], 0) + max(0, r["start"] or 0)
        job = next((j for j in mine if j["start"] <= at <= j["end"]), None)
        if job:  # a skill named under a job was used there
            db.execute("UPDATE skills SET job=?, since=?, until=?, why=? WHERE id=?", (job["id"], job["since"], job["until"], f"Your profile names this under {job['name']}", r["id"]))
    have = {r["name"].lower() for r in db.execute("SELECT name FROM skills WHERE doc=?", (doc,))}
    for job in mine:
        for name, a, b in job["did"]:
            if name.lower() not in have or (doc, "", name) in decided:
                have.add(name.lower())
                put(name, "gave", a, b, job)
    for job, listed in [*((j, j["skills"]) for j in mine), (None, said["skills"])]:
        for name, a, b in listed:
            if name.lower() not in have or (doc, "", name) in decided:
                have.add(name.lower())
                put(name, "skill", a, b, job)


def place(db, number, name, lat, lon):
    """Where one skill belongs. A course moves its whole subject; an unplaced skill places its document."""
    lat, lon = dm._position(lat, lon)
    row = db.execute("SELECT * FROM skills WHERE id=?", (number,)).fetchone()
    if not row:
        raise ValueError("That skill is no longer here")
    name = (name or row["place"] or "Place you chose").strip()[:200]
    if row["prefix"]:
        db.execute("INSERT OR REPLACE INTO homes VALUES(?,?,?,?)", (row["prefix"], name, lat, lon))
        db.execute("UPDATE skills SET place=?, lat=?, lon=?, why='Placed by you' WHERE prefix=? AND status!='suggested'",
                   (name, lat, lon, row["prefix"]))
    elif row["lat"] is None and row["status"] == "suggested" and row["kind"] != "gave":
        db.execute("INSERT OR REPLACE INTO homes VALUES(?,?,?,?)", ("doc:" + row["doc"], name, lat, lon))
    else:
        db.execute("UPDATE skills SET place=?, lat=?, lon=?, why='Placed by you', status='kept' WHERE id=?", (name, lat, lon, number))


def add(db, name, where, date, lat, lon, kind="skill", job=None):
    at = db.execute("SELECT * FROM jobs WHERE id=?", (job,)).fetchone() if job else None
    if at:
        db.execute("""INSERT INTO skills(doc,title,date,name,kind,count,cut,place,lat,lon,why,how,job,since,until,status) VALUES(?,'Added by you',?,?,?,1,'',?,?,?,'Added by you','did',?,?,?,'kept')""",
                   (BY_HAND, date or None, name.strip()[:200] or "Something you did", kind, at["name"], at["lat"], at["lon"], job, None if date else at["since"], None if date else at["until"]))
        return
    if not name.strip() or not where.strip():
        raise ValueError("Give the skill and the place a name")
    lat, lon = dm._position(lat, lon)
    db.execute("""INSERT INTO skills(doc,title,date,name,kind,count,cut,place,lat,lon,why,how,status)
                  VALUES(?,'Added by you',?,?,?,1,'',?,?,?,'Added by you','did','kept')""",
               (BY_HAND, date or None, name.strip()[:200], kind, where.strip()[:200], lat, lon))
