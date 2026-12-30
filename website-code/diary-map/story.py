"""Works out the story behind the writing: which day each part is about, flights, homes, and the order of travel.

Nothing here is certain, so every day, flight and home carries how it was worked out.
"""
import bisect
import datetime as dt
import functools
import itertools
import re

import diarymap as dm

DRIVE = 1200  # km: as far as you are taken to have gone home in a day when you wrote that you did
REACH = 100  # km: further than this from a home, you are taken to have slept somewhere else

# ---------- sentences and who did it ----------
BREAK = re.compile(r"[.!?]+(?=\s|$)|\n+|\s[-–—•]\s")


@functools.lru_cache(maxsize=4000)
def sentences(text):
    """[(start, end)] of each sentence or bullet point."""
    out, at = [], 0
    for m in [*BREAK.finditer(text), None]:
        end = m.start() if m else len(text)
        if text[at:end].strip():
            out.append((at, end))
        at = m.end() if m else end
    return out


def sentence(text, at):
    """Which sentence holds this position: (index, start, end)."""
    rows = sentences(text)
    for i, (a, b) in enumerate(rows):
        if at <= b:
            return i, min(a, at), b
    return len(rows), at, len(text)


OTHERS = set("""he she they mum mom dad grandad grandpa granddad grandma nan nana brother sister uncle aunt aunty cousin friend guy
man woman people who someone everyone kids children parents they others""".split())
NOT_NAMES = dm.NOT_PLACES - OTHERS | set("we later never also once finally just only afterwards eventually so again".split())


def someone_else(text, at):
    """Is the thing done at this position done by somebody else? 'Dad watched ...', but not 'Me and Mum watched ...'."""
    before = text[sentence(text, at)[1]:at]
    before = before[max((m.end() for m in re.finditer(r"\(|\b(?:while|whilst|whereas|because)\b", before)), default=0):]  # "We waited while Sam searched Springfield"
    if re.search(r"\b(?:I|[Ww]e|[Mm]e|[Uu]s)\b", before):
        return False
    m = re.search(r"([A-Za-z][\w'’]*)(?:\s+(?:has|had|have|also|then|both|just|really|was|were))*\s*$", before)
    if not m:
        return False
    word = m[1]
    return word.lower() in OTHERS or word[0].isupper() and word.lower() not in NOT_NAMES


# ---------- days ----------
_LEAD = r"[\s\-–—•*(\"“]*(?:(?:and|but|so|then|later|early|late)\s+)*"
WEEKDAY = re.compile(_LEAD + r"(?P<on>on\s+)?(?P<d>mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?\b(?!['’]s)(?P<after>\s*[:,\-–—]|\s+\w+|\s*$)", re.I)
NEXT_DAY = re.compile(_LEAD + r"(?:on\s+)?(?:the\s+)?(?:next|following)\s+(?:day|morning)\b", re.I)
AHEAD = re.compile(r"\b(?:will|going to|next (?:week|mon|tue|wed|thu|fri|sat|sun)|hope to|plan(?:ning)? to)\b", re.I)


@functools.lru_cache(maxsize=4000)
def markers(text):
    """[(position, weekday number, or None for 'the next day', or 'today')] where the writing moves to a named day."""
    out = []
    for a, b in sentences(text):
        said = text[a:b]
        m = WEEKDAY.match(said)
        if m and not AHEAD.search(said) and (m["on"] or not m["after"].strip().isalpha() or
                                             re.match(r"\s+(?:I|we|morning|afternoon|evening|night|was|went)\b", m["after"], re.I)):
            out.append((a, dm.DAYS.index(m["d"][:3].lower())))
        elif NEXT_DAY.match(said):
            out.append((a, None))
        elif re.search(r"\btoday\b", said, re.I):
            point = max(text.rfind("\n", 0, a), *(text.rfind(f" {dash} ", 0, a) for dash in "-–—"), 0)  # the whole bullet point is about today
            out.append((max(point, out[-1][0] if out else 0), "today"))
    return out


SOFT = re.compile(r"(?<!last )(?<!next )(?:\bon\s+(mon|tues?|wednes|thurs?|fri|satur|sun)day\b(?!['’]s)|\b(mon|tues|wednes|thurs|fri|satur|sun)day\s+(?:morning|afternoon|evening|night)\b)", re.I)


def soft_days(text):
    """[(start, end, weekday)]: sentences that name their day part way through, as in 'left for the beach on Friday'."""
    out = []
    hard = {at for at, _ in markers(text)}
    for a, b in sentences(text):
        found = {dm.DAYS.index((m[1] or m[2])[:3].lower()) for m in SOFT.finditer(text[a:b])}
        if len(found) > 1:  # "left on Friday (packed on Thursday night)"
            found = {dm.DAYS.index((m[1] or m[2])[:3].lower()) for m in SOFT.finditer(re.sub(r"\([^)]*\)?", "", text[a:b]))}
        if len(found) == 1 and a not in hard and not AHEAD.search(text[a:b]) and not PLAN.search(text[a:b]):
            out.append((a, b, found.pop()))
    return out


# A full date inside the writing says more than any weekday: "On Friday 6/2/15 we left", "- 6/2/15 (wet)".
WRITTEN = re.compile(r"(?:\b(?:mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?,?\s+)?(?<![\d/])(\d{1,2})/(\d{1,2})/((?:20)?\d\d)\b(?!/)", re.I)
_NOT_THEN = re.compile(r"\b(?:until|till|since|before|after|by|for|from|due|between)\s+(?:the\s+)?$", re.I)
_AND_THEN = re.compile(r"(?:\band|\bto|[-–—&,])\s*(?:on\s+)?$", re.I)


@functools.lru_cache(maxsize=8000)
def written(text, date):
    """[(from, to or None, day)]: where the writing gives a whole date, and how far that date holds. None is until another day is named."""
    out, base, before, end, sentence_ = [], dt.date.fromisoformat(date), "", 0, None
    for m in WRITTEN.finditer(text):
        try:
            day = dt.date(2000 + int(m[3]) % 100, int(m[2]), int(m[1]))
        except ValueError:
            continue
        i, a, b = sentence(text, m.start())
        before, joined = text[a:m.start()], sentence_ is not None and len(text[end:m.start()]) < 14 and _AND_THEN.search(text[end:m.start()])
        end, sentence_, first = m.end(), i, sentence_ != i
        line = text.rfind("\n", 0, m.start()) + 1
        lead = re.fullmatch(_LEAD + r"(?:(?:also|from|on|the|that|this|\[)\s*)*", text[max(a, line):m.start()], re.I)
        if joined or not -21 <= (day - base).days <= 21 or not lead and _NOT_THEN.search(before) or re.search(r"\b(?:says?|said|reads?)\s+$", text[line:m.start()]) or AHEAD.search(text[a:min(b, m.end() + 25)]) or PLAN.search(text[a:min(b, m.end() + 25)]):
            continue
        titled = re.match(r"[^.\n]{0,12}:", text[m.end():]) or re.search(r"\[[^\]\n]*$", text[line:m.start()])
        if lead or titled:  # a heading, or the start of what was done that day
            out.append((max(a, line) if lead else line, None, day.isoformat()))
        elif before.rstrip().endswith(",") and re.match(r"\s+[a-z]", text[m.end():]):  # "We stayed the night, 7/2/15 went home"
            out.append((m.start(), None, day.isoformat()))
        else:  # part way through a sentence: that sentence and the rest of its bullet point
            turn = max((t.end() for t in re.finditer(r"\b(?:but|then|and)\s+", before)), default=0) if not first or re.search(r"\b(?:but|then)\b", before) else 0
            stop = re.compile(r"\n\s*(?:[-–—•*]|\n)|$").search(text, m.end()).start()
            out.append((a + turn, stop, day.isoformat()))
    return tuple(out)


def headed(text, at):
    """"Camp at Springfield:" and then "Went there Friday": the heading belongs to that Friday too."""
    line = text.rfind("\n", 0, at) + 1
    if line and not text[line:at].strip(" -–—•*("):
        above = text.rfind("\n", 0, line - 1) + 1
        if text[above:line].rstrip().endswith(":") and not any(above <= p < line for p, _ in markers(text)) and not WRITTEN.search(text[above:line]):
            return above
    return at


