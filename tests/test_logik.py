from custom_components.pebs_news import logik

ORTE = [{"name": n, "art": a, "km": k, "einwohner": 0, **({"eigen": True} if n == "Sinzheim" else {})} for n, a, k in (
    ("Sinzheim", "village", 0.2), ("Baden-Baden", "town", 5.6), ("Steinbach", "suburb", 4.0), ("Bühl", "town", 8.0), ("Rastatt", "town", 11.0),
    ("Au", "village", 9.0), ("Karlsruhe", "city", 30.0), ("Achern", "town", 17.0))]
U = logik.Umkreis(ORTE, 12, ["Landkreis Rastatt"], "Baden-Württemberg")


def test_orte():
    p = U.pruefen
    assert p("Baustelle in Sinzheim", "", "") == ["Sinzheim"]
    assert p("Konzert in Baden-Baden", "", "Auch Rastatter kamen, viele Rastatter.") == ["Baden-Baden", "Rastatt"]
    assert p("Wetter in Baden-Württemberg", "Sonne in Baden", "") == []
    assert p("Unfall bei Steinbach", "", "Im Taunus krachte es bei Steinbach.") == []
    assert p("Unfall bei Steinbach", "", "Die Polizei Baden-Baden ermittelt.")[0] == "Steinbach"
    assert p("Bühl gewinnt", "", "Andreas Bühl siegt in Berlin.") == []
    assert p("Bühler Klinik schließt", "", "Der Landkreis Rastatt bedauert das.") == ["Bühl"]
    assert p("KSC siegt in Karlsruhe", "", "Fans aus Karlsruhe. " + "x " * 100 + "Einer kam aus Rastatt.") == []
    assert p("Au weia", "", "Au Au") == []
    assert p("Golf in Steinbach", "", "Steinbach, Karlsruhe, Hamburg") == []  # Liste aus dem ganzen Land
    assert p("Fest in Steinbach", "", "Gäste aus Achern in Steinbach") == ["Steinbach"]


def test_suchanfragen():
    s = U.suchen()
    assert s[0] == '"Sinzheim"' and '"Baden-Baden"' in s and '"Bühl" Rastatt' in s and not any("Steinbach" in x or "Karlsruhe" in x for x in s)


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
    beides = ("BVB-Fanclub Sinzheim nach Verkehrsunfall", "")
    assert e([bvb], *beides) == (["Sinzheim"], ["bvb"], False)
    assert e([bvb, regel("x", ["Unfall"], True, True, False)], *beides) == ([], ["bvb"], False)
    assert e([bvb, regel("x", ["Unfall"], True, False, True)], *beides) == (["Sinzheim"], [], False)
    assert e([bvb, regel("x", ["Unfall"], True, True, True)], *beides) == ([], [], True)
    # kurze Wörter nur als ganzes Wort
    assert e([regel("x", ["Rat"], True, True)], "Ratgeber Sinzheim")[0] == ["Sinzheim"]
    # Finden bei Lokalnews schränkt nur die Lokalnews ein
    nur = regel("n", ["Gemeinderat"], False, True, False)
    assert e([bvb, nur], "Sinzheim feiert") == ([], [], True)
    assert e([bvb, nur], "Gemeinderat Sinzheim tagt") == (["Sinzheim"], [], False)
    assert e([bvb, nur], "BVB siegt") == ([], ["bvb"], False)


def test_kategorie_doppelte_adresse():
    k = logik.kategorie
    assert k("Schwerer Unfall auf der A5", "Polizei sucht Zeugen", "", "https://a.example/x", "") == "polizei"
    assert k("Gemeinderat stimmt Haushalt zu", "", "Der Bürgermeister", "https://a.example/x", "") == "politik"
    assert k("BVB verliert", "", "Der Trainer der Mannschaft", "https://a.example/sport/x", "") == "sport"
    assert k("Etwas", "", "", "https://a.example/x", "") == "sonstiges"
    # fremde Kurzmeldungen im Text überstimmen den Titel nicht
    fremd = "Krippenspiel im Klinikum. Patienten im Krankenhaus. Grippe nimmt zu. Neue Kita eröffnet. Schule, Lehrer, Schüler. Ärzte und Pflege."
    assert k("Spannend bis zum Schluss: Dynamo Dresden gegen Karlsruhe", "Führung kam ins Wackeln", fremd, "https://a.example/video/video-1.html", "") == "sport"
    # der ausgeschriebene Titel in der Adresse ist keine Rubrik, ein Ordner schon
    assert k("Winterlieder im Ratssaal", "", "", "https://a.example/kultur-events/item/musikschule-singt-im-alten-ratssaal", "") == "kultur"
    assert k("Etwas", "", "", "https://a.example/etwas-mit-der-musikschule/a-1", "") == "sonstiges"
    # ganze Wörter: Staufen ist kein Stau, „vereinbart“ kein Verein
    assert k("Staufen vereinbart Weinanbau", "", "", "https://a.example/x", "") == "sonstiges"
    assert k("Langer Stau", "", "", "https://a.example/x", "") == "verkehr"
    t = "Ein Kind hat in Rastatt einen Brand gelegt und sich danach selbst bei der Polizei gestellt, sagte ein Sprecher am Montag."
    assert logik.gleiche_meldung(logik.abdruck("Kind legt Brand", t), logik.abdruck("Feuerwehreinsatz", t + " Mehr dazu später."))
    assert not logik.gleiche_meldung(logik.abdruck("Unfall in Rastatt", "Ein Auto fuhr gegen einen Baum am Abend"), logik.abdruck("Brand in Rastatt", "Ein Haus brannte in der Nacht"))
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
    assert not d("EV Battery Recycling", "", "Europe expands the capacity for used batteries and the industry is growing with new plants in Karlsruhe. " * 4)
    assert not d("Vente appartement 3 pièces", "à Bischheim", "Appartement dans une résidence avec balcon")
    assert d("Unfall Sinzheim", "", "") and d("BVB-Sieg", "Tore: Beier, Guirassy", "")


def test_gleiches_ereignis_und_wiederholung():
    e, g = logik.ereignis, logik.gleiches_ereignis
    orte = e("Sinzheim Rastatt Baden-Baden")[0]
    a = e("Rastatt: Weihnachtsbaum löst Unfall auf L99b aus", "Ein Baum fiel vom Anhänger.")
    assert g(a, e("Weihnachtsbaum fliegt von Anhänger: Unfall auf der L99b bei Rastatt", "Der Baum löste sich."), orte)
    assert not g(a, e("Unfall in Rastatt: Radfahrer gestürzt", "Auf der L99b"), orte)
    # Ort und Suchwort allein belegen nichts
    assert not g(e("Baden-Baden: Rastatt plant Konzert"), e("Baden-Baden und Rastatt streiten"), orte)
    text = " ".join(f"wort{i}" for i in range(80))
    x, y = logik.abdruck("Bericht vom Wochenende", text), logik.abdruck("Bericht vom Wochenende", " ".join(f"neu{i}" for i in range(80)))
    assert logik.wiederholung("Bericht vom Wochenende", x, "Anderer Titel", x)
    assert not logik.wiederholung("Bericht vom Wochenende", x, "Bericht vom Wochenende", y)
