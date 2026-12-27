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
