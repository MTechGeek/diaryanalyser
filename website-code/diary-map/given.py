"""Finds what you did for other people, and the places you worked, volunteered or studied.

From a diary it takes things you say you did yourself ("I helped set up ..."). From a profile, such as LinkedIn or a CV, it takes
each job with its dates, and the lines under it that say what you did there. Everything is a suggestion you can correct.
"""
import datetime as dt
import functools
import re

import diarymap as dm
import story

# ---------- in a diary ----------
_NOUN = r"(?:talk|speech|presentation|demo|demonstration|tour|workshop)"
ACTS = re.compile(rf"\b(?:helped(?! (?:me|us|myself|by|that|when|because|win|a lot)\b)|volunteered|assisted|organi[sz]ed(?! (?:with|and|people|person|our own|my own|myself|ourselves)\b)|taught(?! (?:me|us|myself)\b)|coached|mentored|tutored(?! by\b)|donated|fundraised|raised (?:\$|money)|"
                  rf"ran (?:the|a|an) [\w -]{{0,25}}?(?:event|stall|session|workshop|competition|meeting|quiz|night|activity|activities|camp|class|club)\b|"
                  rf"led (?:the|a|an) [\w -]{{0,25}}?(?:group|team|session|walk|ride|activity|meeting|project|tramp|night)\b|"
                  rf"(?!did (?:a|an|the|another) (?:\w+ ){{0,2}}?tour)(?:gave|did|held|presented) (?:a|an|my|our|the|another) (?:\w+ ){{0,2}}?{_NOUN}\b(?! (?:from|by)\b)|gave [^.,;!?\n]{{0,30}}?\b(?:a|the) (?:\w+ )?(?:lesson|hand|lift|ride)\b(?! (?:from|by)\b)|"
                  rf"(?:made|built|fixed|repaired|cooked|baked|set up|carried|packed up|cleaned|painted|moved|designed|wrote|drew|installed) [^.,;!?\n]{{2,60}}? for (?:the |my |our )?(?:\w+ )?(?:mum|dad|mom|grandma|grandad|nana|brother|sister|friend|friends|neighbou?rs?|school|club|team|church|community|company|scouts?|venturers|them|him|her|people|charity|customers?|clients?)\b|"
                  rf"(?:going|went|came|come|stayed|offered|had|got|tried|signed up|managed)(?: back| over| behind| in)? to help(?! (?:me|us|myself)\b))", re.I)
# Said less directly, or in the middle of telling something else: "me and Bob were organising this night", "with me checking over one bike".
ALSO = re.compile(r"\b(?:(?:was|were) (?:organi[sz]ing|running(?= (?:the|a|an|our|some) )|leading|helping|coaching|volunteering|judging|refereeing|marshalling)(?! (?:me|us|late|out|low|around|away|down|up|to|from|with|in|on|the (?:course|race|track))\b)|"
                  r"(?:did|do|doing) (?:the |some |a bit of )?(?:\w+ ){0,2}?(?:volunteering|timing(?! for how| how)|marshalling|refereeing|umpiring|dishes|fundraising|coaching)\b|"
                  r"(?:washed(?: up)?|dried) the dishes\b|(?:had to |to )?(?:help )?cleaned? up (?:the|after)\b|read (?:out )?the notices\b|"
                  r"(?:showed|showing) (?:him|her|them|[A-Z]\w+|(?:the|some|a) [\w ]{2,20}?) around\b|led (?:him|her|them|[A-Z]\w+|everyone|the others|the group) (?:back|down|up|out|through|along|home)\b|"
                  r"(?:defended|stood up for|stuck up for) (?!my(?:self)?\b|our(?:selves)?\b)\w+|(?:represented|representing) (?:the|our|my) [^.,;!?\n]{2,60}?\b(?:clubs?|school|team|class|group|company)\b|"
                  r"(?:gave|giving) (?:the |them |him |her )[^.;!?\n]{0,50}?\b(?:instructions|advice|activities|directions|feedback|encouragement)\b(?! (?:from|by)\b)|(?:gave|giving) (?:away )?my [^.;!?\n]{2,40}? to (?:the |a |some |him|her|them|[A-Z])|"
                  r"with me (?:\w+ly )?(?:checking|fixing|cleaning|leading|teaching|showing|helping|building|making|cooking|running|organi[sz]ing) [^.;!?\n]{2,}|"
                  r"(?:going|went|came|come) back to help\b|carried (?:him|her|the coffin|the casket)\b|scan(?:ned|ning)? (?:the |their |peoples? )?(?:[\w ]{1,20} )?tickets\b|(?:made|filmed|recorded|edited) [^.,;!?\n]{2,40}? for (?:the |a )(?:[A-Z][\w ]{2,40}|channel|club|group)|"
                  r"(?:showed|showing) (?!(?:me|us|up|off|that|how|it|a|an)\b)(?:him|her|them|[A-Z]\w+|people|everyone|riders?) (?:to|the|how|where)\b|guid(?:ed|ing) (?!(?:me|us|by)\b)\w+(?= )|"
                  r"look(?:ed|ing) after (?!my(?:self)?\b|our(?:selves)?\b|me\b|us\b)\w+|(?:carried|carry) (?:his|her|their|\w+['’]s) (?:pack|bag|bike|gear|things|stuff)\b|"
                  r"(?:did|do|doing) (?:\w+ ){0,3}?(?:jobs|chores|housework|home duties|duties)\b(?! (?:interview|application))|worked (?:a lot |hard )?on (?:mum|dad|grandma|grandad|nana)['’]?s? \w+|"
                  r"(?:moved|moving|stacked|stacking|chopped|chopping|unloaded|worked with) (?:\w+ ){0,3}?(?:wood|firewood)\b|clear(?:ed|ing) [^.,;!?\n]{2,30}? off (?:the|a) (?:track|trail|path|road)\b|"
                  r"(?:gave|said|did|read) (?:my|our|a) (?:\w+ ){0,2}?speech to\b|gave (?:mum|dad|grandma|grandad|nana) (?:a|an|some|his|her|the) \w+|(?:leading|running) the (?:\w+ ){1,4}(?:base|stall|activity|group|station)\b|"
                  r"help(?:ed|ing) out\b|set up (?:the|our) tents?\b|timed the \w+)", re.I)
