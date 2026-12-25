"""Reine Logik: Orte und Themen im Text finden, Kategorien, doppelte Meldungen."""

from __future__ import annotations

import hashlib
import ipaddress
import math
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

BUCHSTABE = r"A-Za-zÀ-ÖØ-öø-ÿ0-9"
WEG = re.compile(r"^(?:utm_|wt_|ocid$|cvid$|ei$|ref$|fbclid|gclid|mc_|at_|xtor|cmpid|source$)", re.I)

KATEGORIEN: dict[str, dict[str, Any]] = {
    "polizei": {"name": "Polizei & Feuerwehr", "url": ("blaulicht", "polizei", "kriminalitaet", "unfall", "/crime"), "worte": (
        "polizei", "polizist", "unfall", "verkehrsunfall", "feuerwehr", "brand ", "brandstift", "einbruch", "einbrecher", "festnahme", "festgenommen",
        "zeugen gesucht", "staatsanwalt", "ermittl", "verletzt", "tatverdächtig", "diebstahl", "raub", "betrüger", "pol-", "messer", "leiche",
        "kripo", "kriminalpolizei", "notarzt", "rettungsdienst", "alkoholfahrt", "trunkenheit", "mordkommission", "haftbefehl", "überfall")},
    "sport": {"name": "Sport", "url": ("sport", "fussball", "fußball", "bundesliga", "handball"), "worte": (
        "sport", "bundesliga", "fußball", "trainer", "spieltag", "tabelle", "handball", "champions league", "dfb-pokal", "stürmer", "torwart",
        "mannschaft", "turnier", "oberliga", "kreisliga", "verbandsliga", "landesliga", "tennis", "volleyball", "transfer", "bvb", "halbzeit",
        "anpfiff", "meisterschaft", "ringer", "galopprenn", "formel 1", "kader", "verein")},
    "politik": {"name": "Politik", "url": ("politik", "wahl", "landtag", "kommunal"), "worte": (
        "gemeinderat", "kreistag", "stadtrat", "bürgermeister", "landrat", "landtag", "bundestag", "minister", "wahl", "partei", "cdu", "spd", "afd",
        "grüne", "fdp", "fraktion", "koalition", "bundesregierung", "landesregierung", "haushalt", "abgeordnet", "kanzler", "eu-kommission",
        "gesetz", "bürgerentscheid", "opposition", "verfassungsschutz")},
    "verkehr": {"name": "Verkehr & Bauen", "url": ("verkehr", "mobilitaet", "/auto", "bahn"), "worte": (
        "sperrung", "gesperrt", "baustelle", "umleitung", "autobahn", "bundesstraße", "stau", "bahnstrecke", "fahrplan", "deutsche bahn", "stadtbahn",
        "rheintalbahn", "straßenbau", "radweg", "parkplätze", "tunnel", "neubaugebiet", "bauarbeiten", "ladesäule", "e-auto", "elektroauto", "wallbox")},
    "wirtschaft": {"name": "Wirtschaft", "url": ("wirtschaft", "finanzen", "boerse", "unternehmen"), "worte": (
        "unternehmen", "arbeitsplätze", "insolvenz", "umsatz", "stellenabbau", "firma", "konzern", "aktie", "werk ", "gewerbegebiet", "eröffnet",
        "einzelhandel", "mitarbeiter", "industrie", "handwerk", "investi", "filiale", "börse", "tarif", "arbeitsmarkt", "produktion")},
    "kultur": {"name": "Kultur & Freizeit", "url": ("kultur", "freizeit", "veranstaltung", "gastro", "ausflug"), "worte": (
        "konzert", "festspielhaus", "theater", "ausstellung", "museum", "festival", "weihnachtsmarkt", "fastnacht", "narren", "musikverein", "kino",
        "restaurant", "michelin", "veranstaltung", "musical", "kunst", "bühne", "ausflug", "jubiläum", "kirche", "gastronomie", "wein")},
    "wetter": {"name": "Wetter & Natur", "url": ("wetter", "umwelt", "natur", "klima"), "worte": (
        "wetter", "unwetter", "sturm", "schnee", "glätte", "gewitter", "hochwasser", "temperaturen", "deutscher wetterdienst", "frost", "hitze", "regen",
        "wolf", "naturschutz", "forst", "nationalpark", "tierheim", "wildtier", "klima")},
    "gesundheit": {"name": "Gesundheit & Schule", "url": ("gesundheit", "bildung", "schule", "medizin"), "worte": (
        "krankenhaus", "klinik", "klinikum", "patienten", "arzt", "ärzte", "pflege", "gesundheit", "impf", "grippe", "schule", "schüler", "kita",
        "kindergarten", "lehrer", "gymnasium", "universität", "hochschule", "apotheke", "studie")},
    "sonstiges": {"name": "Sonstiges", "url": (), "worte": ()},
}
_WORTE = {k: [(w, re.compile(rf"(?<![{BUCHSTABE}]){re.escape(w)}")) for w in v["worte"]] for k, v in KATEGORIEN.items()}


