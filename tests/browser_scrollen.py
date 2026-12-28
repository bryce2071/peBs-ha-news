"""Scrollen im echten Browser prüfen (von Hand, braucht Playwright mit Chromium): python tests/browser_scrollen.py"""

from pathlib import Path

from playwright.sync_api import sync_playwright

KARTE = Path(__file__).parents[1] / "custom_components/pebs_news/frontend/pebs-news-karte.js"
SEITE = """<!DOCTYPE html><meta name=viewport content="width=device-width"><style>body{margin:0}:root{--header-height:56px}
header{position:fixed;top:0;left:0;right:0;height:56px;background:#eee;z-index:9}main{padding-top:56px}</style><header>News</header><main></main>"""
START = """(n) => {
  customElements.get("ha-card") || customElements.define("ha-card", class extends HTMLElement { connectedCallback() { this.style.display = "block"; } });
  customElements.get("ha-icon") || customElements.define("ha-icon", class extends HTMLElement { connectedCallback() { this.style.cssText += "display:inline-block;width:18px;height:18px"; } });
  const s = window.S = { rufe: [], rueck: [], artikel: Array.from({ length: n }, (_, i) => ({ id: "a" + i, titel: "Fest in Musterdorf Nummer " + i, teaser: "", url: "https://eins.example/" + i,
    quelle: "Eins", rechner: "eins.example", datum: new Date(Date.now() - i * 60000).toISOString(), bild: "", kategorie: i % 2 ? "sport" : "polizei", orte: ["Musterdorf"], km: 3, themen: [], auch: [], ganz: true, gelesen: false, gemerkt: false })) };
  let melden = () => {};
  const hass = { user: { is_admin: true }, states: {}, entities: {}, connection: { subscribeMessage: async (f) => { melden = f; return () => {}; } },
    callWS: async (m) => {
      await new Promise((r) => setTimeout(r, 30));
      if (m.type === "pebs_news/daten") return structuredClone({ artikel: s.artikel, themen: [], kategorien: { polizei: "Polizei", sport: "Sport" }, lokal: { an: true, radius: 12, name: "Musterdorf", orte: [], fehler: "" },
        quellen: [], aus: [], einstellungen: { ohne_kategorien: [], minuten: 60, tage: 2 }, ausgelassen: { bezahl_bei: [] }, am: new Date().toISOString(), fehler: "", laeuft: null, rueckgaengig: s.rueck.length });
      if (m.type === "pebs_news/artikel") return { id: m.artikel, text: [["p", "Text ".repeat(300)]], auch: [] };
      s.rufe.push(m);
      const d = m.service_data;
      if (d.rueckgaengig) { s.artikel.forEach((a) => { if (s.rueck.includes(a.id)) a.gelesen = false; }); s.rueck = []; }
      else if (m.service === "alle_gelesen") { s.rueck = d.sammeln ? [...s.rueck, ...d.artikel] : d.artikel; s.artikel.forEach((a) => { if (d.artikel.includes(a.id)) a.gelesen = true; }); }
      else if (m.service === "artikel_aendern") s.artikel.find((a) => a.id === d.artikel).gelesen = d.gelesen;
      setTimeout(() => melden({}), 10);
      return { response: {} };
    } };
  const k = window.K = document.createElement("pebs-news-karte");
  k.setConfig({}); k.hass = hass; document.querySelector("main").append(k);
}"""
GELESEN = "() => S.artikel.filter((a) => a.gelesen).map((a) => a.id)"


