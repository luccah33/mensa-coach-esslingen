"""Read exactly the dated MaxManager responses used by the Stuttgart menu iframe."""
import hashlib
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
from pathlib import PurePosixPath
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen

from lxml import html

SOURCE = "https://www.studierendenwerk-stuttgart.de/essen/speiseplan"
FRAME = "https://sws2.maxmanager.xyz/"
ENDPOINT = urljoin(FRAME, "inc/ajax-php_konnektor.inc.php")
SLUG = "mensa-esslingen-flandernstrasse"
LOCATION = "Mensa Esslingen Flandernstraße"
MAIN_GROUPS = {"hauptgericht", "hauptgerichte", "veganer renner", "aktion", "aktionsessen", "aktionsgericht"}
NUMBER = r"\d+(?:[.,]\d+)?"
NUTRIENTS = {
    "energy_kj": (r"Brennwert|Energie", "kJ"),
    "energy_kcal": (r"Brennwert|Energie", "kcal"),
    "fat": (r"Fett", "g"),
    "saturated_fat": (r"(?:davon\s+)?(?:ges\.\s*FS|gesättigte\s+Fettsäuren)", "g"),
    "carbohydrates": (r"Kohlenhydrate", "g"),
    "sugars": (r"(?:davon\s+)?Zucker", "g"),
    "protein": (r"Eiwei[ßs]s?|Protein", "g"),
    "salt": (r"Salz", "g"),
}


def clean(value):
    return " ".join((value or "").split())


def content(element):
    return clean(" ".join(element.itertext()))


def official_asset(url, section):
    path = urlsplit(urljoin(FRAME, url))
    return path.scheme == "https" and path.netloc == urlsplit(FRAME).netloc and path.path.startswith("/assets/" + section + "/")


