#!/usr/bin/env python3
"""Baut aus RSS-Feeds und News-Sitemaps eine Tageszeitung als einzelne HTML-Datei.
Braucht Python 3.9+ und Pillow (für die Bilder)."""
import json, sys, html, re, urllib.request, urllib.error, threading, time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

WIEN = ZoneInfo("Europe/Vienna")
HERE = Path(__file__).parent
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
TAGS = re.compile(r"<[^>]+>")
_cache, _lock = {}, threading.Lock()

def holen(url):
    """Lädt eine Adresse; jede Adresse wird pro Lauf nur einmal geladen."""
    with _lock:
        if url in _cache:
            if isinstance(_cache[url], Exception): raise _cache[url]
            return _cache[url]
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "de-AT,de"})
    for versuch in range(3):          # bei Verbindungsabbruch noch zweimal probieren
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                daten = r.read()
            break
        except Exception as e:
            endgueltig = isinstance(e, urllib.error.HTTPError) and e.code < 500   # z. B. 404: sinnlos zu wiederholen
            if versuch == 2 or endgueltig:
                with _lock:
                    _cache[url] = e                # Fehler merken, nicht nochmal abrufen
                raise
            time.sleep(2 + 3 * versuch)
    with _lock:
        _cache[url] = daten
    return daten

def sauber(t):
    t = re.sub(r"<br\s*/?>|</(strong|b|h\d|div|li)>", " ", t or "", flags=re.I)   # Zwischenüberschriften nicht ankleben
    return re.sub(r"\s+", " ", html.unescape(TAGS.sub("", t))).strip()

def text(el, *namen):
    for n in namen:
        for c in el.iter():
            if c.tag.split("}")[-1] == n and (c.text or "").strip():
                return c.text.strip()
    return ""

def datum(s):
    for f in (parsedate_to_datetime, datetime.fromisoformat):
        try:
            d = f(s.replace("Z", "+00:00") if f is datetime.fromisoformat else s)
            if d.tzinfo: d = d.astimezone(WIEN)
            return d.replace(tzinfo=None)
        except Exception:
            pass
    return datetime.min

def kuerzen(t, n=280):
    return t[:n] + ("…" if len(t) > n else "")

# ---------- Artikelseiten: Text, Bild, Anreißer, Rubrik ----------

# Feste Regeln: (Adress-Muster, Beginn-Marke, Ende-Marken). Alles andere erkennt dicht().
REGELN = [
    (r"krone\.at/das-freie-wort/", "reader-letter__text", None),
    (r"krone\.at/\d+", "c_tinymce", ['class="box col-xs-12 c_']),
    (r"orf\.at/stories/", "story-story", ["story-footer"]),
    (r"meinbezirk\.at/", "data-content-text", ["teaser-header", "Weitere Beiträge"]),
]
MUELL = ("cookie", "javascript", "abonn", "newsletter", "zustimmung", "werbung", "datenschutz",
         "browsereinstellung", "dieses fenster zeigt", "adblock", "jetzt anmelden", "registrieren sie")
# Kästen mitten im Artikel: überspringen und danach weiterlesen
STOPP = ("auch interessant", "die bilder des tages", "bilder des tages", "video", "zum video", "lesen sie auch", "das könnte sie auch interessieren", "optimieren sie ihre browsereinstellungen")
# Hier ist der Artikel zu Ende
ENDE = ("oe24 tv", "oe24 entdecken", "mehr zum thema", "weitere artikel", "meistgelesen", "kommentare",
        "teilen sie", "mehr aus", "top-themen", "neueste artikel", "das neueste")

def _absaetze(stueck):
    out = []
    for tag, inhalt in re.findall(r"<(p|h2|h3|li)\b[^>]*>(.*?)</\1>", stueck, re.S | re.I):
        t = sauber(inhalt)
        if len(t) >= 3:
            out.append(("h" if tag.lower() in ("h2", "h3") else "p", t))
    return out

def dicht(seite):
    """Allgemeine Erkennung: der Seitenbereich mit dem meisten zusammenhängenden Fließtext."""
    el = []
    for m in re.finditer(r"<(p|h2|h3)\b[^>]*>(.*?)</\1>", seite, re.S | re.I):
        t = sauber(m.group(2))
        if t:
            el.append((m.start(), m.end(), "p" if m.group(1).lower() == "p" else "h", t))
    gewicht = lambda cl: sum(len(x[3]) for x in cl if x[2] == "p" and len(x[3]) > 60)
    cl, best = [], []
    for e in el:
        if cl and e[0] - cl[-1][1] > 2500:
            cl = []
        cl.append(e)
        if gewicht(cl) > gewicht(best):
            best = list(cl)
    return [(a, t) for _, _, a, t in best if (a == "h" and len(t) < 150) or (a == "p" and len(t) >= 40)]

IMMER_MUELL = ("hast du einen hinweis", "haben sie einen hinweis", "datenschutzeinstellung", "einwilligung", "dieses fenster zeigt", "benötigt javascript",
               "instagram post kann", "inhalt kann aufgrund", "drittland")

def aufraeumen(absaetze):
    out, ueberspringen = [], False
    for art, t in absaetze:
        klein = t.lower()
        if art == "h" and any(klein.startswith(s) for s in ENDE):
            break
        if art == "h" and any(klein.startswith(s) for s in STOPP):
            ueberspringen = True          # Kasten wie "Auch interessant": bis zum nächsten echten Absatz weglassen
            continue
        if ueberspringen:
            if art == "p" and len(t) >= 120:
                ueberspringen = False
            else:
                continue
        if any(m in klein for m in IMMER_MUELL) or (len(t) < 220 and any(m in klein for m in MUELL)):
            continue
        if (art, t) not in out:
            out.append((art, t))
    while out and out[-1][0] == "h":
        out.pop()
    # sehr lange Blöcke ohne Absätze (z. B. exxpress) in lesbare Absätze teilen
    geteilt = []
    for art, t in out:
        if art == "p" and len(t) > 900:
            stueck = ""
            for satz in re.split(r"(?<=[.!?“\"])\s+(?=[A-ZÄÖÜ„\"])", t):
                stueck = (stueck + " " + satz).strip()
                if len(stueck) > 450:
                    geteilt.append(("p", stueck)); stueck = ""
            if stueck: geteilt.append(("p", stueck))
        else:
            geteilt.append((art, t))
    return geteilt if sum(len(t) for _, t in geteilt) >= 150 else []

# ---------- Zwischenspeicher für schon gelesene Artikelseiten (App: nur Neues laden) ----------
_seiten, _seiten_datei = {}, None

def speicher_laden(ordner):
    global _seiten, _seiten_datei
    _seiten_datei = Path(ordner) / "seiten.json"
    try:
        _seiten = json.loads(_seiten_datei.read_text(encoding="utf-8"))
    except Exception:
        _seiten = {}

def speicher_sichern(tage=2):
    if not _seiten_datei: return
    grenze = time.time() - tage * 86400
    alt = {u: e for u, e in _seiten.items() if e["t"] >= grenze}
    tmp = _seiten_datei.with_suffix(".tmp")
    tmp.write_text(json.dumps(alt, ensure_ascii=False), encoding="utf-8")
    tmp.replace(_seiten_datei)