def main() -> None:
    with sync_playwright() as p:
        b = p.chromium.launch()
        for breite in (400, 1200):
            def neu(n=25):
                s = b.new_page(viewport={"width": breite, "height": 800})
                s.on("pageerror", lambda e: (_ for _ in ()).throw(AssertionError(e)))
                s.route("https://test.example/", lambda r: r.fulfill(body=SEITE, content_type="text/html; charset=utf-8"))
                s.goto("https://test.example/")
                s.add_script_tag(path=str(KARTE))
                s.evaluate("localStorage.clear()")
                s.evaluate(START, n)
                s.wait_for_function("K.shadowRoot.querySelectorAll('.artikel').length > 0")
                s.wait_for_timeout(700)
                s.mouse.move(breite / 2, 400)
                return s

            def oben(s, i):
                return s.evaluate(f"K.shadowRoot.querySelector('[data-id=a{i}]').getBoundingClientRect().top")

            def rollen(s, dy, schritte):
                for _ in range(schritte):
                    s.mouse.wheel(0, dy)
                    s.wait_for_timeout(120)

            # Langsam: oben Hinausgescrolltes ist gelesen, der Rest nicht, nichts springt
            s = neu()
            assert s.evaluate(GELESEN) == []
            s.evaluate("K.shadowRoot.querySelector('[data-id=a12]').merk = 1")
            rollen(s, 60, 16)
            j = next(i for i in range(25) if oben(s, i) > 200)
            y = oben(s, j)
            s.wait_for_timeout(2500)
            g = s.evaluate(GELESEN)
            raus = [f"a{i}" for i in range(25) if s.evaluate(f"K.shadowRoot.querySelector('[data-id=a{i}]').getBoundingClientRect().bottom") <= 56]
            assert g == raus and len(g) >= 2, (g, raus)
            assert abs(oben(s, j) - y) < 3, ("Ansicht gesprungen", y, oben(s, j))
            assert s.evaluate("K.shadowRoot.querySelector('[data-id=a12]').merk") == 1, "Zeile unnötig ersetzt"
            assert s.evaluate("K.shadowRoot.querySelectorAll('.artikel').length") == 25
            assert not s.evaluate("K.shadowRoot.querySelector('[data-id=a0]').classList.contains('neu')")
            assert f"{25 - len(g)} neu" in s.evaluate("K.shadowRoot.querySelector('.titel').textContent")
            # Rückgängig: alles wieder neu, und Scrollen markiert diese nicht noch einmal
            s.evaluate("scrollTo(0, 0)")
            s.wait_for_timeout(500)
            s.evaluate("K.shadowRoot.querySelector('[data-aktion=rueck]').click()")
            s.wait_for_timeout(3000)
            assert s.evaluate(GELESEN) == []
            rollen(s, 60, 22)
            s.wait_for_timeout(2500)
            g2 = s.evaluate(GELESEN)
            assert g2 and not set(g) & set(g2), (g, g2)
            # Bis ans Ende, dann der Rest
            rollen(s, 200, 40)
            s.wait_for_timeout(2500)
            assert s.evaluate("K.shadowRoot.querySelector('[data-id=a24]').classList.contains('neu')")
            s.evaluate("K.shadowRoot.querySelector('[data-aktion=rest]').click()")
            s.wait_for_timeout(3000)
            assert len(s.evaluate(GELESEN)) == 25 and not s.evaluate("!!K.shadowRoot.querySelector('[data-aktion=rest]')")
            s.close()

            # Sehr schnell: Übersprungenes bleibt neu
            s = neu()
            s.evaluate("scrollTo(0, document.body.scrollHeight)")
            s.wait_for_timeout(2500)
            assert "a10" not in s.evaluate(GELESEN)
            s.close()

            # Ausgeschaltet: nichts
            s = neu()
            s.evaluate("K.shadowRoot.querySelector('[data-scrollen]').click()")
            rollen(s, 60, 20)
            s.wait_for_timeout(2500)
            assert s.evaluate(GELESEN) == [] and s.evaluate("localStorage.getItem('pebs_news_scrollen')") == "aus"
            assert not s.evaluate("!!K.shadowRoot.querySelector('[data-aktion=rest]')")
            s.close()

            # Antippen klappt weiter auf und bleibt stehen; Filter „Neu“ behält Gelesenes; Weglegen speichert sofort
            s = neu()
            s.evaluate("K.shadowRoot.querySelector('[data-filter=neu]').click()")
            s.wait_for_timeout(700)
            rollen(s, 60, 16)
            assert s.evaluate("K.shadowRoot.querySelectorAll('.artikel').length") == 25
            i = next(i for i in range(25) if oben(s, i) > 200)
            y = oben(s, i)
            s.locator(f"pebs-news-karte .artikel[data-id=a{i}] .zeile").click()
            s.wait_for_timeout(2500)
            assert abs(oben(s, i) - y) < 3, (y, oben(s, i))
            assert f"a{i}" in s.evaluate(GELESEN) and f"a{i + 1}" not in s.evaluate(GELESEN)
            rollen(s, 60, 5)
            s.evaluate("K.remove()")
            s.wait_for_timeout(300)
            assert s.evaluate("K._wartet.size") == 0
            s.close()
            print(breite, "ok")
        b.close()


if __name__ == "__main__":
    main()
