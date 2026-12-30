import re

from custom_components.pebs_news import logik

ORTE = [{"name": n, "art": a, "km": k, "einwohner": 0, **({"eigen": True} if n == "Musterdorf" else {})} for n, a, k in (
    ("Musterdorf", "village", 0.2), ("Musterbrunn", "town", 5.6), ("Steinbach", "suburb", 4.0), ("Rohr", "town", 8.0), ("Musterfeld", "town", 11.0),
    ("Au", "village", 9.0), ("Stuttgart", "city", 30.0), ("Beispielheim", "town", 17.0))]
U = logik.Umkreis(ORTE, 12, ["Landkreis Musterfeld"], "Baden-Württemberg")


def test_orte():
    p = U.pruefen
    assert p("Baustelle in Musterdorf", "", "") == ["Musterdorf"]
    assert p("Konzert in Musterbrunn", "", "Auch Musterfelder kamen, viele Musterfelder.") == ["Musterbrunn", "Musterfeld"]
    assert p("Wetter in Baden-Württemberg", "Sonne in Muster", "") == []
    assert p("Unfall bei Steinbach", "", "Im Taunus krachte es bei Steinbach.") == []
    assert p("Unfall bei Steinbach", "", "Die Polizei Musterbrunn ermittelt.")[0] == "Steinbach"
    assert p("Rohr gewinnt", "", "Andreas Rohr siegt in Berlin.") == []
    assert p("Rohrer Klinik schließt", "", "Der Landkreis Musterfeld bedauert das.") == ["Rohr"]
    assert p("VfB siegt in Stuttgart", "", "Fans aus Stuttgart. " + "x " * 100 + "Einer kam aus Musterfeld.") == []
    assert p("Au weia", "", "Au Au") == []
    assert p("Golf in Steinbach", "", "Steinbach, Stuttgart, Hamburg") == []  # Liste aus dem ganzen Land
    assert p("Fest in Steinbach", "", "Gäste aus Beispielheim in Steinbach") == ["Steinbach"]


def test_suchanfragen():
    s = U.suchen()
    assert s[0] == '"Musterdorf"' and '"Musterbrunn"' in s and '"Rohr" Musterfeld' in s and not any("Steinbach" in x or "Stuttgart" in x for x in s)


def test_themen():
    t = {"worte": ["Borussia Dortmund", "BVB"]}
    assert logik.thema_passt(t, "BVB siegt", "", "") and logik.thema_passt(t, "Sieg", "", "Borussia Dortmund kam. Später traf Borussia Dortmund.")
    assert not logik.thema_passt(t, "Sieg", "", "Einmal BVB genannt") and not logik.thema_passt(t, "BVBler", "", "")
    e = {"worte": ["E-Autos"]}
    assert logik.thema_passt(e, "Neues E-Auto vorgestellt", "", "") and not logik.thema_passt(e, "Elektroautos", "", "")
    assert not logik.thema_passt({"worte": ["Bayern"]}, "Bayer Leverkusen", "", "")
    assert logik.worte("a b,  \"c\" ; d\nD, d") == ["a b", "c", "d", "D"]


def regel(i, worte, aus=False, lokal=False, allgemein=True):
    return {"id": i, "worte": worte, "ausschliessen": aus, "lokal": lokal, "allgemein": allgemein}


def test_wortregeln_getrennt():
    bvb = regel("bvb", ["BVB"])
    e = lambda regeln, titel, text="": logik.einordnen(regeln, U, titel, "", text)  # noqa: E731
    beides = ("BVB-Fanclub Musterdorf nach Verkehrsunfall", "")
    assert e([bvb], *beides) == (["Musterdorf"], ["bvb"], False)
    assert e([bvb, regel("x", ["Unfall"], True, True, False)], *beides) == ([], ["bvb"], False)
    assert e([bvb, regel("x", ["Unfall"], True, False, True)], *beides) == (["Musterdorf"], [], False)
    assert e([bvb, regel("x", ["Unfall"], True, True, True)], *beides) == ([], [], True)
    # kurze Wörter nur als ganzes Wort
    assert e([regel("x", ["Rat"], True, True)], "Ratgeber Musterdorf")[0] == ["Musterdorf"]
    # Finden bei Lokalnews schränkt nur die Lokalnews ein
    nur = regel("n", ["Gemeinderat"], False, True, False)
    assert e([bvb, nur], "Musterdorf feiert") == ([], [], True)
    assert e([bvb, nur], "Gemeinderat Musterdorf tagt") == (["Musterdorf"], [], False)
    assert e([bvb, nur], "BVB siegt") == ([], ["bvb"], False)