def seite_lesen(url):
    if _seiten_datei is not None:
        with _lock:
            e = _seiten.get(url)
        if e:
            return e["info"]
        info = _seite_lesen(url)
        if info["voll"] or info["bild"] or info["rubrik"]:      # Fehlschläge nicht merken
            with _lock:
                _seiten[url] = {"t": time.time(), "info": info}
        return info
    return _seite_lesen(url)

def _seite_lesen(url):
    """Liest eine Artikelseite: Volltext, Bild, Beschreibung, Rubrik."""
    info = {"voll": [], "bild": "", "beschreibung": "", "rubrik": ""}
    try:
        seite = holen(url).decode("utf-8", "replace")
    except Exception as e:
        print("  Seite fehlt:", url[:70], e)
        return info
    for name, schluessel in (("og:image", "bild"), ("og:description", "beschreibung")):
        m = (re.search(r'<meta[^>]+property="%s"[^>]+content="([^"]*)"' % name, seite)
             or re.search(r'<meta[^>]+content="([^"]*)"[^>]+property="%s"' % name, seite))
        if m: info[schluessel] = html.unescape(m.group(1))
    info["bezahlt"] = bool(re.search(r'"isAccessibleForFree"\s*:\s*(false|"false"|"False")', seite))
    m = re.search(r'"articleSection"\s*:\s*\[?\s*"([^"]*)"', seite)
    if m:
        try: info["rubrik"] = json.loads('"' + m.group(1) + '"')
        except Exception: info["rubrik"] = m.group(1)
    # 1. Text aus strukturierten Daten (z. B. exxpress)
    for m in re.finditer(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', seite, re.S):
        try: d = json.loads(m.group(1))
        except Exception: continue
        stapel = [d]
        while stapel:
            x = stapel.pop()
            if isinstance(x, list): stapel += x
            elif isinstance(x, dict):
                if isinstance(x.get("articleBody"), str) and len(x["articleBody"]) > 300 and not info["voll"]:
                    teile = [t.strip() for t in re.split(r"\n+", html.unescape(x["articleBody"])) if t.strip()]
                    info["voll"] = aufraeumen([("p", sauber(t)) for t in teile])
                stapel += list(x.values())
    if info["voll"]:
        return info
    roh = re.sub(r"<(script|style|noscript|figure|aside|nav|footer|figcaption|button|form)\b.*?</\1>", "", seite, flags=re.S | re.I)
    # 2. Feste Regeln für bekannte Seiten
    for muster, beginn, enden in REGELN:
        if re.search(muster, url):
            if enden is None:  # Leserbrief: reiner Text mit Zeilenumbrüchen
                k = roh.find(beginn)
                if k != -1:
                    stueck = roh[roh.find(">", k) + 1: roh.find("</div>", k)]
                    info["voll"] = [("p", t) for t in (sauber(x) for x in re.split(r"<br\s*/?>|</p>|\n\s*\n", stueck)) if t]
                return info
            teile, pos = [], 0
            while (k := roh.find(beginn, pos)) != -1:
                ende = min([e for e in (roh.find(x, k + len(beginn)) for x in enden) if e != -1] or [len(roh)])
                teile.append(roh[k:ende]); pos = ende
            info["voll"] = aufraeumen([a for t in teile for a in _absaetze(t)])
            return info
    # 3. Allgemeine Erkennung
    info["voll"] = aufraeumen(dicht(roh))
    return info

# ---------- Quellen lesen ----------

def leserbriefe(feed):
    """Die Krone zeigt pro Seite nur die Briefe eines Tages (…/das-freie-wort/JJJJ/MM/TT).
    Gibt es heute keine (z. B. Feiertag), nehmen wir den letzten Tag mit Briefen."""
    # Die Briefe der gedruckten Ausgabe stehen online meist schon unter dem Vortag.
    # Darum die letzten zwei Tage mit Briefen nehmen (neueste zuerst), jeweils mit Datum.
    heute = datetime.now(WIEN).date()
    protokoll, alle, tage = [], [], 0
    for zurueck in range(8):
        tag = heute - timedelta(days=zurueck)
        out = _leserbriefe_tag(feed, feed["url"].rstrip("/") + tag.strftime("/%Y/%m/%d"), protokoll)
        if out:
            for a in out: a["vom"] = f"{tag.day}.{tag.month}."
            alle += [a for a in out if a["link"] not in {x["link"] for x in alle}]
            tage += 1
            if tage == feed.get("tage", 2):
                break
    if not alle:
        raise RuntimeError("keine Leserbriefe gefunden: " + "; ".join(protokoll))
    return alle

def _leserbriefe_tag(feed, url, protokoll):
    try:
        seite = holen(url).decode("utf-8", "replace")
    except Exception as e:
        protokoll.append(f"{url[-10:]}: {e}")
        return []
    protokoll.append(f"{url[-10:]}: {len(seite) // 1024} KB, {seite.count('rll__item')} Einträge")
    out, gesehen = [], set()
    for m in re.finditer(r'<a href="(https://www\.krone\.at/das-freie-wort/[0-9a-f]{24})" class="rll__item".*?rll__title[^>]*>(.*?)</div>'
                         r'.*?rll__teaser">(.*?)</div>.*?rll__author">(.*?)</div>', seite, re.S):
        link, titel, teaser, autor = m.groups()
        if link in gesehen: continue
        gesehen.add(link)
        autor = sauber(autor).replace("account_circle", "").strip()
        out.append({"titel": sauber(titel), "link": link, "teaser": sauber(teaser), "bild": "", "rubrik": "",
                    "zeit": datetime.min, "quelle": feed["quelle"], "autor": autor})
    return out

def sitemap(feed):
    """News-Sitemap (für Seiten ohne RSS, z. B. Heute, oe24)."""
    root = ET.fromstring(holen(feed["url"]))
    out = []
    for u in root.iter():
        if u.tag.split("}")[-1] != "url": continue
        out.append({"titel": html.unescape(text(u, "title")), "link": text(u, "loc"), "teaser": "", "bild": "",
                    "zeit": datum(text(u, "publication_date")), "quelle": feed["quelle"], "rubrik": ""})
    out.sort(key=lambda a: a["zeit"], reverse=True)
    return out[:feed.get("max", 80)]

def rss(feed):
    root = ET.fromstring(holen(feed["url"]))
    out = []
    for it in root.iter():
        if it.tag.split("}")[-1] not in ("item", "entry"):
            continue
        link = text(it, "link")
        if not link:
            for c in it:
                if c.tag.split("}")[-1] == "link" and c.get("href"):
                    link = c.get("href")
        roh = html.unescape(text(it, "description", "summary"))
        bild = ""
        for c in it.iter():
            n = c.tag.split("}")[-1]
            if n in ("content", "thumbnail", "enclosure") and c.get("url") and "image" in (c.get("type") or "image") and not bild:
                bild = c.get("url")
        if not bild:
            m = re.search(r'<img[^>]+src="([^"]+)"', roh)
            if m: bild = m.group(1)
        out.append({"titel": html.unescape(text(it, "title")), "link": link.strip(), "teaser": kuerzen(sauber(roh)),
                    "zeit": datum(text(it, "pubDate", "published", "updated", "date")),
                    "quelle": feed["quelle"], "bild": bild, "rubrik": text(it, "subject", "category")})
    return out

def passt(feld, liste):
    """True, wenn eines der Wörter am Wortanfang vorkommt (Groß-/Kleinschreibung egal).
    'China' findet also auch 'Chinas', aber 'US-' nicht in 'NIUS-'."""
    feld = feld.lower()
    return any(re.search(r"(?<![a-zäöüß0-9])" + re.escape(w.lower()), feld) for w in liste)

def rubrik_passt(rubrik, liste):
    """Eintrag mit / oder * am Ende: Anfang muss passen. Sonst: genau gleich."""
    r = rubrik.lower().strip()
    for e in liste:
        e = e.lower()
        if e.endswith("*") and r.startswith(e[:-1]): return True
        if e.endswith("/") and r.startswith(e): return True
        if r == e: return True
    return False

def startseite_rang(url, anzahl):
    """Reihenfolge der Artikel auf einer Startseite (z. B. krone.at): {artikel-id: rang}"""
    seite = holen(url).decode("utf-8", "replace")
    ids = []
    for m in re.finditer(r'href="(?:https://www\.krone\.at)?/(\d{6,8})"', seite):
        if m.group(1) not in ids:
            ids.append(m.group(1))
    return {i: r for r, i in enumerate(ids[:anzahl])}

def lesen(feed):
    typ = feed.get("typ", "rss")
    arts = leserbriefe(feed) if typ == "krone_leserbriefe" else sitemap(feed) if typ == "sitemap" else rss(feed)
    if feed.get("startseite"):
        try:
            rang = startseite_rang(feed["startseite"], feed.get("top_anzahl", 40))
            for a in arts:
                m = re.search(r"/(\d{6,8})$", a["link"])
                if m and m.group(1) in rang:
                    a["top"] = rang[m.group(1)]
        except Exception as e:
            print("  Startseite fehlt:", e)
    if feed.get("max"):
        arts = sorted(arts, key=lambda a: a["zeit"], reverse=True)
        top = [a for a in arts if a.get("top") is not None]
        rest = [a for a in arts if a.get("top") is None]
        arts = top + rest[:max(0, feed["max"] - len(top))]
    if feed.get("rubrik"):
        arts = [a for a in arts if a["rubrik"] in feed["rubrik"]]
    if feed.get("seitenrubrik") or typ == "sitemap":
        # Rubrik, Bild und Anreißer stehen nur auf der Artikelseite
        with ThreadPoolExecutor(16) as ex:
            for a, info in zip(arts, ex.map(seite_lesen, [a["link"] for a in arts])):
                a["rubrik"] = info["rubrik"] or a["rubrik"]
                a["bild"] = a["bild"] or info["bild"]
                a["teaser"] = a["teaser"] or kuerzen(info["beschreibung"])
        if feed.get("seitenrubrik"):
            arts = [a for a in arts if rubrik_passt(a["rubrik"], feed["seitenrubrik"])]
    if feed.get("filter"):
        arts = [a for a in arts if passt(a["titel"] + " " + a["teaser"] + " " + a["link"], feed["filter"])]
    if feed.get("ausschluss"):
        arts = [a for a in arts if not passt(a["titel"] + " " + a["teaser"], feed["ausschluss"])]
    return arts

# ---------- Gleiche Geschichte bei mehreren Zeitungen erkennen ----------
FUELL = set("aber alle allem auch beim bereits dass dann dabei damit denn diese dieser dieses doch eine einem einen "
            "einer eines etwa gegen hatte haben hier ihre jetzt kann kein mehr nach nicht noch oder schon sein seine "
            "sich sind soll sollen über unter vom von wegen weil wenn werden wird wieder wurde wurden zum zur zwei drei "
            "sowie laut heute seit montag dienstag mittwoch donnerstag freitag samstag sonntag euro jahr jahre jahren "
            "österreich wien neue neuen ersten erste".split())

_marken = {}
def marken(a):
    k = a["titel"] + "\x00" + a["teaser"]
    if k not in _marken:
        _marken[k] = _marken_neu(a)
    return _marken[k]

def _marken_neu(a):
    w = re.findall(r"[a-zäöüß0-9]{4,}", (a["titel"] + " " + a["teaser"]).lower())
    return {x[:6] for x in w if x not in FUELL}

def familie(a):
    """'meinbezirk Gänserndorf' und 'meinbezirk Mistelbach' sind dieselbe Zeitung."""
    return a["quelle"].split()[0].lower()

def gleiche_geschichte(a, b):
    A, B = marken(a), marken(b)
    if not A or not B:
        return False
    gemeinsam = len(A & B)
    anteil = gemeinsam / min(len(A), len(B))
    if not (marken({"titel": a["titel"], "teaser": ""}) & marken({"titel": b["titel"], "teaser": ""})):
        return False                      # die Überschriften müssen mindestens ein Stichwort teilen
    return (anteil >= 0.4 and gemeinsam >= 5) or (anteil >= 0.55 and gemeinsam >= 4)

def voll_marken(a):
    t = " ".join(x for art, x in a.get("voll", []) if art in ("p", "h"))[:3000]
    return marken({"titel": t, "teaser": ""}) if len(t) >= 400 else None

def voll_aehnlich(a, b):
    """Zweite Prüfung mit dem ganzen Text: erzählen beide Artikel wirklich dasselbe?"""
    A, B = voll_marken(a), voll_marken(b)
    if A is None or B is None:
        return True                       # kein Volltext: bei der Überschriften-Prüfung bleiben
    return len(A & B) / min(len(A), len(B)) >= VOLL_SCHWELLE

VOLL_SCHWELLE = 0.22

def pruefen(g):
    """Teilt eine Gruppe wieder auf, wenn die Volltexte nicht zusammenpassen."""
    teile = []
    for x in g:
        for t in teile:
            if familie(x) not in {familie(y) for y in t} and all(voll_aehnlich(x, y) for y in t):
                t.append(x); break
        else:
            teile.append([x])
    return teile

HEIMAT = ("Wien", "Niederösterreich", "NÖ-", "NÖ ", "NÖN", "Gänserndorf", "Mistelbach", "Marchfeld", "Weinviertel",
          "Deutsch-Wagram", "Wolkersdorf", "Strasshof", "Groß-Enzersdorf", "Laa an der Thaya", "Poysdorf")
FERN = ("Burgenland", "Kärnten", "Oberösterreich", "OÖ", "Salzburg", "Steiermark", "Tirol", "Vorarlberg", "Graz", "Linz", "Innsbruck", "Klagenfurt")

def relevanz(a, jetzt):
    """Punkte für die Wichtigkeit: Top-Schlagzeile, mehrere Zeitungen, Wien/NÖ, Aktualität."""
    fs = a["fassungen"]
    p = 0.0
    tops = [x["top"] for x in fs if x.get("top") is not None]
    if tops:
        p += 30 - min(tops) * 0.5
    p += 8 * (len({familie(x) for x in fs}) - 1)
    ort = " ".join(x["titel"] + " " + x.get("rubrik", "") for x in fs)
    if passt(ort, HEIMAT):
        p += 6
    elif passt(" ".join(x.get("rubrik", "") + " " + x["titel"] for x in fs), FERN):
        p -= 6
    zeiten = [x["zeit"] for x in fs if x["zeit"] != datetime.min]
    if zeiten:
        p += max(0.0, 6 - (jetzt - max(zeiten)).total_seconds() / 3600 / 3)
    return p

def bild_einbetten(url):
    try:
        import io, base64
        try:
            from PIL import Image
        except ImportError:
            return url                    # App ohne Pillow: Bild direkt aus dem Netz laden
        im = Image.open(io.BytesIO(holen(url))).convert("RGB")
        klein = im.width < 300
        im.thumbnail((480, 480))
        buf = io.BytesIO(); im.save(buf, "JPEG", quality=60, optimize=True)
        return ("klein " if klein else "") + "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    except Exception as e:
        print("  Bild fehlt:", url[:80], e)
        return ""

def main(ausgabe=None, speicher=None):
    _cache.clear(); _marken.clear()      # in der App läuft main() mehrmals im selben Prozess
    if speicher:
        speicher_laden(speicher)
    cfg = json.loads((HERE / "quellen.json").read_text(encoding="utf-8"))
    # alle Übersichten (Feeds, Sitemaps, Startseiten) gleichzeitig vorab laden
    adressen = {f[k] for kat in cfg["kategorien"] for f in kat["feeds"] for k in ("url", "startseite") if f.get(k)}
    def vorab(u):
        try: holen(u)
        except Exception: pass
    with ThreadPoolExecutor(16) as ex:
        list(ex.map(vorab, adressen))
    sperre = cfg.get("stichwoerter_ausschluss", [])
    gesehen, sektionen, fehler, roh = set(), [], [], []
    for kat in cfg["kategorien"]:
        je_quelle = []
        for feed in kat["feeds"]:
            try:
                arts = sorted(lesen(feed), key=lambda a: a["zeit"], reverse=True)
                je_quelle.append(arts)
            except Exception as e:
                fehler.append(f'{kat["name"]} / {feed["quelle"]}: {e}')
        # Quellen abwechselnd nehmen, damit keine alles verdrängt; doppelt so viele Kandidaten wie Plätze
        # Alle Artikel aus dem Zeitfenster (Standard: 24 Stunden); Artikel ohne Datum (Leserbriefe) immer
        grenze = datetime.now(WIEN).replace(tzinfo=None) - timedelta(hours=kat.get("stunden", cfg.get("stunden", 24)))
        platz = kat.get("max", cfg["max_pro_kategorie"])   # nur noch Sicherheitsgrenze
        je_quelle = [[a for a in l if a["zeit"] == datetime.min or a["zeit"] >= grenze] for l in je_quelle]
        kandidaten, runde = [], 0
        tops = sorted((a for l in je_quelle for a in l if a.get("top") is not None), key=lambda a: a["top"])
        for a in tops:
            titel_key = re.sub(r"\W+", "", a["titel"].lower())[:60]
            if a["link"] not in gesehen and not passt(a["titel"] + " " + a["teaser"], sperre):
                gesehen.update((a["link"], titel_key)); kandidaten.append(a)
        while any(runde < len(l) for l in je_quelle):
            for l in je_quelle:
                if runde < len(l):
                    a = l[runde]
                    titel_key = re.sub(r"\W+", "", a["titel"].lower())[:60]
                    if a["titel"] and a["link"] not in gesehen and titel_key not in gesehen and not passt(a["titel"] + " " + a["teaser"], sperre):
                        gesehen.update((a["link"], titel_key)); kandidaten.append(a)
            runde += 1
        # Gleiche Geschichte von verschiedenen Zeitungen zu einem Eintrag mit mehreren Fassungen zusammenfassen
        gruppen = []
        for a in kandidaten:
            for g in gruppen if kat.get("gruppieren", True) else []:
                if familie(a) not in {familie(x) for x in g} and all(gleiche_geschichte(a, x) for x in g):
                    g.append(a); break
            else:
                gruppen.append([a])
        roh.append((kat, gruppen))

    alle = [f for _, gs in roh for g in gs for f in g]
    with ThreadPoolExecutor(16) as ex:
        for a, info in zip(alle, ex.map(seite_lesen, [a["link"] for a in alle])):
            a["voll"] = info["voll"]
            if info.get("bezahlt") and a["voll"] and sum(len(t) for _, t in a["voll"]) < 1500:
                a["voll"] = a["voll"] + [("hinweis", "Dieser Artikel ist bei " + a["quelle"] + " kostenpflichtig – hier steht nur der frei zugängliche Teil.")]
            a["bild"] = a["bild"] or info["bild"]
            a["teaser"] = a["teaser"] or kuerzen(info["beschreibung"])
    print(f"  Volltext bei {sum(1 for a in alle if a['voll'])} von {len(alle)} Artikeln")

    jetzt = datetime.now(WIEN).replace(tzinfo=None)
    getrennt = 0
    for kat, gruppen in roh:
        geprueft = []
        for g in gruppen:
            t = pruefen(g)
            getrennt += len(t) - 1
            geprueft += t
        ok = []
        for g in geprueft[:kat.get("max", cfg["max_pro_kategorie"])]:
            haupt = next((x for x in g if x.get("bild")), g[0])
            haupt["fassungen"] = [haupt] + [x for x in g if x is not haupt]
            haupt["top"] = min((x["top"] for x in g if x.get("top") is not None), default=None)
            ok.append(haupt)
        weitere = []
        if kat.get("nach_zeit", True):
            neueste = lambda a: max(x["zeit"] for x in a["fassungen"])
            for a in ok:
                a["punkte"] = relevanz(a, jetzt)
            # Top-Schlagzeilen immer zuerst (in der Reihenfolge der krone.at-Startseite), danach nach Wichtigkeit
            ok.sort(key=lambda a: (0, a["top"]) if a.get("top") is not None else (1, -a["punkte"]))
            # Wichtiges oben, der Rest unter "Weitere Meldungen" (nur bei längeren Rubriken)
            if len(ok) > cfg.get("weitere_ab", 24):
                n = sum(1 for a in ok if a["punkte"] >= cfg.get("wichtig_ab", 9))
                n = max(n, sum(1 for a in ok if a.get("top") is not None))
                n = min(max(n, 20), max(40, sum(1 for a in ok if a.get("top") is not None)))
                ok, weitere = ok[:n], sorted(ok[n:], key=neueste, reverse=True)
        sektionen.append((kat["name"], ok, weitere))
    print(f"  {getrennt} Fassungen nach Volltext-Prüfung wieder getrennt")

    n = cfg.get("bilder_pro_kategorie", 30)
    mit_bild = [a for _, ok, w in sektionen for a in (ok + w)[:n] if a.get("bild")]
    with ThreadPoolExecutor(16) as ex:
        for a, d in zip(mit_bild, ex.map(bild_einbetten, [a["bild"] for a in mit_bild])):
            a["daten"] = d

    render(cfg, sektionen, fehler, ausgabe)
    speicher_sichern()

def volltext_html(a):
    v = a.get("voll", [])
    if v and a["teaser"] and not v[0][1].startswith(a["teaser"][:40].rstrip("…")):
        v = [("lead", a["teaser"])] + v
    stil = {"h": "<h4>{}</h4>", "lead": '<p class="lead">{}</p>', "hinweis": '<p class="hinweis">{}</p>'}
    out = "".join(stil.get(art, "<p>{}</p>").format(html.escape(t)) for art, t in v)
    return out or (f'<p>{html.escape(a["teaser"])}</p><p class="hinweis">Den ganzen Text gibt es nur auf der Seite der Quelle.</p>')

def karte(a):
    zeit = a["zeit"].strftime("%H:%M") if a["zeit"] != datetime.min else ""
    d = a.get("daten", "")
    img = (f'<img class="klein" src="{d[6:]}" alt="" loading="lazy">' if d.startswith("klein ")
           else f'<img src="{d}" alt="" loading="lazy">' if d else "")
    teile = []
    for f in a["fassungen"]:
        fz = f["zeit"].strftime("%H:%M") if f["zeit"] != datetime.min else ""
        info = ("Leserbrief von " + f["autor"] if f.get("autor") else (f["quelle"] + " " + fz).strip())
        teile.append(f'<div class="voll" data-quelle="{html.escape(f["quelle"])}" data-titel="{html.escape(f["titel"])}" '
                     f'data-info="{html.escape(info)}" hidden>{volltext_html(f)}'
                     f'<p class="quelle"><a href="{html.escape(f["link"])}" target="_blank" rel="noopener">Original bei {html.escape(f["quelle"])} öffnen ↗</a></p>'
                     + (f'<p class="quelle"><a href="{html.escape(f["link"])}#comment-list" target="_blank" rel="noopener">💬 Kommentare auf krone.at lesen ↗</a></p>'
                        if re.search(r"krone\.at/(\d+|das-freie-wort/)", f["link"]) else "") + '</div>')
    andere = [f["quelle"] for f in a["fassungen"][1:]]
    auch = f'<span class="auch">Auch bei: {html.escape(", ".join(andere))}</span>' if andere else ""
    top = '<span class="top">Top-Schlagzeile</span>' if a.get("top") is not None else ""
    autor = f'<div class="autor">✉ {html.escape(a["autor"])}</div>' if a.get("autor") else ""
    unten = ("Leserbrief" + (f' vom {a["vom"]}' if a.get("vom") else "")) if a.get("autor") else f'{a["quelle"]} {zeit}'
    return (f'<article tabindex="0"{" class=brief" if a.get("autor") else ""}>{img}{autor}{top}<h3>{html.escape(a["titel"])}</h3>'
            f'<p>{html.escape(a["teaser"])}</p>{auch}'
            f'<small>{html.escape(unten)}{" · ganzer Artikel" if a.get("voll") else ""}</small>'
            + "".join(teile) + '</article>')

def render(cfg, sektionen, fehler, ausgabe=None):
    if cfg.get("reihenfolge"):   # Anzeige-Reihenfolge (die Zuordnung der Artikel bleibt unverändert)
        rang = {n: i for i, n in enumerate(cfg["reihenfolge"])}
        sektionen = sorted(sektionen, key=lambda s: rang.get(s[0], 99))
    heute = datetime.now(WIEN)
    tage = ["Mo","Di","Mi","Do","Fr","Sa","So"]
    stand = f"{tage[heute.weekday()]}, {heute:%d.%m.%Y} · Stand {heute:%H:%M} Uhr · Version {cfg.get('version', '0')}" + (" · GitHub" if __name__ == "bauen_netz" else "")
    nav = "".join(f'<a href="#s{i}">{html.escape(n)}</a>' for i, (n, a, w) in enumerate(sektionen) if a or w)
    body = ""
    for i, (name, arts, weitere) in enumerate(sektionen):
        if not arts and not weitere: continue
        tops = [a for a in arts if a.get("top") is not None]
        rest = [a for a in arts if a.get("top") is None]
        body += f'<section id="s{i}"><h2>{html.escape(name)}</h2>'
        if tops:   # eigener Block, damit alle Top-Schlagzeilen vor den anderen Berichten stehen
            body += '<div class="spalten topblock">' + "".join(karte(a) for a in tops) + '</div>'
        if rest:
            body += '<div class="spalten">' + "".join(karte(a) for a in rest) + '</div>'
        if weitere:
            body += (f'<details class="weitere"><summary>Weitere Meldungen ({len(weitere)})</summary>'
                     f'<div class="spalten">' + "".join(karte(a) for a in weitere) + '</div></details>')
        body += (f'<p class="ende">Ende der Rubrik {html.escape(name)}</p><p class="weginfo" hidden></p>'
                 f'<p class="ende"><button class="hoch" type="button">↑ Andere Rubrik wählen</button></p></section>')
    if fehler:
        body += '<footer><details><summary>Nicht erreichbare Quellen</summary><ul>' + \
                "".join(f"<li>{html.escape(f)}</li>" for f in fehler) + "</ul></details></footer>"

    seite = f"""<!DOCTYPE html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(cfg['titel'])}</title>
<meta name="claude:search" content="Eine persönliche Tageszeitung mit Artikeln aus österreichischen Nachrichtenquellen, nach Rubriken geordnet, mit Suche und Wort-Filtern. Artikel als Karten in Spalten; jeder Artikel öffnet den ganzen Text und verlinkt auf das Original."><style>
:root{{color-scheme:light dark;--rot:#c8102e;--bg:#fff;--ink:#1b1b1b;--mut:#666;--rule:#c9c9c9;--karte:#f4f2ed}}
@media (prefers-color-scheme:dark){{:root{{--bg:#15171a;--ink:#e9e6df;--mut:#9a978f;--rule:#3a3d42;--karte:#1f2226}}}}
:root[data-theme=light]{{color-scheme:light;--bg:#fff;--ink:#1b1b1b;--mut:#666;--rule:#c9c9c9;--karte:#f4f2ed}}
:root[data-theme=dark]{{color-scheme:dark;--bg:#15171a;--ink:#e9e6df;--mut:#9a978f;--rule:#3a3d42;--karte:#1f2226}}
body{{margin:0;background:var(--bg);color:var(--ink);font:19px/1.45 Georgia,'Times New Roman',serif}}
nav{{position:sticky;top:0;z-index:5;background:var(--bg);border-bottom:2px solid var(--ink);padding:6px 12px 8px;font-family:system-ui,sans-serif}}
#reiter{{display:flex;overflow-x:auto;white-space:nowrap;scrollbar-width:none;padding-bottom:2px}}#reiter::-webkit-scrollbar{{display:none}}
#reiter a{{margin-right:4px;flex:none;color:var(--ink);text-decoration:none;font-weight:600;padding:7px 12px;border-radius:4px}}
#reiter a.aktiv{{background:var(--ink);color:var(--bg)}}
#werkzeug{{display:flex;flex-wrap:wrap;align-items:center;padding-top:2px;margin:0 -4px}}#werkzeug>*{{margin:4px}}
.feld{{position:relative;display:flex;align-items:center;flex:1 1 140px;max-width:230px}}
.feld input{{font:16px system-ui,sans-serif;min-height:38px;width:100%;box-sizing:border-box;padding:4px 32px 4px 12px;border:2px solid var(--rule);border-radius:19px;background:var(--bg);color:var(--ink)}}
.feld input:focus{{outline:none;border-color:var(--ink)}}.feld input::-webkit-search-cancel-button{{display:none}}
.feld input.an{{border-color:var(--ink)}}#aus.an{{border-color:var(--rot)}}
.x{{position:absolute;right:3px;width:32px;height:32px;border:0;background:none;color:var(--ink);font-size:20px;cursor:pointer}}
#nrl{{flex:none;display:flex;align-items:center;font-size:15px;min-height:38px;cursor:pointer;user-select:none}}#nr{{width:20px;height:20px;margin:0 6px 0 0;accent-color:var(--ink)}}
#neu{{flex:none;font:600 20px system-ui,sans-serif;min-height:38px;min-width:42px;padding:2px 10px;border:2px solid var(--ink);border-radius:19px;background:var(--bg);color:var(--ink);cursor:pointer}}
#anw{{flex:none;font:600 15px system-ui,sans-serif;min-height:38px;padding:4px 16px;border:2px solid var(--ink);border-radius:19px;background:var(--ink);color:var(--bg);cursor:pointer}}
#stand{{margin-left:auto;font-size:.78rem;color:var(--mut)}}
.verlauf{{position:absolute;top:calc(100% + 4px);left:0;z-index:8;width:260px;max-height:60vh;overflow-y:auto;background:var(--bg);border:1px solid var(--ink);border-radius:8px;box-shadow:0 8px 24px rgba(0,0,0,.25);list-style:none;margin:0;padding:4px 0}}
.verlauf[hidden]{{display:none}}.verlauf .k{{font-size:.75rem;color:var(--mut);padding:4px 12px;text-transform:uppercase;letter-spacing:.04em}}
.verlauf li{{display:flex;align-items:center}}.verlauf li.drin .w{{font-weight:700}}.verlauf li.drin .w::before{{content:"✓ "}}
.verlauf .w{{flex:1;text-align:left;font:16px system-ui,sans-serif;min-height:42px;padding:4px 12px;border:0;background:none;color:var(--ink);cursor:pointer}}
.verlauf .del{{width:42px;min-height:42px;border:0;background:none;color:var(--mut);font-size:18px;cursor:pointer}}
body.sucht main section{{display:none!important}}body.sucht #reiter a.aktiv{{background:none;color:var(--ink)}}
.rub{{display:block;font:600 .75rem system-ui,sans-serif;color:var(--mut);text-transform:uppercase;letter-spacing:.04em;margin-bottom:4px}}
#th{{text-transform:none;letter-spacing:0}}
main{{padding:0 14px 40px;max-width:1500px;margin:auto}}section{{padding-top:4px}}
h2{{font-size:1.7rem;border-bottom:2px solid var(--ink);margin:16px 0 14px;text-transform:uppercase;letter-spacing:.06em}}
.spalten{{column-width:330px;column-gap:18px}}.topblock{{border-bottom:2px solid var(--rule);margin-bottom:16px}}
article{{break-inside:avoid;display:inline-block;width:100%;box-sizing:border-box;margin:0 0 16px;padding:12px 14px 10px;background:var(--karte);border:1px solid var(--rule);border-radius:8px;cursor:pointer}}
article.weg{{display:none}}
h3{{font-size:1.2rem;margin:0 0 6px;line-height:1.25}}
article>img{{width:calc(100% + 28px);max-width:none;height:190px;aspect-ratio:16/9;object-fit:cover;display:block;margin:-12px -14px 10px;border-radius:7px 7px 0 0}}
article>img.klein{{float:right;width:110px;height:110px;aspect-ratio:1;margin:0 0 6px 12px;border-radius:4px}}
@supports (aspect-ratio:1){{article>img{{height:auto}}article>img.klein{{height:auto}}}}
article::after{{content:"";display:block;clear:both}}
article p{{margin:0 0 6px;font-size:.95rem}}
article.brief{{border-left:5px solid var(--ink)}}
.autor{{font:700 .95rem system-ui,sans-serif;margin:0 0 6px;padding-bottom:6px;border-bottom:1px solid var(--rule)}}
small{{color:var(--mut);font-family:system-ui,sans-serif}}
body.reiter main section{{display:none}}body.reiter main section.aktiv{{display:block}}
.weitere{{margin:6px 0 10px}}.weitere>summary{{font:600 1.05rem system-ui,sans-serif;cursor:pointer;padding:12px 16px;border:2px solid var(--ink);border-radius:8px;margin-bottom:14px;list-style:none;text-align:center}}
.weitere>summary::-webkit-details-marker{{display:none}}.weitere>summary::before{{content:"▸ "}}.weitere[open]>summary::before{{content:"▾ "}}
.ende,.weginfo{{text-align:center;font-family:system-ui,sans-serif;color:var(--mut);margin:8px 0 0}}
.ende:first-of-type{{border-top:2px solid var(--ink);padding-top:22px;margin-top:10px;font-size:1.1rem}}
.hoch{{font:600 1rem system-ui,sans-serif;min-height:44px;padding:8px 18px;border:2px solid var(--ink);background:var(--bg);color:var(--ink);cursor:pointer}}
.top{{display:inline-block;background:var(--rot);color:#fff;font:700 .75rem system-ui,sans-serif;text-transform:uppercase;letter-spacing:.04em;padding:2px 7px;margin:0 0 5px}}
.auch{{display:block;font-family:system-ui,sans-serif;font-size:.85rem;font-weight:600;margin:2px 0 4px}}
.auch::before{{content:"◆ ";font-size:.7rem}}
#tabs{{display:flex;flex-wrap:wrap;margin:0 -4px 18px;font-family:system-ui,sans-serif}}
#tabs button{{margin:4px;font:600 1rem system-ui,sans-serif;min-height:44px;padding:8px 16px;border:2px solid var(--ink);background:var(--bg);color:var(--ink);cursor:pointer}}
#tabs button[aria-pressed=true]{{background:var(--ink);color:var(--bg)}}
#tabs span{{width:100%;margin:0 4px;font-size:.9rem;color:var(--mut)}}article:focus-visible{{outline:2px solid var(--ink);outline-offset:2px}}
#leser{{position:fixed;top:0;right:0;bottom:0;left:0;background:rgba(0,0,0,.55);display:flex;justify-content:center;align-items:flex-start;overflow-y:auto;padding:24px 12px;z-index:9}}
#leser[hidden]{{display:none}}
#blatt{{background:var(--bg);color:var(--ink);max-width:760px;width:100%;padding:28px 32px 36px;position:relative;box-shadow:0 10px 40px rgba(0,0,0,.4)}}
#blatt h3{{font-size:2rem;line-height:1.15;margin:0 0 14px}}#blatt img{{width:100%;height:auto;margin-bottom:16px}}
#blatt img.klein{{float:none;width:100%;max-width:300px}}
#blatt p{{font-size:1.1rem;line-height:1.6;margin:0 0 14px}}#blatt h4{{font-size:1.25rem;margin:22px 0 8px}}
#blatt .lead{{font-weight:bold}}#blatt small{{display:block;margin-bottom:18px}}#blatt .hinweis{{color:var(--mut);font-style:italic}}
#blatt .quelle a{{color:var(--ink);font-family:system-ui,sans-serif;font-size:1rem}}
#zu{{position:sticky;top:0;float:right;margin:-12px -18px 0 0;width:48px;height:48px;font-size:28px;border:0;background:var(--bg);color:var(--ink);cursor:pointer}}
body.offen{{overflow:hidden}}footer{{padding:0 28px 30px;color:var(--mut);font-size:.8rem}}
</style></head><body>
<nav><div id="reiter">{nav}</div>
<div id="werkzeug">
<div class="feld"><input id="q" type="search" placeholder="Suchen …" aria-label="Alle Artikel durchsuchen" autocomplete="off" enterkeyhint="search"><button class="x" id="qx" type="button" aria-label="Suche löschen" hidden>×</button></div>
<label id="nrl"><input type="checkbox" id="nr"> nur diese Rubrik</label>
<div class="feld"><input id="zeigen" type="search" placeholder="Nur zeigen …" aria-label="Nur Artikel mit diesen Wörtern zeigen, mit Komma getrennt" autocomplete="off" enterkeyhint="done"><button class="x" type="button" aria-label="Feld leeren" hidden>×</button><ul class="verlauf" hidden></ul></div>
<div class="feld"><input id="aus" type="search" placeholder="Ausblenden …" aria-label="Artikel mit diesen Wörtern ausblenden, mit Komma getrennt" autocomplete="off" enterkeyhint="done"><button class="x" type="button" aria-label="Feld leeren" hidden>×</button><ul class="verlauf" hidden></ul></div>
<button id="anw" type="button">Anwenden</button>
<span id="stand">{stand}</span></div></nav>
<main>{body}<div id="treffer" hidden><h2 id="th"></h2><div class="spalten" id="tl"></div><p class="ende" id="tende"></p></div></main>
<div id="leser" hidden><div id="blatt" role="dialog" aria-modal="true"><button id="zu" aria-label="Schließen">×</button><div id="inhalt"></div></div></div>
<script>{{
document.body.classList.add('reiter');
if(window.App){{const b=document.createElement('button');b.id='neu';b.type='button';b.textContent='↻';b.title='Aktualisieren';b.setAttribute('aria-label','Zeitung jetzt aktualisieren');
  b.addEventListener('click',()=>{{b.disabled=true;b.textContent='…';App.aktualisieren()}});
  document.getElementById('werkzeug').insertBefore(b,document.getElementById('stand'))}}
const sek=[...document.querySelectorAll('main section')],links=[...document.querySelectorAll('#reiter a')];
function rubrik(){{
  const id=location.hash.slice(1);const z=sek.find(x=>x.id===id)||sek[0];
  sek.forEach(x=>x.classList.toggle('aktiv',x===z));
  links.forEach(a=>{{const an=a.hash==='#'+z.id;a.classList.toggle('aktiv',an);if(an)a.scrollIntoView({{inline:'nearest',block:'nearest'}})}});
  scrollTo(0,0);
}}
links.forEach(a=>a.addEventListener('click',e=>{{e.preventDefault();if(location.hash!==a.hash)location.hash=a.hash;else rubrik()}}));
addEventListener('hashchange',rubrik);rubrik();
document.querySelectorAll('.hoch').forEach(b=>b.addEventListener('click',()=>scrollTo({{top:0,behavior:'smooth'}})));
const leser=document.getElementById('leser'),inhalt=document.getElementById('inhalt');

// ---- Speicher: Gerät (localStorage) und, wenn verfügbar, das Claude-Konto ----
let daten={{}},kontoDoc=null;
try{{daten=JSON.parse(localStorage.getItem('tageszeitung')||'{{}}')||{{}}}}catch(e){{}}
function sichern(){{
  try{{localStorage.setItem('tageszeitung',JSON.stringify(daten))}}catch(e){{}}
  if(kontoDoc)kontoDoc.set(JSON.parse(JSON.stringify(daten))).catch(()=>{{}});
}}

// ---- Suche, Nur-zeigen und Ausblenden ----
const q=document.getElementById('q'),qx=document.getElementById('qx'),treffer=document.getElementById('treffer'),
      tl=document.getElementById('tl'),th=document.getElementById('th'),tende=document.getElementById('tende'),
      fz=document.getElementById('zeigen'),fa=document.getElementById('aus'),nr=document.getElementById('nr');
const norm=t=>t.toLowerCase().normalize('NFC');
const woerter=s=>[...new Set(s.split(',').map(w=>w.trim()).filter(w=>w.length>=2))];
const esc=w=>w.replace(/[.*+?^${{}}()|[\\]\\\\]/g,'\\\\$&');
const amAnfang=w=>new RegExp('(?<![a-zäöüß0-9])'+esc(norm(w)));
const index=[...document.querySelectorAll('main section article')].map(a=>{{
  const k=a.cloneNode(true);k.querySelectorAll('.voll').forEach(v=>v.remove());
  return {{a,sek:a.closest('section'),rub:a.closest('section').querySelector('h2').textContent,kopf:norm(k.textContent),t:norm(a.textContent)}}
}});
let warte=null;
function ausblenden(){{
  const ws=woerter(fa.value).map(amAnfang);
  const n=new Map();
  for(const x of index){{const weg=ws.some(r=>r.test(x.kopf));x.a.classList.toggle('weg',weg);if(weg)n.set(x.sek,(n.get(x.sek)||0)+1)}}
  for(const s of sek){{const p=s.querySelector('.weginfo'),z=n.get(s)||0;p.hidden=!z;
    p.textContent=z?(z===1?'1 Artikel':z+' Artikel')+' ausgeblendet ('+woerter(fa.value).join(', ')+')':''}}
}}
function liste(){{
  const wort=q.value.trim();qx.hidden=!wort;
  const zw=woerter(fz.value);
  if(wort.length<2&&!zw.length){{if(document.body.classList.contains('sucht')){{document.body.classList.remove('sucht');treffer.hidden=true;rubrik()}}return}}
  const teile=wort.length>=2?norm(wort).split(/\\s+/):[],zr=zw.map(amAnfang);
  const nur=nr.checked?sek.find(s=>s.classList.contains('aktiv')):null;
  const gef=index.filter(x=>(!nur||x.sek===nur)&&!x.a.classList.contains('weg')&&teile.every(w=>x.t.includes(w))&&(!zr.length||zr.some(r=>r.test(x.t))));
  tl.innerHTML='';
  for(const x of gef.slice(0,200)){{
    const k=x.a.cloneNode(true);k.querySelectorAll('.voll').forEach(v=>v.remove());
    const r=document.createElement('span');r.className='rub';r.textContent=x.rub;
    const bi=k.querySelector(':scope>img:not(.klein)');if(bi)bi.after(r);else k.prepend(r);
    k.addEventListener('click',e=>{{if(!e.target.closest('a'))auf(x.a)}});
    k.addEventListener('keydown',e=>{{if(e.key==='Enter')auf(x.a)}});
    tl.append(k);
  }}
  const was=[wort.length>=2?'„'+wort+'“':'',zw.length?'mit: '+zw.join(', '):''].filter(Boolean).join(' · ');
  th.textContent=(gef.length?gef.length+' Artikel ':'Keine Artikel ')+was+(nur?' – nur in '+nur.querySelector('h2').textContent:'');
  tende.textContent=gef.length>200?'Nur die ersten 200 werden gezeigt – genauer eingrenzen.':'';
  document.body.classList.add('sucht');treffer.hidden=false;scrollTo(0,0);
}}
q.addEventListener('input',()=>{{clearTimeout(warte);warte=setTimeout(liste,250)}});
q.addEventListener('keydown',e=>{{if(e.key==='Enter'){{clearTimeout(warte);liste();q.blur()}}if(e.key==='Escape'){{q.value='';liste()}}}});
qx.addEventListener('click',()=>{{q.value='';liste();q.focus()}});
links.forEach(a=>a.addEventListener('click',()=>{{if(q.value||fz.value){{q.value='';fz.value='';markieren();qx.hidden=true;document.body.classList.remove('sucht');treffer.hidden=true}}}}));

// Verlauf (die letzten 20 Eingaben je Feld) als Klappliste unter dem Feld
const felder=[[fz,'zeigen'],[fa,'aus']];
function markieren(){{for(const [f] of felder){{f.classList.toggle('an',!!woerter(f.value).length);f.nextElementSibling.hidden=!f.value}}}}
function anwenden(){{
  for(const [f,k] of felder){{
    const ws=woerter(f.value),alt=daten['verlauf_'+k]||[];
    daten['verlauf_'+k]=[...ws,...alt.filter(w=>!ws.some(n=>norm(n)===norm(w)))].slice(0,20);
    f.value=ws.join(', ');
  }}
  daten.aus=fa.value;sichern();markieren();ausblenden();liste();
  for(const [f] of felder){{f.blur();zeigeVerlauf(f,false)}}
}}
function zeigeVerlauf(f,an){{
  const ul=f.parentElement.querySelector('.verlauf'),k=f===fz?'zeigen':'aus',v=daten['verlauf_'+k]||[];
  if(!an||!v.length){{ul.hidden=true;return}}
  const drin=woerter(f.value).map(norm);
  ul.innerHTML='';const kopf=document.createElement('li');kopf.className='k';kopf.textContent='Zuletzt verwendet';ul.append(kopf);
  for(const w of v){{
    const li=document.createElement('li');if(drin.includes(norm(w)))li.className='drin';
    const b=document.createElement('button');b.type='button';b.className='w';b.textContent=w;
    b.addEventListener('click',()=>{{const ws=woerter(f.value);const i=ws.findIndex(x=>norm(x)===norm(w));
      if(i>=0)ws.splice(i,1);else ws.push(w);f.value=ws.join(', ')+(ws.length?', ':'');markieren();zeigeVerlauf(f,true)}});
    const d=document.createElement('button');d.type='button';d.className='del';d.textContent='×';d.setAttribute('aria-label',w+' aus der Liste löschen');
    d.addEventListener('click',()=>{{daten['verlauf_'+k]=v.filter(x=>x!==w);sichern();zeigeVerlauf(f,true)}});
    li.append(b,d);ul.append(li);
  }}
  ul.hidden=false;
}}
for(const [f] of felder){{
  const ul=f.parentElement.querySelector('.verlauf');
  ul.addEventListener('pointerdown',e=>e.preventDefault());   // Feld behält den Fokus
  f.addEventListener('focus',()=>zeigeVerlauf(f,true));
  f.addEventListener('blur',()=>setTimeout(()=>{{if(document.activeElement!==f)zeigeVerlauf(f,false)}},150));
  f.addEventListener('input',markieren);
  f.addEventListener('keydown',e=>{{if(e.key==='Enter'){{e.preventDefault();anwenden()}}if(e.key==='Escape')f.blur()}});
  f.nextElementSibling.addEventListener('click',()=>{{f.value='';markieren();f.focus()}});
}}
document.getElementById('anw').addEventListener('click',anwenden);
nr.addEventListener('change',()=>{{daten.nur_rubrik=nr.checked;sichern();liste()}});
function uebernehmen(){{nr.checked=!!daten.nur_rubrik;fa.value=daten.aus||'';markieren();ausblenden()}}
uebernehmen();
(async()=>{{try{{
  if(!window.claude||!window.claude.use)return;
  const [db,user]=await Promise.all([window.claude.use('db'),window.claude.use('user')]);
  if(!db||!user)return;
  const id=await user.id();if(!id)return;
  const doc=db.doc('data/users/'+id+'/einstellungen');
  const snap=await doc.get();
  if(snap.exists){{const d=snap.data()||{{}};daten=Object.assign({{}},daten,JSON.parse(JSON.stringify(d)));
    try{{localStorage.setItem('tageszeitung',JSON.stringify(daten))}}catch(e){{}}
    if(document.activeElement!==fa)uebernehmen();}}
  kontoDoc=doc;
  if(!snap.exists&&!(snap.metadata&&snap.metadata.fromCache)&&Object.keys(daten).length)sichern();
}}catch(e){{}}}})();

// ---- Leseansicht ----
function zeige(art,f,kopf){{
  inhalt.querySelectorAll('.fassung').forEach(e=>e.remove());
  const box=document.createElement('div');box.className='fassung';
  const h=document.createElement('h3');h.textContent=f.dataset.titel;
  const sm=document.createElement('small');sm.textContent=f.dataset.info;
  box.append(h,sm);for(const k of f.children)box.append(k.cloneNode(true));
  inhalt.append(box);
  kopf&&kopf.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',b.dataset.i==f.dataset.i));
}}
function auf(art){{
  inhalt.innerHTML='';
  const img=art.querySelector(':scope>img');if(img)inhalt.append(img.cloneNode());
  const fs=[...art.querySelectorAll('.voll')];fs.forEach((f,i)=>f.dataset.i=i);
  let kopf=null;
  if(fs.length>1){{
    kopf=document.createElement('div');kopf.id='tabs';
    const s=document.createElement('span');s.textContent=fs.length+' Zeitungen berichten darüber:';kopf.append(s);
    fs.forEach(f=>{{const b=document.createElement('button');b.textContent=f.dataset.quelle;b.dataset.i=f.dataset.i;
      b.addEventListener('click',e=>{{e.stopPropagation();zeige(art,f,kopf)}});kopf.append(b)}});
    inhalt.append(kopf);
  }}
  zeige(art,fs[0],kopf);
  leser.hidden=false;document.body.classList.add('offen');leser.scrollTop=0;
  try{{history.pushState({{leser:1}},'')}}catch(e){{}}
}}
function zu(){{leser.hidden=true;document.body.classList.remove('offen')}}
document.querySelectorAll('main section article').forEach(a=>{{
  a.addEventListener('click',e=>{{if(!e.target.closest('a'))auf(a)}});
  a.addEventListener('keydown',e=>{{if(e.key==='Enter')auf(a)}});
}});
document.getElementById('zu').addEventListener('click',()=>history.state&&history.state.leser?history.back():zu());
leser.addEventListener('click',e=>{{if(e.target===leser)document.getElementById('zu').click()}});
addEventListener('keydown',e=>{{if(e.key==='Escape'&&!leser.hidden)document.getElementById('zu').click()}});
addEventListener('popstate',zu);
}}</script></body></html>"""
    out = Path(ausgabe) if ausgabe else Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "index.html"
    out.write_text(seite, encoding="utf-8")
    print(f"{out} geschrieben, {sum(len(a) + len(w) for _, a, w in sektionen)} Artikel, {len(fehler)} Fehler")
    for f in fehler: print("  !", f)


if __name__ == "__main__":
    main()
