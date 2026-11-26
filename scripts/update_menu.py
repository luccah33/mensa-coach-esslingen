"""Refresh the official plan atomically. All schedule arithmetic uses Berlin calendar dates."""
import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from assessment import assess_menu

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA = ROOT / "data/menu.json"
BERLIN = ZoneInfo("Europe/Berlin")


def due(previous, now):
    stamp = previous.get("last_success_at")
    if not stamp:
        return True
    last = datetime.fromisoformat(stamp).astimezone(BERLIN).date()
    return (now.astimezone(BERLIN).date() - last).days >= 3


def refresh(path, previous, verify_ai=False):
    from source import read_menu
    menu = read_menu()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    menu["last_success_at"] = now.isoformat()
    witness = assess_menu(menu["days"], previous, verify_ai)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        try:
            json.dump(menu, out, ensure_ascii=False, indent=2, allow_nan=False)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    temp.replace(path)
    counts = [f"{day['date']} ({len(day['items'])})" for day in menu["days"]]
    print("Geprüfte Angebotstage:", ", ".join(counts) or "Quelle meldet keine Angebote.")
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as out:
            out.write(f"### Quellencheck\n\nStand {menu['last_success_at']}. Angebotstage mit Speisenanzahl: {', '.join(counts)}.\n\n")
            if witness:
                out.write("Modell auf diesem Runner ausgeführt: " + " · ".join(witness) + "\n")
            elif verify_ai and counts:
                out.write("Keine neue Modellantwort für ein Hauptgericht. Bewertungsstatus in der App prüfen.\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--due", action="store_true", help="Gibt true/false aus; lädt keine Daten.")
    parser.add_argument("--verify-ai", action="store_true", help="Prüft ein echtes Hauptgericht auch bei vorhandenem KI-Cache neu.")
    args = parser.parse_args()
    previous = json.loads(args.data.read_text(encoding="utf-8")) if args.data.is_file() else {}
    if args.due:
        print(str(due(previous, datetime.now(timezone.utc))).lower())
        return
    refresh(args.data, previous, args.verify_ai)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Quellencheck fehlgeschlagen. Der bisherige Stand bleibt erhalten. {exc}", file=sys.stderr)
        sys.exit(1)
