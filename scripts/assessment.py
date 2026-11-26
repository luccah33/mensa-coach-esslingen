"""Local, constrained qualitative inference. Every possible explanation uses source evidence."""
import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from urllib.request import urlopen

MODEL = "Qwen/Qwen2.5-1.5B-Instruct-GGUF"
REVISION = "91cad51170dc346986eccefdc2dd33a9da36ead9"
FILENAME = "qwen2.5-1.5b-instruct-q4_k_m.gguf"
DIGEST = "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"
VERSION = f"{MODEL}@{REVISION[:10]}/Q4_K_M/r3"
INSUFFICIENT = "Die veröffentlichten Angaben reichen für eine qualitative Einordnung nicht aus."
LEVEL = {3: "gut passend", 2: "teilweise passend", 1: "weniger passend", 0: "nicht beurteilbar"}

# Only offer word fragments that really occur in the dish name. Allergens alone are not ingredients.
PLANTS = [
    ("Hülsenfrüchte", r"Kichererbsen?|Kidneybohnen?|Linsen|Bohnen|Erbsen|Räuchertofu|Tofu|Soja"),
    ("Vollkorn", r"Vollkorn|Naturreis"),
    ("Gemüse", r"Sauerkraut|Weißkraut|Weisskraut|Rotkraut|Weißkohl|Blumenkohl|Rosenkohl|Brokkoli|Broccoli|"
                r"Cocktailtomaten|Tomaten?|Paprika|Karotten?|Möhren?|Zucchini|Auberginen?|Kürbis|Spinat|"
                r"Champignons?|Pilz[e]?|Sellerie|Lauch|Fenchel|Spargel|Zwiebeln?|Gemüse|Salatgurke"),
    ("Obst und Nüsse", r"Haselnüssen?|Haselnuss|Nuss|Nüsse|Walnuss|Mandeln?|Birnen?|Preiselbeeren|Äpfel|Apfel"),
]
OTHER = r"Schweinebraten|Rahmsauce|Remouladensauce|Fleischkäse|Bratwurst|Schweineschnitzel|Köttbullar|Reibekäse|Gorgonzola|Seelachsfilet|Rindfleisch|Saiten|Backfisch"