@functools.lru_cache(maxsize=8000)
def days(text, date, week, soft=True):
    """[(position, day, about)]: the day each part of an entry is about. `about` is true when it was worked out, not written."""
    if not date:
        return [(0, None, False)]
    base, exact = dt.date.fromisoformat(date), written(text, date)
    firm = {a: d for a, stop, d in exact if stop is None}
    named = [m for m in markers(text) if not (week and m[1] == "today") and not any(a <= m[0] <= a + 25 for a in firm)]
    if not any(isinstance(d, int) for _, d in named) and not firm:  # nothing here says which day but the date itself
        named = [] if not week else [m for m in named if m[1] is not None]
    if not week and not named and not exact:
        return [(0, date, False)]
    out, now, given_ = [], None, None
    for at, d in sorted([*named, *firm.items()], key=lambda m: m[0]):
        if at in firm:
            now = given_ = dt.date.fromisoformat(d)
            out.append((at, d, False))
            continue
        if d == "today":
            now = base
        elif d is None:
            now = (now or base) + dt.timedelta(days=1)
        elif week == 4:  # the week was written down, so a day named out of order is still in it
            now = (given_ - dt.timedelta(days=given_.weekday()) if given_ else base) + dt.timedelta(days=d)
        elif week:  # the page moves forward through its days, past a weekend if need be
            now = base + dt.timedelta(days=d) if now is None else now + dt.timedelta(days=(d - now.weekday()) % 7)
        elif given_ and given_ > base:  # after a later date was written, the page goes on from there
            now = given_ + dt.timedelta(days=(d - given_.weekday()) % 7)
        else:  # a dated entry looks back: "on Friday" is the last Friday
            now = base - dt.timedelta(days=(base.weekday() - d) % 7)
        if not week and now > base and not (given_ and given_ > base):
            now = base
        out.append((at, now.isoformat(), bool(week) or now != base))
    # What comes before the first named day is taken as that day too, as in "... Later on Friday". A dated entry starts on its own date.
    if out and out[0][0] > 0:
        out = [(0, date, False), *out] if not week and out[0][0] in firm else [(0, out[0][1], True) if out[0][0] in firm else (0, *out[0][1:]), *(out if out[0][0] in firm else out[1:])]
    out = out or [(0, date, bool(week))]
    own = set(firm)
    if soft:
        # Part way through a sentence: the day holds for that sentence, and a whole date for the rest of its bullet point.
        some = [(a, stop, d, False) for a, stop, d in exact if stop is not None]
        if week == 4:
            some += [(a, b, (base + dt.timedelta(days=d)).isoformat(), True) for a, b, d in soft_days(text) if not any(x <= b and a <= (y or x + 25) for x, y, _ in exact)]
        for a, b, d, about in sorted(some):
            back = day_at(out, a)
            out = [p for p in out if p[0] != a]
            out.append((a, d, about))
            own.add(a)
            after = next((p[0] for p in sorted(out) if p[0] > a), None)
            if b < len(text) and not (after is not None and after <= b + 3):
                out.append((b, *back))
            out.sort(key=lambda p: p[0])
        out = [(headed(text, at) if at else at, d, about) for at, d, about in out]
        out = [p for n, p in enumerate(out) if n + 1 == len(out) or out[n + 1][0] != p[0]]
    return out


def day_at(parts, at):
    pick = parts[0]
    for p in parts:
        if p[0] <= at:
            pick = p
    return pick[1], pick[2]


def last_day(rows):
    """The last day a page is about, from its entries, or None."""
    found = [d for r in rows for _, d, _ in days(r["text"], r["date"], r["week"], False) if d]
    return max(found) if found else None


def carry_on(text, after):
    """The first day of a page that follows straight on from writing about the day `after`."""
    day = dt.date.fromisoformat(after)
    first = next((d for _, d in markers(text) if d != "today"), "none")
    if first is None:
        day += dt.timedelta(days=1)
    elif first != "none":
        day += dt.timedelta(days=(first - day.weekday()) % 7)
    return day.isoformat()


# ---------- flights ----------
PLANNED = re.compile(r"\b(?:book(?:ed|ing)?|pa(?:y|id)|cancel\w*|credit|tickets?|will|going to|plan\w*|want\w*|would|missed|cheap\w*|next)\b", re.I)
FLEW = re.compile(r"\b(?:flight|flew|flown|flying|plane)\s+(?:back\s+|home\s+)?(?:from\s+)?$", re.I)
FLEW_TO = re.compile(r"\b(?:flew|(?:took|caught|boarded|got on|on)\s+(?:the|a|my|our)\s+(?:\w+\s+)?(?:flight|plane))\s+(?:\w+\s+){0,2}?(?:to|into)\s+$", re.I)
ON_PLANE = re.compile(r"\b(?:on|during|in) (?:the|a|my|our|that|this) (?:\w+ )?(?:plane|flight)\b|\bin-?flight\b|\bwhile flying\b", re.I)


ONWARD = re.compile(r"[\s,(]*(?:and\s+|then\s+|from there\s+|on\s+|onwards?\s+|straight\s+|after that\s+|(?:another|a second|a connecting)(?: one| flight| plane)?\s+)+(?:to|into)\s+(?:the\s+)?", re.I)


def airport(spot, beside, airports):
    """The airport for a town: one named in the same writing, else the nearest main one, else the town itself."""
    for m in beside:
        if "airport" in m["name"].lower() and dm.km(m, spot) < 40:
            return {"name": m["name"], "lat": m["lat"], "lon": m["lon"]}
    near = [a for a in airports if dm.km(a, spot) < 45]
    return dict(min(near, key=lambda a: dm.km(a, spot))) if near else {"name": spot["name"], "lat": spot["lat"], "lon": spot["lon"]}


TO_LIVE = re.compile(r"\b(?:moved|moving|lives?|living|came|comes|is|was|flew|flying)\s+(?:back\s+|home\s+)?(?:to|in|into|at|from)\s+(?:the\s+)?$", re.I)
FLIGHT_TO = re.compile(r"\b(?:flights?|tickets?|fly)\s+(?:back\s+)?(?:to|from)\s+$", re.I)


_GO = r"(?:go(?:ing)?|be(?:ing)?|visit(?:ing|s)?|travel(?:l?ing)?|driv(?:e|ing)|fly(?:ing)?|rid(?:e|ing)|walk(?:ing)?|stay(?:ing)?|head(?:ing)?|do(?:ing)?|jump(?:ing)?|tramp(?:ing)?|com(?:e|ing))"
# Talk of going somewhere, up to the name of the place.
PLAN = re.compile(rf"\b(?:(?<!still )(?<!we )could|might|may|(?:want|hope|hoping|plan|suppose|consider|look|think)\w*(?: (?:to|on|about|of|into|forward to))?|ready to|not|if (?:I|we))\s+(?:\w+\s+)?{_GO}\b"
                  rf"|\b(?:I|[Ww]e) could (?:go|visit|travel|fly|head)\b(?=.{{0,3}}\bto\b)|\bsuggest\w* (?:that )?(?:I|we) (?:should )?{_GO}\b|\bagreed\b[^.!?\n]{{0,30}}\b(?:I|we) should {_GO}\b|\bplanned (?:visit|trip|tour|holiday|ride|walk)s?\b|\b(?:discuss\w*|talked about|cancel\w*|book\w*)\s+(?:[\w-]+\s+){{0,7}}$", re.I)
GOING_TO = re.compile(r"\b(?:am|is|are|was|were|be|'m|'re) (?:not )?going (?:back )?to (?:the )?$", re.I)
LATER = re.compile(r"^[^.!?\n(]{0,45}?\b(?:tom+or+ow|(?:for |on )?the (?:next|following) (?:day|week|weekend|month)|next (?:week|weekend|month|year)|in danger of|(?:was|were|got|being) (?:cancel\w*|postponed))\b", re.I)
NEWS = re.compile(r"\b(?:cases?|outbreak|clusters?|lockdown|news|announce\w*)\b[^.!?\n]{0,40}\b(?:in|out of|from|for|near)\s+(?:the\s+)?(?:[A-Z]\w+ in )?$")
LONG_AGO = r"(?:last year|years? ago|months? ago|(?:\d+|two|three|four|five|few|couple(?: of)?) days ago|back in (?:19|20)\d\d|in ((?:19|20)\d\d))\b"
ELSEWHERE_DATE = re.compile(r"\b(?:on )?(?:the )?\d{1,2}(?:st|nd|rd|th) of (?:last )?(?:January|February|March|April|May|June|July|August|September|October|November|December)\b")


NEVER = re.compile(rf"\b(?:didn['’]?t|did not|couldn['’]?t|could not|wasn['’]?t able to|weren['’]?t able to|never)\s+(?:actually\s+|even\s+|end up\s+)?{_GO}\b", re.I)
WAS_GOING = re.compile(r"\b(?:was|were) (?:all |both )?(?:going|meant|supposed) to (?!be\b|have\b)(?:[\w-]+\s+){1,4}$", re.I)
TALK = re.compile(r"\b(?:discuss\w*|talked about|thought about|thinking about|options? (?:were|are|was)|ideas? (?:were|like))\b", re.I)


def planned(text, m):
    """Does the writing only talk about going there: a plan, a wish, something booked or called off?"""
    if m["start"] < 0:
        return False
    _, start, end = sentence(text, m["start"])
    before, after = text[start:m["start"]], text[m["start"] + m["len"]:end]
    if re.search(r"\b(?:normally|usually|always|often)\b", before[-60:]):
        return False
    plan = [p for p in PLAN.finditer(before)]
    done = re.compile(r"\b(?:went|drove|rode|walked|flew|got to|arrived|left for|decided)\b", re.I)
    if plan and not done.search(before[plan[-1].end():]) and len(before) - plan[-1].end() <= 90:
        return True
    never = [p for p in NEVER.finditer(before)]
    if never and not done.search(before[never[-1].end():]) and len(before) - never[-1].end() <= 90:
        return True
    talk = [p for p in TALK.finditer(before)]
    if talk and len(before) - talk[-1].end() <= 250 and not re.search(r"\b(?:went|drove|rode|walked|flew|got|arrived|left|while|when|on the way|at)\b", before[talk[-1].end():], re.I) and re.search(r"\b(?:maybe|might|could|sometime|someday|possib\w+|or)\b", text[start + talk[-1].start():end], re.I):
        return True
    if WAS_GOING.search(before) or re.match(r"[^.!?\n(]{0,40}\b(?:(?:was|were) (?:also )?considered|couldn['’]?t go)\b", after):
        return True
    return bool(GOING_TO.search(before) or LATER.search(after))


