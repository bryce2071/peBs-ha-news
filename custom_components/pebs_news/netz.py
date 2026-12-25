"""Abrufe im Internet: Suche, Feeds, Artikelseiten, Orte.

Höflich und offen erkennbar: eigene Kennung, robots.txt wird beachtet, Pausen zwischen zwei Abrufen beim selben Anbieter.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any
from urllib.parse import quote, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from . import lesen, logik
from .const import AGENT, KENNUNG, MSN_URL, NOMINATIM_URL, OVERPASS_URLS, SEITE_MAX, SUCH_PAUSE, SUCHE_URL, UMLAND_KM

_ZEIT = aiohttp.ClientTimeout(total=25)


class NetzFehler(Exception):
    """``endgueltig``: Ein neuer Versuch hilft nicht (gesperrt, gelöscht)."""

    def __init__(self, text: str, endgueltig: bool = False) -> None:
        super().__init__(text)
        self.endgueltig = endgueltig


class Netz:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._robots: dict[str, tuple[float, RobotFileParser | None]] = {}
        self._reihe: dict[str, asyncio.Lock] = {}

    async def _holen(self, url: str, params: dict[str, str] | None = None, daten: dict[str, str] | None = None,
                     zeit: Any = _ZEIT) -> tuple[bytes, str, str]:
        """Inhalt, Zeichensatz und endgültige Adresse. Weiterleitungen einzeln, damit keine ins Heimnetz führt."""
        netz = async_get_clientsession(self.hass)
        kopf = {"User-Agent": AGENT, "Accept-Language": "de-DE,de;q=0.9"}
        try:
            for _ in range(6):
                if not logik.oeffentlich(url):
                    raise NetzFehler("Adresse nicht erlaubt", True)
                async with netz.request("POST" if daten else "GET", url, params=params, data=daten, headers=kopf, timeout=zeit,
                                        allow_redirects=False) as r:
                    if r.status in (301, 302, 303, 307, 308) and r.headers.get("Location"):
                        url, params = urljoin(str(r.url), r.headers["Location"]), None
                        continue
                    if r.status != 200:
                        raise NetzFehler(f"Antwort {r.status}", r.status in (401, 402, 403, 404, 410, 451))
                    inhalt = bytearray()
                    async for stueck in r.content.iter_chunked(65536):
                        inhalt += stueck
                        if len(inhalt) > SEITE_MAX:
                            raise NetzFehler("Seite zu groß", True)
                    return bytes(inhalt), r.charset or "", str(r.url)
        except (aiohttp.ClientError, asyncio.TimeoutError, UnicodeError, ValueError) as err:
            raise NetzFehler(f"nicht erreichbar ({type(err).__name__})") from err
        raise NetzFehler("zu viele Weiterleitungen", True)

    async def _erlaubt(self, url: str) -> bool:
        t = urlsplit(url)
        wurzel = f"{t.scheme}://{t.netloc}"
        alt = self._robots.get(wurzel)
        if not alt or time.monotonic() - alt[0] > 86400:
            regeln: RobotFileParser | None = RobotFileParser()
            try:
                inhalt, *_ = await self._holen(f"{wurzel}/robots.txt")
                regeln.parse(inhalt.decode("utf-8", "replace").splitlines())
            except NetzFehler:
                regeln = None  # keine Regeln hinterlegt
            alt = self._robots[wurzel] = (time.monotonic(), regeln)
        return alt[1] is None or alt[1].can_fetch(KENNUNG, url)

    async def _in_ruhe(self, rechner: str, pause: float, arbeit: Any) -> Any:
        """Beim selben Anbieter nacheinander und mit Pause."""
        async with self._reihe.setdefault(rechner, asyncio.Lock()):
            try:
                return await arbeit()
            finally:
                await asyncio.sleep(pause)

    # ------------------------------------------------------------ Suche und Feeds

    async def suche(self, anfrage: str, woche: bool = False) -> list[dict[str, Any]]:
        params = {"q": anfrage, "format": "rss", "cc": "de", "setlang": "de", "mkt": "de-DE",
                  "qft": 'interval="8"' if woche else 'sortbydate="1"'}

        async def los() -> list[dict[str, Any]]:
            inhalt, *_ = await self._holen(SUCHE_URL, params)
            try:
                funde = await self.hass.async_add_executor_job(lesen.feed, inhalt)
            except ValueError as err:
                raise NetzFehler("Die Suche hat nichts Lesbares geliefert") from err
            for f in funde:
                f["link"] = lesen.ziel(f["link"])
                f["quelle"] = re.sub(r"\s+(?:via|on|auf) MSN$", "", f["quelle"])
            return funde

        return await self._in_ruhe("suche", SUCH_PAUSE, los)

    async def feed(self, url: str) -> list[dict[str, Any]]:
        async def los() -> list[dict[str, Any]]:
            if not await self._erlaubt(url):
                raise NetzFehler("Die Seite möchte nicht automatisch gelesen werden", True)
            inhalt, *_ = await self._holen(url)
            try:
                funde = await self.hass.async_add_executor_job(lesen.feed, inhalt)
            except ValueError as err:
                raise NetzFehler("kein lesbarer Feed", True) from err
            for f in funde:
                f["link"] = urljoin(url, f["link"])
            return funde

        return await self._in_ruhe(logik.rechner(url), 0.5, los)

    async def feed_finden(self, url: str) -> str:
        """Zu einer Webseite ihren Feed finden; eine Feed-Adresse bleibt, wie sie ist."""
        inhalt, zeichen, ende = await self._holen(url)
        try:
            await self.hass.async_add_executor_job(lesen.feed, inhalt)
            return ende
        except ValueError:
            pass
        gefunden = (await self.hass.async_add_executor_job(lesen.seite, _text(inhalt, zeichen), ende))["feeds"]
        for f in [*gefunden, urljoin(ende, "/feed"), urljoin(ende, "/rss"), urljoin(ende, "/rss.xml"), ende.rstrip("/") + "/rss"]:
            try:
                await self.feed(f)
                return f
            except NetzFehler:
                continue
        raise NetzFehler("Auf dieser Seite gibt es keinen Nachrichten-Feed (RSS).", True)

    # ------------------------------------------------------------ Artikel

    async def artikel(self, url: str) -> dict[str, Any]:
        async def los() -> dict[str, Any]:
            if logik.rechner(url).endswith("msn.com"):
                m = re.search(r"/(?:ar|vi|ss)-([A-Za-z0-9]+)", url)
                if not m or "/ar-" not in url:
                    raise NetzFehler("kein Artikel", True)
                inhalt, *_ = await self._holen(MSN_URL + quote(m.group(1)))
                try:
                    return {**lesen.msn(json.loads(inhalt)), "url": url}
                except (ValueError, AttributeError) as err:
                    raise NetzFehler("Artikel nicht lesbar", True) from err
            if not await self._erlaubt(url):
                raise NetzFehler("Die Seite möchte nicht automatisch gelesen werden", True)
            inhalt, zeichen, ende = await self._holen(url)
            return {**await self.hass.async_add_executor_job(lesen.seite, _text(inhalt, zeichen), ende), "url": ende}

        return await self._in_ruhe(logik.rechner(url), 0.8, los)

    # ------------------------------------------------------------ Orte (OpenStreetMap)

    async def ortssuche(self, text: str) -> list[dict[str, Any]]:
        inhalt, *_ = await self._in_ruhe("nominatim", 1.0, lambda: self._holen(
            NOMINATIM_URL, {"q": text, "format": "jsonv2", "limit": "6", "accept-language": "de", "countrycodes": "de,at,ch,fr,lu"}))
        return [{"name": str(x.get("name") or x["display_name"].split(",")[0])[:80], "genau": str(x["display_name"])[:160],
                 "lat": round(float(x["lat"]), 4), "lon": round(float(x["lon"]), 4)} for x in json.loads(inhalt)]

    async def orte(self, lat: float, lon: float, radius: float) -> dict[str, Any]:
        """Orte im Umkreis und im Umland, dazu Gemeinde, Landkreis und Bundesland des Mittelpunkts."""
        mitte = f"{lat:.3f},{lon:.3f}"  # auf rund 100 m gerundet
        frage = (f"[out:json][timeout:50];(node(around:{int(radius * 1000)},{mitte})[place~\"^(city|town|village|suburb)$\"][name];"
                 f"node(around:{int((radius + UMLAND_KM) * 1000)},{mitte})[place~\"^(city|town|village)$\"][name];);out tags center;"
                 f"is_in({mitte})->.a;rel(pivot.a)[boundary=administrative][admin_level~\"^(4|6|8)$\"][name];out tags;")
        fehler: Exception | None = None
        for url in OVERPASS_URLS:
            try:
                inhalt, *_ = await self._holen(url, daten={"data": frage}, zeit=aiohttp.ClientTimeout(total=70))
                daten = json.loads(inhalt)
                if daten.get("remark") and not daten.get("elements"):
                    raise NetzFehler(str(daten["remark"])[:120])
                return _orte(daten, lat, lon)
            except (NetzFehler, ValueError, KeyError, TypeError) as err:
                fehler = err
        raise NetzFehler(f"Die Orte im Umkreis lassen sich gerade nicht abrufen ({fehler}).")


def _orte(daten: dict[str, Any], lat: float, lon: float) -> dict[str, Any]:
    orte: list[dict[str, Any]] = []
    ebene: dict[str, str] = {}
    for e in daten["elements"]:
        t = e.get("tags") or {}
        if e["type"] == "node":
            zahl = re.sub(r"\D", "", str(t.get("population") or ""))
            orte.append({"name": t["name"].split(" (")[0].strip(), "art": t["place"], "einwohner": int(zahl or 0),
                         "km": round(logik.entfernung(lat, lon, float(e["lat"]), float(e["lon"])), 1)})
        elif t.get("admin_level"):
            ebene[t["admin_level"]] = t["name"]
    gemeinde = ebene.get("8") or ebene.get("6") or ""
    if gemeinde:
        eigen = next((o for o in sorted(orte, key=lambda o: o["km"]) if o["name"] == gemeinde), None)
        if eigen:
            eigen["eigen"] = True
        else:
            orte.append({"name": gemeinde, "art": "town", "einwohner": 0, "km": 0.0, "eigen": True})
    if not orte:
        raise NetzFehler("keine Orte gefunden")
    return {"orte": sorted(orte, key=lambda o: o["km"]), "gemeinde": gemeinde, "kreise": [ebene["6"]] if ebene.get("6") else [],
            "land": ebene.get("4") or ""}


def _text(inhalt: bytes, zeichen: str) -> str:
    if not zeichen:
        m = re.search(rb"charset=[\"']?([\w-]+)", inhalt[:3000])
        zeichen = m.group(1).decode() if m else "utf-8"
    try:
        return inhalt.decode(zeichen, "replace")
    except LookupError:
        return inhalt.decode("utf-8", "replace")