PLAN = re.compile(r"\b(?:will|would|should|might|may|could|want(?:ed)? to|going to|hop(?:e|ed|ing) to|plan\w*(?: to| on)?|meant to|supposed to|asked if|if (?:I|we)|need(?:ed)? to|not|never|didn['’]?t|couldn['’]?t|wish\w*)\b[^,;]{0,40}$|\b[Ii]f (?:I|we) [^.!?\n]{0,140}$", re.I)
SUBJECT = re.compile(r"(?:^|[,;:(]|\b(?:I|[Ww]e|[Mm]e|and|then|also|plus|but|where|which I|[Uu]s)\b)[\s\"“•*–—-]*(?:(?:also|then|even|just|\w+ly|all|had|have|both|again|later|did|today|yesterday|afterwards)\s+)*$")
AT_WORK = re.compile(r"\b(?:(?<!hard )at (?:my )?work|at my job|on (?:my )?shift|during (?:my|the) shift)\b", re.I)
WORK_ACT = re.compile(r"\bI\s+(?:also |then |finally )?((?!(?:was|had|felt|liked|got|arrived|stayed|wanted|needed|decided|talked|looked|walked|used|ended|started to feel|enjoyed|loved|hated|asked|missed|finished (?:at|work))\b)(?:[a-z]+ed|made|built|ran|led|wrote|drew|set|took|did|put|taught)\b)", re.I)
STOP = re.compile(r"[.,;:!?\n()/]|\s[-–—]\s|\s(?:because|but|which|while|when|as|before|after|then|who|where|until|since|although|though|if|and (?:then|relax\w*|stayed|I|we|he|she|they|got|went|had|was))\b", re.I)
TITLED = re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Dr)\.? [A-Z][\w'’-]+(?:['’]s)?")
FAMILY = {"mum", "dad", "mom", "grandma", "grandad", "nana"}


def no_names(said):
    """Friends' names are never picked out: "helped Sam and Alex pack up" is shown as "helped friends pack up"."""
    said = TITLED.sub("someone", said)
    said = re.sub(r"^((?:[Hh]elped|[Aa]ssisted|[Tt]aught|[Cc]oached|[Tt]utored)(?: out)?) ((?!(?:Mum|Dad|Mom|Nana|Grandma|Grandad)\b)[A-Z][a-z]+)((?:,? and [A-Z][a-z]+)?)(?! [A-Z])", lambda m: m[1] + (" friends" if m[3] else " a friend"), said)
    person = lambda w: w[:1].isupper() and dm.fold(w) not in FAMILY and (dm.fold(w) in dm.people() or dm.fold(re.sub("s$", "", w)) in dm.people())
    out = []
    for w in said.split():
        core = w.strip(",'’\"")
        if person(re.sub(r"['’]s$", "", core)):
            w = "a friend's" if re.search(r"['’]s$", core) else "a friend"
        out.append(w)
    said = " ".join(out)
    said = re.sub(r"a friend(?:,? (?:and )?a friend)+", "friends", said)
    return re.sub(r"\ba friend [A-Z][a-z]+\b", "a friend", said)


def phrase(text, start, least=0):
    """What was done, as a short name, and where it ends."""
    end = min(len(text), start + 120)
    for m in STOP.finditer(text, start + max(1, least)):
        if m.start() < end:
            end = m.start()
        break
    words = list(re.finditer(r"\S+", text[start:end]))
    if len(words) > 14:
        end = start + words[13].end()
    said = re.sub(r"\s+(?:to|the|a|an|and|of|with|for|at|in|on|by|or|from)$", "", re.sub(r"\s+", " ", text[start:end]).strip(), flags=re.I)
    said = no_names(re.sub(r"^(?:going|went|came|come|stayed|offered|had|got|tried|signed up|managed)(?: back| over| behind| in)? to help", "helped", said, flags=re.I))
    return said[:1].upper() + said[1:], end


def find(text):
    """[(name, start, end)]: things the writing says you did for somebody, or at your work."""
    out, taken = {}, []
    for m in ACTS.finditer(text):
        _, a, b = story.sentence(text, m.start())
        before = text[a:m.start()]
        if not SUBJECT.search(before) or PLAN.search(before) or story.someone_else(text, m.start()) or any(s <= m.start() < e for s, e in taken):
            continue
        name, end = phrase(text, m.start(), m.end() - m.start())
        if len(name.split()) < 2 and name.lower() != "volunteered":
            continue
        taken.append((m.start(), end))
        out.setdefault(name, (m.start(), end))
    for m in ALSO.finditer(text):
        _, a, b = story.sentence(text, m.start())
        before = text[a:m.start()]
        mine = SUBJECT.search(before) or re.search(r"\b(?:I|[Ww]e|[Mm]e)\b[^.!?\n]{0,80}$", before) or not re.search(r"\w", before)
        if not mine or PLAN.search(before) or story.someone_else(text, m.start()) or any(s <= m.start() < e or m.start() <= s < m.end() for s, e in taken):
            continue
        name, end = phrase(text, m.start(), m.end() - m.start())
        name = re.sub(r"^(?:was|were|with me|had to|to|do|doing) ", "", name, flags=re.I)
        taken.append((m.start(), end))
        out.setdefault(name[:1].upper() + name[1:], (m.start(), end))
    for a, b in story.sentences(text):
        if AT_WORK.search(text[a:b]):
            for m in WORK_ACT.finditer(text, a, b):
                if PLAN.search(text[a:m.start()]) or any(s <= m.start(1) < e for s, e in taken):
                    continue
                name, end = phrase(text, m.start(1), len(m[1]))
                if len(name.split()) > 1:
                    taken.append((m.start(1), end))
                    out.setdefault(name, (m.start(1), end))
    return [(n, *v) for n, v in out.items()]