def earlier(text, m, year=""):
    """Is the place remembered from another time: last year, in 2014, or beside the date of an earlier day?"""
    if m["start"] < 0:
        return False
    i, start, end = sentence(text, m["start"])
    before, after = text[start:m["start"]], text[m["start"] + m["len"]:end]
    if re.search(r"\b(?:had|have|['’]d|['’]ve) (?:already |only |never )?been to (?:the )?$", before):
        return True
    if re.search(r"\b(?:since|after|before|like|about|for|from|until) (?:the |our |that |my |last )$", before) and re.match(r"\s+(?:trip|camp|weekend|holiday|tramp|visit)\b", after, re.I):
        return True
    dated = re.match(r"[^,;(.!\n]{0,34}\bof (?:Jan|Feb|Mar|Apr|May|June?|July?|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?,? ((?:19|20)\d\d)\b", text[m["start"] + m["len"]:])
    if dated and year and dated[1] != year:
        return True
    ago = re.search(r"^[^,;(]{0,40}\b" + LONG_AGO, after, re.I) or re.search(LONG_AGO + r"[^,;)]{0,50}$", before, re.I)
    if ago and ago[1] != (year or None):
        return True
    # "... on the 16th of last September ... It was at Bob's place": looking back at another day.
    line = text.rfind("\n", 0, m["start"]) + 1
    rows = sentences(text)
    back = max(line, rows[max(0, i - 2)][0] if i < len(rows) else line)
    return bool(year and re.search(r"\bof last \w+", text[back:m["start"]]) and ELSEWHERE_DATE.search(text[back:m["start"]]))


SIMULATOR = re.compile(r"\b(?:flight |driving |racing )?simulator\b|\b\d{3,4} ?(?:kn|knots?)\b", re.I)
AT_A_DISTANCE = re.compile(r"\b(?:virtual|vertual|vertial|vurtial|online|webinars?|zoom|live ?stream\w*|video call\w*)\b[^.!?\n]{0,60}$", re.I)
SOMEONE_IN = re.compile(r"\b(?:someone|somebody|guy|guys|man|woman|lady|girl|boy|friend|friends|mate|person|people|family|buyer|seller|winner|kid|kids|student|students)\s+(?:who (?:is|was|lives|lived)\s+)?(?:in|from|at)\s+(?:the\s+)?$", re.I)
WITH_FROM = re.compile(r"\b(?:with|met|by|named|called)\s+[A-Z][\w'’-]+(?:\s+[A-Z][\w'’-]+)?\s+(?:\(\s*)?from\s+(?:the\s+)?$")
IT_CAME = re.compile(r"\b(?:it|which|they|this|these)\s+(?:\w+\s+)?(?:was|is|were|are|came|had been|got)\s+(?:\w+\s+)?(?:from|moved to|sent to|sold to|posted to|shipped to|shipped from|sent from)\s+(?:the\s+)?$", re.I)
GOODS = re.compile(r"\b(?:bought|buying|ordered|ordering|delivered|shipped|purchas\w+|parcel|package|courier\w*|corier)\b[^.!?\n]{0,80}\bfrom\s+(?:the\s+)?$", re.I)
THEY_WENT = re.compile(r"\b(?:went|going|gone|goes|were|was|are|is|searched|moved|moving|travel(?:l?ed|l?ing))\s+(?:back\s+|off\s+|out\s+|over\s+|up\s+|down\s+|away\s+)?(?:(?:to|in|at|into|around)\s+)?(?:the\s+)?(?:[A-Z]\w+(?:,| and| and then| then)\s+)*$")
ROUTE = re.compile(r"[A-Z][\w'’-]+(?: [A-Z][\w'’-]+)? to (?:New )?[A-Z][\w'’-]+")


BUSINESS = r"\s+(?:Adventures?|Shuttles?|Tours?|Ltd|Limited|Group|Holdings|Contractors|candidates?|guy|man|woman|lady|student|people|team|branch)\b"
CROSSED_OUT = re.compile(r"\((?:this (?:part|bit) (?:is|was) )?crossed out[^)]*\)", re.I)


USED_TO = re.compile(r"\b(?:when|whenever|every time) (?:I|we) would\b[^.!?\n]{0,60}$", re.I)  # "when I would ride the big jump"


def only_named(text, m):
    """Named, but nothing says you went: where somebody else lives or flew, news, or a flight that was only booked."""
    if m["start"] < 0:
        return False
    if USED_TO.search(text[max(0, m["start"] - 90):m["start"]]):
        return True
    i, start, end = sentence(text, m["start"])
    before = text[start:m["start"]]
    about = text[max(0, m["start"] - 120):m["start"]].rpartition("\n\n")[2] + text[m["start"]:m["start"] + m["len"] + 90].partition("\n\n")[0]
    if SIMULATOR.search(about) or AT_A_DISTANCE.search(before) or SOMEONE_IN.search(before) or WITH_FROM.search(before) or IT_CAME.search(before):
        return True
    if any(k in TOWNS for k in m.get("kinds", ())) and GOODS.search(before):
        return True  # a laptop ordered from Auckland, but not lunch bought from Subway
    if len(ROUTE.findall(text[start:end])) >= 3 and not re.search(r"\b(?:I|[Ww]e|[Mm]e|[Uu]s)\b", text[start:end]):
        return True  # a list of routes, such as the longest flights in the world
    if re.search(r"\bcompany (?:called|named) [\"“'‘]?$", before, re.I):
        return True
    after = text[m["start"] + m["len"]:end]
    if re.match(BUSINESS, after) or CROSSED_OUT.search(text[:m["start"]]):
        return True
    if re.search(r"\b(?:(?:based|positioned|located|situated) in|(?:his|her|their|its) (?:\w+ )?(?:business|buisness|shop|company|job|house|farm|work) (?:in|at)|\bthere (?:are|were) [^.!?\n]{1,40} in(?: (?:northern|southern|eastern|western|central))?)\s+(?:the\s+)?$", before, re.I):
        return True
    if text[end:end + 1] == "?" and re.match(r"\W*(?:where|what|which|who|how|when)\b", text[start:end], re.I) and not re.search(r"\b(?:I|we|me|us)\b", text[start:end], re.I):
        return True  # a quiz question
    if re.search(r"\binvest\w*\b", text[max(0, m["start"] - 160):m["start"]], re.I) and re.search(r"[(\n,]\s*(?:The )?$", before + "" if before.strip() else "\n"):
        return True  # a list of shares
    theirs = THEY_WENT.search(before)
    if theirs and someone_else(text, start + theirs.start()):
        return True
    if NEWS.search(before) and not re.search(r"\b(?:run|walk|ride|walked|rode|ran|drove|went)\b[^.!?\n]{0,12}$", before) or ASIDE.search(before) or re.search(r"\bnot from (?:the )?$", before):
        return True
    if re.match(r"(?: trails?|,? [A-Z][^,.!?\n]{0,25}?| and| \([^)]{0,30}| which)*? (?:was|were|had been) (?:all |both )?(?:closed|shut)\b(?! by )", text[m["start"] + m["len"]:end]):
        return True  # "which we later found out was closed"
    named = re.search(r"([A-Z][\w'’-]+) [A-Z][\w'’-]+ \($", before)  # a town in brackets after a full name is where that person is from
    if named and dm.fold(named[1]) in dm.people():
        return True
    if re.search(r"\bdecided to go to (?:his|her|their)\b", before):
        return True
    other = TO_LIVE.search(before)
    if other and someone_else(text, start + other.start()):
        return True
    flight = FLIGHT_TO.search(before) or re.search(r"\bflight\b", text[m["start"]:end][:60], re.I) and re.search(r"\b(?:to|the)\s+$|^\W*$", before)
    if flight and PLANNED.search(text[start:end]):
        return True
    earlier = re.search(r"\bflew\s+(?:back\s+|home\s+)?from\b", before)
    return bool(earlier and someone_else(text, start + earlier.start()))


