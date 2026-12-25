"""Webseiten und Feeds lesen: ganzen Artikeltext, Datum und Bild herausholen, Bezahlartikel erkennen.

Bezahlschranken werden nur erkannt, nie umgangen: Steht der ganze Text trotzdem in den Seitendaten, wird er verworfen.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import html
from html.parser import HTMLParser
import json
import re
from typing import Any
from urllib.parse import parse_qs, urljoin, urlsplit
from xml.etree import ElementTree

LEER = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
BLOCK = {"address", "article", "aside", "blockquote", "div", "dl", "figure", "footer", "form", "h1", "h2", "h3", "h4",
         "header", "hr", "main", "nav", "ol", "p", "section", "table", "ul"}
AUSLASSEN = {"script", "style", "noscript", "nav", "aside", "footer", "form", "figure", "figcaption", "button", "svg",
             "iframe", "video", "audio", "select", "template", "dialog", "head", "picture"}
KLASSEN = re.compile(
    r"(?:^|[-_\s])(?:shar(?:e|ing)|social|teaser|related|newsletter|comments?|kommentare?|advert\w*|werbung|anzeige|ads?|cookie|"
    r"consent|breadcrumbs?|recommend\w*|promo|paywall|author|autor|byline|caption|tags?|navigation|footer|sidebar|"
    r"toolbar|gallery|login|abo|podcast|player|poll|copyright|mehr-zum-thema|read-?more|outbrain|taboola|hidden)(?:[-_\s]|$)", re.I)
FLOSKEL = re.compile(
    r"^(?:lesen sie (?:auch|hier|mehr)|mehr zum thema|auch interessant|anzeige|werbung|foto:|bild:|quelle:|©|\(c\)|"
    r"teilen|drucken|kommentare?|zur startseite|newsletter|jetzt (?:kostenlos )?abonnieren|empfohlener (?:externer )?inhalt|"
    r"an dieser stelle finden sie|mit dem laden|diesen artikel|artikel anhören|zum thema|dpa-infocom|© dpa)", re.I)
# Nur eindeutige Sätze von Bezahlschranken. „Mit Werbung oder Pur-Abo“ (Cookies) gehört nicht dazu.
BEZAHL = re.compile(
    r"(?:(?:um|zum) (?:diesen artikel |den artikel |den ganzen artikel )?(?:weiterlesen|weiterzulesen|zu lesen),? (?:bitte |müssen sie |brauchen sie |benötigen sie )?(?:ein |sich )?(?:abo|abonnieren|abonnent|anmelden|registrieren)|"
    r"(?:nur|exklusiv) für (?:unsere )?(?:abonnenten|abonnentinnen|digital-?abonnenten|plus-?(?:leser|mitglieder|abonnenten))|"
    r"(?:jetzt |hier )(?:mit|im) \S{0,20}(?:plus|\+|premium|digital)\S*[- ]?(?:abo)? weiterlesen|"
    r"weiterlesen mit \S{0,25}(?:plus|\+|premium|abo)|"
    r"mit (?:einem )?(?:\S+[- ])?abo (?:weiterlesen|unbegrenzt|alle artikel)|"
    r"sie haben (?:bereits|schon) ein (?:digital-?|plus-?|online-?)?abo\b|bereits abonnent\W|"
    r"sie möchten (?:den artikel |diesen artikel )?weiterlesen\s?\?|"
    r"dieser (?:artikel|inhalt|beitrag) ist (?:ein )?(?:kostenpflichtig|exklusiv|teil (?:unseres|ihres) \S*abo|(?:ein )?plus-?(?:artikel|inhalt)|abonnenten vorbehalten)|"
    r"(?:testen|lesen) sie \S+ (?:jetzt )?(?:\w+ ){0,3}(?:für (?:nur )?\d+(?:,\d+)? ?(?:€|euro|cent))|"
    r"(?:erste[rn]? monat|\d+ (?:monate?|wochen)) (?:gratis|kostenlos|für (?:nur )?\d+(?:,\d+)? ?(?:€|euro)))", re.I)
BEZAHL_LINK = re.compile(r"/(?:plus|bildplus|premium|abo|epaper)/|[-/](?:bild-?plus|plus-artikel)[-/]|/plus\d{6,}", re.I)
GESPERRT = {"locked", "metered", "premium", "paid", "plus", "subscriber", "subscribers"}
ARTIKEL_ARTEN = {"article", "newsarticle", "reportagenewsarticle", "blogposting", "liveblogposting", "analysisnewsarticle",
                 "opinionnewsarticle", "backgroundnewsarticle", "report", "socialmediaposting"}


class Knoten:
    __slots__ = ("tag", "attr", "kinder", "eltern")

    def __init__(self, tag: str, attr: dict[str, str], eltern: Knoten | None) -> None:
        self.tag, self.attr, self.eltern = tag, attr, eltern
        self.kinder: list[Knoten | str] = []

    def alle(self) -> Iterator[Knoten]:
        stapel = [self]
        while stapel:
            k = stapel.pop()
            yield k
            stapel.extend(x for x in reversed(k.kinder) if isinstance(x, Knoten))

    def text(self, ohne: frozenset[str] | set[str] = frozenset({"script", "style"})) -> str:
        teile: list[str] = []
        stapel: list[Knoten | str] = [self]
        while stapel:
            k = stapel.pop()
            if isinstance(k, str):
                teile.append(k)
            elif k.tag == "br":
                teile.append(" ")
            elif k.tag not in ohne:
                stapel.extend(reversed(k.kinder))
        return glatt("".join(teile))


class _Baum(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.wurzel = self.jetzt = Knoten("#", {}, None)
        self.tiefe = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in BLOCK or tag == "li":
            self._schliessen({"p"} if tag in BLOCK else {"li"}, {"ul", "ol", "article", "section", "blockquote", "td"})
        k = Knoten(tag, {a: w or "" for a, w in attrs}, self.jetzt)
        self.jetzt.kinder.append(k)
        if tag not in LEER and self.tiefe < 400:
            self.jetzt = k
            self.tiefe += 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in LEER and tag not in ("div", "p", "section", "article", "span", "a", "script"):
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        self._schliessen({tag}, set())

    def handle_data(self, data: str) -> None:
        self.jetzt.kinder.append(data)

    def _schliessen(self, tags: set[str], grenze: set[str]) -> None:
        k: Knoten | None = self.jetzt
        n = 1
        while k is not None and k.eltern is not None:
            if k.tag in tags:
                self.jetzt = k.eltern
                self.tiefe -= n
                return
            if k.tag in grenze:
                return
            k = k.eltern
            n += 1


def glatt(s: Any) -> str:
    return re.sub(r"\s+", " ", str(s or "").replace("\u00ad", "").replace("\u200b", "")).strip()


def baum(quelltext: str) -> Knoten:
    b = _Baum()
    b.feed(quelltext)
    b.close()
    return b.wurzel


def ohne_html(s: Any) -> str:
    s = str(s or "")
    return baum(html.unescape(s) if "&lt;" in s else s).text() if "<" in s or "&" in s else glatt(s)


def zeitpunkt(wert: Any) -> datetime | None:
    s = str(wert or "").strip()
    if not s:
        return None
    try:
        d = datetime.fromisoformat(re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", s))
    except ValueError:
        try:
            d = parsedate_to_datetime(s)
        except (ValueError, TypeError, IndexError):
            return None
    try:
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    except (OverflowError, ValueError):
        return None


# ------------------------------------------------------------------ Feeds


def feed(quelltext: str | bytes) -> list[dict[str, Any]]:
    """Einträge aus RSS oder Atom. Wirft ValueError, wenn es kein Feed ist."""
    roh = quelltext if isinstance(quelltext, bytes) else quelltext.encode()
    if b"<!ENTITY" in roh:
        raise ValueError("Feed mit eigenen Entitäten")
    try:
        wurzel = ElementTree.fromstring(roh.strip())
    except ElementTree.ParseError as err:
        raise ValueError("kein lesbarer Feed") from err

    def name(e: ElementTree.Element) -> str:
        return e.tag.rsplit("}", 1)[-1].lower() if isinstance(e.tag, str) else ""

    if name(wurzel) not in ("rss", "rdf", "feed"):
        raise ValueError("kein Feed")
    aus = []
    for e in wurzel.iter():
        if name(e) not in ("item", "entry"):
            continue
        x: dict[str, Any] = {"titel": "", "link": "", "teaser": "", "datum": None, "quelle": "", "bild": ""}
        for k in e:
            n, t = name(k), (k.text or "").strip()
            if n == "title":
                x["titel"] = ohne_html(t)
            elif n == "link":
                if t:
                    x["link"] = t
                elif k.get("href") and k.get("rel", "alternate") == "alternate":
                    x["link"] = k.get("href", "")
            elif n in ("description", "summary") and not x["teaser"]:
                x["teaser"] = ohne_html(t)[:600]
            elif n in ("pubdate", "published", "date", "updated") and (n != "updated" or not x["datum"]):
                x["datum"] = zeitpunkt(t) or x["datum"]
            elif n == "source":
                x["quelle"] = glatt(t)
            elif n == "image" and t:
                x["bild"] = t
            elif n in ("enclosure", "content", "thumbnail") and (k.get("type", "image").startswith("image")) and k.get("url"):
                x["bild"] = x["bild"] or k.get("url", "")
        if x["titel"] and x["link"]:
            aus.append(x)
    return aus


def ziel(link: str) -> str:
    """Echte Adresse aus dem Weiterleitungslink der Suche."""
    t = urlsplit(link.strip())
    if (t.hostname or "").endswith("bing.com") and (z := parse_qs(t.query).get("url")):
        return z[0]
    return link.strip()


# ------------------------------------------------------------------ Artikelseite


def _ld(b: Knoten) -> list[dict[str, Any]]:
    aus: list[dict[str, Any]] = []
    for k in b.alle():
        if k.tag != "script" or "ld+json" not in k.attr.get("type", "").lower():
            continue
        try:
            stapel = [json.loads("".join(x for x in k.kinder if isinstance(x, str)).strip().rstrip(";"), strict=False)]
        except (ValueError, RecursionError):
            continue
        while stapel and len(aus) < 200:
            x = stapel.pop()
            if isinstance(x, list):
                stapel.extend(x)
            elif isinstance(x, dict):
                aus.append(x)
                stapel.extend(x[n] for n in ("@graph", "mainEntity", "mainEntityOfPage", "hasPart", "itemListElement")
                              if isinstance(x.get(n), (dict, list)))
    return aus


def _arten(x: dict[str, Any]) -> set[str]:
    a = x.get("@type")
    return {str(t).rsplit("/", 1)[-1].lower() for t in (a if isinstance(a, list) else [a]) if t}


def _nicht_frei(x: dict[str, Any]) -> bool:
    w = x.get("isAccessibleForFree")
    return w is False or str(w).strip().lower().rsplit("/", 1)[-1] in ("false", "0", "no", "nein")


def _bild(w: Any) -> str:
    while isinstance(w, list) and w:
        w = w[0]
    if isinstance(w, dict):
        w = w.get("url") or w.get("contentUrl")
        return _bild(w) if isinstance(w, (list, dict)) else str(w or "")
    return w if isinstance(w, str) else ""


def _weg(k: Knoten, klassen: bool) -> bool:
    if k.tag in AUSLASSEN or "hidden" in k.attr or k.attr.get("aria-hidden") == "true":
        return True
    return klassen and k.tag not in ("article", "main", "body", "html") and bool(
        KLASSEN.search(f"{k.attr.get('class', '')} {k.attr.get('id', '')}"))


class _Mengen:
    """Wie viel Fließtext (Absätze) unter jedem Knoten steht – für den ganzen Baum in einem Durchgang."""

    def __init__(self, b: Knoten, klassen: bool) -> None:
        self.knoten = list(b.alle())
        self._weg: set[int] = {id(k) for k in self.knoten if _weg(k, klassen)}
        self._n: dict[int, int] = {}
        for k in reversed(self.knoten):  # Kinder stehen immer hinter ihren Eltern
            if k.tag == "p":
                n = len(k.text())
                self._n[id(k)] = n if n >= 40 else 0
            else:
                self._n[id(k)] = sum(self._n[id(x)] for x in k.kinder if isinstance(x, Knoten) and id(x) not in self._weg)

    def menge(self, k: Knoten) -> int:
        return self._n[id(k)]

    def weg(self, k: Knoten) -> bool:
        return id(k) in self._weg


def _bloecke(k: Knoten, m: _Mengen) -> list[list[str]]:
    aus: list[list[str]] = []
    gesehen: set[str] = set()

    def dazu(art: str, x: Knoten) -> None:
        t = x.text(AUSLASSEN)
        if not t or t in gesehen or FLOSKEL.match(t):
            return
        links = sum(len(y.text()) for y in x.alle() if y.tag == "a")
        if links > len(t) * 0.7 and len(t) < 300:  # Verweis auf einen anderen Artikel
            return
        gesehen.add(t)
        aus.append([art, t])

    def gehen(x: Knoten, tiefe: int) -> None:
        for y in x.kinder:
            if not isinstance(y, Knoten) or m.weg(y) or tiefe > 420:
                continue
            if y.tag == "p":
                dazu("p", y)
            elif y.tag in ("h2", "h3", "h4"):
                dazu("h", y)
            elif y.tag == "li":
                dazu("li", y)
            elif y.tag == "blockquote":
                dazu("z", y)
            elif y.tag == "article" and m.menge(y) < 300:
                continue
            elif y.tag not in ("h1",):
                gehen(y, tiefe + 1)

    gehen(k, 0)
    while aus and aus[-1][0] == "h":  # Überschrift ohne Text dahinter
        aus.pop()
    return aus


def _hauptteil(b: Knoten, klassen: bool) -> list[list[str]]:
    m = _Mengen(b, klassen)
    body = next((k for k in m.knoten if k.tag == "body"), b)
    gesamt = m.menge(body)
    if not gesamt:
        return []
    beste = body
    for tag, anteil in (("article", 0.35), ("main", 0.5)):
        top = max((k for k in m.knoten if k.tag == tag), key=m.menge, default=None)
        if top is not None and m.menge(top) >= gesamt * anteil:
            beste = top
            break
    ganz = m.menge(beste)
    while kind := next((k for k in beste.kinder if isinstance(k, Knoten) and not m.weg(k) and k.tag != "p"
                        and m.menge(k) >= ganz * 0.9), None):  # so weit hinein, wie fast der ganze Text zusammenbleibt
        beste = kind
    return _bloecke(beste, m)


def _aus_text(t: str) -> list[list[str]]:
    """Text ohne Absätze (aus den Seitendaten) in lesbare Stücke teilen."""
    if "<p" in t or "<br" in t or "&lt;p" in t:
        b = baum(html.unescape(t) if "&lt;" in t else t)
        if bl := _bloecke(b, _Mengen(b, False)):
            return bl
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    absaetze = [glatt(a) for a in re.split(r"\n\s*\n|\r?\n", t) if glatt(a)]
    aus: list[list[str]] = []
    for a in absaetze:
        saetze = re.split(r"(?<=[a-zäöüß\"“)][.!?]) (?=[A-ZÄÖÜ„\"])", a) if len(a) > 900 else [a]
        aus += [["p", " ".join(saetze[i:i + 4])] for i in range(0, len(saetze), 4)]
    return aus


def laenge(bloecke: list[list[str]]) -> int:
    return sum(len(t) for _, t in bloecke)


def seite(quelltext: str, url: str) -> dict[str, Any]:
    """Artikelseite auswerten. ``stand``: ok, bezahl oder kurz (kein ganzer Text lesbar)."""
    b = baum(quelltext)
    meta: dict[str, str] = {}
    feeds: list[str] = []
    h1 = titel = ""
    for k in b.alle():
        if k.tag == "meta":
            n = (k.attr.get("property") or k.attr.get("name") or k.attr.get("itemprop") or "").lower()
            if n and n not in meta:
                meta[n] = glatt(k.attr.get("content"))
        elif k.tag == "link" and re.search(r"rss|atom", k.attr.get("type", "")) and k.attr.get("href"):
            feeds.append(urljoin(url, k.attr["href"]))
        elif k.tag == "h1" and not h1:
            h1 = k.text()
        elif k.tag == "title" and not titel:
            titel = k.text()
    ld = _ld(b)
    artikel = [x for x in ld if _arten(x) & ARTIKEL_ARTEN]
    haupt = max(artikel, key=lambda x: (bool(x.get("articleBody")), len(x)), default={})
    kopf = meta.get("og:title") or glatt(haupt.get("headline")) or h1 or titel
    vorn = re.split(r"\s+\|\s+", kopf)[0]  # „Titel | Name der Seite“
    kopf = vorn if len(vorn) >= 25 else kopf
    bezahl = (any(_nicht_frei(x) for x in ld)
              or meta.get("article:content_tier", "").lower() in GESPERRT
              or meta.get("isaccessibleforfree", "").lower() == "false"
              or bool(BEZAHL_LINK.search(urlsplit(url).path)))
    bloecke = _hauptteil(b, True)
    if laenge(bloecke) < 300 and laenge(weit := _hauptteil(b, False)) > laenge(bloecke):
        bloecke = weit
    text = haupt.get("articleBody")
    if isinstance(text, str) and laenge(bloecke) < len(text) * 0.7 and (aus := _aus_text(text)):
        bloecke = aus
    n = laenge(bloecke)
    if not bezahl:
        # Bei einer Bezahlschranke steht der Hinweis auf der Seite, und vom Artikel ist nur der Anfang da
        treffer = BEZAHL.search(b.text({"script", "style", "nav", "footer", "head", "template"}))
        bezahl = bool(treffer) and (n < 1800 or any(BEZAHL.search(t) for _, t in bloecke))
    # Übersichts- und Startseiten sind keine Artikel
    seitenname = meta.get("og:site_name", "").casefold()
    if not artikel and (kopf.casefold() == seitenname or meta.get("og:type", "").lower() == "website"
                        and not (meta.get("article:published_time") or meta.get("date"))):
        bloecke, n = [], 0
    ende = bloecke[-1][1] if bloecke else ""
    kurz = n < 250 or (n < 900 and bool(re.search(r"(?:…|\.\.\.|\[…\]|weiterlesen)$", ende)))
    keys = haupt.get("keywords")
    herausgeber = haupt.get("publisher")
    herausgeber = herausgeber[0] if isinstance(herausgeber, list) and herausgeber else herausgeber
    return {
        "stand": "bezahl" if bezahl else "kurz" if kurz else "ok",
        "titel": kopf, "teaser": meta.get("og:description") or meta.get("description") or ohne_html(haupt.get("description")),
        "datum": zeitpunkt(haupt.get("datePublished")) or zeitpunkt(meta.get("article:published_time")) or zeitpunkt(meta.get("date")),
        "bild": urljoin(url, meta.get("og:image") or _bild(haupt.get("image")) or "") if meta.get("og:image") or haupt.get("image") else "",
        "quelle": meta.get("og:site_name") or (glatt(herausgeber.get("name")) if isinstance(herausgeber, dict) else ""),
        "rubrik": glatt(" ".join(str(x) for x in (meta.get("article:section", ""), haupt.get("articleSection") or "",
                                                  " ".join(map(str, keys)) if isinstance(keys, list) else keys or "")))[:300],
        "text": bloecke, "feeds": list(dict.fromkeys(feeds))[:4],
    }


def msn(daten: dict[str, Any]) -> dict[str, Any]:
    """Artikel von MSN: Die Seite selbst ist leer, der Text kommt als eigene Datei."""
    bloecke = _aus_text(str(daten.get("body") or ""))
    anbieter = daten.get("provider") if isinstance(daten.get("provider"), dict) else {}
    return {"stand": "ok" if laenge(bloecke) >= 250 else "kurz", "titel": glatt(daten.get("title")),
            "teaser": ohne_html(daten.get("abstract")), "datum": zeitpunkt(daten.get("publishedDateTime")),
            "bild": _bild(daten.get("imageResources")), "quelle": glatt(anbieter.get("name")), "rubrik": "", "text": bloecke,
            "feeds": []}