# ---------- in a profile or CV ----------
MARK = "Read from a profile data file"
_M = r"(?:(?:jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)[a-z]*\.?,? ?)?(?:19|20)\d\d|(?:0?[1-9]|1[0-2])/(?:19|20)\d\d"
RANGE = re.compile(rf"(?<![\w/])({_M})\s*(?:[-–—~]+|\bto\b)\s*({_M}|present|current|now|today|ongoing)(?![\w/])", re.I)
LONG = re.compile(r"\b(?:(\d{1,2})\+? ?(?:yrs?|years?))?\s*(?:(\d{1,2}) ?(?:mos?|mths?|months?))?(?![\w])", re.I)
TYPE = r"(?:full[- ]time|part[- ]time|self[- ]employed|freelance|contract|internship|apprenticeship|seasonal|casual|permanent|temporary)"
HEADS = {
    "work": "experience|work experience|professional experience|relevant experience|other experience|employment|employment history|work history|career|career history|experience and employment",
    "volunteer": "volunteering|volunteer experience|volunteer work|voluntary work|volunteering experience|community involvement|community service|leadership and volunteering|volunteering and leadership",
    "study": "education|education and training|qualifications|academic background|education and qualifications",
    "skills": "skills|top skills|key skills|technical skills|skills and abilities|skills & endorsements",
    "end": "summary|about|about me|contact|contact details|languages|certifications|licenses & certifications|licences & certifications|licenses and certifications|honors-awards|honors & awards|honours & awards|"
           "awards|projects|publications|courses|recommendations|interests|activity|organizations|organisations|references|referees|featured|people you may know|more profiles for you|people also viewed|"
           "explore premium profiles|you might like|resources|analytics|suggested for you|hobbies|hobbies and interests|patents|test scores|causes|profile|personal profile|objective|pages for you"}
HEAD = {re.sub(r"\W+", " ", h).strip(): k for k, hs in HEADS.items() for h in hs.split("|")}
NOISE = re.compile(r"^(?:page \d+ of \d+|show (?:all|more|less)\b.*|(?:…|\.{3})?\s*see (?:more|less)|.{1,60} logo|\+ ?\d+ skills?|helped me get this job|\d+ endorsements?|endorsed by .*|\W*|(?:\d{1,2}:\d\d|\d{1,3} ?%)(?: ?[ap]m)?)$", re.I)
BULLET = re.compile(r"^\s*(?:[•·▪●◦*‣»]|[-–—](?=\s))\s*")
SKILLS = re.compile(r"^\W{0,3}skills\s*[:：]\s*(.+)$", re.I)
ORG = re.compile(r"\b(?:ltd|limited|inc|llc|pty|university|college|school|institute|polytechnic|council|company|co|group|services|systems|automation|solutions|engineering|hospital|trust|club|society|association|ministry|department|"
                 r"foundation|centre|center|church|electric|industries|technologies|consulting|consultants|restaurant|cafe|store|supermarket|bakery|farms?|scouts?|rotary|kitchen|museum|observatory|bank|studio)\b", re.I)
SCHOOL = re.compile(r"\b(?:university|college|school|institute|polytechnic|academy|kura|wānanga|wananga|tafe|ara)\b", re.I)
ROLE = re.compile(r"\b(?:engineer|technician|assistant|manager|intern|internship|tutor|teacher|driver|worker|labourer|operator|developer|analyst|designer|officer|volunteer|member|president|secretary|treasurer|chair\w*|leader|captain|"
                  r"supervisor|coordinator|co-ordinator|consultant|director|cleaner|chef|cook|waiter|waitress|barista|cashier|electrician|mechanic|scientist|researcher|programmer|apprentice|trainee|graduate|hand|coach|instructor|"
                  r"representative|administrator|crew|staff|attendant|packer|picker|founder|owner|head|lead|ambassador|mentor|demonstrator|marshal|scanner)\b", re.I)
COUNTRY = re.compile(r"\b(?:new zealand|nz|aotearoa|australia|united kingdom|uk|united states|usa|canada|ireland|singapore|germany|france|india|china|japan)\b", re.I)
SITE = re.compile(r"\s*[·•|.,-]?\s*\(?\b(?:on-?site|hybrid|remote)\b\)?\s*$", re.I)
LATER = {"present", "current", "now", "today", "ongoing"}
MONTH = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def month(said):
    """'Mar 2022', '3/2022' and '2022-03-14' become 2022-03. A year alone stays a year. None where there is no date."""
    said = str(said or "").strip()
    m = re.fullmatch(r"((?:19|20)\d\d)(?:-(0[1-9]|1[0-2])(?:-\d\d)?)?", said)
    if m:
        return m[1] + (f"-{m[2]}" if m[2] else "")
    m = re.fullmatch(r"(0?[1-9]|1[0-2])/((?:19|20)\d\d)", said)
    if m:
        return f"{m[2]}-{int(m[1]):02}"
    m = re.fullmatch(r"(?:\d{1,2}(?:st|nd|rd|th)? )?([A-Za-z]{3,9})\.?,? ?(?:\d{1,2},? )?((?:19|20)\d\d)", said)
    if m and m[1][:3].lower() in dm.MONTHS:
        return f"{m[2]}-{dm.MONTHS[m[1][:3].lower()]:02}"
    return None


