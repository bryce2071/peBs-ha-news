import asyncio
from datetime import timedelta
import json

from conftest import JETZT, ConfigEntry, ServiceValidationError
import pytest

from custom_components.pebs_news import netz as netz_modul
from custom_components.pebs_news.kern import NewsKern

SATZ = "In diesem Absatz steht genug über den Ablauf des Tages, damit er als Text erkannt wird. "


def html(titel, text, kopf=""):
    return f"<html><head><meta property='og:title' content='{titel}'>{kopf}</head><body><article>" + "".join(f"<p>{text} {i} {SATZ}</p>" for i in range(5)) + "</article></body></html>"


@pytest.fixture(autouse=True)
def ohne_pausen(monkeypatch):
    echt = asyncio.sleep
    monkeypatch.setattr(netz_modul.asyncio, "sleep", lambda s: echt(0))


def bauen(hass):
    n = hass.netz
    n.orte = json.dumps({"elements": [
        {"type": "node", "lat": 48.5, "lon": 9.501, "tags": {"name": "Musterdorf", "place": "village"}},
        {"type": "node", "lat": 48.5, "lon": 9.572, "tags": {"name": "Musterbrunn", "place": "town", "population": "55000"}},
        {"type": "relation", "tags": {"name": "Musterdorf", "admin_level": "8"}},
        {"type": "relation", "tags": {"name": "Landkreis Musterfeld", "admin_level": "6"}},
        {"type": "relation", "tags": {"name": "Baden-Württemberg", "admin_level": "4"}}]})
    n.suche = {"Musterdorf": [("Kopie", "https://sieben.example/kopie", "x"), ("Fest", "https://eins.example/fest", "x"), ("Abo", "https://zwei.example/abo", "x"), ("Fremd", "https://drei.example/fremd", "x"),
                            ("Umleitung", "https://vier.example/um", "x"), ("Weg", "https://fuenf.example/weg", "x"), ("Verboten", "https://sechs.example/v", "x")],
               "BVB": [("BVB siegt", "https://eins.example/bvb", "x")]}
    n.seiten = {
        "https://eins.example/fest": html("Fest in Musterdorf", "Alle feiern in Musterdorf.", "<link rel='alternate' type='application/rss+xml' href='/rss'>"),
        "https://eins.example/bvb": html("BVB siegt", "Der BVB trifft im Stadion, der Trainer jubelt."),
        "https://zwei.example/abo": html("Abo in Musterdorf", "Text", "<meta property='article:content_tier' content='locked'>"),
        "https://drei.example/fremd": html("Anderswo", "Nichts von hier."),
        "https://vier.example/um": "-> http://192.168.1.1/geheim",
        "https://sechs.example/robots.txt": "User-agent: *\nDisallow: /",
        "https://sechs.example/v": html("Musterdorf", "verboten"),
        "https://sieben.example/kopie": html("Großes Fest", "Alle feiern in Musterdorf."),
    }
    return NewsKern(hass, ConfigEntry())


async def ruhe(kern):
    while offen := [a for a in kern.entry.aufgaben if not a.done()]:
        await asyncio.gather(*offen)