def fetch(url, form=None):
    body = urlencode(form).encode() if form else None
    request = Request(url, data=body, headers={"User-Agent": "Mensa-Coach-Esslingen/1.0", "Accept-Language": "de"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=35) as response:
                return response.read().decode("utf-8-sig")
        except HTTPError as exc:
            if exc.code < 500 and exc.code not in {408, 429}:
                raise
            if attempt == 2:
                raise
        except (URLError, TimeoutError, OSError):
            if attempt == 2:
                raise
        time.sleep(1.5 * (attempt + 1))


def get_context(page):
    root = html.fromstring(page)
    locations = {}
    for opt in root.xpath('//*[@id="listbox-locations"]/option'):
        # The official select uses self-closing option tags, followed by their labels.
        label = content(opt) or clean(opt.tail)
        locations[label.casefold()] = opt.get("value")
    location_id = locations.get(LOCATION.casefold())
    if not location_id:
        raise ValueError("Flandernstraße fehlt in der offiziellen Standortauswahl.")
    weeks = [date.fromisoformat(root.get_element_by_id(key).get("value")) for key in ("startThisWeek", "startNextWeek")]
    tabs = [date.fromisoformat(tab.get("id")) for tab in root.find_class("panel_item")]
    if len(tabs) != len(set(tabs)) or not tabs or any(not 0 <= (day-weeks[0]).days < 7 for day in tabs):
        raise ValueError("Die Datumsreiter gehören nicht eindeutig zur veröffentlichten Woche.")
    if weeks[0].weekday() != 0 or weeks[1] - weeks[0] != timedelta(days=7):
        raise ValueError("Ungültiger Wochenwechsel der Quelle.")
    days = list(tabs)
    if root.xpath('//*[@id="nw"]'):
        days += [weeks[1] + (day - weeks[0]) for day in tabs]
    icons = {}
    for img in root.xpath('//*[contains(concat(" ",normalize-space(@class)," ")," legende ")]//tr/td/img'):
        row = img.getparent().getparent()
        labels = row.find_class("td2")
        if labels:
            code = PurePosixPath(urlsplit(img.get("src")).path).stem
            icons[code] = content(labels[0])
    if icons.get("VG", "").casefold() != "vegan":
        raise ValueError("Die Vegan-Kennzeichnung der offiziellen Legende ist nicht verifizierbar.")
    codes = {el.get("id")[6:]: content(el) for el in root.xpath('//*[starts-with(@id,"kname-")]')}
    return {"location_id": location_id, "weeks": weeks, "days": days, "icons": icons, "codes": codes}


def basis(value):
    value = clean(value).casefold()
    if re.search(r"\b100\s*g\b", value):
        return "100g"
    if re.search(r"\bportion\b", value):
        return "portion"
    return None


def price(line):
    # The first slash-delimited column can itself be empty. Never advance to the next price.
    first = re.split(r"\s*/\s*", line, maxsplit=1)[0]
    match = re.search(r"(?:^|€\s*)(\d+[,.]\d{2})\s*(?:€|$|\()", first.strip())
    cents = int(Decimal(match.group(1).replace(",", ".")) * 100) if match else None
    unit = basis(line)
    if not unit and cents is not None and not re.search(r"\b(je|pro)\b|/\s*(?:kg|g|ml|l)\b", line, re.I):
        unit = "portion"
    return {"student_cents": cents, "basis": unit}


def nutrients(meal):
    blocks = meal.find_class("azn")
    if not blocks:
        return []
    panels = blocks[0].xpath('.//div[text()[contains(., "Nährwerte")]]')
    result = []
    for panel in panels:
        lines = [clean(s).lstrip("- ") for s in panel.itertext() if clean(s)]
        text = " ".join(lines)
        base = re.search(r"Nährwerte\s+(?:pro|je)\s+(.+?)(?=\s+(?:Brennwert|Energie|Fett|Kohlenhydrate|Eiweiß|Salz)\s*:|$)", text, re.I)
        raw_basis = clean(base.group(1)) if base else None
        values = {}
        for key, (label, unit) in NUTRIENTS.items():
            value = None
            for line in lines:
                if re.match(r"^(?:" + label + r")\s*:", line, re.I):
                    found = re.search(r"(?<![\d.,])(" + NUMBER + r")\s*" + unit + r"\b", line, re.I)
                    if found:
                        value = {"value": float(found.group(1).replace(",", ".")), "unit": unit}
                    break
            values[key] = value
        if any(v is not None for v in values.values()):
            result.append({"basis": basis(raw_basis), "source_basis": raw_basis, "values": values})
    return result


def parse_day(page, day, ctx):
    if not page.strip():
        raise ValueError(f"Leere Antwort für {day}.")
    root = html.fragment_fromstring(page, create_parent="main")
    meals = root.find_class("splMeal")
    if not meals:
        if re.search(r"(mensa hat an diesem tag geschlossen|keine (?:speisen|gerichte|speiseplan(?:daten)?|angebote) (?:vorhanden|verfügbar|hinterlegt|veröffentlicht)|kein speiseplan (?:vorhanden|verfügbar|hinterlegt))", content(root), re.I):
            return None
        raise ValueError(f"Unbekannte Antwort ohne Gerichte für {day}.")
    week = day - timedelta(days=day.weekday())
    expected = f"{SLUG}_{week}.pdf"
    links = [el.get("href", "") for el in root.find_class("downloadpdf")]
    pdf = next((link for link in links if official_asset(link, "pdf/wochenplaene") and PurePosixPath(urlsplit(link).path).name == expected), None)
    # Published week PDFs are an independent location stamp. They can be absent during preparation.
    if links and not pdf:
        raise ValueError(f"Die PDF-Verweise bestätigen Standort und Woche für {day} nicht.")
    category = None
    seen = Counter()
    items = []
    for row in root.iter("div"):
        classes = set(row.get("class", "").split())
        if "gruppenkopf" in classes:
            names, headings = row.find_class("gruppenname"), row.find_class("preise-head")
            if not names or not headings or not re.search(r"studis\*?\s*\|\s*bedienstete\s*\|\s*gäste", content(headings[0]), re.I):
                raise ValueError(f"Unbekannter Kategorie- oder Preiskopf für {day}.")
            category = content(names[0])
        if "splMeal" not in classes:
            continue
        names = row.xpath('./div/span[1]')
        boxes = row.find_class("col-md-3")
        if not category or not names or not content(names[0]) or not boxes or not boxes[0].findall("div"):
            raise ValueError(f"Unvollständige Speise für {day}.")
        name = content(names[0])
        original_codes = [c.strip() for c in row.get("lang", "").split(",") if c.strip()]
        labels = {}
        for img in row.xpath('.//img[contains(@src,"/icons/")]'):
            code = PurePosixPath(urlsplit(img.get("src")).path).stem
            label = clean(img.get("title") or img.get("alt")) or ctx["icons"].get(code)
            if label:
                labels[code] = re.sub(r"^Piktogramm\s+", "", label, flags=re.I)
        for code in original_codes:
            if code in ctx["icons"] and code not in labels:
                labels[code] = ctx["icons"][code]
        icons = [{"code": key, "label": value} for key, value in labels.items()]
        food_labels = [label.casefold() for label in labels.values()]
        dietary = "vegan" if "vegan" in food_labels else "vegetarian" if "vegetarisch" in food_labels else "other" if any(code in labels for code in ("S","R","RS","G","MSC","Fi")) else "unknown"
        photos = row.find_class("smallFoto")
        photo = urljoin(FRAME, photos[0].get("src", "")) if photos else None
        key = (category, name)
        seen[key] += 1
        stable = hashlib.sha256(f"{SLUG}|{category}|{name}|{seen[key]}".encode()).hexdigest()[:18]
        items.append({
            "id": stable, "name": name, "category": category,
            "is_main": category.casefold() in MAIN_GROUPS, "dietary": dietary, "labels": icons,
            "declarations": [{"code": c, "label": ctx["codes"].get(c)} for c in original_codes if c not in labels],
            "price": price(content(boxes[0].findall("div")[0])), "nutrition": nutrients(row),
            "photo": photo if photo and official_asset(photo, "fotos") else None,
        })
    if len(items) != len(meals):
        raise ValueError(f"Unvollständiger Tagesplan für {day}.")
    return {"date": day.isoformat(), "source_pdf": urljoin(FRAME, pdf).split("?")[0] if pdf else None, "items": items}


def read_menu():
    ctx = get_context(fetch(FRAME))
    def read_day(day):
        form = {"func": "make_spl", "locId": ctx["location_id"], "date": day.isoformat(), "lang": "de",
                "startThisWeek": str(ctx["weeks"][0]), "startNextWeek": str(ctx["weeks"][1])}
        return parse_day(fetch(ENDPOINT, form), day, ctx)
    with ThreadPoolExecutor(max_workers=2) as pool:
        parsed = list(pool.map(read_day, ctx["days"]))
    days = [day for day in parsed if day]
    # Explicit closed/unpublished responses for every tab are a valid empty holiday plan.
    return {"schema_version": 1, "location": {"name": LOCATION, "slug": SLUG, "source_id": ctx["location_id"]},
            "source_url": SOURCE, "source_endpoint": ENDPOINT, "checked_dates": [d.isoformat() for d in ctx["days"]], "days": days}