def first_day(when):
    """The first day of a month or year, for putting it in order."""
    return when and (when + "-01-01"[:0 if len(when) > 7 else 3 if len(when) == 7 else 6])


def _span(line, m):
    """How many months a line says its dates come to, such as (1 year 9 months)."""
    n = LONG.match(line[m.end():].lstrip(" ·•.(|–—-"))
    return int(n[1] or 0) * 12 + int(n[2] or 0) if n and (n[1] or n[2]) else 0


def _count(when, end=False):
    y, _, m = when.partition("-")
    return int(y) * 12 + (int(m[:2]) - 1 if m else 11 if end else 0)


def _months(line):
    """'2 years 5 months' as 29, when that is all there is on the line apart from the kind of work."""
    rest = re.sub(rf"\b{TYPE}\b", "", line, flags=re.I).strip(" ·•|.,-()")
    m = LONG.fullmatch(rest) if rest else None
    return (int(m[1] or 0) * 12 + int(m[2] or 0)) if m and (m[1] or m[2]) else 0


def _head(line):
    return HEAD.get(re.sub(r"\W+", " ", line).strip().lower()) if len(line) < 45 else None


@functools.lru_cache(maxsize=4000)
def is_profile(text):
    """Is this a LinkedIn profile, a CV, or part of one?"""
    if text.startswith(MARK):
        return True
    ranges = list(RANGE.finditer(text))
    if not ranges:
        return False
    timed = sum(bool(LONG.match(text[m.end():m.end() + 30].lstrip(" ·•.(|-—")) and re.match(r"[\s·•.(|—-]*\d{1,2} ?(?:yr|year|mo)", text[m.end():m.end() + 30], re.I)) for m in ranges)
    heads = {_head(line) for line in text.splitlines()} & {"work", "study", "volunteer"}
    return bool(heads or timed > 1 or timed and re.search(rf"\b{TYPE}\b", text, re.I))


def _lines(text):
    """[(line, start)] without repeats and page furniture. A saved LinkedIn page has everything twice, once for screen readers."""
    out, at = [], 0
    for raw in text.split("\n"):
        line = raw.strip()
        start = at + (raw.find(line) if line else 0)
        at += len(raw) + 1
        half = len(line) // 2
        if half > 3 and line[:half].strip() == line[-half:].strip():
            line = line[:half].strip()
        if NOISE.match(line) or out and out[-1][0] == line:
            continue
        out.append((line, start))
    return out


def _short(said):
    said = re.sub(r"\s+", " ", BULLET.sub("", said)).strip(" .;,")
    if len(said) > 110:
        cut = max(said.rfind(c, 40, 110) for c in (". ", "; ", ", "))
        said = said[:cut] if cut > 0 else said[:110].rsplit(" ", 1)[0] + "…"
    said = re.sub(r"^(?:I|We) (?:have |also |was |am )?(?=[a-z])", "", said)
    return no_names(said[:1].upper() + said[1:])


def _did(rows):
    """The lines under a job as separate things done. A line that runs on from the one before is joined to it."""
    pieces = []
    for line, start in rows:
        fresh = BULLET.match(line) or not pieces or re.search(r"[.;:!?]$", pieces[-1][0]) or line[:1].isupper() and len(pieces[-1][0]) < 40 and not any(BULLET.match(x) for x, _ in rows)
        if fresh:
            pieces.append([line, start, start + len(line)])
        else:
            pieces[-1][0] += " " + line
            pieces[-1][2] = start + len(line)
    out = []
    for said, start, end in pieces:
        for part in re.split(r"(?<=[a-z)][.!?])\s+(?=[A-Z])", said):
            name = _short(part)
            if len(name.split()) > 1 and not name.endswith(":"):
                at = start if part == said else max(start, start + said.find(part[:25]))
                out.append((name, at, end if part == said else min(end, at + len(part))))
    return out[:15]


def _skill_list(said, start):
    out = []
    for m in re.finditer(r"[^·•|,;]+", re.sub(r"\s*(?:,|and)?\s*\+ ?\d+ (?:more )?skills?.*$", "", said)):
        name = m[0].strip(" .")
        if 1 < len(name) <= 45 and not re.match(r"(?:and )?\+?\d+ (?:more )?skills?", name, re.I):
            out.append((re.sub(r"^and ", "", name), start + m.start() + m[0].find(name[0]), start + m.start() + m[0].find(name[0]) + len(name)))
    return out


