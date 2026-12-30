"""Opens documents, slides, spreadsheets, emails and map files using only what comes with Python.

Works the same on the PC, on the Pi and in the website. Nothing inside a file is ever run.
"""
import csv
import datetime as dt
import email
import email.policy
import email.utils
import html.parser
import io
import json
import pathlib
import re
import xml.etree.ElementTree as ET
import zipfile

PICTURES = {".jpg", ".jpeg", ".jfif", ".png", ".heic", ".heif", ".tif", ".tiff", ".bmp", ".gif", ".webp"}
PACKED = {".docx", ".docm", ".odt", ".pptx", ".pptm", ".odp", ".eml", ".mht", ".mhtml"}  # text, and maybe pictures too
SHEETS = {".csv", ".tsv", ".xlsx", ".xlsm", ".ods"}  # rows and columns
MAPS = {".kml", ".kmz", ".tcx"}
BIG = 200 * 1024 * 1024  # the most one part of a file may unpack to
ROWS = 20000


def plain(data):
    for code in ("utf-8-sig", "utf-16") if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",):
        try:
            return data.decode(code)
        except UnicodeDecodeError:
            pass
    return data.decode("cp1252", "replace")


class _Html(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.out, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        self.hidden += tag in ("script", "style", "title", "noscript", "svg", "template", "nav")
        if tag in ("p", "br", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "section", "article", "button", "dt", "dd"):
            self.out.append("\n")

    def handle_endtag(self, tag):
        self.hidden -= bool(self.hidden) and tag in ("script", "style", "title", "noscript", "svg", "template", "nav")

    def handle_data(self, data):
        if not self.hidden:
            self.out.append(re.sub(r"\s+", " ", data))


def web_page(text):
    parser = _Html()
    # LinkedIn writes each line twice, once on the screen and once for screen readers
    text = re.sub(r"""<span[^>]*\b(?:visually-hidden|sr-only)\b[^>]*>.*?</span>""", "", text, flags=re.S | re.I)
    text = re.sub(r"""<span[^>]*\baria-hidden=["']?true[^>]*>""", "<br><span>", text, flags=re.I)
    parser.feed(text)
    return re.sub(r"[ \t]*\n\s*", "\n", "".join(parser.out)).strip()


def _xml(data):
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ValueError("This file has parts a normal one does not have, so it was not read")
    root = ET.fromstring(data)
    for el in root.iter():
        if isinstance(el.tag, str):
            el.tag = el.tag.rsplit("}", 1)[-1]
        for name in [n for n in el.attrib if "}" in n]:
            el.attrib.setdefault(name.rsplit("}", 1)[-1], el.attrib[name])
    return root


def _part(z, name):
    if z.getinfo(name).file_size > BIG:
        raise ValueError("The file is too big to open")
    return z.read(name)


def _number(name):
    return [int(n) for n in re.findall(r"\d+", name)]


# ---------- documents and slides ----------
def _paragraphs(root):
    return "".join("\n" + "".join(el.itertext()) for el in root.iter() if el.tag in ("p", "h"))


def packed(path):
    """(text, [(name, picture)], date) of a Word document, slides, OpenDocument file or email."""
    path = pathlib.Path(path)
    kind = path.suffix.lower()
    if kind == ".eml":
        return _email(path.read_bytes())
    if kind in (".mht", ".mhtml"):  # a web page saved as one file
        page = next((p for p in email.message_from_bytes(path.read_bytes(), policy=email.policy.default).walk() if p.get_content_type() == "text/html"), None)
        if not page:
            raise ValueError("There is no web page in it")
        return web_page(page.get_content()).strip(), [], None
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if kind in (".docx", ".docm"):
            text = "".join({"p": "\n", "br": "\n", "tab": " ", "t": el.text or ""}.get(el.tag, "") for el in _xml(_part(z, "word/document.xml")).iter())
        elif kind in (".pptx", ".pptm"):
            slides = sorted((n for n in names if re.fullmatch(r"ppt/(slides|notesSlides)/\w+\.xml", n)), key=lambda n: (_number(n), "notes" in n))
            text = "\n".join("".join({"p": "\n", "br": "\n", "t": el.text or ""}.get(el.tag, "") for el in _xml(_part(z, n)).iter()) for n in slides)
        else:
            text = _paragraphs(_xml(_part(z, "content.xml")))
        pictures = [(n, _part(z, n)) for n in names if re.match(r"(word/media|ppt/media|Pictures)/", n) and pathlib.PurePath(n).suffix.lower() in PICTURES]
    return text.strip(), pictures, None


def _email(data):
    m = email.message_from_bytes(data, policy=email.policy.default)
    body = m.get_body(("plain", "html"))
    text = body.get_content() if body else ""
    if body and body.get_content_type() == "text/html":
        text = web_page(text)
    text = "\n".join(x for x in text.splitlines() if not x.lstrip().startswith(">"))  # what an earlier email said
    try:
        date = email.utils.parsedate_to_datetime(str(m["date"])).date().isoformat()
    except (TypeError, ValueError):
        date = None
    pictures = [(a.get_filename() or "picture." + a.get_content_subtype(), a.get_content()) for a in m.walk() if a.get_content_maintype() == "image"]
    return f"{m['subject'] or ''}\n{text}".strip(), [(n, p) for n, p in pictures if pathlib.PurePath(n).suffix.lower() in PICTURES], date


_RTF = re.compile(r"\\([a-z]{1,32})(-?\d{1,10})? ?|\\'([0-9a-f]{2})|\\([^a-z])|([{}])|[\r\n]+|(.)", re.I | re.S)
_UNSEEN = set("""fonttbl colortbl stylesheet info pict object header footer headerl headerr footerl footerr themedata datastore generator listtable
listoverridetable rsidtbl xmlnstbl latentstyles fldinst filetbl revtbl bkmkstart bkmkend nonshppict""".split())
_RTF_AS = {"par": "\n", "line": "\n", "row": "\n", "sect": "\n", "page": "\n", "tab": " ", "cell": " ", "emdash": "\u2014", "endash": "\u2013", "lquote": "\u2018",
           "rquote": "\u2019", "ldblquote": "\u201c", "rdblquote": "\u201d", "bullet": "\u2022"}
_LETTERS = {"186": "cp1257", "238": "cp1250", "161": "cp1253", "162": "cp1254", "204": "cp1251"}  # Word keeps a macron, as in Maori, as a letter from another alphabet


def rich_text(data):
    """The words of an .rtf file."""
    out, before, hidden, wide, skip, font, fonts = [], [], False, 1, 0, None, {}
    for word, number, code, sign, brace, letter in _RTF.findall(data.decode("cp1252", "replace")):
        if brace == "{":
            before.append((hidden, wide, font))
            skip = 0
        elif brace:
            hidden, wide, font = before.pop() if before else (False, 1, None)
            skip = 0
        elif sign:
            if sign == "*":
                hidden = True
            elif not hidden and sign in "{}\\~\n\r":
                out.append({"~": " ", "\n": "\n", "\r": "\n"}.get(sign, sign))
        elif word:
            skip = 0
            if word in _UNSEEN:
                hidden = True
            elif word == "f":
                font = number
            elif word == "fcharset":
                fonts[font] = _LETTERS.get(number, "cp1252")
            elif word == "uc":
                wide = int(number or 1)
            elif word == "u" and not hidden:
                out.append(chr(int(number) % 65536))
                skip = wide  # the plain letters after it are for programs that cannot show it
            elif not hidden:
                out.append(_RTF_AS.get(word, ""))
        elif skip and (code or letter):
            skip -= 1
        elif not hidden:
            out.append(bytes.fromhex(code).decode(fonts.get(font, "cp1252"), "replace") if code else letter)
    return "".join(out).encode("utf-16", "surrogatepass").decode("utf-16", "replace").strip()


# ---------- spreadsheets ----------
def rows(path):
    """[[cell, ...]] from every sheet. Dates come out as 2020-07-14."""
    path = pathlib.Path(path)
    kind = path.suffix.lower()
    if kind in (".csv", ".tsv"):
        return [r for r in csv.reader(io.StringIO(plain(path.read_bytes())), delimiter="\t" if kind == ".tsv" else ",")]
    with zipfile.ZipFile(path) as z:
        out = _ods(_xml(_part(z, "content.xml"))) if kind == ".ods" else _xlsx(z)
    return [r for r in out if any(c.strip() for c in r)]


def _ods(root):
    out = []
    for row in root.iter("table-row"):
        cells = []
        for c in row:
            if c.tag == "table-cell":
                value = (c.get("date-value") or "")[:10] or "\n".join("".join(p.itertext()) for p in c.iter("p"))
                cells += [value] * min(int(c.get("number-columns-repeated") or 1), 50)
        out.append(cells)
        if len(out) >= ROWS:
            break
    return out


def _xlsx(z):
    names, shared, dates = z.namelist(), [], set()
    if "xl/sharedStrings.xml" in names:
        shared = ["".join(t.text or "" for t in si.iter("t")) for si in _xml(_part(z, "xl/sharedStrings.xml")).iter("si")]
    if "xl/styles.xml" in names:
        styles = _xml(_part(z, "xl/styles.xml"))
        made = {f.get("numFmtId"): re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", f.get("formatCode") or "") for f in styles.iter("numFmt")}
        for group in styles.iter("cellXfs"):
            for i, x in enumerate(group):
                n = x.get("numFmtId") or "0"
                if 14 <= int(n) <= 17 or int(n) == 22 or re.search(r"[yd]", made.get(n, ""), re.I):
                    dates.add(str(i))
    start = dt.date(1899, 12, 30)
    if "xl/workbook.xml" in names and any(p.get("date1904") in ("1", "true") for p in _xml(_part(z, "xl/workbook.xml")).iter("workbookPr")):
        start = dt.date(1904, 1, 1)
    out = []
    for sheet in sorted((n for n in names if re.fullmatch(r"xl/worksheets/\w+\.xml", n)), key=_number):
        for row in _xml(_part(z, sheet)).iter("row"):
            cells = []
            for c in row.iter("c"):
                letters = re.match(r"[A-Z]+", c.get("r") or "")
                if letters:  # empty cells are left out of the file, so the columns are counted from their letters
                    at = 0
                    for x in letters[0]:
                        at = at * 26 + ord(x) - 64
                    cells += [""] * min(at - 1 - len(cells), 200)
                value, what = c.findtext("v") or "", c.get("t")
                try:
                    if what == "s":
                        value = shared[int(value)]
                    elif what == "inlineStr":
                        value = "".join(t.text or "" for t in c.iter("t"))
                    elif what in (None, "n") and value and c.get("s") in dates:
                        value = (start + dt.timedelta(days=int(float(value)))).isoformat()
                except (ValueError, IndexError, OverflowError):
                    pass
                cells.append(value)
            out.append(cells)
            if len(out) >= ROWS:
                return out
    return out


def as_csv(table):
    out = io.StringIO()
    csv.writer(out).writerows(table)
    return out.getvalue()


def as_text(table, is_date):
    """Each row as a line of writing. A row with a date starts with it, so the row belongs to that day."""
    out = []
    for row in table:
        cells = [re.sub(r"\s+", " ", c).strip() for c in row]
        at = next((i for i, c in enumerate(cells) if c and is_date(c)), None)
        if at:
            cells.insert(0, cells.pop(at))
        out.append(", ".join(c for c in cells if c))
    return "\n".join(x for x in out if x)


# ---------- maps and rides ----------
def map_file(path):
    """(text, '.geojson' or '.gpx'): Google Earth and Garmin files in the forms the map already reads."""
    path = pathlib.Path(path)
    kind = path.suffix.lower()
    if kind == ".kmz":
        with zipfile.ZipFile(path) as z:
            data = _part(z, next((n for n in z.namelist() if n.lower().endswith(".kml")), "doc.kml"))
    else:
        data = path.read_bytes()
    root = _xml(data.lstrip(b"\xef\xbb\xbf \r\n"))
    if kind == ".tcx":
        points = [(p.findtext("Position/LatitudeDegrees"), p.findtext("Position/LongitudeDegrees"), p.findtext("Time") or "") for p in root.iter("Trackpoint")]
        return _gpx([p for p in points if p[0] and p[1]], path.stem), ".gpx"
    ride = [(*c.text.split()[1::-1], w.text or "") for t in root.iter("Track") for c, w in zip(t.iter("coord"), t.iter("when")) if c.text and len(c.text.split()) > 1]
    if ride:
        return _gpx(ride, path.stem), ".gpx"
    features = []
    for mark in root.iter("Placemark"):
        for shape in mark.iter():
            if shape.tag in ("Point", "LineString", "LinearRing"):
                points = [[float(n) for n in p.split(",")[:2]] for p in (shape.findtext("coordinates") or "").split() if "," in p]
                if points:
                    features.append({"properties": {"name": (mark.findtext("name") or "").strip()},
                                     "geometry": {"type": "Point", "coordinates": points[0]} if shape.tag == "Point" else {"type": "LineString", "coordinates": points}})
                break
    return json.dumps({"features": features}), ".geojson"


def _gpx(points, name):
    root = ET.Element("gpx")
    track = ET.SubElement(root, "trk")
    ET.SubElement(track, "name").text = name
    part = ET.SubElement(track, "trkseg")
    for lat, lon, when in points:
        p = ET.SubElement(part, "trkpt", lat=lat, lon=lon)
        if when:
            ET.SubElement(p, "time").text = when
    return ET.tostring(root, "unicode")
