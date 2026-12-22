"""Verbindung zwischen App und Generator.
Holt bei jedem Bau die neueste Fassung von Generator und Quellenliste von GitHub;
klappt das nicht, wird die zuletzt geladene oder die in der App mitgelieferte Fassung genommen."""
import os, io, json, contextlib, traceback, importlib.util, urllib.request
from pathlib import Path

NETZ = "https://raw.githubusercontent.com/Messerfuzi/tageszeitung/main/generator/"
DATEIEN = ("bauen.py", "quellen.json")

def _netz_holen(ordner):
    """Lädt beide Dateien; übernimmt sie nur, wenn beide in Ordnung sind."""
    ordner.mkdir(exist_ok=True)
    neu = {}
    try:
        for name in DATEIEN:
            with urllib.request.urlopen(urllib.request.Request(NETZ + name, headers={"User-Agent": "Tageszeitung-App"}), timeout=10) as r:
                daten = r.read()
            if name.endswith(".py"):
                compile(daten, name, "exec")
            else:
                json.loads(daten)
            neu[name] = daten
    except Exception as e:
        return f"GitHub nicht erreichbar ({e}) – nehme gespeicherte Fassung"
    for name, daten in neu.items():
        (ordner / (name + ".neu")).write_bytes(daten)
        os.replace(ordner / (name + ".neu"), ordner / name)
    return "Generator von GitHub"

def _modul(pfad):
    spec = importlib.util.spec_from_file_location("bauen_netz", pfad)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m

def bauen(ziel, speicher=None):
    try:
        import certifi
        os.environ.setdefault("SSL_CERT_FILE", certifi.where())
    except Exception:
        pass
    log = io.StringIO()
    hinweis = ""
    if speicher:
        code = Path(speicher) / "code"
        hinweis = _netz_holen(code)
        if all((code / n).exists() for n in DATEIEN):
            try:
                m = _modul(code / "bauen.py")
                with contextlib.redirect_stdout(log):
                    m.main(ziel, speicher)
                return "OK\n" + hinweis + "\n" + log.getvalue()[-1500:]
            except Exception:
                hinweis += "\nGitHub-Fassung fehlerhaft, nehme mitgelieferte:\n" + traceback.format_exc()[-800:]
    import bauen as b    # in der App mitgelieferte Fassung
    try:
        with contextlib.redirect_stdout(log):
            b.main(ziel, speicher)
        return "OK\n" + hinweis + "\n" + log.getvalue()[-1500:]
    except Exception:
        return "FEHLER\n" + hinweis + "\n" + traceback.format_exc()[-1500:] + "\n" + log.getvalue()[-800:]