def test_ganzer_ablauf(hass):
    async def los():
        kern = bauen(hass)
        await kern.async_laden()
        assert await kern.async_suchen() == {"neu": 1}
        a = kern.ansicht
        assert len(a["artikel"]) == 1
        eins = a["artikel"][0]
        assert eins["orte"] == ["Musterdorf"] and eins["quelle"] == "Testblatt" and "text" not in eins and len(eins["auch"]) == 1
        assert len(kern.artikel(eins["id"])["text"]) == 5
        g = a["ausgelassen"]
        assert (g["bezahl"], g["fremd"], g["gesperrt"], g["bezahl_bei"]) == (1, 1, 3, [("zwei.example", 1)])
        assert not any("192.168" in u for u, _ in hass.netz.abrufe)
        assert a["quellen"][0]["url"] == "https://eins.example/rss" and a["lokal"]["name"] == "Musterdorf"
        # zweiter Lauf holt keine Seite noch einmal
        vorher = sum(u.endswith("/fest") for u, _ in hass.netz.abrufe)
        assert await kern.async_suchen() == {"neu": 0}
        assert sum(u.endswith("/fest") for u, _ in hass.netz.abrufe) == vorher

        # Thema dazu, dann beide Bereiche filtern
        t = (await kern.async_dienst("thema_anlegen", {"worte": "BVB"}))["thema"]
        await ruhe(kern)
        assert {x["titel"]: (x["orte"], x["themen"]) for x in kern.ansicht["artikel"]} == {"Fest in Musterdorf": (["Musterdorf"], []), "BVB siegt": ([], [t])}
        assert next(x for x in kern.ansicht["artikel"] if x["themen"])["kategorie"] == "sport"
        f = (await kern.async_dienst("thema_anlegen", {"worte": "feiern, trifft", "ausschliessen": True, "lokal": True, "allgemein": False}))["thema"]
        await ruhe(kern)
        assert [x["titel"] for x in kern.ansicht["artikel"]] == ["BVB siegt"] and kern.ansicht["ausgelassen"]["gefiltert"] == 2
        await kern.async_dienst("thema_aendern", {"thema": f, "lokal": False, "allgemein": True})
        await ruhe(kern)
        assert [x["titel"] for x in kern.ansicht["artikel"]] == ["Fest in Musterdorf"]
        await kern.async_dienst("thema_entfernen", {"thema": f})
        await ruhe(kern)
        assert len(kern.ansicht["artikel"]) == 2

        # Lesestand
        assert await kern.async_dienst("alle_gelesen", {}) == {"anzahl": 2}
        assert all(x["gelesen"] for x in kern.ansicht["artikel"]) and kern.ansicht["rueckgaengig"] == 2
        await kern.async_dienst("alle_gelesen", {"rueckgaengig": True})
        assert not any(x["gelesen"] for x in kern.ansicht["artikel"])
        # Beim Scrollen: mehrere Pakete, ein gemeinsames „Rückgängig“
        for x in list(kern.ansicht["artikel"]):
            assert await kern.async_dienst("alle_gelesen", {"artikel": [x["id"]], "sammeln": True}) == {"anzahl": 1}
        assert kern.ansicht["rueckgaengig"] == 2
        assert await kern.async_dienst("alle_gelesen", {"artikel": [], "sammeln": True}) == {"anzahl": 0}
        assert kern.ansicht["rueckgaengig"] == 2
        await kern.async_dienst("alle_gelesen", {"rueckgaengig": True})
        assert not any(x["gelesen"] for x in kern.ansicht["artikel"])
        await kern.async_dienst("einstellungen", {"ohne_kategorien": "sport"})
        assert [x["titel"] for x in kern.ansicht["artikel"]] == ["Fest in Musterdorf"]
        await kern.async_dienst("quelle_aendern", {"seite": "eins.example"})
        assert kern.ansicht["artikel"] == []

        # Umkreis aus: gemerkte bleiben
        await kern.async_dienst("quelle_aendern", {"seite": "eins.example", "ausblenden": False})
        await kern.async_dienst("umkreis", {"an": False})
        await ruhe(kern)
        assert kern.ansicht["artikel"] == [] and kern.ansicht["lokal"]["orte"] == []
        await kern.async_stop()
        zweiter = NewsKern(hass, ConfigEntry())
        await zweiter.async_laden()
        assert zweiter.ansicht["themen"][0]["worte"] == ["BVB"]
        json.dumps(zweiter.ansicht)

    asyncio.run(los())


def test_kategorien_neu_beim_laden(hass):
    async def los():
        a = {"teaser": "", "url": "https://a.example/x", "quelle": "A", "bild": "", "datum": "2026-01-01T10:00:00+00:00", "dazu": "2026-01-01T10:00:00+00:00",
             "text": [["p", "Das ist der Text und er ist auf Deutsch."]], "ganz": True, "gelesen": True, "gemerkt": True, "auch": [], "orte": [], "themen": []}
        alt = {"artikel": {"1": {**a, "titel": "Dynamo Dresden gegen Stuttgart", "kategorie": "gesundheit"},
                           "2": {**a, "titel": "Etwas anderes", "kategorie": "kultur"}}}
        kern = NewsKern(hass, ConfigEntry())
        await kern._store.async_save(alt)
        await kern.async_laden()
        art = kern.daten["artikel"]
        assert art["1"]["kategorie"] == "sport" and art["1"]["gelesen"]
        assert art["2"]["kategorie"] == "kultur"  # nichts erkannt, Rubrik unbekannt: bleibt
        art["1"]["kategorie"] = "kultur"
        await kern.async_stop()
        zweiter = NewsKern(hass, ConfigEntry())
        await zweiter.async_laden()
        assert zweiter.daten["artikel"]["1"]["kategorie"] == "kultur"  # nur einmal je Stand

    asyncio.run(los())


def test_fehleingaben(hass):
    async def los():
        kern = bauen(hass)
        for dienst, daten in (("thema_anlegen", {"worte": " , "}), ("thema_anlegen", {"worte": "abc", "allgemein": False}), ("umkreis", {"radius": "viel"}),
                              ("umkreis", {"radius": 100}), ("einstellungen", {"minuten": 1}), ("quelle_hinzufuegen", {"link": "http://192.168.1.1"}),
                              ("artikel_aendern", {"artikel": "x"}), ("thema_entfernen", {"thema": "x"})):
            with pytest.raises(ServiceValidationError):
                await kern.async_dienst(dienst, daten)

    asyncio.run(los())


