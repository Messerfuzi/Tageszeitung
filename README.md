# Tageszeitung

Persönliche Tageszeitung aus österreichischen Nachrichtenquellen.

- `generator/bauen.py` – baut aus Feeds und Artikelseiten eine HTML-Zeitung
- `generator/quellen.json` – Quellen, Rubriken, Filter, Version
- `android/` – Android-App (Java + Chaquopy), die den Generator direkt am Tablet ausführt.
  Die App lädt `generator/` bei jeder Aktualisierung von hier nach, Änderungen dort brauchen also keine neue App.

Bauen der App: siehe `android/NOTIZEN.md`. Der Signierschlüssel liegt nicht hier.
