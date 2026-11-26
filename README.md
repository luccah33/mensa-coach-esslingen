# Mensa-Coach · Esslingen-Flandernstraße

[Web-App auf GitHub Pages öffnen](https://luccah33.github.io/mensa-coach-esslingen/)

Wähle einen Angebotstag und deine Priorität. „Nur vegan empfehlen“ ist anfangs eingeschaltet. Die Empfehlung berücksichtigt dann nur ausdrücklich vegan gekennzeichnete Hauptgerichte. Alle Speisen bleiben im Plan. Tippe für Nährwerte und Kennzeichnungen auf eine Speise. Die Auswahl von Priorität und Veganfilter wird lokal im Browser gespeichert.

## Daten manuell aktualisieren

1. Öffne im Repository **Actions → Speiseplan aktualisieren**.
2. Wähle **Run workflow**, den Branch **main** und **Run workflow**. Der manuelle Lauf prüft den Plan sofort und bewertet mindestens ein verfügbares Hauptgericht erneut auf dem Runner.
3. Nach dem grünen Veröffentlichungsschritt zeigt der App-Link die neue Version. Das Abrufdatum steht unter der Speisekarte.

Der tägliche Zeitplan für 20:15 Uhr in Europe/Berlin prüft den Abstand zum letzten erfolgreichen Abruf. Ab drei Kalendertagen lädt die Action die aktuelle und die kommende Angebotswoche. Ein Abruffehler lässt die vorherige Datei und die öffentliche App bestehen. Neue Daten werden zuerst geprüft, dann atomar gespeichert, in Git eingecheckt und aus derselben Aktualisierung über den Pages-Workflow veröffentlicht. Im Laufprotokoll steht die vom Runner geprüfte Modellbewertung.

## Woher die Angaben kommen

[Offizieller Speiseplan des Studierendenwerks Stuttgart](https://www.studierendenwerk-stuttgart.de/essen/speiseplan) · [Eingebettete MaxManager-Ansicht](https://sws2.maxmanager.xyz/)

Der Import löst „Mensa Esslingen Flandernstraße“ über die Standortauswahl auf. Für jedes Datum der Datumsreiter fragt er wie die offizielle Ansicht per POST den Endpunkt `inc/ajax-php_konnektor.inc.php` ab (`func=make_spl`, `locId`, `date`, `lang=de`, `startThisWeek`, `startNextWeek`). Verlinkte Wochen-PDFs werden auf Standort und Woche geprüft. Explizit geschlossene Tage entfallen. Eine unerwartete oder unvollständige Antwort bricht den gesamten Abruf ab.

Die erste der drei Preisspalten gilt für Studierende. Ein Gewichtspreis behält seine Bezugsgröße. Die Nährwerte haben eine eigene Bezugsgröße. Fehlende Werte bleiben leer. Nährwerte verschiedener Bezugsgrößen werden weder umgerechnet noch gegeneinander gewertet. Der Import speichert die Originalkategorien und Symbolbeschriftungen, zusätzlich deklarierte Stoffe und die Reihenfolge der Gerichte. „Aktion“ zählt in Flandernstraße wie „Hauptgericht“ und „Veganer Renner“ als Hauptgericht. Ein unbekannter Kategoriename bleibt sichtbar und wird vorsorglich von der Empfehlung ausgeschlossen.

## Wie die Auswahl funktioniert

- **Ausgewogen.** Das freie, mehrsprachige [Qwen2.5-1.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF) läuft quantisiert mit llama.cpp auf der CPU. Es erhält den deutschen Gerichtsnamen und die publizierten Nährwerte. Es wählt eine qualitative Einstufung und eine zum Gericht passende, mit Originalangaben belegte Begründung. Diese beschränkt sich auf tatsächlich genannte Bestandteile und Zahlen. „Nicht beurteilbar“ bleibt eine mögliche Antwort. Der Bewertungsstatus steht getrennt von den Originaldaten. Geänderte Eingaben, Modell- oder Bewertungsänderungen lösen eine Neubewertung aus. Bei einem KI-Ausfall laufen Import und Zahlenvergleiche weiter. Eine vorhandene Bewertung zu identischen Eingaben darf weiterverwendet werden.
- **Kalorien.** Wenn alle passenden Gerichte Portionswerte aufweisen, zählt der geringste kcal-Wert pro Portion. Sonst folgt eine gemeinsame Angabe je 100 g. Fehlt beides, dient der günstigste bekannte Portionspreis als gekennzeichnetes Ersatzkriterium.
- **Preis.** Verglichen werden bekannte Studierendenpreise pro Portion. Bei gleichem Ergebnis folgen Portionspreis und anschließend die offizielle Reihenfolge.
- **Ein passendes Hauptgericht.** Die App zeigt es mit dem Hinweis auf die einzige passende Auswahl. Bei mehreren Hauptgerichten ohne vergleichbare oder beurteilbare Daten erklärt die App die Datenlücke.

## Lokal testen

Python 3.12, Node.js ab 20 und Chrome/Chromium reichen. Der Webserver wird nur für die lokale Entwicklung benötigt.

```sh
python -m pip install -r scripts/requirements.txt
python -m unittest discover -s tests
node --test tests/ranking.test.js
python -m pip install playwright
python tests/mobile.py
python -m http.server 8000
```

Für einen vollständigen lokalen Modelllauf unter Linux x86-64 zusätzlich `python -m pip install -r scripts/requirements-ai.txt` und `python scripts/update_menu.py --verify-ai` ausführen. Die Modellrevision und SHA-256-Prüfsumme sind festgelegt. Der erste Lauf lädt rund 1,12 GB, spätere Läufe nutzen den Cache. Das Handy lädt ausschließlich die Webseite, die Menüdatei und gegebenenfalls das offizielle Gerichtsfoto. Der undatierte Beispielauszug liegt ausschließlich unter `tests/fixtures/` und wird nicht auf GitHub Pages ausgeliefert.
