import json
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import assessment
import source
import update_menu

TEST_DATE = date(2032, 1, 5)
ITEMS = json.loads((Path(__file__).parent / "fixtures/excerpt.json").read_text())["items"]
CTX = {"icons": {"VG":"vegan","V":"vegetarisch","S":"Schwein","VR":"Veganer Renner"}, "codes": {}}


def make_html():
    rows = []
    for item in ITEMS:
        diet = item["diet"]
        code = next((k for k,v in CTX["icons"].items() if v==diet), "")
        cents = item["cents"]
        initial = "–" if cents is None else f"{cents/100:.2f}".replace(".", ",")
        weight = "<br>(je 100g)" if item["basis"] == "100g" else ""
        nut = "" if item["kcal"] is None else f'<div>Nährwerte pro <span>100 g</span><br>Brennwert: {item["kcal"]} kcal<br>Salz: 0.0 g</div>'
        rows.append(f'<div class="gruppenkopf"><div class="gruppenname">{item["category"]}</div><div class="preise-head">PREIS STUDIS* | BEDIENSTETE | GÄSTE</div></div>')
        rows.append(f'<div class="splMeal" lang="{code}"><div><span>{item["name"]}</span></div><div class="azn">{nut}</div><div class="col-md-3"><div>€ {initial} / 5,99 / 6,49{weight}</div></div></div>')
    return "".join(rows)


class SourceTests(unittest.TestCase):
    def test_excerpt_through_parser(self):
        day = source.parse_day(make_html(), TEST_DATE, CTX)
        self.assertEqual(day["date"], "2032-01-05")
        dishes = day["items"]
        self.assertEqual([i["name"] for i in dishes], [i["name"] for i in ITEMS])
        self.assertEqual(sum(i["is_main"] for i in dishes), 3)
        self.assertEqual(dishes[1]["dietary"], "vegan")
        self.assertEqual(dishes[2]["dietary"], "vegetarian")
        self.assertEqual(dishes[3]["labels"], [{"code":"S","label":"Schwein"}])
        self.assertEqual(dishes[0]["dietary"], "unknown")
        self.assertEqual(dishes[4]["price"], {"student_cents":110,"basis":"100g"})
        self.assertEqual(dishes[1]["price"], {"student_cents":299,"basis":"portion"})
        self.assertEqual(dishes[0]["nutrition"], [])
        nut = dishes[1]["nutrition"][0]
        self.assertEqual(nut["basis"], "100g")
        self.assertEqual(nut["values"]["energy_kcal"], {"value":99,"unit":"kcal"})
        self.assertEqual(nut["values"]["salt"]["value"], 0)
        self.assertIsNone(nut["values"]["fat"])
        self.assertIsNone(dishes[5]["price"]["student_cents"])
        self.assertEqual(dishes[1]["id"], source.parse_day(make_html().replace("2,99","3,99"), TEST_DATE, CTX)["items"][1]["id"])

    def test_false_empty_or_wrong_location_fails(self):
        self.assertIsNone(source.parse_day("<div>Die Mensa hat an diesem Tag geschlossen.</div>",TEST_DATE,CTX))
        for payload in ("", "<div>Service nicht erreichbar</div>",make_html().replace("STUDIS","GÄSTE"),
                        make_html()+'<a class="downloadpdf" href="https://sws2.maxmanager.xyz/assets/pdf/wochenplaene/mensa-andere_2032-01-05.pdf">PDF</a>'):
            with self.assertRaises(ValueError):
                source.parse_day(payload,TEST_DATE,CTX)

    def test_failed_refresh_preserves_exact_file(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"menu.json"
            path.write_text('{"last_success_at":"2026-10-01T08:00:00Z"}')
            before=path.read_bytes()
            with patch("source.read_menu", side_effect=ValueError("Quelle ausgefallen")), self.assertRaises(ValueError):
                update_menu.refresh(path,{},False)
            self.assertEqual(path.read_bytes(),before)

    def test_calendar_month_and_dst(self):
        for last,now,expected in [("2026-01-30T19:15:00+00:00","2026-02-01T19:15:00+00:00",False),
                                ("2026-01-30T19:15:00+00:00","2026-02-02T19:15:00+00:00",True),
                                ("2026-03-27T20:30:00+00:00","2026-03-30T18:15:00+00:00",True),
                                ("2026-10-23T21:00:00+00:00","2026-10-26T19:15:00+00:00",True)]:
            self.assertEqual(update_menu.due({"last_success_at":last},datetime.fromisoformat(now)),expected)

    def test_ai_cache_and_outage(self):
        day=source.parse_day(make_html(),TEST_DATE,CTX)
        with patch("assessment.open_model",side_effect=OSError("Test")):
            assessment.assess_menu([day],{})
        self.assertEqual(day["items"][1]["assessment"]["status"],"unavailable")
        self.assertEqual(day["items"][0]["assessment"]["status"],"insufficient")
        first=day["items"][1]
        cached={**first,"assessment":{**first["assessment"],"status":"rated","score":2}}
        with patch("assessment.open_model",side_effect=AssertionError("Modell unerwartet geladen")) as loader:
            assessment.assess_menu([{"date":str(TEST_DATE),"items":[first]}],{"days":[{"items":[cached]}]})
            loader.assert_not_called()
        self.assertEqual(first["assessment"]["score"],2)