def flights(text, mentions, airports):
    """Flights you took that the writing names: [{at, from, to, name, used}]. Flights only booked or planned are left out."""
    real = sorted((m for m in mentions if m["start"] >= 0 and m["status"] != "ignored"), key=lambda m: m["start"])
    out = []
    for i, b in enumerate(real):
        _, start, end = sentence(text, b["start"])
        said, before = text[start:end], text[start:b["start"]]
        a = real[i - 1] if i else None
        tail = text[b["start"] + b["len"]:end]
        if a and a["start"] >= start and re.fullmatch(r"\s*(?:to|-|–|→|->)\s*", text[a["start"] + a["len"]:b["start"]]) and \
                (re.match(r"\s+(?:\w+\s+)?(?:flight|plane)\b", tail) or FLEW.search(text[start:a["start"]])):
            pass
        elif FLEW_TO.search(before):
            earlier = [m for m in real[:i] if dm.km(m, b) > 100 and m.get("how") != "mention"]
            a = earlier[-1] if earlier else None
        elif a and out and out[-1]["used"][1] == id(a) and a["start"] >= start and ONWARD.fullmatch(text[a["start"] + a["len"]:b["start"]]):
            pass  # "We flew to Rome then from there to Paris"
        else:
            continue
        if not a or PLANNED.search(said) or "mention" in (a.get("how"), b.get("how")) or dm.km(a, b) < 50 or \
                re.search(r"\bflew\b", before) and someone_else(text, start + re.search(r"\bflew\b", before).start()):
            continue
        out.append({"at": b["start"], "from": airport(a, real, airports), "to": airport(b, real, airports),
                    "name": f"{a['name']} to {b['name']}", "used": [id(a), id(b)]})
    return out


def main_airports(db):
    return [dict(r, name=r["name"].split(" / ")[0]) for r in db.execute("SELECT name, lat, lon FROM places WHERE source='airports.csv'")]


# ---------- homes ----------
_ROAD = r"(?:St|Street|Rd|Road|Ave|Avenue|Dr|Drive|Pl|Place|Tce|Terrace|Cres|Crescent|Lane|Ln|Way|Court|Ct|Close|Grove|Parade|Quay|Highway|Hwy)"
_NAME = rf"(?P<name>(?:\d+[A-Za-z]?(?:/\d+[A-Za-z]?)?\s+)?[A-ZĀĒĪŌŪ][\w'’-]*(?:\s+[A-ZĀĒĪŌŪ][\w'’-]*){{0,3}})"
LIVES = [re.compile(p + r"\s+(?:the\s+|a\s+|an\s+|my\s+|our\s+)?(?:(?:new\s+)?(?:flat|house|place|unit|apartment|room)\s+(?:on|in|at)\s+)?" + _NAME) for p in (
    r"\b(?P<v>[Mm]oved(?:\s+in)?\s+(?:to|into))",
    r"\b(?:I|[Ww]e)\s+(?:now\s+|still\s+)?(?P<v>live[ds]?|am living|are living|was living)\s+(?:at|on|in)",
    r"\b(?:[Mm]y|[Oo]ur)\s+(?:new\s+|old\s+|[A-Z]\w+\s+)?(?P<v>flat|house|home|place|apartment|room|unit)\s+(?:is\s+|was\s+)?(?:at|on|in)")]
AWAY = re.compile(r"\b(?:didn['’]?t|did not|never|couldn['’]?t)\s+(?:go|get|come|make it|return|sleep)\s+(?:back\s+)?(?:to\s+|at\s+)?home\b"
                  r"|\bslept\s+(?:at|over|on)\b(?!\s+home)|\bstay(?:ed|ing)\s+(?:the night|overnight|over\b|at|with|in)(?!\s+(?:my\s+)?(?:home|bed))|\bcamped\b|\bspent the night\b", re.I)
LODGING = re.compile(r"\b(?:hotel|motel|hostel|lodge|backpackers|airbnb|campsite|camp ?ground|holiday park|(?<!pizza )hut|lylo|jucy|novotel|ibis)\b", re.I)
GOT_HOME = re.compile(r"(?<!lift )(?<!lift back )\b(?:(?:got|came|went|walked|drove|biked|cycled|returned|ran|headed)\s+(?:back\s+)?|back\s+|at\s+)home\b", re.I)


def find_homes(db):
    """Homes the writing names. One you have added, moved or removed stays as you left it."""
    db.execute("DELETE FROM lived WHERE status='found'")
    decided = {dm.make_key(r["name"]) for r in db.execute("SELECT name FROM lived")}
    for r in db.execute("SELECT * FROM houses ORDER BY ifnull(since,''), page_id").fetchall():  # the pages' own `Home:` lines
        spot = dm.place_named(db, r["place"])
        if spot and dm.make_key(r["name"]) not in decided:
            db.execute("INSERT INTO lived(name,lat,lon,since,until,wide,status,why) VALUES(?,?,?,?,?,0,'found',?)",
                       (r["name"], spot["lat"], spot["lon"], r["since"], r["until"], "A guess, from what the pages say about it" if r["guess"] else GIVEN))
    decided |= {dm.make_key(r["name"]) for r in db.execute("SELECT name FROM houses")}
    for r in db.execute("""SELECT e.id, e.date, e.week, e.text, p.title FROM entries e JOIN pages p ON p.id=e.page_id
                           WHERE p.kind IN ('page','text') AND (e.text LIKE '%moved%' OR e.text LIKE '% liv%' OR e.text LIKE '%my %' OR e.text LIKE '%our %')
                           ORDER BY e.date IS NULL, e.date, e.id""").fetchall():
        for i, form in enumerate(LIVES):
            for m in form.finditer(r["text"]):
                name = re.sub(rf"\s+(?!{_ROAD}\b)(?:On|In|At|And|The|Then|But|I|We)\b.*$", "", m["name"]).strip()
                key = dm.make_key(name)
                _, a, b = sentence(r["text"], m.start())
                if dm.is_person(name) and not re.search(rf"\b{_ROAD}$", name) or re.search(r"['’]s$", name):
                    continue  # "moved to Bob's"
                if not key or key in dm.NOT_PLACES or key in decided or AHEAD.search(r["text"][a:b]) or re.search(r"\b(?:if|might|may|in case)\b", r["text"][a:m.start()], re.I) \
                        or i == 0 and someone_else(r["text"], m.start()):
                    continue
                at = m.start("name")
                spot = db.execute("""SELECT lat, lon, candidates FROM mentions WHERE entry_id=? AND start>=? AND start<? AND status!='ignored'
                                     ORDER BY len DESC""", (r["id"], at, at + len(name))).fetchone()
                road = re.search(rf"\b{_ROAD}$", name)  # a town of the same name is not the street
                if not road and not spot:
                    continue  # "moved to" can name a channel, and "moved in to" a person
                since = day_at(days(r["text"], r["date"], r["week"]), at)[0] if i == 0 else None
                db.execute("INSERT INTO lived(name,lat,lon,since,wide,status,why) VALUES(?,?,?,?,?,'found',?)",
                           (name, spot["lat"] if spot and not road else None, spot["lon"] if spot and not road else None, since,
                            int(bool(spot) and '"City"' in (spot["candidates"] or "")), f"Named as your home in {r['title']}"))
                decided.add(key)


GIVEN = "Given on one of your pages"
_AT_PARENT = r"(?P<who>mum|mom|dad)['’]?s\b(?=\s*(?:(?:new |old )?(?:house|home|place)\b)?\s*(?:$|[^\w\s]|(?:for|on|that|this|at|with|by|before|after|and|all|again|overnight|late|via|then|in|the|where|because|until|when|while|over|to|via|sunday|monday|tuesday|wednesday|thursday|friday|saturday)\b))"
PARENT = re.compile(rf"\b(?:to|at)\s+(?:my\s+)?{_AT_PARENT}|^\W*(?P<week>mum|mom|dad)['’]?s(?:\s+week)?\W*$", re.I | re.M)
CAME_TO = re.compile(rf"\b(?:back|home|went|headed|returned|drove|got|dropped(?: of+)?|dropped me and \w+|moved|moving)\s+(?:back\s+|home\s+)?to\s+(?:my\s+)?{_AT_PARENT}", re.I)


def staying(db):
    """[(day, 'mum' or 'dad')]: whose house the writing says you went to, for someone with two homes."""
    out = []
    for r in db.execute("SELECT id, date, week, text FROM entries WHERE date IS NOT NULL AND (text LIKE '%mum%' OR text LIKE '%mom%' OR text LIKE '%dad%') ORDER BY date, id"):
        parts = None
        for m in PARENT.finditer(r["text"]):
            _, a, b = sentence(r["text"], m.start())
            if re.search(r"n['’]t\b|\b(?:did|could|would|was|do|ca|wo|have|had)nt\b|\bnot\b|\b(?:if|will|would|might|party was)\b", r["text"][a:m.start()], re.I):
                continue
            parts = parts or days(r["text"], r["date"], r["week"])
            out.append((day_at(parts, m.start())[0], r["id"], m.start(), (m["who"] or m["week"]).lower().replace("mom", "mum")))
    return [(d, who) for d, _, _, who in sorted(out)]


def homes(db):
    out = [dict(r) for r in db.execute("SELECT * FROM lived WHERE status!='removed' ORDER BY ifnull(since,''), id")]
    if any(re.match(r"(?:mum|mom|dad)\b", h["name"], re.I) for h in out):
        turns = staying(db)
        for h in out:
            h["turns"] = turns
    return out