def adresse(url: str) -> str:
    """Adresse ohne Werbekennungen – gleiche Artikel haben dann die gleiche Adresse."""
    t = urlsplit(url)
    fragen = [(a, b) for a, b in parse_qsl(t.query) if not WEG.match(a)]
    return urlunsplit((t.scheme.lower(), t.netloc.lower(), t.path, urlencode(fragen), ""))


def kennung(url: str) -> str:
    return hashlib.sha1(re.sub(r"^https?://(www\.|m\.|amp\.)?", "", adresse(url)).rstrip("/").encode()).hexdigest()[:12]


def rechner(url: str) -> str:
    h = (urlsplit(url).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def oeffentlich(url: str) -> bool:
    """Nur Adressen im Internet, nichts im Heimnetz."""
    try:
        t = urlsplit(url)
        h, port = (t.hostname or "").lower(), t.port
    except ValueError:
        return False
    if t.scheme not in ("http", "https") or port not in (None, 80, 443) or t.username:
        return False
    try:
        return ipaddress.ip_address(h).is_global
    except ValueError:
        return "." in h and not re.search(r"(?:^|\.)(?:local|localhost|lan|home|internal|box|fritz|arpa|\d+)$", h)


def entfernung(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    a, b = math.radians(lat1), math.radians(lat2)
    h = math.sin((b - a) / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 12742 * math.asin(min(1.0, math.sqrt(h)))


# ------------------------------------------------------------------ Orte


def _ortsmuster(namen: list[str]) -> re.Pattern[str] | None:
    """Alle Namen auf einmal, längste zuerst („Baden-Baden“ vor „Baden“), auch „Rastatter“ und „Rastatts“."""
    if not namen:
        return None
    teile = [re.escape(n) + (r"(?:er(?:innen|in|n|s)?|s)?" if len(n) >= 4 else "") for n in sorted(set(namen), key=len, reverse=True)]
    return re.compile(rf"(?<![{BUCHSTABE}\-])({'|'.join(teile)})(?![{BUCHSTABE}])")


class Umkreis:
    """Findet im Text die Orte im Umkreis.

    Viele Ortsnamen gibt es mehrfach (Steinbach, Bühl). Sie zählen nur, wenn im Artikel noch ein anderer Ort der Gegend
    oder der Landkreis vorkommt. ``orte``: {name, art, km, einwohner}; km bis zum Mittelpunkt.
    """

    def __init__(self, orte: list[dict[str, Any]], radius: float, kreise: list[str], land: str) -> None:
        self.drin: dict[str, dict[str, Any]] = {}
        umland: set[str] = set()
        self._staedtchen: set[str] = set()
        for o in sorted(orte, key=lambda o: (not o.get("eigen"), o["km"])):
            if o["km"] <= radius or o.get("eigen"):
                self.drin.setdefault(o["name"], o)
            elif o["art"] in ("city", "town", "village"):
                umland.add(o["name"])
                if o["art"] == "town":
                    self._staedtchen.add(o["name"])
        # Kreis „Landkreis Rastatt“: der Zusatz macht den Unterschied zum Ort
        self.kreise = [n for k in kreise if (n := k.strip())]
        kurz = [f"{v} {re.sub(r'^(?:Landkreis|Kreis|Stadtkreis) ', '', k)}" for k in self.kreise if k.startswith(("Landkreis", "Kreis"))
                for v in ("Landkreis", "Kreis")]
        self._namen = {n for n in self.drin} | umland
        self._muster = _ortsmuster([*self._namen, *kurz, *self.kreise])
        self._land = land

    def sicher(self, o: dict[str, Any]) -> bool:
        n = o["name"]
        return bool(o.get("eigen")) and len(n) >= 5 or o["art"] in ("city", "town") and (len(n) >= 6 or "-" in n)

    def _gegend(self, namen: set[str]) -> bool:
        """Belegen die übrigen Namen, dass es um diese Gegend geht? Große Städte weiter weg stehen auch in Listen aus dem ganzen Land."""
        belege = [n for n in namen if n not in self._namen or n in self.drin and self.drin[n]["art"] in ("city", "town") or n in self._staedtchen]
        return bool(belege) or len(namen & set(self.drin)) >= 2

    def _finden(self, text: str) -> dict[str, int]:
        aus: dict[str, int] = {}
        for m in self._muster.finditer(text) if self._muster else ():
            t = m.group(1)
            name = next((n for n in (t, t[:-1], t[:-2], t[:-3], t[:-4], t[:-6]) if n in self._namen), t)
            aus[name] = aus.get(name, 0) + 1
        return aus

    def pruefen(self, titel: str, teaser: str, text: str) -> list[str]:
        """Orte im Umkreis, um die es im Artikel geht – der wichtigste zuerst."""
        oben, unten = self._finden(f"{titel} . {teaser} . {text[:160]}"), self._finden(text)
        vorn = self._finden(titel)
        alle = set(oben) | set(unten)
        aus = []
        for name in alle & set(self.drin):
            o = self.drin[name]
            punkte = oben.get(name, 0) * 3 + unten.get(name, 0)
            if punkte < 2:  # einmal nebenbei erwähnt
                continue
            if not self.sicher(o) and not self._gegend(alle - {name}) and not (self._land and self._land in f"{teaser} {text}" and name in titel and len(name) >= 6
                                                          and o["art"] != "suburb"):
                continue
            aus.append((-punkte - 10 * (name in vorn), o["km"], name))
        return [n for *_, n in sorted(aus)][:5]

    def koennte(self, text: str) -> bool:
        """Grobe Vorauswahl für Einträge aus Feeds: Ein Ort aus dem Umkreis kommt vor."""
        return bool(set(self._finden(text)) & set(self.drin))

    def suchen(self) -> list[str]:
        """Suchanfragen, der eigene Ort und die Städte zuerst."""
        orte = [o for o in self.drin.values() if o.get("eigen") or o["art"] in ("city", "town", "village")]
        orte.sort(key=lambda o: (not o.get("eigen"), {"city": 0, "town": 1}.get(o["art"], 2), o["km"]))
        kreis = next((re.sub(r"^(?:Landkreis|Kreis|Stadtkreis) ", "", k) for k in self.kreise), "") or self._land
        return [f'"{o["name"]}"' if self.sicher(o) or not kreis or kreis == o["name"] else f'"{o["name"]}" {kreis}' for o in orte]


# ------------------------------------------------------------------ Themen


def worte(eingabe: Any) -> list[str]:
    """Suchwörter: durch Komma, Semikolon oder Zeile getrennt; jedes für sich genügt."""
    teile = eingabe if isinstance(eingabe, list) else re.split(r"[,;\n]", str(eingabe or ""))
    return list(dict.fromkeys(w for t in teile if (w := " ".join(str(t).replace('"', " ").split())[:80])))[:12]


def _wort_muster(wort: str) -> re.Pattern[str]:
    stamm = wort.casefold()
    if len(stamm) > 5:  # E-Autos findet auch E-Auto
        stamm = re.sub(r"(?:en|e|s)$", "", stamm)
    ende = "" if len(stamm) > 5 else rf"(?![{BUCHSTABE}])"
    return re.compile(rf"(?<![{BUCHSTABE}]){re.escape(stamm)}{ende}".replace(r"\ ", r"[\s\-]+"))


def thema_passt(thema: dict[str, Any], titel: str, teaser: str, text: str) -> bool:
    """Ein Suchwort steht in Titel oder Vorspann oder mindestens zweimal im Text."""
    oben, unten = f"{titel} . {teaser}".casefold(), text.casefold()
    return any((m := _wort_muster(w)).search(oben) or len(m.findall(unten)) >= 2 for w in thema["worte"])


def enthaelt(worte_: list[str], text: str) -> bool:
    """Filter: Eines der Wörter kommt irgendwo vor. Ab fünf Buchstaben auch mitten im Wort (Unfall in Verkehrsunfall)."""
    klein = " ".join(text.casefold().split())
    return any(w.casefold() in klein if len(w) >= 5 else
               re.search(rf"(?<![{BUCHSTABE}]){re.escape(w.casefold())}(?![{BUCHSTABE}])", klein) for w in worte_)


def einordnen(regeln: list[dict[str, Any]], umkreis: Umkreis | None, titel: str, teaser: str, text: str) -> tuple[list[str], list[str], bool]:
    """Orte und Themen eines Artikels nach allen Wortregeln; dazu, ob nur ein Filter ihn verhindert hat.

    Regeln gelten getrennt: ``lokal`` für die Nachrichten im Umkreis, ``allgemein`` für die übrigen. ``ausschliessen``
    lässt Artikel mit dem Wort weg. Finden bei ``allgemein`` ist ein eigenes Suchthema, bei ``lokal`` eine Bedingung.
    """
    alles = f"{titel}\n{teaser}\n{text}"
    orte = umkreis.pruefen(titel, teaser, text) if umkreis else []
    themen = [r["id"] for r in regeln if r["allgemein"] and not r["ausschliessen"] and thema_passt(r, titel, teaser, text)]
    passte = bool(orte or themen)
    if themen and any(r["ausschliessen"] and r["allgemein"] and enthaelt(r["worte"], alles) for r in regeln):
        themen = []
    if orte:
        nur = [r for r in regeln if r["lokal"] and not r["ausschliessen"]]
        if (any(r["ausschliessen"] and r["lokal"] and enthaelt(r["worte"], alles) for r in regeln)
                or nur and not any(enthaelt(r["worte"], alles) for r in nur)):
            orte = []
    return orte, themen, passte and not (orte or themen)


# ------------------------------------------------------------------ Sprache

# Häufige kleine Wörter; „die“, „des“, „in“ und andere, die es in mehreren Sprachen gibt, fehlen absichtlich
_KLEINE = {
    "de": "der das und ist nicht mit von den dem ein eine einen einem einer zu zum zur auf für sich auch werden wurde wird sind war aus bei nach "
          "über als wie im am vom noch nur aber oder dass sie er wir ich haben hat bis vor durch gegen",
    "en": "the and of to is that for with was are on this by from have has it be at not which their will",
    "fr": "le la les et du une est pour dans que qui sur au aux avec par ce cette sont pas plus ses sa il elle",
    "es": "el los las y una es para con por su como más pero fue sus al",
    "it": "il gli e di che è per una con sono della nel alla dei non più",
    "nl": "het een van en is dat niet met voor zijn op te door ook wordt",
}
_KLEINE_WORTE = {k: frozenset(v.split()) for k, v in _KLEINE.items()}


def deutsch(titel: str, teaser: str, text: str) -> bool:
    """Ist der Artikel auf Deutsch? Gezählt werden kleine Wörter; ein paar fremdsprachige Zitate stören nicht."""
    w = re.findall(r"[a-zà-öø-ÿ]+", f"{titel} {teaser} {text}"[:12000].casefold())
    treffer = {k: sum(x in v for x in w) for k, v in _KLEINE_WORTE.items()}
    fremd = max(n for k, n in treffer.items() if k != "de")
    if len(w) < 25:  # zu wenig Text für eine sichere Aussage: nur bei klaren Anzeichen weglassen
        return treffer["de"] >= fremd
    return treffer["de"] > fremd and treffer["de"] >= len(w) * 0.06


# ------------------------------------------------------------------ Kategorie, Doppelte


def kategorie(titel: str, teaser: str, text: str, url: str, rubrik: str) -> str:
    t, z, u = titel.casefold(), f"{teaser} {text[:2500]}".casefold(), f"{urlsplit(url).path} {rubrik}".casefold()
    punkte: dict[str, float] = {}
    for k, v in KATEGORIEN.items():
        p = 5.0 if any(x in u for x in v["url"]) else 0.0
        for _, m in _WORTE[k]:
            p += (3 if m.search(t) else 0) + min(2, len(m.findall(z))) * 0.8
        punkte[k] = p
    beste = max(punkte, key=lambda k: punkte[k])
    return beste if punkte[beste] >= 2.4 else "sonstiges"


def _menge(s: str, ab: int = 4) -> set[str]:
    return {w for w in re.findall(r"[a-zäöüß0-9]+", s.casefold()) if len(w) >= ab}


def abdruck(titel: str, text: str) -> tuple[set[str], set[str]]:
    w = re.findall(r"[a-zäöüß0-9]+", text.casefold())[:140]
    return _menge(titel), {" ".join(w[i:i + 3]) for i in range(len(w) - 2)}


def gleiche_meldung(a: tuple[set[str], set[str]], b: tuple[set[str], set[str]], selbe_seite: bool = False) -> bool:
    """Dieselbe Meldung auf zwei Seiten (oft von einer Agentur): fast gleicher Text oder fast gleicher Titel.

    Artikel derselben Webseite teilen sich oft Standardsätze – dort muss fast alles übereinstimmen.
    """

    def anteil(x: set[str], y: set[str]) -> float:
        return len(x & y) / min(len(x), len(y)) if x and y else 0.0

    if anteil(a[1], b[1]) >= (0.85 if selbe_seite else 0.45):
        return True
    gemeinsam = len(a[0] & b[0])
    return gemeinsam >= 4 and gemeinsam / len(a[0] | b[0]) >= 0.65


def gesperrt_link(url: str) -> bool:
    """Schon an der Adresse als Bezahlartikel zu erkennen."""
    from .lesen import BEZAHL_LINK

    return bool(BEZAHL_LINK.search(urlsplit(url).path))