def fingerprint(item):
    fields = {k: item[k] for k in ("name", "category", "price", "labels", "nutrition")}
    payload = json.dumps([VERSION, fields], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def model_path():
    folder = Path(os.environ.get("MENSA_MODEL_DIR", str(Path.home() / ".cache/mensa-coach")))
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / FILENAME
    def valid(path):
        with path.open("rb") as handle:
            return hashlib.file_digest(handle, "sha256").hexdigest() == DIGEST
    if target.exists() and valid(target):
        return target
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as handle:
        temporary = Path(handle.name)
    try:
        url = f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{FILENAME}"
        with urlopen(url, timeout=85) as response, temporary.open("wb") as handle:
            shutil.copyfileobj(response, handle, length=1024 * 1024)
        if not valid(temporary):
            raise ValueError("Modell-Prüfsumme stimmt nicht.")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def open_model():
    from llama_cpp import Llama
    return Llama(model_path=str(model_path()), n_ctx=2048, n_batch=256,
                 n_threads=min(4, os.cpu_count() or 2), n_gpu_layers=0, seed=42, verbose=False)


def format_num(n):
    return f"{n:g}".replace(".", ",")


def options_for(item):
    name = item["name"]
    groups = []
    for label, pattern in PLANTS:
        matches = list(dict.fromkeys(m.group() for m in re.finditer(pattern, name, re.I)))
        if matches:
            groups.append((label, matches))
    evidence = [word for _, words in groups for word in words][:3]
    quoted = " und ".join("„" + word + "“" for word in evidence[:2])
    reason = f"Der Speiseplan nennt {quoted}." if quoted else ""
    facts = []
    for block in item["nutrition"]:
        unit = {"100g": "je 100 g", "portion": "pro Portion"}.get(block["basis"])
        if not unit:
            continue
        for key, label in (("protein", "Eiweiß"), ("saturated_fat", "gesättigte Fettsäuren"), ("salt", "Salz")):
            value = block["values"].get(key)
            if value is not None:
                facts.append((key, f"{format_num(value['value'])} {value['unit']} {label} {unit}"))
        break
    def number_reason(key):
        fact = next((s for k, s in facts if k == key), "")
        return f"Der Plan weist {fact} aus." if fact else ""
    descriptor = re.search(OTHER, name, re.I)
    other_reason = f"Der Name nennt „{descriptor.group()}“." if descriptor else ""
    options = {}
    if groups:
        options["A"] = (3, reason)
        options["B"] = (2, reason + (" " + number_reason("protein") if facts and number_reason("protein") else ""))
    if descriptor or facts:
        line = other_reason or number_reason("protein") or number_reason("salt") or number_reason("saturated_fat")
        options["C"] = (2, line)
        if other_reason or number_reason("saturated_fat"):
            caution = " ".join(x for x in (other_reason, number_reason("saturated_fat")) if x)
            options["D"] = (1, caution)
    options["X"] = (0, INSUFFICIENT)
    return options


def infer(item, model):
    options = options_for(item)
    key = "X"
    if len(options) > 1:
        from llama_cpp import LlamaGrammar
        # Single constrained token selects both the level and a verifiable explanation.
        choices = "\n".join(f"{k} = {LEVEL[score]}. {reason}" for k, (score, reason) in options.items())
        data = []
        for block in item["nutrition"]:
            values = {k: v for k, v in block["values"].items() if v is not None}
            data.append({"Bezug": block["source_basis"], "Werte": values})
        prompt = (
            "<|im_start|>system\nDu beurteilst grob die Ausgewogenheit eines Mensagerichts. "
            "Antworte nur mit dem Buchstaben der am besten belegten Option. "
            "A: deutliche Hinweise durch mehrere pflanzliche Bestandteile, Hülsenfrüchte oder Vollkorn. "
            "B: einzelne erkennbare pflanzliche Bestandteile. C: neutral oder gemischte Hinweise. "
            "D: wenige Hinweise auf Ausgewogenheit, etwa ein fleisch- oder rahmbetontes Gericht. "
            "X: zu wenig aussagekräftige Angaben. Niedrige Kalorien oder vegan allein genügen nicht. "
            "Nutze nur den Namen und die tatsächlichen Werte mit ihrem Bezug. "
            "Errate keine Mengen, Zutaten oder Portionen.<|im_end|>\n<|im_start|>user\n"
            f"Gericht: {item['name']}\nVeröffentlichte Nährwerte: {json.dumps(data, ensure_ascii=False)}\n"
            f"Verfügbare Antworten:\n{choices}\nWelcher Buchstabe passt am besten?<|im_end|>\n<|im_start|>assistant\n"
        )
        grammar = LlamaGrammar.from_string("root ::= " + " | ".join(json.dumps(k) for k in options), verbose=False)
        result = model.create_completion(prompt, grammar=grammar, temperature=0, max_tokens=3,
                                         stop=["<|im_end|>", "\n"])
        key = result["choices"][0]["text"].strip()
        if key not in options:
            raise ValueError("Das Modell hat keine gültige Option gewählt.")
    score, reason = options[key]
    return {"status": "rated" if score else "insufficient", "verdict": LEVEL[score],
            "score": score or None, "reason": reason, "model": VERSION if len(options) > 1 else None}


def assess_menu(days, previous, verify_ai=False):
    previous = {item["assessment"].get("input_hash"): item["assessment"]
                for day in previous.get("days", []) for item in day["items"] if item.get("assessment")}
    cache = {}
    engine = None
    load_failed = False
    witness = None
    new_runs = 0
    for day in days:
        for item in day["items"]:
            key = fingerprint(item)
            old = previous.get(key)
            verify = verify_ai and witness is None and item["is_main"] and len(options_for(item)) > 1
            if key in cache and not verify:
                item["assessment"] = cache[key]
                continue
            if old and old["status"] != "unavailable" and not verify:
                result = old
            else:
                try:
                    has_choice = len(options_for(item)) > 1
                    if has_choice and engine is None and not load_failed:
                        try:
                            engine = open_model()
                        except Exception:
                            load_failed = True
                            raise
                    if has_choice and engine is None:
                        raise RuntimeError("Modell konnte nicht geladen werden.")
                    result = infer(item, engine)
                    if has_choice:
                        new_runs += 1
                        if item["is_main"] and witness is None:
                            witness = (day["date"], item["name"], result["verdict"], result["reason"])
                except Exception as exc:
                    if not load_failed or not cache:
                        print(f"KI derzeit nicht verfügbar ({type(exc).__name__}: {exc}).", flush=True)
                    result = old if old and old["status"] != "unavailable" else {
                        "status": "unavailable", "score": None, "verdict": None, "model": None,
                        "reason": "KI-Bewertung derzeit nicht verfügbar."}
            item["assessment"] = cache[key] = {**result, "input_hash": key}
    if witness:
        print("Echte Modellprüfung:", " | ".join(witness), flush=True)
    print(f"{new_runs} neue Modellbewertungen.", flush=True)
    return witness
