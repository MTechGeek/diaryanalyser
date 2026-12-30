"""Finds food and drink in the writing, and whether you say you had it. The words are in food.txt."""
import functools
import pathlib
import re

import story

LIST = pathlib.Path(__file__).resolve().with_name("food.txt")
EAT = re.compile(r"\b(?:ate|eaten|eating|eat|drank|drinking|sipped|devoured|had(?!\s+(?:to|been|a hernia)\b)|having|tried|enjoyed|shared|ordered|grabbed|got(?!\s+(?:to|back|home|into|up|out|there|here|a lift|ready|shown|told)\b)|"
                 r"(?:met|went|stopped|out|caught up|catch up)\b[^.]*?\bfor)\b", re.I)
MEAL = re.compile(r"\b(?:breakfast|lunch|dinner|brunch|supper|dessert|morning tea|afternoon tea|snack|meal|tea)\b", re.I)
NOT_HAD = re.compile(r"\b(?:no|not|n[o']t enough|didn['’]?t|did not|without|never|want(?:ed)?|wish|instead of|plan(?:ned)?|would have|couldn['’]?t|next time|will|going to(?!\s+(?:the\s+)?(?-i:[A-Z]))|to make|allerg\w+|sells?|selling)\b|n['’]t\b", re.I)

THEN_HAD = re.compile(r"\s+(?:that\s+)?(?:I|we)\s+(?:got|had|ordered|ate|drank|tried|shared|chose)\b", re.I)  # "the hot chocolate I got"
CRAZY = re.compile(r"\b(?:was|were|is|are|it['’]s|went|going|absolutely|totally|so|pretty)\s+$", re.I)  # "the queues were nuts"
SHOP = re.compile(r"(?:mc\s?donald['’]?s?|kfc|subway|pizza hut|domino['’]?s?|burger king|burger ?fuel|hells pizza|lone star|cobb and co)$", re.I)


@functools.lru_cache(maxsize=1)
def words():
    """(pattern for one or more food words side by side, {plain words}, {describing words}, {words with other meanings})"""
    plain, more, unsure = [], [], set()
    for line in LIST.read_text("utf-8-sig").splitlines() if LIST.exists() else ():
        line = line.partition("#")[0].strip()
        into = more if line.startswith("+") else plain
        for w in (x.strip().lower() for x in line.lstrip("+").split(",")):
            if w.endswith("?"):
                w = w[:-1]
                unsure.add(w)
            if w:
                into.append(w)
    if not plain:
        return None, set(), set(), set()
    one = "(?:" + "|".join(re.escape(w).replace(r"\ ", r"[\s-]+") for w in sorted({*plain, *more}, key=len, reverse=True)) + ")(?:es|s)?"
    return re.compile(rf"(?<![\w-])({one}(?:[ \t]+{one})*)(?![\w-])", re.I), set(plain), set(more), unsure


def _is(word, among):
    word = re.sub(r"[\s-]+", " ", word.lower())
    return any(w in among for w in (word, word[:-1] if word.endswith("s") else word, word[:-2] if word.endswith("es") else word))


@functools.lru_cache(maxsize=20000)
def find(text):
    """[(name, 'did' or 'mention', start, end)]"""
    pattern, plain, _, unsure = words()
    out, rows = [], story.sentences(text)
    if not pattern:
        return out
    for i, (a, b) in enumerate(rows):
        said = text[a:b]
        for m in pattern.finditer(said):
            parts = [m[1]] if _is(m[1], plain) else m[1].split()
            if not any(_is(p, plain) for p in parts):
                continue
            before, had = said[:m.start()], False
            if m[1].lower() == "nuts" and CRAZY.search(before):
                continue
            eat = [e for e in EAT.finditer(before) if not story.someone_else(text, a + e.start())]
            if eat or THEN_HAD.match(said[m.end():]):
                had = not NOT_HAD.search(before)
            elif not SHOP.match(m[1]) and MEAL.search(said) and not NOT_HAD.search(before):  # "Pasta for lunch"
                had = not EAT.search(before) and not story.someone_else(text, a + m.start())
            elif i and not before.strip(" -–—,") and MEAL.search(text[slice(*rows[i - 1])]):  # "I had early dinner. Chicken curry rice."
                prior = text[slice(*rows[i - 1])]
                e = EAT.search(prior)
                had = not NOT_HAD.search(prior) and not (e and story.someone_else(text, rows[i - 1][0] + e.start()))
            elif i and out and out[-1][1] == "did" and out[-1][2] >= a and not NOT_HAD.search(before):
                had = True
            if not had and (all(_is(p, unsure) or not _is(p, plain) for p in parts) or m[1][0].isupper() and before.strip()):
                continue
            name = re.sub(r"[\s-]+", " ", m[1]).lower()
            out.append((name[0].upper() + name[1:], "did" if had else "mention", a + m.start(1), a + m.end(1)))
    return out
