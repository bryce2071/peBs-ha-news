# peBs News

Nachrichten in Home Assistant, die wirklich interessieren: zu eigenen Suchwörtern von überall und dazu alle Nachrichten aus dem Umkreis. Der ganze Artikel steht direkt im Dashboard. Bezahlartikel werden weggelassen.

## Was die Karte kann

- **News allgemein:** beliebige Suchwörter, jedes mit eigenem Knopf und eigener Zahl neuer Artikel
- **Lokalnews:** alles aus dem Umkreis von 0,5 bis 60 km um das Zuhause oder einen anderen Punkt, unabhängig von den Suchwörtern
- **Wörter finden oder ausschließen:** getrennt für Lokalnews und News allgemein
- **Ganzer Artikel** zum Aufklappen, mit Quelle als Link und Datum des Artikels
- **Weiterleiten:** Titel, Quelle, Datum und Link über die Teilen-Auswahl des Geräts verschicken, auch in der Android-App von Home Assistant; ohne Teilen-Auswahl wird der Text kopiert
- **Kategorien:** Polizei, Sport, Politik, Verkehr, Wirtschaft, Kultur, Wetter, Gesundheit; einzelne lassen sich ganz ausblenden
- **Farbige Gruppen:** jeder Tag bzw. jede Kategorie steht in einem eigenen farbigen Kasten mit Balken oben und Abschlusszeile unten
- **Neu und gelesen:** Zahl der neuen Artikel gesamt, je Bereich, Kategorie und Gruppe; „Alle gelesen“ für die Auswahl oder nur für eine Gruppe (Knopf über und unter der Gruppe), 10 Minuten lang rückgängig zu machen
- **Beim Scrollen als gelesen markieren:** Artikel, die oben aus dem Bild scrollen, gelten als gelesen, auch zugeklappt; je Gerät abschaltbar, rückgängig zu machen, mit „Rest als gelesen markieren“ am Ende der Liste
- **Zahl im Menü:** neue Artikel stehen auch links in der Seitenleiste, wenn das Dashboard unter `/pebs-news` liegt
- **Sortieren** nach Datum oder neue oben, **gruppieren** nach Tag oder Kategorie, suchen, merken
- **Nur deutschsprachige Artikel**, auch wenn der Umkreis über die Grenze reicht
- **Doppelte Meldungen** erscheinen nur einmal, auch wenn Seiten mit eigenen Worten über dasselbe Ereignis schreiben; die anderen Seiten stehen im Artikel
- **Nur Aktuelles:** Artikel sind höchstens 2 Tage alt (einstellbar, 1 bis 30). Wird ein alter Artikel mit neuem Datum noch einmal veröffentlicht, erscheint er nicht wieder

## Einrichten

1. Repository im Marketplace als Integration hinzufügen, herunterladen, Home Assistant neu starten.
2. Einstellungen → Geräte & Dienste → Integration hinzufügen → „peBs News“.
3. Karte `custom:pebs-news-karte` auf ein Dashboard legen. Sie wird automatisch geladen.
4. In der Karte über das Zahnrad Wörter und Umkreis einstellen.

## Woher die Nachrichten kommen

- Nachrichtensuche von Bing (RSS), dazu die Feeds der Seiten, die schon passende freie Artikel hatten, und selbst eingetragene Seiten
- Orte im Umkreis von OpenStreetMap; der Mittelpunkt wird dafür auf etwa 100 m gerundet
- Ein Schlüssel oder Konto ist nicht nötig

## Grenzen

- Gezeigt wird, was die Suche und die Quellen kennen, nicht das gesamte Internet.
- Bezahlschranken werden erkannt, nicht umgangen. Ganz sicher ist die Erkennung nicht.
- Seiten, die in ihrer `robots.txt` automatisches Lesen nicht erlauben, bleiben außen vor.
- Kategorien und Orte werden an Wörtern erkannt und liegen manchmal daneben.

## Automationen

- `sensor.pebs_news_ungelesen`: Zahl der neuen Artikel, dazu Zahlen je Suchwort und die neuesten Titel
- `button.pebs_news_aktualisieren`: sofort suchen
- Aktionen: `aktualisieren`, `artikel_aendern`, `alle_gelesen`, `thema_anlegen`, `thema_aendern`, `thema_entfernen`, `umkreis`, `quelle_hinzufuegen`, `quelle_aendern`, `einstellungen`

## Lizenz

MIT – siehe [LICENSE](LICENSE).

## Haftungsausschluss

Privates Hobbyprojekt – kostenlos und ohne Gewähr. Die Nutzung erfolgt auf eigene Gefahr; prüfe Ergebnisse und
Einstellungen selbst, bevor du dich darauf verlässt.

*Private hobby project, provided free of charge and without any warranty – use at your own risk.*
