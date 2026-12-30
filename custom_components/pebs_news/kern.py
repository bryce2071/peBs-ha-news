"""Kern: suchen, Artikel lesen und zuordnen, Lesestand und Einstellungen speichern."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import logging
from typing import Any
import uuid

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import lesen, logik
from .const import (
    ARTIKEL_MAX,
    EREIGNIS_STUNDEN,
    GESEHEN_MAX,
    GESEHEN_TAGE,
    GLEICHZEITIG,
    MINUTEN,
    MINUTEN_MIN,
    ORTE_TAGE,
    QUELLEN_MAX,
    RADIUS_KM,
    RADIUS_MAX,
    RUECKGAENGIG_MINUTEN,
    SEITEN_JE_LAUF,
    SIGNAL_NEU,
    SPEICHER_SCHLUESSEL,
    SPEICHER_VERSION,
    SUCHEN_ORTE,
    TAGE,
    VERSUCHE,
)
from .netz import Netz, NetzFehler

_LOGGER = logging.getLogger(__name__)

GRUENDE = ("bezahl", "kurz", "gesperrt", "fremd", "gefiltert", "sprache", "alt", "doppelt")
DOPPELTE_STAND = 1  # hochzählen, wenn gespeicherte Artikel neu auf Doppelte geprüft werden sollen


def _vorgabe() -> dict[str, Any]:
    return {"artikel": {}, "geprueft": {}, "themen": [], "quellen": [], "aus": [], "zeiger": 0, "am": "", "fehler": "",
            "kategorien_stand": logik.KATEGORIEN_STAND, "doppelte_stand": DOPPELTE_STAND, "gesehen": {}, "lesestand": {},
            "lokal": {"an": True, "lat": None, "lon": None, "name": "", "radius": RADIUS_KM, "orte": None, "orte_am": "",
                      "orte_fuer": "", "fehler": ""},
            "einstellungen": {"minuten": MINUTEN, "tage": TAGE, "kurze": False, "ohne_kategorien": []}}


def _kategorie(a: dict[str, Any], rubrik: str) -> str:
    return logik.kategorie(a["titel"], a["teaser"], " ".join(t for _, t in a["text"]), a["url"], rubrik)


def _wahr(w: Any) -> bool:
    return str(w).strip().lower() in ("true", "1", "on", "ja", "yes")


def _zahl(w: Any, von: float, bis: float, name: str) -> float:
    try:
        z = float(str(w).replace(",", "."))
    except ValueError:
        z = float("nan")
    if not von <= z <= bis:
        raise ServiceValidationError(f"{name}: bitte eine Zahl von {von:g} bis {bis:g} eingeben.")
    return z


class NewsKern:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._store: Store[dict[str, Any]] = Store(hass, SPEICHER_VERSION, SPEICHER_SCHLUESSEL)
        self.daten = _vorgabe()
        self.netz = Netz(hass)
        self._umkreis: logik.Umkreis | None = None
        self._sperre = asyncio.Lock()
        self._laeuft: dict[str, Any] | None = None
        self._nochmal = False
        self._versuch: datetime | None = None  # letzter Start nach Zeitplan, auch ein misslungener
        self._rueck: dict[str, Any] | None = None
        self._abdruecke: dict[str, Any] = {}
        self._ab: list[Any] = []

    # ------------------------------------------------------------ Laden, Takt

    async def async_laden(self) -> None:
        daten = await self._store.async_load()
        if isinstance(daten, dict):
            neu = _vorgabe()
            for k, v in daten.items():
                neu[k] = {**neu[k], **v} if k in ("lokal", "einstellungen") and isinstance(v, dict) else v
            einmal: dict[str, dict[str, Any]] = {}
            for q in neu["quellen"]:
                if q["von"] == "hand" or q["url"].rsplit("/", 1)[-1].count("-") < 4:
                    einmal.setdefault(q["url"], q)
            neu["quellen"] = list(einmal.values())
            neu["artikel"] = {k: a for k, a in neu["artikel"].items() if a["gemerkt"]
                              or a["titel"].casefold() != a["quelle"].casefold() and _ist_deutsch(a)}
            self.daten = neu
            if daten.get("kategorien_stand") != logik.KATEGORIEN_STAND:
                await self.hass.async_add_executor_job(self._kategorien_neu)
                neu["kategorien_stand"] = logik.KATEGORIEN_STAND
                self._store.async_delay_save(lambda: self.daten, 30)
        self._umkreis_bauen()
        if isinstance(daten, dict) and daten.get("doppelte_stand") != DOPPELTE_STAND:
            await self.hass.async_add_executor_job(self._doppelte_zusammenlegen)
            self.daten["doppelte_stand"] = DOPPELTE_STAND
            self._store.async_delay_save(lambda: self.daten, 30)

    def _doppelte_zusammenlegen(self) -> None:
        """Gespeicherte Artikel nach geänderten Regeln vergleichen; der älteste bleibt."""
        alle = sorted(self.daten["artikel"].items(), key=lambda x: x[1]["datum"])
        self.daten["artikel"] = {}
        for k, a in alle:
            datum = lesen.zeitpunkt(a["datum"])
            b = self._zwilling(k, a, datum) if datum and not a["gemerkt"] else None
            if b is None:
                self.daten["artikel"][k] = a
                continue
            b["gelesen"] = b["gelesen"] or a["gelesen"]
            for x in ({"quelle": a["quelle"], "url": a["url"], "titel": a["titel"]}, *a["auch"]):
                self._auch(b, x)
            self._pruefung(k, "doppelt", logik.rechner(a["url"]))

    def _kategorien_neu(self) -> None:
        """Vorhandene Artikel nach geänderten Regeln einordnen."""
        for a in self.daten["artikel"].values():
            k = _kategorie(a, a.get("rubrik", ""))
            if k != "sonstiges" or "rubrik" in a:  # ohne gemerkte Rubrik (vor 1.5.0) ist „sonstiges“ nicht besser als das Bisherige
                a["kategorie"] = k

    async def async_start(self) -> None:
        self._ab.append(async_track_time_interval(self.hass, self._regelmaessig, timedelta(minutes=1)))

    async def async_stop(self) -> None:
        for ab in self._ab:
            ab()
        self._ab.clear()
        await self._store.async_save(self.daten)

    async def _regelmaessig(self, *_: Any) -> None:
        am = lesen.zeitpunkt(self.daten["am"])
        if self._versuch and dt_util.utcnow() - self._versuch < timedelta(minutes=MINUTEN_MIN):
            return
        if self._sperre.locked() or (am and dt_util.utcnow() - am < timedelta(minutes=self.daten["einstellungen"]["minuten"])):
            return
        self._versuch = dt_util.utcnow()
        self._anstossen()

    @callback
    def _anstossen(self) -> None:
        """Suche im Hintergrund starten; läuft schon eine, folgt danach noch eine."""
        if self._sperre.locked():
            self._nochmal = True
            return
        self.entry.async_create_background_task(self.hass, self.async_suchen(), "pebs_news_suche")

    @callback
    def _speichern(self, bald: bool = False) -> None:
        self._store.async_delay_save(lambda: self.daten, 2 if bald else 30)
        async_dispatcher_send(self.hass, SIGNAL_NEU)

    # ------------------------------------------------------------ Umkreis

    def _mitte(self) -> tuple[float, float]:
        l = self.daten["lokal"]
        if l["lat"] is None:
            return float(self.hass.config.latitude), float(self.hass.config.longitude)
        return float(l["lat"]), float(l["lon"])

    def _umkreis_bauen(self) -> None:
        l = self.daten["lokal"]
        o = l["orte"]
        self._umkreis = logik.Umkreis(o["orte"], l["radius"], o["kreise"], o["land"]) if l["an"] and o else None

    async def _orte_holen(self) -> None:
        """Liste der Orte, wenn Mittelpunkt oder Radius neu sind oder sie zu alt ist."""
        l = self.daten["lokal"]
        if not l["an"]:
            return
        lat, lon = self._mitte()
        fuer = f"{lat:.3f},{lon:.3f},{l['radius']:g}"
        am = lesen.zeitpunkt(l["orte_am"])
        if l["orte"] and l["orte_fuer"] == fuer and am and dt_util.utcnow() - am < timedelta(days=ORTE_TAGE):
            return
        try:
            orte = await self.netz.orte(lat, lon, l["radius"])
        except NetzFehler as err:
            l["fehler"] = str(err)
            _LOGGER.warning("%s", err)
            return
        l.update(orte=orte, orte_fuer=fuer, orte_am=dt_util.utcnow().isoformat(timespec="seconds"), fehler="")
        self._umkreis_bauen()
        await self._neu_zuordnen()

    # ------------------------------------------------------------ Zuordnen

    def _suchthemen(self) -> list[dict[str, Any]]:
        return [t for t in self.daten["themen"] if t["allgemein"] and not t["ausschliessen"]]

    def _zuordnen(self, a: dict[str, Any]) -> str:
        """Orte und Themen eines Artikels setzen. Ergebnis: leer, wenn er gezeigt wird, sonst der Grund."""
        text = "\n".join(t for _, t in a["text"])
        a["orte"], a["themen"], gefiltert = logik.einordnen(self.daten["themen"], self._umkreis, a["titel"], a["teaser"], text)
        return "gefiltert" if gefiltert else "" if a["orte"] or a["themen"] else "fremd"

    async def _neu_zuordnen(self) -> None:
        """Nach neuen Einstellungen: vorhandene Artikel neu einordnen, was nirgends mehr hingehört, fällt weg."""
        def rechnen() -> list[tuple[str, str]]:
            return [(k, g) for k, a in list(self.daten["artikel"].items()) if (g := self._zuordnen(a)) and not a["gemerkt"]]

        for k, grund in await self.hass.async_add_executor_job(rechnen):
            a = self.daten["artikel"].pop(k, None)
            if a and a["gelesen"]:  # passt er nach der nächsten Änderung wieder, ist er nicht wieder neu
                self.daten["lesestand"][k] = dt_util.utcnow().isoformat(timespec="seconds")
            self._abdruecke.pop(k, None)
            self._pruefung(k, grund)
        self._speichern()

    def _pruefung(self, k: str, grund: str, rechner: str = "", versuche: int = 0) -> None:
        self.daten["geprueft"][k] = [grund, dt_util.utcnow().isoformat(timespec="seconds"), rechner, versuche]

    def _wieder_pruefen(self) -> None:
        """Was bisher nicht passte, kann nach neuen Einstellungen passen."""
        self.daten["geprueft"] = {k: v for k, v in self.daten["geprueft"].items() if v[0] not in ("fremd", "gefiltert", "doppelt")}

    # ------------------------------------------------------------ Suchen

    async def async_suchen(self) -> dict[str, Any]:
        if self._sperre.locked():
            self._nochmal = True
            async with self._sperre:  # auf die laufende Suche warten
                return {"neu": 0}
        neu = 0
        async with self._sperre:
            while True:
                self._nochmal = False
                try:
                    self._laeuft = {"schritt": "suche", "fertig": 0, "von": 0}
                    async_dispatcher_send(self.hass, SIGNAL_NEU)
                    neu += await self._durchgang()
                    # Nur nach einem ganzen Durchgang: Ein Neustart mittendrin soll nicht erst in einer Stunde weitersuchen
                    self.daten["am"] = dt_util.utcnow().isoformat(timespec="seconds")
                finally:
                    self._laeuft = None
                    self._aufraeumen()
                    self._speichern()
                if not self._nochmal:
                    return {"neu": neu}

    async def _durchgang(self) -> int:
        await self._orte_holen()
        funde, fehler = await self._funde()
        self.daten["fehler"] = fehler
        grenze = dt_util.utcnow() - timedelta(days=self.daten["einstellungen"]["tage"])
        offen: dict[str, dict[str, Any]] = {}
        for f in funde:
            if not logik.oeffentlich(f["link"]):
                continue
            k = logik.kennung(f["link"])
            alt = self.daten["geprueft"].get(k)
            if k in self.daten["artikel"] or k in offen or logik.rechner(f["link"]) in self.daten["aus"]:
                continue
            if alt and not (alt[0] == "fehler" and alt[3] < VERSUCHE):
                continue
            if f["datum"] and f["datum"] < grenze:
                continue
            if logik.gesperrt_link(f["link"]):
                self._pruefung(k, "bezahl", logik.rechner(f["link"]))
                continue
            offen[k] = f
        reihe = sorted(offen.items(), key=lambda x: x[1]["datum"].timestamp() if x[1]["datum"] else 0, reverse=True)[:SEITEN_JE_LAUF]
        self._laeuft = {"schritt": "lesen", "fertig": 0, "von": len(reihe)}
        async_dispatcher_send(self.hass, SIGNAL_NEU)
        gleichzeitig = asyncio.Semaphore(GLEICHZEITIG)
        neu = 0

        async def einer(k: str, f: dict[str, Any]) -> None:
            nonlocal neu
            async with gleichzeitig:
                try:
                    dazu = await self._artikel_lesen(k, f, grenze)
                    neu += dazu
                except Exception:  # noqa: BLE001 – eine kaputte Seite darf die anderen nicht aufhalten
                    _LOGGER.exception("Artikel nicht auswertbar: %s", f["link"])
                    self._pruefung(k, "gesperrt", logik.rechner(f["link"]))
            if self._laeuft:
                self._laeuft["fertig"] += 1
                if self._laeuft["fertig"] % 8 == 0:
                    async_dispatcher_send(self.hass, SIGNAL_NEU)

        await asyncio.gather(*(einer(k, f) for k, f in reihe))
        return neu

    async def _funde(self) -> tuple[list[dict[str, Any]], str]:
        funde: list[dict[str, Any]] = []
        fehler: list[str] = []
        erst = not self.daten["am"]
        anfragen: list[tuple[str, bool]] = []
        for t in self._suchthemen():
            for w in t["worte"]:
                anfragen.append((f'"{w}"', False))
                if erst or not t.get("gesucht"):
                    anfragen.append((f'"{w}"', True))  # beim ersten Mal auch die ganze Woche
            t["gesucht"] = True
        if self._umkreis:
            orte = self._umkreis.suchen()
            fest, rest = orte[:6], orte[6:]
            platz = SUCHEN_ORTE - len(fest)
            if len(rest) > platz:  # die kleinen Orte gehen reihum
                ab = self.daten["zeiger"] % len(rest)
                self.daten["zeiger"] = (ab + platz) % len(rest)
                rest = (rest + rest)[ab:ab + platz]
            for n, o in enumerate(fest + rest):
                anfragen.append((o, False))
                if n < 6:
                    anfragen.append((o, True))
        schlecht = 0
        for a, woche in anfragen:
            try:
                funde += await self.netz.suche(a, woche)
            except NetzFehler as err:
                schlecht += 1
                _LOGGER.debug("Suche %s: %s", a, err)
                if schlecht >= 4 and not funde:
                    break
        if anfragen and schlecht and not funde:
            fehler.append("Die Nachrichtensuche antwortet gerade nicht.")

        async def quelle(q: dict[str, Any]) -> list[dict[str, Any]]:
            try:
                e = await self.netz.feed(q["url"])
                q["fehler"], q["pannen"] = "", 0
            except NetzFehler as err:
                q["fehler"], q["pannen"] = str(err), q.get("pannen", 0) + 1
                return []
            # Selbst eingetragene Quellen ganz prüfen, gefundene nur, wenn Titel oder Vorspann passen
            return e[:25] if q["von"] == "hand" else await self.hass.async_add_executor_job(self._vorauswahl, e)

        for teil in await asyncio.gather(*(quelle(q) for q in self.daten["quellen"] if q["an"])):
            funde += teil
        self.daten["quellen"] = [q for q in self.daten["quellen"] if q["von"] == "hand" or q.get("pannen", 0) < 8]
        return funde, " ".join(fehler)

    def _vorauswahl(self, eintraege: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Einträge eines Feeds, in denen ein Ort oder Suchwort vorkommt. Läuft im Hintergrund, sonst steht Home Assistant so lange."""
        umkreis, themen = self._umkreis, self._suchthemen()

        def passt(text: str) -> bool:
            return bool(umkreis and umkreis.koennte(text)) or any(logik.thema_passt(t, text, "", "") for t in themen)

        return [f for f in eintraege if passt(f"{f['titel']} . {f['teaser']}")]

    async def _artikel_lesen(self, k: str, f: dict[str, Any], grenze: datetime) -> int:
        rechner = logik.rechner(f["link"])
        try:
            s = await self.netz.artikel(f["link"])
        except NetzFehler as err:
            versuche = (self.daten["geprueft"].get(k) or [0, 0, 0, 0])[3] + 1
            self._pruefung(k, "gesperrt" if err.endgueltig or versuche >= VERSUCHE else "fehler", rechner, versuche)
            return 0
        jetzt = dt_util.utcnow()
        datum = s["datum"] or f["datum"] or jetzt
        a = {"titel": s["titel"] or f["titel"], "teaser": (s["teaser"] or f["teaser"])[:500], "url": logik.adresse(s["url"]),
             "quelle": (f["quelle"] or s["quelle"] or rechner)[:60], "bild": _sicheres_bild(s["bild"] or f["bild"]),
             "datum": min(datum, jetzt).isoformat(timespec="seconds"), "dazu": jetzt.isoformat(timespec="seconds"),
             "text": s["text"][:400], "ganz": s["stand"] == "ok", "gelesen": False, "gemerkt": False, "auch": []}
        weg = await self.hass.async_add_executor_job(self._zuordnen, a)
        if not weg and not await self.hass.async_add_executor_job(_ist_deutsch, a):
            weg = "sprache"
        grund = (weg if weg else "bezahl" if s["stand"] == "bezahl" else "alt" if datum < grenze
                 else "kurz" if s["stand"] == "kurz" and not self.daten["einstellungen"]["kurze"] else "")
        if grund:
            self._pruefung(k, grund, rechner)
            return 0
        a["rubrik"] = s["rubrik"][:200]
        a["kategorie"] = _kategorie(a, a["rubrik"])
        self._quellen_lernen(rechner, s["feeds"], a["quelle"])
        if zwilling := self._zwilling(k, a, datum):
            self._auch(zwilling, {"quelle": a["quelle"], "url": a["url"], "titel": a["titel"]})
            self._pruefung(k, "doppelt", rechner)
            return 0
        if self._schon_gesehen(k, a, datum):
            self._pruefung(k, "gesehen", rechner)
            return 0
        a["gelesen"] = k in self.daten["lesestand"]
        self.daten["artikel"][k] = a
        return 1

    @staticmethod
    def _auch(a: dict[str, Any], x: dict[str, Any]) -> None:
        """Weitere Seite mit derselben Meldung am Artikel vermerken."""
        if x["url"] != a["url"] and all(y["url"] != x["url"] for y in a["auch"]):
            a["auch"].append(x)

    def _abdruck(self, k: str, a: dict[str, Any]) -> Any:
        """Woran eine Meldung wiederzuerkennen ist: Titel und Textanfang, dazu die Wörter für „dasselbe Ereignis“."""
        if k not in self._abdruecke:
            text = a["anfang"] if "anfang" in a else " ".join(t for art, t in a["text"] if art != "h")[:2500]
            self._abdruecke[k] = (logik.abdruck(a["titel"], text), logik.ereignis(a["titel"], a["teaser"]))
        return self._abdruecke[k]

    def _bekannt(self) -> frozenset[str]:
        """Orte und Suchwörter: Sie stehen in vielen Titeln und belegen nicht, dass es um dasselbe geht."""
        namen = [*(self._umkreis.drin if self._umkreis else ()), *(w for t in self._suchthemen() for w in t["worte"])]
        return logik.ereignis(" ".join(namen))[0]

    def _suche_gleichen(self, k: str, a: dict[str, Any], datum: datetime, bestand: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
        text, worte = self._abdruck(k, a)
        bekannt = self._bekannt()
        for k2, b in bestand.items():
            d = lesen.zeitpunkt(b["datum"])
            if k2 == k or not d:
                continue
            text_b, worte_b = self._abdruck(k2, b)
            abstand = abs(d - datum)
            if (abstand <= timedelta(days=2) and logik.gleiche_meldung(text, text_b, logik.rechner(a["url"]) == logik.rechner(b["url"]))
                    or abstand <= timedelta(hours=EREIGNIS_STUNDEN) and logik.gleiches_ereignis(worte, worte_b, bekannt)
                    or logik.wiederholung(a["titel"], text, b["titel"], text_b)):
                return b
        return None

    def _zwilling(self, k: str, a: dict[str, Any], datum: datetime) -> dict[str, Any] | None:
        return self._suche_gleichen(k, a, datum, self.daten["artikel"])

    def _schon_gesehen(self, k: str, a: dict[str, Any], datum: datetime) -> bool:
        """War die Meldung schon da und ist inzwischen als zu alt verschwunden?"""
        return self._suche_gleichen(k, a, datum, self.daten["gesehen"]) is not None

    def _quellen_lernen(self, rechner: str, feeds: list[str], name: str) -> None:
        """Feeds der Seiten, die passende freie Artikel hatten, künftig direkt mitlesen."""
        gelernt = [q for q in self.daten["quellen"] if q["von"] != "hand"]
        if not feeds or len(gelernt) >= QUELLEN_MAX or any(logik.rechner(q["url"]) == rechner for q in self.daten["quellen"]):
            return
        # Der kürzeste ist meist der allgemeine; Feeds zu einem einzelnen Artikel haben dessen Titel in der Adresse
        feed = next((x for x in sorted(feeds, key=len) if logik.oeffentlich(x) and "comment" not in x.lower()
                     and x.rsplit("/", 1)[-1].count("-") < 4), "")
        if feed and all(q["url"] != feed for q in self.daten["quellen"]):
            self.daten["quellen"].append({"id": uuid.uuid4().hex[:8], "url": feed, "name": name, "von": "gefunden", "an": True, "fehler": ""})

    def _aufraeumen(self) -> None:
        jetzt = dt_util.utcnow()
        grenze = (jetzt - timedelta(days=self.daten["einstellungen"]["tage"])).isoformat()
        artikel = {k: a for k, a in self.daten["artikel"].items() if a["gemerkt"] or a["datum"] >= grenze}
        if len(artikel) > ARTIKEL_MAX:
            weg = sorted((k for k, a in artikel.items() if not a["gemerkt"]), key=lambda k: artikel[k]["datum"])[:len(artikel) - ARTIKEL_MAX]
            for k in weg:
                artikel.pop(k)
        am = jetzt.isoformat(timespec="seconds")
        gesehen = self.daten["gesehen"]
        for k, a in self.daten["artikel"].items():
            if k not in artikel:  # merken, sonst käme er mit neuem Datum als neuer Artikel wieder
                gesehen[k] = {"titel": a["titel"], "teaser": a["teaser"][:200], "url": a["url"], "datum": a["datum"], "am": am,
                              "anfang": " ".join(t for art, t in a["text"] if art != "h")[:600]}
                self._abdruecke.pop(k, None)
                self._pruefung(k, "gesehen", logik.rechner(a["url"]))
        vergessen = (jetzt - timedelta(days=GESEHEN_TAGE)).isoformat()
        self.daten["gesehen"] = dict([(k, g) for k, g in gesehen.items() if g["am"] >= vergessen][-GESEHEN_MAX:])
        self.daten["lesestand"] = {k: z for k, z in self.daten["lesestand"].items() if z >= vergessen}
        self.daten["artikel"] = artikel
        self._abdruecke = {k: v for k, v in self._abdruecke.items() if k in artikel or k in self.daten["gesehen"]}
        alt = (jetzt - timedelta(days=max(21, self.daten["einstellungen"]["tage"] + 7))).isoformat()
        self.daten["geprueft"] = {k: v for k, v in self.daten["geprueft"].items() if v[1] >= alt}

    # ------------------------------------------------------------ Ansicht

    def sichtbar(self) -> list[tuple[str, dict[str, Any]]]:
        ohne = set(self.daten["einstellungen"]["ohne_kategorien"])
        aus = set(self.daten["aus"])
        return sorted(((k, a) for k, a in self.daten["artikel"].items()
                       if a["gemerkt"] or a["kategorie"] not in ohne and logik.rechner(a["url"]) not in aus),
                      key=lambda x: x[1]["datum"], reverse=True)

    @property
    def ansicht(self) -> dict[str, Any]:
        l, e = self.daten["lokal"], self.daten["einstellungen"]
        rueck = self._rueck
        if rueck and dt_util.utcnow() - rueck["zeit"] > timedelta(minutes=RUECKGAENGIG_MINUTEN):
            rueck = self._rueck = None
        gezaehlt = {g: 0 for g in GRUENDE}
        bezahl: dict[str, int] = {}
        for grund, _, rechner, _ in self.daten["geprueft"].values():
            if grund in gezaehlt:
                gezaehlt[grund] += 1
            if grund == "bezahl" and rechner:
                bezahl[rechner] = bezahl.get(rechner, 0) + 1
        drin = sorted(self._umkreis.drin.values(), key=lambda o: o["km"]) if self._umkreis else []
        km = {o["name"]: o["km"] for o in drin}
        return {
            "artikel": [{**{n: v for n, v in a.items() if n not in ("text", "rubrik")}, "id": k, "rechner": logik.rechner(a["url"]),
                         "km": km.get(a["orte"][0]) if a["orte"] else None} for k, a in self.sichtbar()],
            "themen": [{n: t[n] for n in ("id", "name", "worte", "ausschliessen", "lokal", "allgemein")} for t in self.daten["themen"]],
            "kategorien": {k: v["name"] for k, v in logik.KATEGORIEN.items()},
            "lokal": {"an": l["an"], "radius": l["radius"], "name": l["name"] or ((l["orte"] or {}).get("gemeinde") or "Zuhause"),
                      "zuhause": l["lat"] is None, "fehler": l["fehler"], "orte": [{"name": o["name"], "km": o["km"]} for o in drin]},
            "quellen": self.daten["quellen"], "aus": self.daten["aus"], "einstellungen": e,
            "ausgelassen": {**gezaehlt, "bezahl_bei": sorted(bezahl.items(), key=lambda x: -x[1])[:12]},
            "am": self.daten["am"], "fehler": self.daten["fehler"], "laeuft": self._laeuft,
            "rueckgaengig": len(rueck["ids"]) if rueck else 0,
        }

    def artikel(self, kennung: str) -> dict[str, Any]:
        a = self.daten["artikel"].get(kennung)
        if not a:
            raise ServiceValidationError("Diesen Artikel gibt es nicht mehr.")
        return {"id": kennung, "text": a["text"], "auch": a["auch"]}

    # ------------------------------------------------------------ Dienste

    async def async_dienst(self, name: str, d: dict[str, Any]) -> dict[str, Any]:
        return await getattr(self, f"_d_{name}")(d)

    async def _d_aktualisieren(self, d: dict[str, Any]) -> dict[str, Any]:
        r = await self.async_suchen()
        if self.daten["fehler"]:
            raise ServiceValidationError(self.daten["fehler"])
        return r

    async def _d_artikel_aendern(self, d: dict[str, Any]) -> dict[str, Any]:
        a = self.daten["artikel"].get(str(d.get("artikel") or ""))
        if not a:
            raise ServiceValidationError("Diesen Artikel gibt es nicht mehr.")
        for feld in ("gelesen", "gemerkt"):
            if feld in d:
                a[feld] = _wahr(d[feld])
        self._speichern(bald=True)
        return {"gelesen": a["gelesen"], "gemerkt": a["gemerkt"]}

    async def _d_alle_gelesen(self, d: dict[str, Any]) -> dict[str, Any]:
        if _wahr(d.get("rueckgaengig")):
            ids = (self._rueck or {}).get("ids") or []
            for k in ids:
                if a := self.daten["artikel"].get(k):
                    a["gelesen"] = False
            self._rueck = None
        else:
            wahl = d.get("artikel")
            wahl = wahl.split(",") if isinstance(wahl, str) else wahl
            ids = [k for k, a in self.sichtbar() if not a["gelesen"] and (wahl is None or k in wahl)]
            for k in ids:
                self.daten["artikel"][k]["gelesen"] = True
            alt = self._rueck
            if _wahr(d.get("sammeln")) and alt and dt_util.utcnow() - alt["zeit"] <= timedelta(minutes=RUECKGAENGIG_MINUTEN):
                # beim Scrollen kommen viele kleine Pakete: „Rückgängig“ holt sie zusammen zurück
                self._rueck = {"ids": list(dict.fromkeys([*alt["ids"], *ids])), "zeit": dt_util.utcnow() if ids else alt["zeit"]}
            else:
                self._rueck = {"ids": ids, "zeit": dt_util.utcnow()} if ids else None
        self._speichern(bald=True)
        return {"anzahl": len(ids)}

    def _thema(self, d: dict[str, Any]) -> dict[str, Any]:
        for t in self.daten["themen"]:
            if d.get("thema") and d["thema"] in (t["id"], t["name"]):
                return t
        raise ServiceValidationError("Diesen Eintrag gibt es nicht.")

    def _thema_lesen(self, d: dict[str, Any], alt: dict[str, Any]) -> dict[str, Any]:
        worte = logik.worte(d["worte"]) if "worte" in d else alt["worte"]
        if not worte:
            raise ServiceValidationError("Bitte mindestens ein Suchwort eingeben.")
        if any(len(w) < 2 for w in worte):
            raise ServiceValidationError("Ein Suchwort braucht mindestens zwei Zeichen.")
        name = " ".join(str(d["name"] if d.get("name") else alt["name"] if "name" not in d and alt["name"] else worte[0]).split())[:40]
        if any(t["name"].casefold() == name.casefold() and t["id"] != alt["id"] for t in self.daten["themen"]):
            raise ServiceValidationError(f"Den Eintrag „{name}“ gibt es schon.")
        neu = {"id": alt["id"], "name": name, "worte": worte,
               **{n: _wahr(d[n]) if n in d else alt[n] for n in ("ausschliessen", "lokal", "allgemein")}}
        if not (neu["lokal"] or neu["allgemein"]):
            raise ServiceValidationError("Bitte Lokalnews, News allgemein oder beides ankreuzen.")
        return neu

    async def _neue_regeln(self) -> None:
        self._wieder_pruefen()
        await self._neu_zuordnen()
        self._speichern(bald=True)
        self._anstossen()

    async def _d_thema_anlegen(self, d: dict[str, Any]) -> dict[str, Any]:
        if len(self.daten["themen"]) >= 30:
            raise ServiceValidationError("Mehr als 30 Einträge gehen nicht.")
        t = self._thema_lesen(d, {"id": uuid.uuid4().hex[:8], "name": "", "worte": [], "ausschliessen": False, "lokal": False, "allgemein": True})
        self.daten["themen"].append(t)
        await self._neue_regeln()
        return {"thema": t["id"]}

    async def _d_thema_aendern(self, d: dict[str, Any]) -> dict[str, Any]:
        t = self._thema(d)
        t.update(self._thema_lesen(d, t), gesucht=False)
        await self._neue_regeln()
        return {"thema": t["id"]}

    async def _d_thema_entfernen(self, d: dict[str, Any]) -> dict[str, Any]:
        t = self._thema(d)
        self.daten["themen"].remove(t)
        await self._neue_regeln()
        return {"entfernt": t["id"]}

    async def _d_umkreis(self, d: dict[str, Any]) -> dict[str, Any]:
        l = self.daten["lokal"]
        neu = dict(l)
        if "an" in d:
            neu["an"] = _wahr(d["an"])
        if "radius" in d:
            neu["radius"] = round(_zahl(d["radius"], 0.5, RADIUS_MAX, "Umkreis in Kilometern"), 1)
        if _wahr(d.get("zuhause")):
            neu.update(lat=None, lon=None, name="")
        elif "lat" in d or "lon" in d:
            neu.update(lat=_zahl(d.get("lat"), -90, 90, "Breitengrad"), lon=_zahl(d.get("lon"), -180, 180, "Längengrad"),
                       name=" ".join(str(d.get("name") or "Eigener Punkt").split())[:80])
        l.update(neu)
        await self._orte_holen()
        self._umkreis_bauen()
        await self._neue_regeln()
        if l["an"] and l["fehler"]:
            raise ServiceValidationError(l["fehler"])
        return {"orte": len(self._umkreis.drin) if self._umkreis else 0}

    async def _d_einstellungen(self, d: dict[str, Any]) -> dict[str, Any]:
        e = dict(self.daten["einstellungen"])
        if "minuten" in d:
            e["minuten"] = int(_zahl(d["minuten"], MINUTEN_MIN, 1440, "Minuten"))
        if "tage" in d:
            e["tage"] = int(_zahl(d["tage"], 1, 30, "Tage"))
        if "kurze" in d:
            e["kurze"] = _wahr(d["kurze"])
            weg = {"kurz"} if e["kurze"] else set()
            self.daten["geprueft"] = {k: v for k, v in self.daten["geprueft"].items() if v[0] not in weg}
            if not e["kurze"]:
                self.daten["artikel"] = {k: a for k, a in self.daten["artikel"].items() if a["ganz"] or a["gemerkt"]}
        if "ohne_kategorien" in d:
            w = d["ohne_kategorien"]
            w = w.split(",") if isinstance(w, str) else w or []
            e["ohne_kategorien"] = [k for k in logik.KATEGORIEN if k in {str(x).strip() for x in w}]
        self.daten["einstellungen"] = e
        self._aufraeumen()
        self._speichern(bald=True)
        return e

    async def _d_quelle_hinzufuegen(self, d: dict[str, Any]) -> dict[str, Any]:
        link = str(d.get("link") or "").strip()
        link = link if "://" in link else f"https://{link}"
        if not logik.oeffentlich(link):
            raise ServiceValidationError("Bitte die Adresse einer Webseite eingeben.")
        try:
            url = await self.netz.feed_finden(link)
        except NetzFehler as err:
            raise ServiceValidationError(str(err)) from err
        if alt := next((q for q in self.daten["quellen"] if q["url"] == url), None):
            alt.update(von="hand", an=True)
            q = alt
        else:
            q = {"id": uuid.uuid4().hex[:8], "url": url, "name": " ".join(str(d.get("name") or logik.rechner(url)).split())[:60],
                 "von": "hand", "an": True, "fehler": ""}
            self.daten["quellen"].append(q)
        self._speichern(bald=True)
        self._anstossen()
        return {"quelle": q["id"], "url": url}

    async def _d_quelle_aendern(self, d: dict[str, Any]) -> dict[str, Any]:
        """Quelle an/aus oder entfernen; mit ``seite`` alle Artikel einer Webseite aus- oder wieder einblenden."""
        if seite := str(d.get("seite") or "").strip().lower():
            aus = [s for s in self.daten["aus"] if s != seite]
            self.daten["aus"] = sorted([*aus, seite]) if _wahr(d.get("ausblenden", True)) else aus
        else:
            q = next((q for q in self.daten["quellen"] if q["id"] == d.get("quelle")), None)
            if not q:
                raise ServiceValidationError("Diese Quelle gibt es nicht.")
            if _wahr(d.get("entfernen")):
                self.daten["quellen"].remove(q)
            elif "an" in d:
                q["an"] = _wahr(d["an"])
        self._speichern(bald=True)
        return {"ausgeblendet": self.daten["aus"]}


def _ist_deutsch(a: dict[str, Any]) -> bool:
    return logik.deutsch(a["titel"], a["teaser"], " ".join(t for _, t in a["text"]))


def _sicheres_bild(url: str) -> str:
    url = url.strip()
    if url.startswith("//"):
        url = "https:" + url
    if url.startswith("http://"):
        url = "https://" + url[7:]
    return url if logik.oeffentlich(url) and len(url) < 1500 else ""