def test_kategorie_doppelte_adresse():
    k = logik.kategorie
    assert k("Schwerer Unfall auf der A5", "Polizei sucht Zeugen", "", "https://a.example/x", "") == "polizei"
    assert k("Gemeinderat stimmt Haushalt zu", "", "Der Bürgermeister", "https://a.example/x", "") == "politik"
    assert k("BVB verliert", "", "Der Trainer der Mannschaft", "https://a.example/sport/x", "") == "sport"
    assert k("Etwas", "", "", "https://a.example/x", "") == "sonstiges"
    # fremde Kurzmeldungen im Text überstimmen den Titel nicht
    fremd = "Krippenspiel im Klinikum. Patienten im Krankenhaus. Grippe nimmt zu. Neue Kita eröffnet. Schule, Lehrer, Schüler. Ärzte und Pflege."
    assert k("Spannend bis zum Schluss: Dynamo Dresden gegen Stuttgart", "Führung kam ins Wackeln", fremd, "https://a.example/video/video-1.html", "") == "sport"
    # der ausgeschriebene Titel in der Adresse ist keine Rubrik, ein Ordner schon
    assert k("Winterlieder im Ratssaal", "", "", "https://a.example/kultur-events/item/musikschule-singt-im-alten-ratssaal", "") == "kultur"
    assert k("Etwas", "", "", "https://a.example/etwas-mit-der-musikschule/a-1", "") == "sonstiges"
    # ganze Wörter: Staufen ist kein Stau, „vereinbart“ kein Verein
    assert k("Staufen vereinbart Weinanbau", "", "", "https://a.example/x", "") == "sonstiges"
    assert k("Langer Stau", "", "", "https://a.example/x", "") == "verkehr"
    t = "Ein Kind hat in Musterfeld einen Brand gelegt und sich danach selbst bei der Polizei gestellt, sagte ein Sprecher am Montag."
    assert logik.gleiche_meldung(logik.abdruck("Kind legt Brand", t), logik.abdruck("Feuerwehreinsatz", t + " Mehr dazu später."))
    assert not logik.gleiche_meldung(logik.abdruck("Unfall in Musterfeld", "Ein Auto fuhr gegen einen Baum am Abend"), logik.abdruck("Brand in Musterfeld", "Ein Haus brannte in der Nacht"))
    assert logik.kennung("http://www.a.example/x/?utm_source=b") == logik.kennung("https://a.example/x")


def test_nichts_im_heimnetz():
    for u in ("http://192.168.1.1/", "http://localhost/", "http://homeassistant.local/", "http://[::1]/", "http://fritz.box/", "ftp://a.example/", "http://nas/", "https://a.example:8123/", "http://127.1/", "https://u:p@a.example/"):
        assert not logik.oeffentlich(u), u
    assert logik.oeffentlich("https://www.swr.de/x")


def test_nur_deutsch():
    d = logik.deutsch
    assert d("Baustelle in der Ortsmitte", "", "Die Straße ist bis Freitag gesperrt. " * 8)
    assert d("Straßburg: Markt eröffnet", "", "Der Markt in Straßburg wurde am Freitag eröffnet. „C'est la vie“, sagte eine Besucherin, die mit dem Zug gekommen war und nicht lange blieb.")
    assert not d("Tarifs municipaux à Bischheim", "", "Le conseil municipal a voté les tarifs pour la nouvelle année et la plupart des prestations restent stables. " * 4)
    assert not d("EV Battery Recycling", "", "Europe expands the capacity for used batteries and the industry is growing with new plants in Stuttgart. " * 4)
    assert not d("Vente appartement 3 pièces", "à Bischheim", "Appartement dans une résidence avec balcon")
    assert d("Unfall Musterdorf", "", "") and d("BVB-Sieg", "Tore: Beier, Guirassy", "")


def test_gleiches_ereignis_und_wiederholung():
    e, g = logik.ereignis, logik.gleiches_ereignis
    orte = e("Musterdorf Musterfeld Musterbrunn")[0]
    a = e("Musterfeld: Weihnachtsbaum löst Unfall auf L99b aus", "Ein Baum fiel vom Anhänger.")
    assert g(a, e("Weihnachtsbaum fliegt von Anhänger: Unfall auf der L99b bei Musterfeld", "Der Baum löste sich."), orte)
    assert not g(a, e("Unfall in Musterfeld: Radfahrer gestürzt", "Auf der L99b"), orte)
    # Ort und Suchwort allein belegen nichts
    assert not g(e("Musterbrunn: Musterfeld plant Konzert"), e("Musterbrunn und Musterfeld streiten"), orte)
    text = " ".join(f"wort{i}" for i in range(80))
    x, y = logik.abdruck("Bericht vom Wochenende", text), logik.abdruck("Bericht vom Wochenende", " ".join(f"neu{i}" for i in range(80)))
    assert logik.wiederholung("Bericht vom Wochenende", x, "Anderer Titel", x)
    assert not logik.wiederholung("Bericht vom Wochenende", x, "Bericht vom Wochenende", y)


def test_ortsmuster_wie_eine_einfache_liste():
    """Der Baum aus Namen findet dasselbe wie alle Namen nebeneinander, längste zuerst."""
    namen = ["Au", "Aue", "Auen", "Bad Muster", "Bad Musterfeld", "Muster", "Musterdorf", "Muster (Süd)", "Muster-Mitte", "Rohr", "Rohrs", "Ro"]
    teile = [re.escape(n) + (r"(?:er(?:innen|in|n|s)?|s)?" if len(n) >= 4 else "") for n in sorted(namen, key=len, reverse=True)]
    einfach = re.compile(rf"(?<![{logik.BUCHSTABE}\-])({'|'.join(teile)})(?![{logik.BUCHSTABE}])")
    baum = logik._ortsmuster(namen)
    for n in namen:
        for e in ("", "s", "er", "erin", "erinnen", "ern", "x", "-Süd", ".", " am See"):
            for v in ("", "in ", "Neu-", "Neu"):
                assert [m.group(1) for m in baum.finditer(v + n + e)] == [m.group(1) for m in einfach.finditer(v + n + e)], v + n + e
    assert logik._ortsmuster([]) is None