def home_on(all_homes, day, spot, reach=REACH):
    """Which home you would go back to that night, or None when every one is too far away."""
    fit = [h for h in all_homes if h["lat"] is not None and (not h["since"] or not day or h["since"] <= day) and
           (not h["until"] or not day or day < h["until"]) and dm.km(h, spot) <= reach]
    turns = fit and day and fit[0].get("turns")
    if turns:  # with a home at each parent's, the one the writing last put you at
        n = bisect.bisect_right(turns, (day, "~"))
        who = turns[n - 1][1] if n else None
        known = [h for h in fit if h["name"].lower().replace("mom", "mum").startswith(("mum", "dad"))]
        if who and known:
            fit = [h for h in fit if h not in known or h["name"].lower().replace("mom", "mum").startswith(who)]
    # The one moved into last wins. A whole city is only used when no nearer address is known.
    return max(fit, key=lambda h: (not h["wide"], h["since"] or "", -dm.km(h, spot))) if fit else None


# ---------- the journey ----------
def visited(entry):
    """The places in one entry that you went to, without a city that only repeats a place inside it."""
    been = [m for m in entry["mentions"] if m["status"] not in ("ignored", "checkin") and m["how"] != "mention"]
    day = lambda m: day_at(entry["parts"], max(0, m["start"]))[0] if entry.get("parts") else None
    return [m for m in been if not (m["wide"] and any(not o["wide"] and dm.km(o, m) < 12 and day(o) == day(m) for o in been))]


def over_the_leaf(text, parts, before):
    """A page that opens in the middle of a sentence or story goes on about the last day of the page before it, until it names a day itself."""
    first = min([at for at, _ in markers(text)] + [m.start() for m in WRITTEN.finditer(text)], default=None)
    opening = text.lstrip()
    if first and parts[0][1] and before < parts[0][1] and (dt.date.fromisoformat(parts[0][1]) - dt.date.fromisoformat(before)).days <= 2 and (opening[:1].islower() or opening[:1] == "(" or opening[:1] not in "-–—•*" and re.match(r"\w+day:\s*\n", text[first:].lstrip())):
        rest = [p for p in parts if p[0] >= first]
        return [(0, before, True), *(rest if rest and rest[0][0] == first else [(first, parts[0][1], True), *rest])]
    return parts


# ---------- the order things happened in ----------
TOWNS = {"City": 12, "Town": 3, "Suburb": 3, "Locality": 3.5, "Village": 3.5}  # km: how far a place can be from the middle of a town and still be in it
TITLE_AFTER = re.compile(r"^ (?:day|trip|weekend|tramp|camp)\b(?!\s+(?:\d|two|one|three))", re.I)
AIM = re.compile(r"\b(?:on the (?:road|way) to|left for|leaving for|headed (?:off |up |out |down )*(?:to|for)|journey to|drove (?:off |up |down )*to|set off (?:to|for)|nearly in|to go (?:on|to)|on the road to|pick (?:us|me) up (?:in|at)|went (?:via .{3,40} )?to|had to get to) (?:the |a |our )?$", re.I)
BOUND = re.compile(r"\b(?:on the (?:road|way) to|left for|leaving for|headed (?:off |up |out |down )*(?:to|for)|journey to|set off (?:to|for)|nearly in|to go (?:on|to)|pitch .{0,30}around) (?:the |a |our )?$", re.I)
MOTION = re.compile(r"\b(?:back (?:in|at|into|up)?\s*(?:to|in|at|into|up)|return(?:ed|ing) to|again (?:to|at)|via .{2,40} to|then to) (?:the |our |a )?$", re.I)
VIA = re.compile(r"\b(?:via|by way of)\b", re.I)
MORNING = re.compile(r"[\s\-–—•*]*(?:on \w+day morning|(?:earlier )?(?:that|in the|this) morning|earlier (?:that day|on|in the day)|before (?:this|that|then|all that|lunch|breakfast))\b", re.I)
REACHED = re.compile(r"\b(?:got|came|walked|made it|arrived|drove) (?:back )?(?:to|at) (?:the )?|\breached (?:the )?", re.I)
ASIDE = re.compile(r"\b(?:(?:like|as) (?:we|I) (?:would )?(?:normally|usually)(?: would| do| did)?(?: have| do| go)?|(?:we|I) (?:said|talked|thought) (?:about|that)) (?:in|at|to|on )?\s*(?:the )?$", re.I)
SAME = .3  # km


def _town(m):
    return next((TOWNS[k] for c in m.get("kinds", ()) for k in (c,) if k in TOWNS), 0)


