import time

import pytest

from custom_components.pebs_news import lesen

SATZ = "Das ist ein ausreichend langer Satz über die Baustelle in der Ortsmitte, damit ein Absatz entsteht. "


def seite(inhalt, kopf="", url="https://blatt.example/artikel"):
    return lesen.seite(f"<html><head><title>T</title>{kopf}</head><body>{inhalt}</body></html>", url)


def artikel(n=6, mehr=""):
    return "<nav><p>" + SATZ * 2 + "</p></nav><main><article><h1>Titel</h1>" + "".join(f"<div class='absatz'><p>{i}. {SATZ}</p></div>" for i in range(n)) \
        + mehr + "</article></main><footer><p>" + SATZ * 3 + "</p></footer>"


def test_ganzer_text_ohne_drumherum():
    s = seite(artikel(mehr="<h2>Zwischentitel</h2><ul><li>Punkt eins</li><li>Punkt zwei</li></ul><div class='related-teaser'><p>" + SATZ
                      + "Teaser</p></div><p>Lesen Sie auch: anderes</p><p>Schluss. " + SATZ + "</p>"),
              "<meta property='og:title' content='Großer &amp; kleiner Titel'><meta property='og:image' content='/b.jpg'>"
              "<link rel='alternate' type='application/rss+xml' href='/feed.xml'>")
    assert s["stand"] == "ok" and s["titel"] == "Großer & kleiner Titel"
    arten = [a for a, _ in s["text"]]
    assert arten == ["p"] * 6 + ["h", "li", "li", "p"]
    assert not any("Teaser" in t or "Lesen Sie" in t for _, t in s["text"])
    assert s["bild"] == "https://blatt.example/b.jpg" and s["feeds"] == ["https://blatt.example/feed.xml"]


@pytest.mark.parametrize("kopf,mehr,url", [
    ("<script type='application/ld+json'>{\"@type\":\"NewsArticle\",\"isAccessibleForFree\":\"False\"}</script>", "", "https://b.example/a"),
    ("<script type='application/ld+json'>{\"@graph\":[{\"@type\":\"NewsArticle\",\"hasPart\":{\"isAccessibleForFree\":false}}]}</script>", "", "https://b.example/a"),
    ("<meta property='article:content_tier' content='locked'>", "", "https://b.example/a"),
    ("", "<div class='x'>Sie haben bereits ein Abo? Anmelden</div>", "https://b.example/a"),
    ("", "<div>Jetzt mit BT+ weiterlesen</div>", "https://b.example/a"),
    ("", "", "https://b.example/plus/lokales/a"),
])
def test_bezahlartikel(kopf, mehr, url):
    assert seite(artikel(3, mehr), kopf, url)["stand"] == "bezahl"


def test_werbung_fuer_abo_macht_freien_artikel_nicht_zum_bezahlartikel():
    assert seite(artikel(25, "<div>Sie haben bereits ein Abo? Anmelden</div>"))["stand"] == "ok"
    frei = "<script type='application/ld+json'>{\"@type\":\"NewsArticle\",\"isAccessibleForFree\":true}</script>"
    assert seite(artikel(), frei)["stand"] == "ok"


def test_kurz_und_text_aus_seitendaten():
    assert seite("<p>Nur ein Video.</p>")["stand"] == "kurz"
    ld = "<script type='application/ld+json'>{\"@type\":\"NewsArticle\",\"headline\":\"H\",\"datePublished\":\"2026-12-24T10:00:00+0100\",\"articleBody\":\"" + SATZ * 20 + "\"}</script>"
    s = seite("<div>leer</div>", ld)
    assert s["stand"] == "ok" and len(s["text"]) == 5 and s["datum"].hour == 9


def test_uebersichtsseite_ist_kein_artikel():
    assert seite(artikel(), "<meta property='og:type' content='website'>")["stand"] == "kurz"
    assert seite(artikel(), "<meta property='og:title' content='Blatt'><meta property='og:site_name' content='Blatt'>")["stand"] == "kurz"
    assert seite(artikel(), "<meta property='og:type' content='article'>")["stand"] == "ok"


def test_kaputtes_html_und_tiefe_schachtelung():
    assert lesen.seite("<div>" * 5000 + "<p>" + SATZ * 5, "https://a.example/")["stand"] in ("ok", "kurz")
    assert lesen.seite("", "https://a.example/")["stand"] == "kurz"


def test_feed():
    atom = "<feed xmlns='http://www.w3.org/2005/Atom'><entry><title>A &amp; B</title><link href='https://a.example/1'/><updated>2026-12-24T10:00:00Z</updated><summary>&lt;p&gt;Kurz&lt;/p&gt;</summary></entry></feed>"
    e = lesen.feed(atom)[0]
    assert (e["titel"], e["link"], e["teaser"], e["datum"].hour) == ("A & B", "https://a.example/1", "Kurz", 10)
    for falsch in ("<html></html>", "nix", "<!DOCTYPE x [<!ENTITY a 'b'>]><rss/>"):
        with pytest.raises(ValueError):
            lesen.feed(falsch)
    assert lesen.ziel("http://www.bing.com/news/apiclick.aspx?url=https%3a%2f%2fa.example%2fx%3fb%3d1&c=2") == "https://a.example/x?b=1"


def test_grosse_verschachtelte_seite_geht_schnell():
    anfang = time.perf_counter()
    lesen.seite("<body>" + "<div>" * 300 + f"<div><a>x</a><p>{SATZ}</p></div>" * 8000, "https://a.example/x")
    assert time.perf_counter() - anfang < 10