@functools.lru_cache(maxsize=200)
def parse(text):
    """{'jobs': [...], 'skills': [...]} from the text of a profile. Each date range marks one job, so the lines around it say the rest."""
    rows, section, jobs, skills, listed = _lines(text), None, [], [], 0
    heads = {_head(line) for line, _ in rows}
    ranged = [i for i, (line, _) in enumerate(rows) if RANGE.search(line)]
    if ranged and not heads & {"work", "study", "volunteer"}:
        section = "work"  # a picture that starts part way down the list
    marks, last = [], -1  # (row of the dates, section, first row after the job before or the heading)
    for i, (line, start) in enumerate(rows):
        kind = _head(line)
        if kind:
            section, last, listed = kind, i, 0
            top = re.search(r"top", line, re.I)
            marks.append((i, "stop", i))
        elif section == "skills":
            listed += 1
            if (not top or listed <= 3) and len(line) <= (400 if re.search(r"[·•|,;]", line) else 45) and not re.search(r"\bat\b|endorse|experiences? ", line):
                skills += _skill_list(BULLET.sub("", line), start + len(line) - len(BULLET.sub("", line)))
        elif section in ("work", "study", "volunteer") and RANGE.search(line):
            marks.append((i, section, last))
            last = i
    group = None  # an organisation with several roles: (name, months in all, first month, last month)
    for n, (i, kind, floor) in enumerate(marks):
        if kind == "stop":
            group = None
            continue
        line, start = rows[i]
        m = RANGE.search(line)
        since, until = month(m[1]), None if m[2].lower() in LATER else month(m[2])
        ends = _count(until, True) if until else _count(since) + _span(line, m) - 1 if since and _span(line, m) else _now()
        beside = BULLET.sub("", line[:m.start()]).strip(" ·•|,–—-(:")
        after = line[m.end():].strip()
        if not beside and not _span(line, m) and (ORG.search(after) or ROLE.search(after)):  # "2019 - 2023 Tutor, University of Canterbury"
            beside, after = after.strip(" ·•|,–—-"), ""
            line = line[:m.end()]
            rows[i] = (line, start)
        above, k = [], i - 1
        while k > floor and len(above) < 4:
            above.append(k)
            k -= 1
        titles = [k for k in above if len(rows[k][0]) <= 100 and not BULLET.match(rows[k][0]) and not SKILLS.match(rows[k][0])]
        types = [k for k in titles[:2] if re.fullmatch(rf"{TYPE}", rows[k][0].strip(" ·•"), re.I)]
        titles = [k for k in titles if k not in types]
        total = next(((k, _months(rows[k][0])) for k in titles[:3] if _months(rows[k][0])), None)
        clean = lambda s: re.sub(rf"\s*[·•|,.-]\s*{TYPE}\b.*$", "", s, flags=re.I).strip(" ·•|,–—-")
        name = role = ""
        top = i
        pdf, web = bool(re.match(r"\(", after)), bool(re.match(r"[·•.—-]?\s*\d{1,2} ?(?:yr|year|mo)", after, re.I))
        if total:  # the name of the organisation, its total time, maybe its town, then the first role
            over = [k for k in titles if k > total[0]]
            named = next((k for k in titles if k < total[0]), None)
            name = clean(rows[named][0]) if named is not None else ""
            role = clean(rows[over[0]][0]) if over else ""
            top = named if named is not None else total[0]
            group = [name, total[1], _count(since) if since else _now(), ends]
        elif group and since and max(group[3], ends) - min(group[2], _count(since)) + 1 <= group[1] + 2:
            name, role = group[0], clean(beside or (rows[titles[0]][0] if titles else ""))
            top = titles[0] if titles and not beside else i
            group[2:] = min(group[2], _count(since)), max(group[3], ends)
        else:
            group = None
            near = titles[0] if titles and titles[0] == i - 1 - len(types) else titles[0] if titles else None
            second = next((k for k in titles[1:2]), None)
            one, two = (clean(rows[near][0]) if near is not None else ""), (clean(rows[second][0]) if second is not None else "")
            if beside and kind == "study":  # "University of Canterbury, BE(Hons), 2019 - 2023", or the degree with the school above or below it
                halves = re.split(r"\s*[|–—·•]\s*|\s+-\s+|,\s+", beside)
                school = next((h for h in halves if SCHOOL.search(h)), None)
                under = rows[i + 1][0] if i + 1 < len(rows) and len(rows[i + 1][0]) <= 80 and not _head(rows[i + 1][0]) else ""
                if school:
                    name, role = school, ", ".join(h for h in halves if h != school)
                elif near is not None and (SCHOOL.search(one) or not SCHOOL.search(under)):
                    name, role, top = one, beside, near
                else:
                    name, role = clean(under), beside
            elif beside:  # "Tutor, University of Canterbury, Feb 2021 - Nov 2022", or only half of it with the rest beside it
                halves = re.split(r"\s+(?:at|@)\s+|\s*[|–—·•]\s*|\s+-\s+|,\s+", beside, maxsplit=1)
                below = rows[i + 1][0] if i + 1 < len(rows) and not BULLET.match(rows[i + 1][0]) and len(rows[i + 1][0]) <= 60 and not _head(rows[i + 1][0]) else ""
                if len(halves) == 2 and (ORG.search(beside) or ROLE.search(beside)) and not (below and ORG.search(below) and not ORG.search(beside)):
                    role, name = halves
                elif near is not None and near == i - 1 and i - 1 > floor and (ORG.search(one) or ROLE.search(one)) and not re.search(r"\.$", rows[near][0]) and not (below and (ORG.search(below) or ROLE.search(below))):
                    role, name, top = beside, one, near
                else:
                    role, name = beside, clean(below)
                    if below:
                        rows[i + 1] = ("", rows[i + 1][1])
                if ROLE.search(name) and not ROLE.search(role) or ORG.search(role) and not ORG.search(name):
                    role, name = name, role
            else:
                typed = second is not None and re.search(rf"\b{TYPE}\b", rows[second][0], re.I)
                swap = pdf or typed if pdf or web or typed else kind == "study" and ORG.search(two) and not ORG.search(one) or ORG.search(two) and not ORG.search(one) or ROLE.search(one) and not ROLE.search(two)
                if kind == "study":
                    swap = bool(SCHOOL.search(two)) or not SCHOOL.search(one)
                role, name = (one, two) if swap else (two, one)
                if kind == "study" and not (ORG.search(one) or ORG.search(two)) and not two:
                    role, name = "", one
                top = second if second is not None else near if near is not None else i
            if not name:
                role, name = "", role
        if not name or len(name) > 100 or not since:
            continue
        jobs.append({"name": name, "role": role, "kind": kind, "since": since, "until": until, "now": m[2].lower() in LATER, "where": "", "top": top, "row": i,
                     "start": rows[top][1], "end": 0, "did": [], "skills": []})
    for j in jobs:
        if j["kind"] == "work" and re.search(r"\bvolunteer", j["role"], re.I):
            j["kind"] = "volunteer"
    # What lies between one job's dates and the next job's name was done in the first.
    stops = sorted([(j["top"], None) for j in jobs] + [(i, None) for i, kind, _ in marks if kind == "stop"] + [(len(rows), None)])
    for j in jobs:
        stop = next(k for k, _ in stops if k > j["row"])
        under = [(line, start) for line, start in rows[j["row"] + 1:stop] if line]
        j["end"] = under[-1][1] + len(under[-1][0]) if under else rows[j["row"]][1] + len(rows[j["row"]][0])
        rest = RANGE.split(rows[j["row"]][0])[-1].strip(" ·•|,")
        if "," in rest and not re.match(r"\(?\d", rest):
            j["where"] = rest
        if under and not j["where"]:
            line = under[0][0]
            site = SITE.search(line)
            if len(line) <= 80 and not BULLET.match(line) and not SKILLS.match(line) and not line.endswith(".") and (site or COUNTRY.search(line) or re.fullmatch(r"[A-ZĀĒĪŌŪ][\w'’-]+(?: [A-ZĀĒĪŌŪ][\w'’-]+){0,3}(?:, [A-ZĀĒĪŌŪ][\w'’ -]+){0,2}", line)
                                                                                                                 and (("," in line) or len(line.split()) < 3)):
                j["where"] = SITE.sub("", line).strip(" ·•") or "Remote"
                under = under[1:]
        keep = []
        for line, start in under:
            said = SKILLS.match(line)
            if said:
                j["skills"] += _skill_list(said[1], start + said.start(1))
            elif not _months(line) and not re.fullmatch(TYPE, line.strip(" ·•"), re.I):
                keep.append((line, start))
        j["did"] = [] if j["kind"] == "study" else _did(keep)
    for j in jobs:  # several roles at one place, with the town written once
        j["where"] = j["where"] or next((o["where"] for o in jobs if o["name"] == j["name"] and o["where"] not in ("", "Remote")), "")
    return {"jobs": jobs, "skills": skills}