def arrange(items):
    """One day's places in the order you were at them, not the order you named them.

    Each item has its place `m` (name, lat, lon, kinds), `at`, the entry's `text`, and `entry`. The wording decides: "A via B",
    "A after B", "that morning", a drive's destination named before what was passed on the way, a place inside another,
    and a look back at a place already named. Nothing is moved without such words."""
    for n, x in enumerate(items):
        x["n"], x["name"] = n, x["m"]["name"]
        i, x["a"], x["b"] = sentence(x["text"], x["at"])
        x["line"] = (x["entry"], i)
        x["before"], x["after"] = x["text"][x["a"]:x["at"]], x["text"][x["at"] + x["m"]["len"]:x["b"]]
    far = lambda x, y: dm.km(x["m"], y["m"])
    same = lambda x, y: dm.make_key(x["name"]) == dm.make_key(y["name"]) and far(x, y) < 25 or far(x, y) < .05
    was, out = [x["n"] for x in items], []

    # Going back to where you came from: "from A to B and back", and "the A side to the tunnel and back".
    for x in list(items):
        side = re.match(r"\s+(?:side|end)\b.*\band back\b(?! (?:to|up|down|into|in|at|onto|home)\b)", x["after"], re.I | re.S)
        there = re.search(r"\bfrom (?:the )?$", x["before"]) and re.match(r"[^.!?]{0,60}\band back\b(?! (?:to|up|down|into|in|at|onto|home)\b)", x["after"], re.S)
        line = [y for y in items if y["line"] == x["line"]]
        if (side or there) and len(line) > 1:
            items.remove(x)
            first, last = next(i for i, y in enumerate(items) if y in line), max(i for i, y in enumerate(items) if y in line)
            items[last + 1:last + 1] = [dict(x, back=True)]
            items.insert(first, dict(x, ends=True))

    # "X near Y" says where X is. It is not a second stop.
    items = [x for x in items if not (re.search(r"\bnear (?:the )?$", x["before"]) and any(y["line"] == x["line"] and y["at"] < x["at"] and x["at"] - y["at"] - y["m"]["len"] < 25 for y in items))]

    # A drive's end is often named first. What was passed on the way is put back on the way.
    for x in list(items):
        at = items.index(x)
        if x.get("back") or not AIM.search(x["before"]):
            continue
        rest = [y for y in items[at + 1:] if y["entry"] == x["entry"] and not y.get("back")]
        start = items[at - 1]["m"] if at else x.get("from")
        if not start or not rest or dm.km(start, x["m"]) < 25:
            continue
        whole = dm.km(start, x["m"])
        first = next((y for y in rest if re.search(r"\b(?:pass|road|drive|route|way|highway|stretch|leg) from (?:the )?$", y["before"]) and dm.km(y["m"], x["m"]) < whole * 1.3 and far(y, x) > 6), None)
        if first:  # "on the road to Ongarue ... The pass from Turangi to Taumarunui was icy"
            way = [first, *(y for y in rest if y["line"] == first["line"] and y["at"] > first["at"] and re.search(r"\bto (?:the )?$", y["before"]) and far(y, x) < far(first, x))][:2]
            for y in way:
                items.remove(y)
            items[items.index(x):items.index(x)] = way
            rest = [y for y in rest if y not in way]
        road = [y for y in rest if y["n"] < x["n"] + 14 and dm.km(start, y["m"]) + far(y, x) < 1.25 * whole and far(y, x) > max(6, whole / 10, _town(x["m"]))]
        if road:
            for y in road:
                items.remove(y)
            at = items.index(x)
            items[at:at] = sorted(road, key=lambda y: dm.km(start, y["m"]))

    # A place named as the title of the day, or as where you were heading, counts from where it is named again.
    for x in list(items):
        again = [y for y in items if y["n"] > x["n"] and y is not x and same(x, y) and not y.get("back")]
        if again and (TITLE_AFTER.match(x["after"]) or BOUND.search(x["before"]) or REACHED.search(again[0]["text"][max(again[0]["a"], again[0]["at"] - 14):again[0]["at"] + again[0]["m"]["len"]]) and not REACHED.search(x["before"][-14:]) and not any(y.get("back") for y in items)):
            items.remove(x)

    # A place named twice is one visit, unless the writing says you came back. What is told in between about somewhere at it goes with it.
    n = 0
    while n < len(items):
        x = items[n]
        first = next((i for i, y in enumerate(items[:n]) if same(x, y)), None)
        if first is None or x.get("back"):
            n += 1
            continue
        away = max((far(x, y) for y in items[first:n]), default=0)
        if away > 1 and MOTION.search(x["before"]) and not re.search(r"\([^)]*$", x["before"]):
            x["back"] = True
            n += 1
            continue
        items.pop(n)
        if away > 5:
            inside = 0
            while n + inside < len(items) and far(items[n + inside], x) <= 2 and items[n + inside]["entry"] == x["entry"]:
                inside += 1
            items[first + 1:first + 1], items[n + inside:n + 2 * inside] = items[n:n + inside], []

    def shift(who, to):  # `who` goes in front of `to`
        for y in who:
            items.remove(y)
        at = items.index(to)
        items[at:at] = who

    # Within a sentence: "to A via B", and "A after B".
    for line in dict.fromkeys(x["line"] for x in items):
        row = [x for x in items if x["line"] == line and not x.get("back")]
        for words in (VIA, re.compile(r"\bafter\b", re.I)):
            for m in words.finditer(row[0]["text"], row[0]["a"], row[0]["b"]) if row else ():
                then = re.search(r"\bthen\b|\)|;|\band (?:back|had|went|we)\b" if words is VIA else r"\bthen\b|\)|;|,| (?:to|on|for) (?:the|a|my|our) (?=[A-Z])", row[0]["text"][m.end():row[0]["b"]])
                stop = m.end() + then.start() if then else row[0]["b"]
                said = [x for x in items if x in row and m.end() <= x["at"] + x["m"]["len"] - 1 and x["at"] < stop and x["at"] >= m.start()]
                ahead = [x for x in items if x in row and x["at"] < m.start()]
                if words is VIA:  # only the place it leads to, not the one it leaves from
                    to = re.search(r"\bto (?:the |a |our )?$", ahead[-1]["before"]) if ahead else None
                    if ahead and not to and m.start() - ahead[-1]["at"] - ahead[-1]["m"]["len"] > 2:
                        continue
                    onward = [x for x in said if re.search(r"\bto (?:the |our )?$", x["before"])]  # "via B to C"
                    said = said[:said.index(onward[0])] if onward else said
                    ahead = ahead[-1:]
                elif ahead and "," in row[0]["text"][ahead[-1]["at"]:m.start()]:
                    continue  # "lost Sam after Example Street" goes on from what came before the comma
                if said and ahead and items.index(ahead[0]) < items.index(said[0]):
                    shift(said, ahead[0])
        row = [x for x in items if x["line"] == line]
        tramp = [x for x in row if re.match(r"[^.!?]{0,30}\bbefore the (?:tramp|walk|ride|hike|run|race)\b", x["after"])]
        if tramp and (at := items.index(tramp[0])) and items[at - 1]["entry"] == tramp[0]["entry"]:
            shift([tramp[0]], items[at - 1])

    # "That morning ..." after the afternoon has been told: that part of the page comes first.
    for x in list(items):
        if x not in items or x.get("back"):
            continue
        point = max(x["text"].rfind("\n", 0, x["at"]) + 1, x["text"].rfind(" - ", 0, x["at"]) + 1, 0)
        early = [y for y in items if y["entry"] == x["entry"] and y["at"] >= point and not y.get("back")]
        if not (MORNING.match(x["text"][point:]) or MORNING.match(x["text"][x["a"]:]) and re.match(r"[\s\-–—•*]*(?:that|before)", x["text"][x["a"]:], re.I)) or items.index(x) == 0:
            continue
        start = point if MORNING.match(x["text"][point:]) else x["a"]
        early = [y for y in early if y["at"] >= start]
        block = items[items.index(x):]
        ends = x["text"].find("\n", start)
        early = [y for y in block if y in early and (ends < 0 or y["at"] < ends)]
        # A page that ends in the middle of the story carries on over the leaf.
        if ends < 0:
            early += [y for y in block if y["entry"] != x["entry"] and y["text"][:1].islower()]
        others = [y for y in items if y not in early]
        if others and not MORNING.match(others[0]["text"][others[0]["a"]:]):
            items = early + others
        break

    # Breakfast comes first, but not before where you woke up.
    for x in list(items):
        meal = re.search(r"\bbreakfast (?:\(?at|in|from) (?:the )?$", x["before"], re.I) or re.match(r"[^.!?]{0,12}\bfor breakfast\b", x["after"], re.I)
        if meal and not re.search(r"\b(?:normally|usually)\b", x["before"]) and x in items:
            at = items.index(x)
            woke = next((i + 1 for i, y in enumerate(items[:at]) if LODGING.search(y["name"])), 0)
            row = [y for y in items if y["line"] == x["line"] and y["at"] > x["at"] and re.fullmatch(r"\s*(?:at|in|,)\s*(?:the )?", x["text"][x["at"] + x["m"]["len"]:y["at"]])]
            if at > woke and not any(re.search(r"\bbreakfast\b", y["before"][-16:] + y["after"][:14]) for y in items[woke:at]):
                items.pop(at)
                items.insert(woke, x)

    # A town is not one more stop when the page names somewhere in it: Springfield and the Springfield monument.
    for x in list(items):
        reach = _town(x["m"])
        inside = [y for y in items if y is not x and not _town(y["m"]) and far(x, y) <= reach] if reach else []
        end = re.search(r"\bfrom (?:the )?$", x["before"]) or re.search(r"\bto (?:the )?$", x["before"]) and re.search(r"\bfrom\b", x["before"])
        if inside and not x.get("back") and not x.get("ends") and not end:
            near = min(inside, key=lambda y: (abs(items.index(y) - items.index(x)), far(x, y)))
            near.setdefault("also", []).append(x)
            items.remove(x)
    moved = [x["n"] for x in items] != sorted(x["n"] for x in items)
    for x in items:
        x["moved"] = moved
    return items


def in_your_order(items, places):
    """The day as its `Order:` line gives it: every place once for each time it is named there. Anything left out stays after the place it followed, unless the line ends in `only`."""
    out, used = [], set()
    for p in places:
        x = next((x for x in items if x["n"] not in used and dm.make_key(x["name"]) == dm.make_key(p["name"])), None) or \
            next((x for x in items if x["n"] not in used and p["lat"] is not None and dm.km(x["m"], p) < .05), None) or \
            next((x for x in items if dm.make_key(x["name"]) == dm.make_key(p["name"])), None)
        if x:
            out.append(dict(x, back=x["n"] in used, moved=False, told=True))
            used.add(x["n"])
        elif p["lat"] is not None and items:
            near = out[-1] if out else items[0]
            m = {"id": None, "name": p["name"], "lat": p["lat"], "lon": p["lon"], "status": "likely", "how": "alone", "start": -1, "len": 0}
            out.append(dict(near, m=m, name=p["name"], n=-1, back=True, moved=False, told=True, also=[]))
    last = 0
    for x in items if not places[-1].get("only") else ():
        if x["n"] in used:
            last = next(i for i, y in enumerate(out) if y["n"] == x["n"]) + 1
        else:
            out.insert(last, x)
            last += 1
    return out


# A camp is where you sleep, however near home it is.
CAMP_AT = re.compile(r"\bcamp(?:ed|ing|s)?\b(?!\s+(?:mums?|mothers?|fees?|costs?|chairs?|stoves?|gear|food))[^.\n]{0,20}\b(?:at|in|near|by|on|to)\s+(?:the\s+)?$", re.I)
NIGHT_IN = re.compile(r"\b(?:stay(?:ed|ing)?|slept|spent|overnight|camped)\b[^.\n]{0,30}\b(?:at|in|near|by)\s+(?:the\s+)?$", re.I)
SET_UP = re.compile(r"[ ,]+(?:and |where we |then )?(?:we )?(?:set up|made|pitched) (?:\w+ )?(?:camp|tents?)\b", re.I)
CAMP_IS = re.compile(r"\s+(?:\w+\s+){0,2}camp\b(?!\s*(?:site|ground|mums?|mothers?))", re.I)
NIGHT_AT = re.compile(r"\b(?:overnight|(?:for|spent|stay(?:ed|ing)?) the night)\b", re.I)
CAMP_OVER = re.compile(r"\b(?:packed up|left|leaving|after (?:the )?camp|back from|before (?:the )?camp|(?:most )?recent|last|old|previous|day camp|(?:my|his|her) \w+ camps?)\b", re.I)
WOKE = re.compile(r"\b(?:packed up|woke|woken|checked out|slept)\b", re.I)  # so the night before was spent there
CAME_BACK = re.compile(r"\b(?:drive|drove|trip|flight|ride|bus|way) back from\b(?! (?:the )?(?:shops?|school|town|supermarket)\b)|\b(?:returned|got back|came back) from\b", re.I)
STAYED = re.compile(r"\b(?:stay(?:ed|ing)?(?! (?:behind|with|for|until|up|ahead))|slept|camped|set up (?:the |our )?tents?|holiday (?:house|home|park)|hire house|bach|batch|air ?b(?:nb)?|hotel|motel|hostel|lodge|campsite|camp ?ground|accom\w+|room \d+)\b", re.I)

SLEPT_IN = re.compile(rf"{STAYED.pattern}[^.\n]{{0,25}}\b(?:in|at|near|by|on)\s+(?:the\s+)?$", re.I)


def split_days(entries):
    """A day told on two pages: the page that starts in the middle of it goes after the one that ends with it."""
    first, last, days_ = {}, {}, {}
    for e in entries:
        page = e.get("page_id")
        if e["date"]:
            days_.setdefault(e["date"], []).append(e)
            if page is not None:
                first.setdefault(page, e["id"])
                last[page] = e["id"]

    def place(e):
        page = e.get("page_id")
        if re.match(r"\s*\[[^\]\n]*(?:carried on|continued)\b[^\]\n]*\bpage\b", e["text"], re.I):
            return 1 if page is not None and first[page] == last[page] else 2  # a page all about the one day is in the middle of it
        if e["week"] or page is None or first[page] == last[page]:
            return 1
        return 0 if last[page] == e["id"] else 2 if first[page] == e["id"] else 1
    return [e for day in days_.values() for e in (sorted(day, key=place) if len({x.get("page_id") for x in day}) > 1 else day)]


