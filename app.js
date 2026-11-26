const euros = new Intl.NumberFormat("de-DE", { style: "currency", currency: "EUR" });
const number = new Intl.NumberFormat("de-DE", { maximumFractionDigits: 3 });
const bases = { portion: "pro Portion", "100g": "je 100 g" };
const priorities = ["balanced", "calories", "price"];
const labels = { energy_kj: "Energie (kJ)", energy_kcal: "Energie (kcal)", fat: "Fett", saturated_fat: "Gesättigte Fettsäuren", carbohydrates: "Kohlenhydrate", sugars: "Zucker", protein: "Eiweiß", salt: "Salz" };
const settingsKey = "mensa-coach.v1";
function known(n) { return Number.isFinite(n) && n >= 0; }
function portionPrice(item) {
  return item.price?.basis === "portion" && known(item.price.student_cents) ? item.price.student_cents : null;
}
function energy(item, base) {
  const found = item.nutrition?.find(block => block.basis === base && block.values.energy_kcal?.unit === "kcal" && known(block.values.energy_kcal.value));
  return found?.values.energy_kcal.value ?? null;
}
export function energyView(item, preferred) {
  for (const base of new Set([preferred, "portion", "100g"].filter(Boolean))) {
    const n = energy(item, base);
    if (n !== null) return number.format(n) + " kcal " + bases[base];
  }
  const other = item.nutrition?.find(b => b.values.energy_kcal?.unit === "kcal" && known(b.values.energy_kcal.value));
  if (other) return number.format(other.values.energy_kcal.value) + " kcal · " + (other.source_basis || "Bezugsgröße unbekannt");
  return item.nutrition?.length ? "kcal nicht ausgewiesen" : "Keine Nährwerte veröffentlicht";
}
function priceView(item) {
  return known(item.price?.student_cents) ? euros.format(item.price.student_cents / 100) : "Preis unbekannt";
}
function officialOrder(a, b) {
  const pa = portionPrice(a.item) ?? Infinity;
  const pb = portionPrice(b.item) ?? Infinity;
  return (pa < pb ? -1 : pa > pb ? 1 : 0) || a.order - b.order;
}
function sorted(entries, value, descending = false) {
  return entries.filter(entry => known(value(entry.item))).sort((a, b) => {
    const diff = value(a.item) - value(b.item);
    return (descending ? -diff : diff) || officialOrder(a, b);
  });
}
export function decide(items, vegan = true, priority = "balanced", today = true) {
  const when = today ? "Heute" : "An diesem Tag";
  const candidates = items.map((item, order) => ({item, order})).filter(({item}) =>
    item.is_main && (!vegan || item.labels.some(label => label.label.trim().toLowerCase() === "vegan"))
  );
  const empty = (title, reason = "") => ({ item: null, title, reason, ranking: [] });
  if (!candidates.length) return empty(when + (vegan ? " ist kein veganes Hauptgericht ausgewiesen." : " ist kein Hauptgericht ausgewiesen."));
  if (candidates.length === 1) return { item: candidates[0].item, ranking: [candidates[0].item], reason: when + " das einzige " + (vegan ? "ausdrücklich vegane " : "ausgewiesene ") + "Hauptgericht." };
  let ranked, reason, base;
  if (priority === "balanced") {
    const score = item => item.assessment?.status === "rated" ? item.assessment.score : null;
    ranked = sorted(candidates, score, true);
    if (!ranked.length) {
      const unavailable = candidates.some(({item}) => item.assessment?.status === "unavailable");
      return empty("Ausgewogenheit nicht beurteilbar.", unavailable ? "Die KI-Bewertung ist für mindestens ein Gericht nicht verfügbar. Preis und Kalorien kannst du weiterhin vergleichen." : "Die veröffentlichten Angaben reichen für eine Empfehlung nicht aus.");
    }
    reason = ranked[0].item.assessment.reason;
    if (ranked.length < candidates.length) reason += " Beste Einstufung unter den beurteilbaren Gerichten.";
    if (ranked.length > 1 && score(ranked[0].item) === score(ranked[1].item)) {
      reason += portionPrice(ranked[0].item) !== portionPrice(ranked[1].item)
        ? " Bei gleicher Einstufung entscheidet der Portionspreis." : " Bei Gleichstand entscheidet die Reihenfolge im Plan.";
    }
  } else if (priority === "calories") {
    base = ["portion", "100g"].find(unit => candidates.every(({item}) => energy(item, unit) !== null));
    if (base) {
      ranked = sorted(candidates, item => energy(item, base));
      reason = base === "100g" ? "Weniger kcal je 100 g. Verglichen wurde die Energiedichte aller passenden Hauptgerichte." : "Weniger kcal pro Portion. Alle passenden Hauptgerichte haben veröffentlichte Portionswerte.";
    } else {
      ranked = sorted(candidates, portionPrice);
      reason = "Keine gemeinsame kcal-Bezugsgröße. Ersatzkriterium ist der günstigste bekannte Portionspreis.";
      if (!ranked.length) return empty("Kalorien nicht vergleichbar.", "Eine gemeinsame kcal-Bezugsgröße und ein bekannter Portionspreis als Ersatz fehlen.");
    }
  } else {
    ranked = sorted(candidates, portionPrice);
    if (!ranked.length) return empty("Kein Portionspreis ausgewiesen.", "Für die passenden Hauptgerichte ist kein Studierendenpreis pro Portion bekannt.");
    reason = "Günstigster bekannter Studierendenpreis pro Portion.";
  }
  if (priority !== "balanced" && ranked.length > 1) {
    const value = base ? item => energy(item, base) : portionPrice;
    const first = ranked[0].item, second = ranked[1].item;
    if (value(first) === value(second)) {
      reason += base && portionPrice(first) !== portionPrice(second) ? " Bei Gleichstand entscheidet der Portionspreis." : " Bei Gleichstand entscheidet die Reihenfolge im Plan.";
    }
  }
  return { item: ranked[0].item, ranking: ranked.map(entry => entry.item), reason, base };
}
export function berlinDate(now = new Date()) {
  return new Intl.DateTimeFormat("sv-SE", {timeZone: "Europe/Berlin", year:"numeric", month:"2-digit", day:"2-digit"}).format(now);
}
export function initialDay(days, today) {
  return days.find(day => day.date >= today) || days.at(-1);
}
function dateObj(iso) { return new Date(iso + "T12:00:00Z"); }
function fmtDate(iso, options) { return dateObj(iso).toLocaleDateString("de-DE", { ...options, timeZone: "Europe/Berlin" }); }
function weekStart(iso) {
  const day = dateObj(iso);
  day.setUTCDate(day.getUTCDate() - ((day.getUTCDay() + 6) % 7));
  return day.toISOString().slice(0, 10);
}
function el(tag, text, cls) {
  const elem = document.createElement(tag);
  if (cls) elem.className = cls;
  if (text !== undefined && text !== null) elem.textContent = text;
  return elem;
}
const $ = id => document.getElementById(id);
function remember(value) { try { localStorage.setItem(settingsKey, JSON.stringify(value)); } catch {} }
function recall() {
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(settingsKey)) || {}; } catch {}
  return {vegan: typeof saved.vegan === "boolean" ? saved.vegan : true, priority: priorities.includes(saved.priority) ? saved.priority : "balanced"};
}
function dietaryText(item) {
  const names = item.labels.map(label => label.label).filter(name => name.toLowerCase() !== "veganer renner");
  return names.length ? names.join(" · ") : "Kennzeichnung unbekannt";
}
function safeOfficial(value, part) {
  if (!value) return null;
  try {
    const url = new URL(value);
    return url.origin === "https://sws2.maxmanager.xyz" && url.pathname.startsWith("/assets/" + part + "/") ? url.href : null;
  } catch { return null; }
}
function dishRow(item) {
  const row = el("details", null, "dish");
  row.dataset.dishId = item.id;
  const summary = el("summary");
  const desc = el("span", null, "dish-title");
  desc.append(document.createTextNode(item.name), el("span", dietaryText(item) + " · " + energyView(item), "dish-sub"));
  const price = el("span", priceView(item), "dish-price");
  if (known(item.price?.student_cents)) price.append(el("small", bases[item.price.basis] || "Bezug unbekannt"));
  summary.append(desc, price);
  const panel = el("div", null, "dish-details");
  if (!item.nutrition.length) panel.append(el("p", "Zu dieser Speise sind keine Nährwerte veröffentlicht."));
  for (const block of item.nutrition) {
    panel.append(el("h4", "Nährwerte " + (bases[block.basis] || block.source_basis || "ohne ausgewiesene Bezugsgröße")));
    const dl = el("dl");
    for (const [key, label] of Object.entries(labels)) {
      const datum = block.values[key];
      const pair = el("div", null, "pair");
      pair.append(el("dt", label), el("dd", datum ? number.format(datum.value) + " " + datum.unit : "–"));
      dl.append(pair);
    }
    panel.append(dl);
  }
  if (item.declarations?.length) {
    panel.append(el("h4", "Kennzeichnungen laut Speiseplan"), el("p", item.declarations.map(l => l.label || l.code).join(" · ")));
  }
  if (item.is_main && item.assessment) {
    panel.append(el("h4", "KI-Einschätzung"), el("p", item.assessment.status === "rated" ? item.assessment.verdict + ". " + item.assessment.reason : item.assessment.status === "insufficient" ? "Nicht beurteilbar. " + item.assessment.reason : item.assessment.reason));
  }
  row.append(summary, panel);
  return row;
}
function menu(day) {
  const content = document.createDocumentFragment();
  let group, last;
  for (const item of day.items) {
    if (!group || item.category !== last) {
      group = el("section", null, "category");
      group.append(el("h3", item.category));
      content.append(group);
      last = item.category;
    }
    group.append(dishRow(item));
  }
  $("categories").replaceChildren(content);
  $("menu-count").textContent = day.items.length + " Speisen · " + fmtDate(day.date, {weekday: "short", day:"2-digit", month:"2-digit"});
  const pdf = safeOfficial(day.source_pdf, "pdf/wochenplaene");
  $("week-pdf").hidden = !pdf;
  if (pdf) $("week-pdf").href = pdf;
}
function recommendation(day, settings) {
  const result = decide(day.items, settings.vegan, settings.priority, day.date === berlinDate());
  const {item} = result;
  $("rec-title").textContent = item?.name || result.title;
  $("rec-reason").textContent = result.reason;
  $("rec-metrics").replaceChildren();
  $("rec-assessment").textContent = "";
  const url = safeOfficial(item?.photo, "fotos");
  const photo = $("rec-photo");
  if (url) {
    photo.onload = () => { if (photo.src === url) $("photo-wrap").hidden = false; };
    photo.onerror = () => { $("photo-wrap").hidden = true; };
    if (photo.getAttribute("src") !== url) {
      $("photo-wrap").hidden = true;
      photo.src = url;
    } else if (photo.complete && photo.naturalWidth) $("photo-wrap").hidden = false;
  } else {
    photo.onload = null; photo.onerror = null;
    photo.removeAttribute("src"); $("photo-wrap").hidden = true;
  }
  if (!item) return;
  const price = el("span");
  price.append(el("strong", priceView(item)));
  if (known(item.price?.student_cents)) price.append(" " + (bases[item.price.basis] || "· Bezug unbekannt"));
  $("rec-metrics").append(price, el("span", energyView(item, result.base)));
  const assessment = item.assessment;
  if (!assessment || assessment.status === "unavailable") $("rec-assessment").textContent = "KI-Bewertung derzeit nicht verfügbar.";
  else if (settings.priority === "balanced") {
    const extra = result.reason.includes(assessment.reason) ? "" : " " + assessment.reason;
    $("rec-assessment").textContent = "KI-Einschätzung: " + assessment.verdict + "." + extra;
  }
}
export function mount(data) {
  const days = [...data.days].sort((a,b) => a.date.localeCompare(b.date));
  const stamp = new Date(data.last_success_at);
  $("updated").dateTime = data.last_success_at;
  $("updated").textContent = stamp.toLocaleString("de-DE", {timeZone:"Europe/Berlin", dateStyle:"medium", timeStyle:"short"}) + " Uhr (Berlin)";
  if (!days.length) { $("loading").textContent = "Für die geprüften Tage ist kein Angebot veröffentlicht."; return; }
  const today = berlinDate(), weeks = [...new Set(days.map(day => weekStart(day.date)))];
  let selected = initialDay(days, today);
  const settings = recall();
  $("vegan").checked = settings.vegan;
  document.querySelector('input[value="' + settings.priority + '"]').checked = true;
  function select(day) {
    selected = day;
    const week = weekStart(day.date), wi = weeks.indexOf(week);
    const available = days.filter(d => weekStart(d.date) === week);
    const end = available.at(-1).date;
    $("week-title").textContent = fmtDate(available[0].date, {day:"numeric", month:"short"}) + " – " + fmtDate(end, {day:"numeric", month:"short", year:"numeric"});
    $("prev").disabled = wi === 0; $("next").disabled = wi === weeks.length-1;
    $("days").style.setProperty("--day-count", available.length);
    $("days").replaceChildren(...available.map(d => {
      const current = d.date === today;
      const button = el("button", null, "day" + (current ? " current" : ""));
      button.type = "button";
      button.setAttribute("aria-pressed", String(d.date === selected.date));
      button.setAttribute("aria-label", fmtDate(d.date, {weekday:"long",day:"numeric",month:"long",year:"numeric"}) + (current ? ", heute" : ""));
      button.dataset.date = d.date;
      button.append(el("span", current ? "Heute" : fmtDate(d.date, {weekday:"short"})), el("b", fmtDate(d.date, {day:"2-digit",month:"2-digit"})));
      button.onclick = () => { select(d); $("days").querySelector('[aria-pressed="true"]').focus({preventScroll:true}); };
      return button;
    }));
    const archive = days.at(-1).date < today;
    const nextDay = !days.some(d => d.date === today) && day.date === initialDay(days, today).date;
    const note = archive ? "Der letzte vorliegende Plan ist abgelaufen. Angezeigt wird ein früherer Angebotstag."
      : nextDay ? "Für heute ist kein Angebot veröffentlicht. Angezeigt wird der nächste Angebotstag." : "";
    $("date-note").hidden = !note; $("date-note").textContent = note;
    menu(day); recommendation(day, settings);
  }
  function move(by) {
    const targetWeek = weeks[weeks.indexOf(weekStart(selected.date)) + by];
    const targets = days.filter(d => weekStart(d.date) === targetWeek);
    if (targets.length) select(targets.find(d => d.date === today) || targets[0]);
  }
  $("prev").onclick = () => move(-1); $("next").onclick = () => move(1);
  $("vegan").onchange = event => {
    settings.vegan = event.target.checked;
    remember(settings); recommendation(selected, settings);
  };
  $("priorities").onchange = event => {
    if (!priorities.includes(event.target.value)) return;
    settings.priority = event.target.value;
    remember(settings); recommendation(selected, settings);
  };
  select(selected);
  $("loading").hidden = true; $("dashboard").hidden = false;
}
async function start() {
  try {
    const embedded = $("embedded-menu");
    if (embedded) { mount(JSON.parse(embedded.textContent)); return; }
    const result = await fetch("./data/menu.json", {cache:"no-cache"});
    if (!result.ok) throw new Error("Speiseplan konnte nicht geladen werden.");
    mount(await result.json());
  } catch {
    $("loading").textContent = "Der Speiseplan lässt sich gerade nicht öffnen. Über die Quelle unten erreichst du die Mensa direkt.";
  }
}
if (typeof document !== "undefined") start();
