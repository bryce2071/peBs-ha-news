# Hinweise für Claude

## Versionsnummern und Releases

- Jede Änderung an `custom_components/` bekommt eine neue Nummer `x.y.z` (Fehler → z, Funktion → y, Umstellung → x), gleich in `manifest.json`, `const.py` und `frontend/pebs-news-karte.js`.
- Nach dem Push auf `main` legt die Action „Release“ Tag und Release an; die Commit-Texte werden die Release-Notes (Betreff „x.y.z: Was ist neu“). Tags und Releases nicht von Hand anlegen.
- Installieren: auf das Release warten, im Marketplace `update_information` und `download`, dann Home Assistant neu starten (vorher prüfen, ob ein Update oder Backup läuft).

## Prüfen

- `python -m pytest -q tests` (ohne Home Assistant, Attrappen in `tests/conftest.py`), `node --check` für die Karte.

## Aufbau

- `lesen.py`: Feeds und Artikelseiten auswerten, Bezahlartikel erkennen. Bezahlschranken nie umgehen, auch wenn der Text in den Seitendaten steht.
- `logik.py`: Orte (`Umkreis`), Wortregeln (`einordnen`), Kategorien, doppelte Meldungen, `oeffentlich` (keine Abrufe ins Heimnetz).
- Kategorien: nach jeder Änderung an `KATEGORIEN` oder `kategorie()` `KATEGORIEN_STAND` hochzählen, dann ordnet `kern.py` gespeicherte Artikel beim Start neu ein.
- Doppelte: `kern._suche_gleichen` vergleicht jeden neuen Artikel mit `artikel` und mit `gesehen` (verschwundene, 14 Tage gemerkt). Drei Regeln in `logik.py`: `gleiche_meldung` (fast gleicher Text oder Titel, bis 2 Tage), `gleiches_ereignis` (eigene Worte, bis 36 Stunden; Orte und Suchwörter zählen nicht als Beleg), `wiederholung` (neu datiert, ohne Zeitgrenze). Nach Änderungen daran `DOPPELTE_STAND` in `kern.py` hochzählen. `lesestand` hält „gelesen“ für Artikel, die nur wegen geänderter Wörter wegfielen.
- `netz.py`: alle Abrufe. Eigene Kennung, `robots.txt`, Pausen je Anbieter; Weiterleitungen einzeln geprüft.
- `kern.py`: Speicher, Suchlauf, Dienste. `geprueft` merkt sich je Adresse, warum sie nicht gezeigt wird, damit keine Seite zweimal geholt wird; nach Änderungen an Wörtern oder Umkreis werden „fremd“ und „gefiltert“ dort gelöscht.
- Wortliste `themen`: `ausschliessen`, `lokal`, `allgemein`. Finden + allgemein = Suchthema mit eigenem Knopf, Finden + lokal = Bedingung für den Umkreis, Ausschließen = Filter im angekreuzten Bereich.
- `PebsNewsMenue` in der Karte: Zahl am Menüpunkt `/pebs-news`. Hängt am Aufbau von `ha-sidebar` (`#sidebar-panel-<pfad>`, `.badge`) – nach Frontend-Umbauen prüfen.
- Google News wird nicht genutzt (dessen `robots.txt` erlaubt es nicht).
- Knöpfe, die Artikel nachladen (`mehr`, `gruppe-ganz`), rufen vor dem Zeichnen `_nachUnten(k)` auf: hält den Artikel über dem Knopf fest, sonst springt die Ansicht ans Ende der neuen Artikel.
- Karte: gemeinsame peBs-Bausteine (Position, Speichern, Aktualisieren, ✕, Markieren) unverändert aus den anderen Karten übernehmen. Neue Funktionen in `_erklaerungen` zugeklappt beschreiben.

## Öffentliches Repo

- Keine Schlüssel, Adressen, Suchwörter oder private Angaben des Nutzers in Code, Tests oder Commits.

## Dubletten (Regel für alle peBs-Integrationen, festgelegt am 27.12.2026)

- Wunsch des Nutzers: Vor jedem automatischen Anlegen oder Übernehmen prüfen, ob es das schon gibt.
  - Sicher doppelt: das neue Exemplar von selbst weg, das ältere bleibt mit allem, was daran hängt. Nur eine Meldung
    „… war eine Dublette“ – keine Aufgabe, zählt nirgends mit –, mit „Zurückholen“, wo es geht.
  - Unsicher: eine Frage „Ist das doppelt?“ mit Ja und Nein und beiden Dokumenten bzw. Einträgen direkt darunter
    (nebeneinander, am Handy untereinander). Nur dann eine Aufgabe.
  - Anderes Datum, anderer Betrag, andere Nummer oder eine andere Person im Haushalt: kein Doppel, keine Frage.
- Dokumente (Paperless, Synology Drive) prüft und löscht nur peBs Assistent; hier geht es um die eigenen Einträge.
  Vorbild: Repo peBs-Assistent, `dubletten_logik.py`, `dubletten.py`, in der Karte `_dublettenHtml` und
  `_dubletteFrageHtml` (dort in der CLAUDE.md: „Dubletten ab“).
- Diese Regel ist hier nur festgehalten. Was es in dieser Integration schon gegen Doppeltes gibt, steht oben; bei der
  nächsten passenden Änderung angleichen. Verlangt eine Regel oben ausdrücklich ein OK vor dem Löschen, vorher fragen.

## Aktualisieren-Knopf und „Zuletzt aktualisiert“ (feste Regel für alle peBs-Karten, 27.12.2026)

- Jeder Knopf, der Daten neu holt, nutzt den gemeinsamen Baustein `PebsAktualisieren` (Attribut `data-pebs-ak`, unverändert
  aus den anderen Karten): Solange es läuft, dreht sich das ⟳; danach kurz ✓ (grün) oder rot mit dem Grund. Holt die
  Integration von selbst Daten, setzt die Karte `data-pebs-ak="laeuft"`.
- Beim Knopf steht immer `pebsStand(zeit)`: „Zuletzt aktualisiert: TT.MM.JJJJ, HH:MM Uhr“ – mit Datum, nicht „Stand“,
  „heute“ oder „vor 5 Min.“. `zeit` ist der letzte gelungene Abruf der Integration; lädt der Knopf nur die Ansicht neu,
  der Zeitpunkt dieses Ladens. Nach dem Aktualisieren muss dort die neue Zeit stehen.
- `pebsStand` steht direkt hinter `PebsAktualisieren` und ist in allen peBs-Karten gleich.

## Veröffentlichung: Lizenz, Haftungsausschluss, keine echten Daten

Das Repo ist öffentlich. Seit 6.12.2026 gilt (so für alle peBs-Repos festgelegt):

- Lizenz MIT (Datei `LICENSE`). Die README endet mit dem Abschnitt „Haftungsausschluss“ (privates Hobbyprojekt,
  kostenlos und ohne Gewähr, Nutzung auf eigene Gefahr, darunter eine englische Zeile) – beim Überarbeiten der
  README stehen lassen.
- Tests, Beispiele und Kommentare nur mit erfundenen Namen und Orten (z. B. „Musterstadt“): keine echten Namen,
  Adressen, Koordinaten, Kennzeichen, Vertrags- oder Versichertennummern, Zugangsdaten oder Messwerte.
- Die Tests spielen in einer erfundenen Gegend (Musterdorf, Musterbrunn, Musterfeld, Rohr, Beispielheim; Mittelpunkt
  48,5/9,5). Keine echten Orte oder Koordinaten aus der Umgebung des Nutzers eintragen, auch nicht in Hilfetexten.
