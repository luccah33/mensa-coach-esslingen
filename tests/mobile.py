"""Exercise the mobile UI against the real data file, then isolated browser-only fixtures."""
import argparse
import json
import os
import shutil
import threading
from datetime import datetime
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def case_data(today):
    rows=json.loads((ROOT/"tests/fixtures/excerpt.json").read_text())["items"]
    items=[]
    for n, r in enumerate(rows):
        block=[] if r["kcal"] is None else [{"basis":"100g","values":{"energy_kcal":{"value":r["kcal"],"unit":"kcal"}}}]
        items.append({"id":str(n),"name":r["name"],"category":r["category"],"is_main":r["category"] in {"HAUPTGERICHT","VEGANER RENNER"},
                      "labels":[{"label":r["diet"]}] if r["diet"] else [],"price":{"student_cents":r["cents"],"basis":r["basis"]},
                      "nutrition":block,"assessment":{"status":"unavailable","reason":"KI-Bewertung derzeit nicht verfügbar."}})
    return {"last_success_at":today+"T07:00:00Z","days":[{"date":today,"items":items}]}


def run(url, screenshot=None, public_only=False):
    today=datetime.now(ZoneInfo("Europe/Berlin")).date().isoformat()
    with sync_playwright() as pw:
        path=os.environ.get("MOBILE_BROWSER") or shutil.which("google-chrome") or shutil.which("chromium")
        browser=pw.chromium.launch(executable_path=path, args=["--no-sandbox"])
        context=browser.new_context(viewport={"width":360,"height":800}, device_scale_factor=1, is_mobile=True,
                                    has_touch=True,locale="de-DE",timezone_id="Europe/Berlin",reduced_motion="reduce")
        page=context.new_page()
        errors=[]
        page.on("pageerror",lambda ex: errors.append(str(ex)))
        page.goto(url,wait_until="domcontentloaded")
        data=page.request.get(url.rstrip("/")+"/data/menu.json").json()
        if not data["days"]:
            page.get_by_text("Für die geprüften Tage ist kein Angebot veröffentlicht.").wait_for()
            if public_only:
                print("Veröffentlichten Leerstand geprüft.")
                browser.close()
                return
        else:
            page.locator("#dashboard").wait_for()
            days=sorted(data["days"],key=lambda d:d["date"])
            expected=next((d for d in days if d["date"]>=today),days[-1])
            assert page.locator(".day[aria-pressed=true]").get_attribute("data-date")==expected["date"]
            expected_count=len(expected["items"])
            def count_is(n): assert page.locator("details.dish").count()==n
            count_is(expected_count)
            choices=[i for i in expected["items"] if i["is_main"] and any(l["label"].casefold()=="vegan" for l in i["labels"])]
            if len(choices)==1: assert page.locator("#rec-title").inner_text()==choices[0]["name"]
            print("App geprüft",expected["date"],expected_count,"Speisen |",page.locator("#rec-title").inner_text(),"|",page.locator("#rec-assessment").inner_text())
            if screenshot:
                page.screenshot(path=screenshot,full_page=True,timeout=18000)
            page.locator(".switch-row").click(); count_is(expected_count)
            for label in ("Kalorien","Preis","Ausgewogen"):
                page.get_by_text(label,exact=True).click(); count_is(expected_count)
            page.get_by_text("Preis",exact=True).click()
            page.reload(wait_until="domcontentloaded"); page.locator("#dashboard").wait_for()
            assert not page.locator("#vegan").is_checked() and page.locator('input[value="price"]').is_checked()
            if not page.locator("#next").is_disabled():
                page.locator("#next").click()
                assert page.locator(".day[aria-pressed=true]").get_attribute("data-date")!=expected["date"]
                page.locator("#prev").click()
        if not public_only:
            fixture=case_data(today)
            page.route("**/data/menu.json",lambda route:route.fulfill(json=fixture))
            page.evaluate("localStorage.clear()")
            page.reload(wait_until="domcontentloaded"); page.locator("#dashboard").wait_for()
            assert page.locator("#vegan").is_checked()
            assert page.locator("details.dish").count()==9
            assert page.locator("#rec-title").inner_text()=="Schupfnudel-Sauerkraut-Pfanne"
            assert "99 kcal je 100 g" in page.locator("#rec-metrics").inner_text()
            assert "2,99" in page.locator("#rec-metrics").inner_text()
            soup=page.locator("details").filter(has_text="Tagessuppe")
            assert "Keine Nährwerte veröffentlicht" in soup.locator("summary").inner_text()
            buffet=page.locator("details").filter(has_text="Salatbuffet").locator("summary").inner_text()
            assert "1,10" in buffet and "je 100 g" in buffet
            for p in ("Kalorien","Preis"):
                page.get_by_text(p,exact=True).click(); assert page.locator("#rec-title").inner_text()=="Schupfnudel-Sauerkraut-Pfanne"
            page.locator(".switch-row").click(); assert page.locator("details.dish").count()==9
            page.get_by_text("Kalorien",exact=True).click(); assert "Weniger kcal je 100 g" in page.locator("#rec-reason").inner_text()
            fixture["days"][0]["items"][2]["nutrition"]=[]
            page.reload(wait_until="domcontentloaded"); page.locator("#dashboard").wait_for()
            assert "Ersatzkriterium" in page.locator("#rec-reason").inner_text()
            fixture["days"][0]["items"][1]["labels"]=[]
            page.reload(wait_until="domcontentloaded"); page.locator("#dashboard").wait_for();page.locator(".switch-row").click()
            assert page.locator("#rec-title").inner_text()=="Heute ist kein veganes Hauptgericht ausgewiesen."
            assert page.locator("details.dish").count()==9
        for width in (320,360,390,768):
            page.set_viewport_size({"width":width,"height":800})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        assert not errors,errors
        browser.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--url");parser.add_argument("--screenshot")
    args=parser.parse_args()
    if args.url:
        run(args.url,args.screenshot,public_only=True)
    else:
        server=ThreadingHTTPServer(("127.0.0.1",0),partial(QuietHandler,directory=str(ROOT)))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try: run(f"http://127.0.0.1:{server.server_port}/",args.screenshot)
        finally: server.shutdown();server.server_close()