def test_suche_faellt_aus(hass):
    async def los():
        kern = bauen(hass)
        hass.netz.orte = "kaputt"
        await kern.async_suchen()
        assert "Orte im Umkreis" in kern.ansicht["lokal"]["fehler"]

    asyncio.run(los())


def _gespeichert(titel, tage, nr, gelesen=False, text=None):
    d = (JETZT - timedelta(days=tage)).isoformat(timespec="seconds")
    return {"titel": titel, "teaser": "", "url": f"https://a{nr}.example/x", "quelle": f"Blatt {nr}", "bild": "", "datum": d, "dazu": d, "kategorie": "sonstiges", "rubrik": "",
            "text": [["p", text or f"Das ist der {nr}. Text und er ist auf Deutsch. {SATZ}"]], "ganz": True, "gelesen": gelesen, "gemerkt": False, "auch": [], "orte": ["Musterdorf"], "themen": []}


def test_altes_kommt_nicht_wieder(hass):
    async def los():
        kern = bauen(hass)
        await kern.async_laden()
        await kern.async_suchen()
        k, a = next(iter(kern.daten["artikel"].items()))
        a["gelesen"] = True
        a["datum"] = (JETZT - timedelta(days=3)).isoformat(timespec="seconds")
        kern._aufraeumen()
        assert not kern.daten["artikel"] and k in kern.daten["gesehen"]
        # dieselbe Adresse, und derselbe Artikel unter neuer Adresse mit neuem Datum
        hass.netz.suche["Musterdorf"].append(("Fest", "https://acht.example/neu", "x"))
        hass.netz.seiten["https://acht.example/neu"] = hass.netz.seiten["https://eins.example/fest"]
        assert await kern.async_suchen() == {"neu": 0}
        assert kern.daten["geprueft"][k][0] == "gesehen"
        json.dumps(kern.daten)

    asyncio.run(los())


def test_gelesen_uebersteht_neue_regeln(hass):
    async def los():
        kern = bauen(hass)
        await kern.async_laden()
        await kern.async_suchen()
        await kern.async_dienst("alle_gelesen", {})
        f = (await kern.async_dienst("thema_anlegen", {"worte": "feiern", "ausschliessen": True, "lokal": True, "allgemein": False}))["thema"]
        await ruhe(kern)
        assert kern.ansicht["artikel"] == []
        await kern.async_dienst("thema_entfernen", {"thema": f})
        await ruhe(kern)
        assert [x["gelesen"] for x in kern.ansicht["artikel"]] == [True]

    asyncio.run(los())


def test_bestand_zusammenlegen(hass):
    async def los():
        kern = NewsKern(hass, ConfigEntry())
        await kern._store.async_save({"einstellungen": {"tage": 7}, "artikel": {
            "1": _gespeichert("Weihnachtsbaum löst Unfall auf L99b aus", 1, 1, gelesen=True),
            "2": _gespeichert("Fliegender Weihnachtsbaum verursacht Unfall auf L99b", 0.8, 2),
            "3": _gespeichert("Sieben Heilbäder im Land", 5, 3, gelesen=True, text="Moor und Quellen sind im ganzen Land bekannt. " + SATZ),
            "4": _gespeichert("Sieben Heilbäder im Land", 0.5, 4, text="Moor und Quellen sind im ganzen Land bekannt. " + SATZ)}})
        await kern.async_laden()
        assert {k: a["gelesen"] for k, a in kern.daten["artikel"].items()} == {"1": True, "3": True}
        assert kern.ansicht["ausgelassen"]["doppelt"] == 2
        assert kern.artikel("1")["auch"][0]["titel"].startswith("Fliegender")
        await kern.async_dienst("einstellungen", {"tage": 2})
        assert set(kern.daten["artikel"]) == {"1"} and set(kern.daten["gesehen"]) == {"3"}

    asyncio.run(los())


def test_vorauswahl_der_feeds_im_hintergrund(hass):
    """Die Vorauswahl läuft nicht im Hauptablauf – sonst steht Home Assistant so lange."""
    async def los():
        kern = bauen(hass)
        await kern.async_laden()
        await kern.async_suchen()
        kern.daten["quellen"] = [{"id": "x", "url": "https://zehn.example/feed", "name": "x", "von": "gefunden", "an": True, "fehler": ""}]

        async def feed(url):
            return [{"titel": "Fest in Musterdorf", "teaser": "", "link": "a"}, {"titel": "Anderswo", "teaser": "", "link": "b"}]

        kern.netz.feed = feed
        echt, namen = hass.async_add_executor_job, []

        def merken(f, *a):
            namen.append(getattr(f, "__name__", ""))
            return echt(f, *a)

        hass.async_add_executor_job = merken
        funde, _ = await kern._funde()
        assert "_vorauswahl" in namen
        assert "a" in [f["link"] for f in funde] and "b" not in [f["link"] for f in funde]

    asyncio.run(los())