def _now():
    today = dt.date.today()
    return today.year * 12 + today.month - 1


# ---------- lists from a LinkedIn data download ----------
def from_table(rows, filename=""):
    """The rows of Positions.csv, Education.csv, Volunteering.csv or Skills.csv as the text of a profile, or None for any other list."""
    if not rows:
        return None
    at = next((i for i, r in enumerate(rows[:6]) if sum(bool(c.strip()) for c in r) and any(re.search(r"\b(?:name|title|company|school|role)\b", c, re.I) for c in r)), 0)
    cols = {re.sub(r"\W+", " ", c).strip().lower(): i for i, c in enumerate(rows[at])}
    if {"first name", "last name"} <= set(cols) and ("connected on" in cols or "company" in cols) or "conversation id" in cols or {"from", "to", "direction"} <= set(cols):
        raise ValueError("It lists other people and what they wrote to you, so it was left out")
    col = lambda *names: next((cols[n] for n in names if n in cols), None)
    get = lambda r, i: re.sub(r"[ \t]+", " ", r[i]).strip() if i is not None and i < len(r) else ""
    org, role = col("company name", "company", "organization", "organisation", "organization name", "employer", "school name", "school"), col("title", "role", "position", "job title", "degree name", "degree")
    since, until = col("started on", "start date", "started", "start", "from"), col("finished on", "end date", "finished", "ended", "end", "to")
    if org is not None and since is not None:
        kind = "Education" if {"school name", "school"} & set(cols) else "Volunteering" if "cause" in cols or re.search("volunteer", filename, re.I) else "Experience"
        where, about, out = col("location", "place", "city"), col("description", "notes", "details"), [MARK, kind]
        for r in rows[at + 1:]:
            began, ended = month(get(r, since)), month(get(r, until))
            if get(r, org) and began:
                say = lambda d: f"{MONTH[int(d[5:7]) - 1]} {d[:4]}" if len(d) > 4 else d
                told = [x.strip() for x in re.split(r"\n+|\s{2,}|(?<=[.;])\s+(?=[A-Z•-])", r[about] if about is not None and about < len(r) else "") if x.strip()]
                out += [get(r, role) or "Student" if kind == "Education" else get(r, role) or "Worked", get(r, org), f"{say(began)} - {say(ended) if ended else 'Present'} · 1 yr"]
                out += ([get(r, where) + " · On-site"] if get(r, where) else []) + ["• " + BULLET.sub("", x) for x in told]
        return "\n".join(out) if len(out) > 2 else None
    if re.match(r"skills?\b", filename, re.I) and len(cols) == 1 and "name" in cols:
        return "\n".join([MARK, "Skills"] + [r[0].strip() for r in rows[at + 1:] if r and r[0].strip()])
    return None


# ---------- workplaces ----------
KINDS = ("work", "volunteer", "study")
STARTED = re.compile(r"\b(?P<v>(?:[Ss]tarted|[Bb]egan|[Ff]irst day)(?: of)? (?:(?:work(?:ing)?|my (?:new )?(?:job|internship|placement|role))(?: \w+)? (?:at|with|for)|(?:at|as) my new job at)|[Mm]y (?:new |old |summer |part[- ]time )?(?:job|internship|placement|work) (?:is |was )?(?:at|with)|"
                     r"(?:I|[Ww]e) (?:now |then |still |also |have |had |used to )?(?:work(?:ed)?|volunteer(?:ed)?|intern(?:ed)?)(?: part[- ]time| full[- ]time)? (?:at|for)|(?:[Vv]olunteering|[Ii]nternship) (?:at|for|with))\s+(?:the\s+)?"
                     r"(?P<name>[A-ZĀĒĪŌŪ][\w&'’-]*(?:\s+(?:of\s+|and\s+|&\s+)?[A-ZĀĒĪŌŪ][\w&'’-]*){0,5})")


