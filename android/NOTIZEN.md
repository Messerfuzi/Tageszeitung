# Tageszeitung-App – Projektnotizen

## Aufbau
- Android-App in Java (ohne AndroidX), WebView zeigt die Zeitung.
- Python läuft über Chaquopy 17.2 (Python 3.13, nur arm64-v8a) direkt auf dem Tablet.
- Build: JDK 21, Gradle 8.14.3, AGP 8.13.2, Android SDK 35 unter /opt/android-sdk.
  Maven Central über Google-Spiegel (maven-central.storage-download.googleapis.com), weil repo1 Anfragen bremst (429).
- Signierschlüssel: schluessel/tageszeitung.jks (Passwort/Alias: tageszeitung). NICHT neu erzeugen,
  sonst lassen sich Updates nicht über die alte App installieren.

## SDK neu einrichten (neue Cloud-Sitzung)
    mkdir -p /opt/android-sdk/cmdline-tools && cd /tmp && curl -sSfL -o clt.zip https://dl.google.com/android/repository/commandlinetools-linux-13114758_latest.zip
    unzip -q clt.zip -d /opt/android-sdk/cmdline-tools && mv /opt/android-sdk/cmdline-tools/cmdline-tools /opt/android-sdk/cmdline-tools/latest
    yes | /opt/android-sdk/cmdline-tools/latest/bin/sdkmanager --licenses; /opt/android-sdk/cmdline-tools/latest/bin/sdkmanager "platform-tools" "platforms;android-35" "build-tools;35.0.0"
    cd <projekt> && echo "sdk.dir=/opt/android-sdk" > local.properties && gradle --no-daemon assembleRelease

## Schritte
1. [erledigt] Werkzeuge + Gerüst.
2. [erledigt, am Tablet noch ungetestet] Generator (bauen.py) in die App: Zeitung auf dem Tablet bauen, Bilder als Adressen statt eingebettet
   (kein Pillow nötig), Ergebnis im WebView anzeigen, Knopf „Jetzt aktualisieren“.
3. [erledigt] Anzeige-Feinheiten: Zurück-Taste schließt Leseansicht, Links öffnen im Browser, Speicher für Filter (localStorage).
4. [erledigt, ungetestet] Automatische Ausgaben 2× täglich im Hintergrund (WorkManager-Ersatz: AlarmManager/JobScheduler).
5. quellen.json aus dem Netz nachladen (Ort noch offen, z. B. GitHub), Feinschliff.

## Stand Schritt 2
- app/src/main/python/bauen.py und quellen.json sind KOPIEN von generator/ (vor jedem App-Bau neu kopieren).
- app_start.bauen(ziel) ruft bauen.main(ziel); ohne Pillow werden Bilder als Adressen eingebunden.
- Haupt.java: zeigt files/zeitung.html über https://zeitung.local/index.html (shouldInterceptRequest),
  baut beim Start neu, wenn älter als 6 h; JS-Brücke window.App.aktualisieren(); fremde Links -> Browser.
- pip in der App: tzdata (für zoneinfo), certifi (SSL).

## Stand Schritt 3 (app3)
- Bauer.java: gemeinsamer Bau (App + Hintergrund), nur einer gleichzeitig.
- Zeitplan.java: AlarmManager.setWindow ~4:00/17:00 (+30 min Fenster) -> Wecker (BroadcastReceiver, auch BOOT_COMPLETED)
  -> JobScheduler mit Netzbedingung -> Auftrag (JobService) baut.
- Haupt: fragt einmalig nach Akku-Optimierung-Ausnahme; onResume lädt neuere Ausgabe nach.
- Offen: Schritt 5 (quellen.json/bauen.py aus dem Netz nachladen) – Ort noch nicht entschieden (Vorschlag: öffentliches GitHub-Repo).

## Stand app4 (ersetzt Hintergrund-Plan aus app3)
- KEINE Hintergrund-Aktualisierung mehr (Wunsch: nur wenn die Zeitung benutzt wird). Zeitplan/Wecker/Auftrag entfernt.
- Beim Öffnen (onResume): Ausgabe älter als 30 min -> bauen, Schleier „Aktualisiere Artikel …“ (antippbar = alte Ausgabe lesen).
- bauen.py: Zwischenspeicher files/seiten.json (gelesene Artikelseiten, 2 Tage), Übersichten parallel vorab,
  404 nicht wiederholen, Fehler merken. main(ausgabe, speicher). Inkrementell: ~2–3 s am Server.

## Stand app5 – GitHub (ab jetzt maßgeblich)
- Repo github.com/Messerfuzi/tageszeitung (Zweig main). Dieses Repo ist die Hauptablage für Generator und App.
- app/build.gradle nimmt generator/ als Python-Quelle mit (sourceSets python.srcDirs), keine Kopien mehr.
- app_start.py lädt bei jedem Bau raw.githubusercontent.com/Messerfuzi/tageszeitung/main/generator/{bauen.py,quellen.json},
  prüft sie (compile / json) und legt sie in files/code/ ab. Fehlerhaft oder nicht erreichbar -> gespeicherte bzw. mitgelieferte Fassung.
  Repo muss öffentlich sein, sonst 404 (dann läuft die mitgelieferte Fassung).
- Achtung: Die Claude-Ausgabe (geplante Aufgabe) liest den Generator weiterhin aus dem Artifact (generator/ dort).
  Änderungen am Generator daher an BEIDEN Stellen ablegen, solange das so ist.
- Signierschlüssel: hat der Besitzer (tageszeitung-schluessel.jks), liegt nicht im Repo. Für neue App-Versionen nach android/schluessel/ legen.