def journey(entries, checkins, all_homes, orders=None, airports=(), ways=()):
    """Every stop in date order: visits, flights, and home each night. Each entry needs its mentions, parts and flights."""
    by_day, away, order, told, flying, orders = {}, set(), 0, {}, set(), orders or {}
    entries, seen = split_days(entries), {}
    homeward, bases, camped = {}, {}, {}  # `camped` is where the writing says you were at a camp that night, and
    # the last time each day's writing says you went home, and where you slept away from home
    for n, e in enumerate(entries):
        for m in [*GOT_HOME.finditer(e["text"]), *CAME_TO.finditer(e["text"]), *CAME_BACK.finditer(e["text"])]:
            _, a, b = sentence(e["text"], m.start())
            day, about = day_at(e["parts"], m.start())
            if not (about and e["week"] and not any(p[0] for p in e["parts"])) and not someone_else(e["text"], m.start()) and not AWAY.search(e["text"][a:b]) and not AHEAD.search(e["text"][a:b]) \
                    and not re.search(r"n['’]t\b|\b(?:did|could|would|was|do|ca|wo|have|had)nt\b|\bnot\b|\b(?:if|before|after|way)\b[^.]*$", e["text"][a:m.start()], re.I):
                via = re.match(r"[^\w.\n]*(?:via|through|past|along)\b", e["text"][m.end():], re.I)  # "back home via Example Road"
                homeward[day] = max(homeward.get(day, (-1,)), (n, b if via else m.start(), e, about), key=lambda h: h[:2])
        for m in visited(e):
            if m["start"] >= 0:
                _, a, b = sentence(e["text"], m["start"])
                said, after = e["text"][m["start"]:m["start"] + m["len"]], e["text"][m["start"] + m["len"]:]
                near = LODGING.search(m["name"]) or STAYED.search(said) or SLEPT_IN.search(e["text"][a:m["start"]]) or STAYED.match(after[:b - m["start"] - m["len"]].lstrip()) or re.match(r"[^\w\n]*room \d", after, re.I)
                if near and not home_on(all_homes, day_at(e["parts"], m["start"])[0], m, 25):
                    bases[day_at(e["parts"], m["start"])[0]] = m
                day, line = day_at(e["parts"], m["start"])[0], e["text"][a:b]
                own = home_on(all_homes, day, m)
                if day and not (own and dm.km(own, m) < 1) and not AHEAD.search(line) and not someone_else(e["text"], m["start"]):
                    at = m["start"] - a
                    if (CAMP_AT.search(line[:at]) or CAMP_IS.match(line[at + m["len"]:]) or SET_UP.match(line[at + m["len"]:]) or NIGHT_AT.search(line) and NIGHT_IN.search(line[:at])) and not CAMP_OVER.search(line) and not re.search(r"\b(?:s?he|they|his|her)\b", line, re.I):
                        camped[day] = (n, m["start"], m)
                    if WOKE.search(line[:m["start"] - a]):
                        night = (dt.date.fromisoformat(day) - dt.timedelta(days=1)).isoformat()
                        if any(dm.km(o, m) < 1 for o in seen.get(night, ())):
                            camped.setdefault(night, (n, -1, m))
                seen.setdefault(day, []).append(m)
    for day in list(camped):  # the writing went on to say you went home that day
        if day in homeward and homeward[day][:2] > camped[day][:2] and camped[day][1] >= 0:
            del camped[day]
    for day in sorted(camped):  # a night between two at the same camp
        then = (dt.date.fromisoformat(day) + dt.timedelta(days=2)).isoformat()
        between = (dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat()
        if then in camped and dm.km(camped[then][2], camped[day][2]) < 1 and between not in homeward:
            camped.setdefault(between, camped[day])
    place_in = {e["id"]: n for n, e in enumerate(entries)}

    def add(day, about, lo, hi, **stop):
        nonlocal order
        order += 1
        by_day.setdefault(day, []).append(dict(stop, date=day, about=about, lo=lo, hi=hi, order=order))
    for e in entries:
        if not e["date"]:
            continue
        end = (dt.date.fromisoformat(e["date"]) + dt.timedelta(days=6)).isoformat() if e["week"] else e["date"]
        span = lambda day, about: (min(day, e["date"]), max(day, end)) if about else (day, day)
        for a, b in sentences(e["text"]):
            if AWAY.search(e["text"][a:b]) and not PARENT.search(e["text"][a:b]) and not someone_else(e["text"], a + AWAY.search(e["text"][a:b]).start()):
                away.add(day_at(e["parts"], a)[0])
        used = {i for f in e["flights"] for i in f["used"]}
        events = [(m["start"] if m["start"] >= 0 else 1e9, m, None) for m in visited(e) if id(m) not in used]
        events += [(f["at"], None, f) for f in e["flights"]]
        named_days = any(p[0] for p in e["parts"]) or not e["week"]
        for at, m, f in sorted(events, key=lambda x: x[0]):
            day, about = day_at(e["parts"], at)
            base = dict(entry=e["id"], named=named_days)
            if m:
                told.setdefault(day, []).append(dict(m=m, page=place_in[e["id"]], at=at if at < 1e9 else len(e["text"]), text=e["text"], entry=e["id"], about=about, span=span(day, about), base=base, week=e["week"]))
            else:
                flying.add(day)
                told.setdefault(day, []).append(None)  # flights keep their place among the visits, as written
                add(day, about, *span(day, about), **f["from"], kind="visit", how="alone", unsure=False, **base)
                add(day, about, *span(day, about), **f["to"], kind="flight", how="alone", unsure=False, flight=f["name"], **base)
    slept = None
    for day in sorted(told):
        flown = by_day.pop(day, [])
        items = [x for x in told[day] if x]
        if day not in flying:
            if slept and items and (dt.date.fromisoformat(day) - dt.date.fromisoformat(slept[0])).days > 1:
                home = home_on(all_homes, day, slept[1])
                slept = (day, home) if home else (day, slept[1]) if (dt.date.fromisoformat(day) - dt.date.fromisoformat(slept[0])).days <= 14 else None
            if slept and len(items) > 1:
                items[0]["from"] = slept[1]
                for x in items[1:]:  # where you woke up, named again later, is not a way back there
                    a = sentence(x["text"], x["at"])[1]
                    if dm.km(x["m"], slept[1]) < SAME and not MOTION.search(x["text"][a:x["at"]]) and LODGING.search(x["m"]["name"]) and not re.search(r"\b(?:night|evening|campfire|set up)\b", x["text"][a:x["at"]], re.I):
                        items.remove(x)
                        items.insert(0, dict(x, from_=None))
                        break
                # The second day of a long trail goes on from where you slept. It does not start again.
                for x in list(items):
                    if re.match(r" (?:day (?:2|two|3|three)|second day)\b", x["text"][x["at"] + x["m"]["len"]:]) and len(items) > 1 and any(dm.km(x["m"], o) < SAME for o in slept[2:]):
                        items.remove(x)
            items = arrange(items)
            if day in orders and items:
                items = in_your_order(items, orders[day])
        flown = iter(flown)
        for x in items if day not in flying else told[day]:
            if x is None:
                for s in itertools.islice(flown, 2):
                    order += 1
                    by_day.setdefault(day, []).append(dict(s, order=order))
                continue
            m, also = x["m"], [y["m"] for y in x.get("also", ())]
            add(day, x["about"], *x["span"], ids=[i for i in (m["id"], *(o["id"] for o in also)) if i], name=m["name"], also=[o["name"] for o in also], lat=m["lat"], lon=m["lon"], kind="visit", how=m["how"],
                unsure=m["status"] == "check" or x["week"] == 1, back=bool(x.get("back")), **({"sorted": True} if x.get("moved") else {}), **({"told": True} if x.get("told") else {}), **x["base"])
        if items:
            slept = (day, items[-1]["m"], *(x["m"] for x in items))
    for c in checkins:
        if c["lat"] is not None and c["date"]:
            add(c["date"], False, c["date"], c["date"], name=c["name"], lat=c["lat"], lon=c["lon"], kind="checkin", how="alone", unsure=False, entry=None, named=True)
    stops, base = [], None
    for day in homeward:  # a day with nothing on it but the way home
        by_day.setdefault(day, [])
    every = sorted(by_day)
    for number, day in enumerate(every):
        # The order within a day: as written, then check-ins, nearest first, because Trailforks gives only the day.
        wait, today = sorted(by_day[day], key=lambda s: (s["kind"] == "checkin", s["order"])), []
        while wait:
            last, n = (today or stops or [None])[-1], 0
            if wait[0]["kind"] == "checkin" and last:
                n = min(range(len(wait)), key=lambda i: dm.km(last, wait[i]))
            s = wait.pop(n)
            s["names"] = [s["name"], *(n for n in s.pop("also", ()) if n != s["name"])]
            if today and dm.km(today[-1], s) < .3 and s["kind"] != "flight":  # still at the same place
                if s["name"] not in today[-1]["names"]:
                    today[-1]["names"] += [n for n in s["names"] if n not in today[-1]["names"]]
                    if s["entry"] == today[-1]["entry"]:
                        today[-1].setdefault("ids", []).extend(s.get("ids", []))
                today[-1]["unsure"] = today[-1]["unsure"] or s["unsure"]
                continue
            here = next((i for i, o in enumerate(today) if dm.km(o, s) < SAME), None)
            if s["kind"] != "flight" and here is not None and not s.get("back") and (s["name"] in today[here]["names"] or s["kind"] == "checkin" or max(dm.km(o, s) for o in today[here:]) < 1):
                for n in s["names"]:
                    if n not in today[here]["names"] and s["kind"] != "checkin":
                        today[here]["names"].append(n)
                        today[here].setdefault("ids", []).extend(i for i in s.get("ids", []) if i not in today[here].get("ids", []))
                continue  # one place counts once a day, however often the page names it, unless you came back to it
            today.append(s)
        going = homeward.get(day)
        if not today:
            back = stops and stops[-1]["kind"] != "home" and (dt.date.fromisoformat(day) - dt.date.fromisoformat(stops[-1]["date"])).days <= 10 and home_on(all_homes, day, stops[-1], DRIVE)
            if back and dm.km(back, stops[-1]) > 25:
                e = going[2]
                hi = (dt.date.fromisoformat(e["date"]) + dt.timedelta(days=6)).isoformat() if e["week"] else e["date"]
                stops.append({"date": day, "about": going[3], "lo": min(day, e["date"]) if going[3] else day, "hi": max(day, hi) if going[3] else day, "entry": e["id"], "named": True, **_home(back)})
                base = None
            continue
        last = today[-1]
        ended = told.get(day) and next((x for x in reversed(told[day]) if x), None)
        far = going and last["kind"] != "checkin" and ended and (going[0], going[1]) >= (ended["page"], ended["at"])
        home = home_on(all_homes, day, last, DRIVE) if far and not home_on(all_homes, day, last) else None if day in away or day in camped or LODGING.search(" ".join(last["names"])) else home_on(all_homes, day, last)
        if home and dm.km(home, last) >= .1:
            today.append({**{k: last[k] for k in ("date", "about", "lo", "hi", "entry", "named")}, **_home(home)})
        if day in camped and not home:
            m = camped[day][2]
            if dm.km(m, last) > .3:
                today.append({**{k: last[k] for k in ("date", "about", "lo", "hi", "entry", "named")}, "name": m["name"], "names": [m["name"]], "lat": m["lat"], "lon": m["lon"],
                              "kind": "visit", "how": "alone", "unsure": False, "back": True, "note": "You were on a camp here, so you slept here that night"})
            bases[day] = m
        # Several nights in one place: you went back to where you slept, when the next day goes on from near there.
        slept_at = bases.get(day)
        base = None if home else slept_at or base
        after = every[number + 1] if number + 1 < len(every) else None
        if base and not home and not slept_at and after and by_day[after] and (dt.date.fromisoformat(after) - dt.date.fromisoformat(day)).days == 1 and day not in orders:
            coming = min(by_day[after], key=lambda s: s["order"])
            if 1 < dm.km(base, last) <= 130 and (dm.km(base, coming) <= dm.km(last, coming) or dm.km(base, last) <= 25 and dm.km(base, coming) <= 130) and not home_on(all_homes, after, coming, 60):
                today.append({**{k: last[k] for k in ("date", "about", "lo", "hi", "entry", "named")}, "name": base["name"], "names": [base["name"]], "lat": base["lat"], "lon": base["lon"],
                              "kind": "visit", "how": "alone", "unsure": True, "back": True, "note": "Assumed: you slept here the night before, and went on from near here the next day"})
        elif not slept_at and dm.km(base, last) > 130 if base else False:
            base = None
        stops += today
    stops = flown_back(stops, entries, airports, ways)
    for a, b in zip([None, *stops], stops):
        # Known order: home at the end of a day, a flight, or days that cannot overlap.
        b["known"] = not a or b["kind"] in ("home", "flight") or a["hi"] < b["lo"] or a["entry"] == b["entry"] is not None and b["named"] and a["date"] < b["date"]
    for s in stops:
        s.pop("order", None)
    return stops


def _home(home):
    return {"name": "Home, " + home["name"], "names": ["Home, " + home["name"]], "lat": home["lat"], "lon": home["lon"], "kind": "home", "how": "alone",
            "unsure": home["status"] == "found" and home["why"] != GIVEN}


def ways_back(db):
    """The `Way back:` lines on the pages, for the end of a trip that the writing leaves out: [{page, day, steps}]."""
    out = []
    for r in db.execute("SELECT * FROM ways ORDER BY page_id").fetchall():
        steps = []
        for part in filter(None, map(str.strip, r["route"].split(">"))):
            fly = re.match(r"fly (?:to )?", part, re.I)
            spot = dm.place_named(db, part[fly.end():] if fly else part, [dict(steps[-1], days=0)] if steps else [])
            if spot:
                steps.append({"fly": bool(fly), "name": (part[fly.end():] if fly else part).split(",")[0].strip(), "lat": spot["lat"], "lon": spot["lon"]})
        out.append({"page": r["page_id"], "day": r["day"], "steps": steps})
    return out


def flown_back(stops, entries, airports=(), ways=()):
    """You flew away and are next back where you left from, with no word of the way back: it is taken from a `Way back:` line,
    else you are assumed to have flown home from the main airport nearest to where the writing stops."""
    pages = {e["id"]: e.get("page_id") for e in entries}
    port = lambda s: min(airports, key=lambda a: dm.km(a, s), default=None)
    town = lambda a: re.sub(r"(?: International)? Airport$", "", a["name"])
    out, legs = [], []
    for n, s in enumerate(stops):
        last = out[-1] if out else None
        if s["kind"] == "flight" or n + 1 < len(stops) and stops[n + 1]["kind"] == "flight" and not legs:
            if s["kind"] == "flight":
                if legs and dm.km(legs[-1][1], last) > 60:
                    legs = []  # a later flight that the writing gives
                legs.append((last, s))
            out.append(s)
            continue
        if legs and dm.km(s, legs[0][0]) <= 60:
            if dm.km(last, s) > 250:
                written = min((e["date"] for e in entries if e["date"] and e["date"] > last["date"]), default=s["lo"])
                day = max(last["date"], (dt.date.fromisoformat(min(written, s["lo"])) - dt.timedelta(days=1)).isoformat())
                same = {"date": day, "about": True, "lo": last["date"], "hi": max(day, min(written, s["lo"])), "entry": legs[0][1]["entry"], "named": True, "how": "alone", "unsure": True,
                        "note": "Assumed: the page does not tell the way back, so it is taken to be the way you came"}
                trip = {pages.get(x["entry"]) for x in out if legs[0][1]["date"] <= x["date"]}
                way = next((w for w in ways if w["page"] in trip and w["steps"]), None)
                if way:
                    same["note"] = "The way back is from you, because the pages stop before it" + ("" if way["day"] else ". The day is a guess")
                    if way["day"]:
                        same.update(date=way["day"], lo=way["day"], hi=way["day"], about=False)
                    same["unsure"], at = not way["day"], last
                    for x in way["steps"]:
                        a, b = port(at), port(x)
                        if x["fly"] and a and b:
                            if dm.km(at, a) > 0.1:
                                out.append({**same, "kind": "visit", "name": a["name"], "names": [a["name"]], "lat": a["lat"], "lon": a["lon"]})
                            x = b
                            out.append({**same, "kind": "flight", "flight": f"{town(a)} to {town(b)}", "name": b["name"], "names": [b["name"]], "lat": b["lat"], "lon": b["lon"]})
                        else:
                            out.append({**same, "kind": "visit", "name": x["name"], "names": [x["name"]], "lat": x["lat"], "lon": x["lon"]})
                        at = x
                    legs = []
                    out.append(s)
                    continue
                at, near = legs[-1][1], port(last)
                if near and dm.km(near, last) + 20 < dm.km(at, last) and dm.km(near, legs[-1][0]) > 60:  # flown in at one end and out at the other
                    legs[-1] = (legs[-1][0], {**legs[-1][1], **{k: near[k] for k in ("name", "lat", "lon")}, "flight": f"{legs[-1][1]['flight'].split(' to ')[0]} to {town(near)}"})
                    at = legs[-1][1]
                    same["note"] = "Assumed: the page does not tell the way back, so it is taken from the airport nearest to where it stops"
                if dm.km(last, at) > 1:
                    out.append({**same, "kind": "visit", "name": at["name"], "names": [at["name"]], "lat": at["lat"], "lon": at["lon"]})
                for a, b in reversed(legs):
                    title = " to ".join(reversed(b["flight"].split(" to ")))
                    out.append({**same, "kind": "flight", "flight": title, "name": a["name"], "names": [a["name"]], "lat": a["lat"], "lon": a["lon"]})
            legs = []
        out.append(s)
    return out