def pages_of(db):
    """{doc: (whole text, [(where it starts, entry)])} of the documents that are profiles."""
    docs = {}
    for r in db.execute("""SELECT e.id, e.text, ifnull(p.source,'page '||p.id) doc FROM entries e JOIN pages p ON p.id=e.page_id
                           WHERE p.kind IN ('page','text') AND e.text!='' ORDER BY p.id, e.id"""):
        docs.setdefault(r["doc"], []).append(r)
    out = {}
    for doc, rows in docs.items():
        if not any(is_profile(r["text"]) for r in rows):
            continue
        text, at = "", []
        for r in rows:
            at.append((len(text), r["id"]))
            text += r["text"] + "\n"
        out[doc] = (text, at)
    return out


def profiles(db):
    return set(pages_of(db))


def _spot(db, name, where, near=()):
    """(name of the place, lat, lon, why) for a workplace: itself if the lists have it, otherwise the town the profile gives."""
    town = None
    where = re.sub(r"\b(?:Greater|Metropolitan|Region|District|Area|City of)\b", "", where or "").strip()
    parts = [p.strip() for p in where.split(",") if p.strip()]
    abroad = parts and COUNTRY.search(parts[-1]) and not re.search(r"zealand|\bnz\b|aotearoa|australia", parts[-1], re.I)
    if parts and not abroad:
        nz, au = re.search(r"zealand|\bnz\b|aotearoa", where, re.I), re.search(r"australia", where, re.I)
        for i, part in enumerate(parts):
            if COUNTRY.fullmatch(part):
                break
            options = [dict(r) for r in db.execute("SELECT p.name, p.kind, p.region, p.lat, p.lon FROM names n JOIN places p ON p.id=n.place_id WHERE n.key=? AND (p.kind IN ('City','Town','Suburb','Locality','Village') OR p.kind LIKE 'Your%')", (dm.make_key(part),))]
            options = [o for o in options if not (nz and not dm.at_home(o) or au and dm.at_home(o))]
            wide = next((o for p in parts[i + 1:] for o in [dm.place_named(db, p)] if o and o["kind"] in ("City", "Town")), None)
            if options:
                town = min(options, key=lambda o: dm.km(o, wide)) if wide else max(options, key=lambda o: (dm.rank(o), dm.support(o, near)))
                town = dict(town, name=town["name"].split(" / ")[0])
                break
    itself = dm.place_named(db, name, [dict(town, days=0)] if town else near)
    if itself and abroad:
        itself = None
    if itself and dm.make_key(name) in {k for n in [itself["name"], *itself["name"].split(" / ")] for k in dm.aliases(n)} and (not town or dm.km(itself, town) < 60) and itself["kind"] not in ("Trail", "Street"):
        given = (itself["region"] or "") if itself["kind"].startswith(("Your", "Company")) else ""
        return itself["name"].split(" / ")[0], itself["lat"], itself["lon"], "Found on the place lists" + (f". {given}" if given else "")
    if town:
        return town["name"], town["lat"], town["lon"], f"In the middle of {town['name']}, because the lists do not have {name} itself. Move it to the right spot"
    return where or None, None, None, "Nothing says where this is. Place it on the map"


def key(name, role=""):
    name = re.sub(r"\b(?:ltd|limited|inc|llc|pty|the)\b\.?", "", dm.make_key(name)).strip()
    return re.sub(r"\s+", " ", name) + "|" + dm.make_key(role or "")


def find_jobs(db):
    """Work out the workplaces again. One you have added, changed or removed stays as you left it. Returns {doc: what its profile says}."""
    want, out = {}, {}

    def add(doc, name, role, kind, since, until, where, title, near=()):
        k = key(name, role)
        old = want.get(k)
        like = lambda a, b: a and b and (a.startswith(b) or b.startswith(a))
        if not old and since:  # the same job, with its title written another way on another document
            twin = next((o for o, j in want.items() if o.split("|")[0] == k.split("|")[0] and j["doc"] != doc and j["kind"] == kind and like(j["since"], since) and (j["until"] == until or like(j["until"], until))), None)
            if twin:
                k, old = twin, want[twin]
        if old:  # a second picture or list that names the same job fills in what was missing
            for part, new in (("since", since), ("until", until), ("where", where)):
                old[part] = old[part] or new
        else:
            same = next((o for o in want if o.split("|")[0] == k.split("|")[0] and (not role or not o.split("|")[1])), None) if not since or not role else None
            if same:
                return same
            want[k] = dict(name=name[:200], role=(role or "")[:200], kind=kind, since=since, until=until, where=where, doc=doc, title=title, near=near)
        return k
    every = shown(db)
    other = set() if every else not_diary(db)
    for doc, (text, at) in (pages_of(db) if every else {}).items():
        title = re.split(r"[\\/]", doc)[-1] if not re.fullmatch(r"page \d+", doc) else db.execute("SELECT title FROM pages WHERE id=?", (int(doc[5:]),)).fetchone()[0]
        said = parse(text)
        out[doc] = dict(said, at=at, title=title, text=text, jobs=[dict(j, key=add(doc, j["name"], j["role"], j["kind"], j["since"], j["until"], j["where"], title)) for j in said["jobs"]])
    for r in db.execute("SELECT r.line, p.title, ifnull(p.source,'page '||p.id) doc FROM roles r JOIN pages p ON p.id=r.page_id ORDER BY p.id, r.rowid"):
        part = [x.strip() for x in r["line"].split("|")] + [""] * 5  # Role: Secretary at Example Club | volunteer | 2020-03 | | Example Hall
        role, _, name = part[0].partition(" at ")
        if r["doc"] in other:
            continue
        add(r["doc"], name or role, role if name else "", part[1] if part[1] in KINDS else "work", month(part[2]), month(part[3]), "=" + part[4] if part[4] else "", r["title"])
    for r in db.execute("""SELECT e.id, e.date, e.week, e.text, p.title, ifnull(p.source,'page '||p.id) doc FROM entries e JOIN pages p ON p.id=e.page_id WHERE p.kind IN ('page','text')
            AND (e.text LIKE '%work%' OR e.text LIKE '%job%' OR e.text LIKE '%volunteer%' OR e.text LIKE '%intern%' OR e.text LIKE '%placement%') AND p.id NOT IN (SELECT page_id FROM roles) ORDER BY e.date IS NULL, e.date, e.id""").fetchall():
        if r["doc"] in out or r["doc"] in other:
            continue
        for m in STARTED.finditer(r["text"]):
            name = re.sub(r"['’]s$", "", m["name"]).strip()
            _, a, _ = story.sentence(r["text"], m.start())
            if dm.is_person(name) or dm.make_key(name) in dm.NOT_PLACES or PLAN.search(r["text"][a:m.start()] + " ") or story.someone_else(r["text"], m.start()):
                continue
            began = re.match(r"(?:started|began|first)", m["v"], re.I)
            day = story.day_at(story.days(r["text"], r["date"], r["week"]), m.start())[0] if began else None
            add(r["doc"], name, "", "volunteer" if "olunteer" in m["v"] else "work", day and day[:7], None, "", r["title"],
                [dict(lat=x["lat"], lon=x["lon"], days=0) for x in db.execute("SELECT lat, lon FROM mentions WHERE entry_id=? AND lat IS NOT NULL", (r["id"],))])
    have = {r["found"]: dict(r) for r in db.execute("SELECT * FROM jobs WHERE found IS NOT NULL")}
    numbers = {}
    for k, j in want.items():
        old = have.pop(k, None)
        if old and old["status"] != "found":
            numbers[k] = old["id"] if old["status"] != "removed" else None
            continue
        if j["where"].startswith("="):
            spot = dm.place_named(db, j["where"][1:])
            place = (spot["name"].split(" / ")[0], spot["lat"], spot["lon"], "") if spot else (j["where"][1:], None, None, "Place it on the map")
        else:
            place = _spot(db, j["name"], j["where"], j["near"])
        why = f"Read in {j['title']}" + (". " + place[3] if place[3] else "")
        row = (j["name"], j["role"], j["kind"], j["since"], j["until"], *place[:3], why, j["doc"])
        if old:
            db.execute("UPDATE jobs SET name=?, role=?, kind=?, since=?, until=?, place=?, lat=?, lon=?, why=?, doc=? WHERE id=?", (*row, old["id"]))
            numbers[k] = old["id"]
        else:
            numbers[k] = db.execute("INSERT INTO jobs(name,role,kind,since,until,place,lat,lon,why,doc,found,status) VALUES(?,?,?,?,?,?,?,?,?,?,?,'found')", (*row, k)).lastrowid
    for old in have.values():  # nothing says so any more
        if old["status"] == "found":
            db.execute("DELETE FROM jobs WHERE id=?", (old["id"],))
    for said in out.values():
        for j in said["jobs"]:
            j["id"] = numbers.get(j["key"])
    return out


def jobs(db):
    return [dict(r) for r in db.execute("SELECT * FROM jobs WHERE status!='removed' ORDER BY ifnull(since,'9999') DESC, id")]


def job_for(all_jobs, text, start, end, day, place=None):
    """The workplace a line of the diary is about: one it names, or your only job at the time when it says "at work"."""
    _, a, b = story.sentence(text, start)
    said = " " + dm.make_key(text[a:b]) + " "
    during = lambda j: not day or (not j["since"] or j["since"] <= day[:len(j["since"])]) and (not j["until"] or day[:len(j["until"])] <= j["until"])
    fit = [j for j in all_jobs if during(j)]
    named = [j for j in fit if place and dm.make_key(place) in (dm.make_key(j["name"]), dm.make_key(j["place"] or "") if "In the middle of" not in (j["why"] or "") else "") or f" {key(j['name']).split('|')[0]} " in said]
    if named:
        exact = [j for j in named if place and dm.make_key(place) == dm.make_key(j["name"])]
        return (exact or named)[0]
    paid = [j for j in fit if j["kind"] == "work" and j["since"]]
    return paid[0] if AT_WORK.search(text[a:b]) and len(paid) == 1 else None


# ---------- work comes from the diary alone ----------
def shown(db):
    """Is work from files other than diary pages shown too? On, because you put those files in yourself, until it is switched off."""
    r = db.execute("SELECT value FROM settings WHERE name='work'").fetchone()
    return not r or r[0] == "on"


def not_diary(db):
    """The documents that are not diary writing: photos, typed files, emails, web pages, and anything that is a profile or CV."""
    return {r[0] for r in db.execute("SELECT ifnull(source,'page '||id) FROM pages WHERE kind!='page'")} | profiles(db)


def without_work(db, entries, items, all_jobs):
    """Leaves out jobs, and what was done in them, that only another kind of document gives. Nothing is deleted."""
    other, mine = not_diary(db), profiles(db)
    ids = {j["id"] for j in all_jobs if j["doc"] in other}
    hidden = {}
    for e in entries:
        if e["doc"] in mine:
            hidden[e["page_id"]] = {dm.make_key(m["name"]) for m in e["mentions"]}
            e["mentions"] = []
    text = {e["id"]: e["text"] for e in entries}

    def leave(s):
        if s["doc"] in mine or s["job"] in ids:
            return True
        if s["doc"] not in other or s["entry_id"] not in text or s["start"] is None:
            return False
        return bool(s["job"] or s["kind"] == "gave" and AT_WORK.search(text[s["entry_id"]][slice(*story.sentence(text[s["entry_id"]], s["start"])[1:])]))
    return [s for s in items if not leave(s)], [j for j in all_jobs if j["id"] not in ids], hidden
