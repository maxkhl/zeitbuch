"use strict";

const TABS = ["overview", "review", "external", "problems", "dolibarr", "settings"];
const WEEKDAYS = ["So", "Mo", "Di", "Mi", "Do", "Fr", "Sa"];

const ACTIONS = {
  create: ["wird angelegt", "info"],
  update: ["wird geändert", "warn"],
  unchanged: ["unverändert", ""],
  locked: ["fakturiert", "ok"],
  locked_diff: ["fakturiert, weicht ab", "bad"],
  conflict: ["Konflikt", "bad"],
};

const state = {
  info: null,
  month: "",
  tab: "overview",
  data: null, // /api/month
  loading: false,
  plan: null, // /api/dolibarr/preview
  planMonth: "",
  planBusy: false,
  applyResult: null,
  settings: null,
  check: null,
  filterDay: "",
  filterProject: "",
  onlyOpen: true, // Externe Systeme: übertragene Zeilen ausblenden („geändert“ gilt als offen)
  review: {
    period: "week",
    date: "", // JJJJ-MM-TT, irgendein Tag im angezeigten Zeitraum
    data: null, // /api/review
    loading: false,
    busy: false,
    result: null, // Ergebnis des letzten Speicherns/Übernehmens
    pending: null, // laufender Vorgang: {kind: row-save|row-approve|day|all, id|date}
    anchor: null, // {sel, top}: bleibt beim Schreiben an derselben Stelle im Fenster
    countFrom: null, // zuletzt angezeigte Beträge {Schlüssel: {cents, open_cents}} fürs Hochzählen
    counting: [], // laufendes Hochzählen
    edits: {}, // Work-Item-ID → {hm, text}, noch nicht gespeichert
  },
};

// ------------------------------------------------------------------ Helfer

const $ = (sel, root = document) => root.querySelector(sel);

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[c]);
}

function fmtDate(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  const wd = WEEKDAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
  return `${wd} ${String(d).padStart(2, "0")}.${String(m).padStart(2, "0")}.${y}`;
}

function shortDate(iso) {
  const [y, m, d] = iso.split("-");
  return `${d}.${m}.${y}`;
}

function link(url, text) {
  return url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(text)}</a>` : esc(text);
}

// Link auf ein YouTrack-Ticket: zeigt beim Hovern und bei Fokus die Ticket-Vorschau
function issueLink(url, issue, text = issue) {
  if (!url) return esc(text);
  return `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer" data-issue="${esc(issue)}">${esc(text)}</a>`;
}

function copyBtn(value, title = "Kopieren") {
  if (value === null || value === undefined || value === "") return "";
  return `<button class="copy" type="button" data-copy="${esc(value)}" title="${esc(title)}" aria-label="${esc(title)}">⧉</button>`;
}

function copyFallback(text) {
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.setAttribute("readonly", "");
  ta.className = "offscreen";
  document.body.appendChild(ta);
  ta.select();
  const ok = document.execCommand("copy");
  ta.remove();
  if (!ok) throw new Error("execCommand");
}

async function copyText(text, btn) {
  try {
    try {
      await navigator.clipboard.writeText(text);
    } catch (e) {
      // Ohne HTTPS oder ohne Berechtigung: klassischer Weg
      copyFallback(text);
    }
    btn.classList.add("done");
    btn.textContent = "✓";
    setTimeout(() => { btn.classList.remove("done"); btn.textContent = "⧉"; }, 1200);
  } catch (e) {
    showError("Kopieren fehlgeschlagen");
  }
}

async function api(method, url, body) {
  const opts = { method, headers: {} };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const r = await fetch(url, opts);
  let data = null;
  try { data = await r.json(); } catch (e) { /* kein JSON */ }
  if (!r.ok) {
    const err = new Error((data && data.error) || `HTTP ${r.status}`);
    err.status = r.status;
    err.data = data;
    throw err;
  }
  return data;
}

function showError(msg) {
  const el = $("#error");
  el.textContent = msg || "";
  el.hidden = !msg;
}

function currentMonth() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

function shiftMonth(month, delta) {
  const [y, m] = month.split("-").map(Number);
  const d = new Date(y, m - 1 + delta, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

function pad2(n) {
  return String(n).padStart(2, "0");
}

function todayIso() {
  const d = new Date();
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
}

function addDaysIso(iso, n) {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
}

// „1:30“ → 90; null, wenn es kein h:mm ist
function parseHm(s) {
  const m = /^\s*(\d{1,2}):([0-5]\d)\s*$/.exec(s || "");
  return m ? Number(m[1]) * 60 + Number(m[2]) : null;
}

// Umsatz: „1.234,50 €“ plus „+ 12,50 € offen“; leer, wenn es keinen Stundensatz gibt
function money(r, empty = "") {
  if (!r) return empty;
  return `${esc(r.text)}${r.open_cents ? ` <span class="open">+ ${esc(r.open_text)} offen</span>` : ""}`;
}

// Wie format_eur auf dem Server: 123450 → „1.234,50 €“
function fmtEur(cents) {
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(cents);
  const euros = String(Math.floor(abs / 100)).replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  return `${sign}${euros},${String(abs % 100).padStart(2, "0")} €`;
}

function rateInput(cents) {
  return cents === undefined || cents === null ? "" : (cents / 100).toFixed(2).replace(".", ",");
}

function duration(d) {
  return `${esc(d.hm)} <span class="muted">(${esc(d.decimal)})</span>`;
}

// ------------------------------------------------------------------ Laden

async function loadInfo() {
  try {
    state.info = await api("GET", "/api/info");
  } catch (e) {
    showError(`Info nicht ladbar: ${e.message}`);
    return;
  }
  $("#version").textContent = state.info.version;
  const mocks = [];
  if (state.info.mock.youtrack) mocks.push("YouTrack");
  if (state.info.mock.dolibarr) mocks.push("Dolibarr");
  const banner = $("#mock-banner");
  banner.hidden = !mocks.length;
  banner.textContent = `MOCK-MODUS – ${mocks.join(" und ")} simuliert, es werden keine echten Daten gelesen oder gebucht`;
  renderConfigBanner(state.info.check);
  document.querySelector('.tab[data-tab="review"]').hidden = !state.info.review;
  if (state.tab === "review") setTab(state.info.review ? "review" : "overview");
  // Die Startprüfung läuft im Hintergrund; bis sie fertig ist, nachfragen
  if (!state.info.check.done) setTimeout(loadInfo, 2000);
}

function renderConfigBanner(check) {
  const el = $("#config-banner");
  const msgs = [];
  if (check && check.done) {
    for (const [name, label] of [["youtrack", "YouTrack"], ["dolibarr", "Dolibarr"]]) {
      if (check[name] && !check[name].ok) msgs.push(`${label}: ${check[name].error}`);
    }
    msgs.push(...(check.config || []));
  }
  el.hidden = !msgs.length;
  el.innerHTML = msgs.length
    ? `<strong>Konfiguration prüfen:</strong><ul>${msgs.map((m) => `<li>${esc(m)}</li>`).join("")}</ul>`
    : "";
  updateLight();
}

// Im Reiter „Prüfen“ hängt nur der Zähler am Reiter am Monat: dort nicht die Liste neu
// aufbauen (kostet Fokus und Scroll-Position), sondern nur die Zähler aktualisieren.
function renderMonthState() {
  if (state.tab === "review") updateBadges();
  else render();
}

async function loadMonth({ keepError = false } = {}) {
  state.loading = true;
  state.data = null;
  renderMonthState();
  try {
    state.data = await api("GET", `/api/month?month=${encodeURIComponent(state.month)}`);
    if (!keepError) showError("");
  } catch (e) {
    showError(`YouTrack-Daten nicht ladbar: ${e.message}`);
  } finally {
    state.loading = false;
  }
  renderMonthState();
}

async function loadPlan() {
  state.planBusy = true;
  render();
  try {
    state.plan = await api("GET", `/api/dolibarr/preview?month=${encodeURIComponent(state.month)}`);
    state.planMonth = state.month;
    showError("");
  } catch (e) {
    state.plan = null;
    showError(`Dolibarr-Vorschau nicht ladbar: ${e.message}`);
  } finally {
    state.planBusy = false;
  }
  render();
}

async function loadSettings() {
  try {
    state.settings = await api("GET", "/api/settings");
  } catch (e) {
    showError(`Einstellungen nicht ladbar: ${e.message}`);
  }
  render();
}

// ------------------------------------------------------------------ Darstellung

function render() {
  hideCard(); // der Link unter der Karte wird gleich neu gezeichnet
  for (const t of TABS) {
    $(`#tab-${t}`).hidden = t !== state.tab;
    document.querySelector(`.tab[data-tab="${t}"]`).classList.toggle("active", t === state.tab);
  }
  updateBadges();
  const fn = { overview: renderOverview, review: renderReview, external: renderExternal, problems: renderProblems,
    dolibarr: renderDolibarr, settings: renderSettings }[state.tab];
  fn($(`#tab-${state.tab}`));
}

function updateBadges() {
  const d = state.data;
  const ext = $("#badge-external");
  const prob = $("#badge-problems");
  const open = d ? d.totals.open + d.totals.changed : 0;
  ext.hidden = !open;
  ext.textContent = open;
  ext.title = d ? `${d.totals.open} offen, ${d.totals.changed} geändert` : "";
  prob.hidden = !(d && d.totals.problems);
  prob.textContent = d ? d.totals.problems : "";
  const rev = $("#badge-review");
  const proposals = d ? d.totals.proposals : 0;
  rev.hidden = !proposals;
  rev.textContent = proposals;
  rev.title = proposals ? `${proposals} offene(r) Vorschlag/Vorschläge im Monat` : "";
  updateLight();
}

function updateLight() {
  const el = $("#light");
  const d = state.data;
  const check = state.info && state.info.check;
  const configBad = check && check.done && ((check.config || []).length
    || (check.youtrack && !check.youtrack.ok) || (check.dolibarr && !check.dolibarr.ok));
  el.className = "light";
  if (!d) return;
  let color = "green";
  let title = "Alles zugeordnet";
  if (d.totals.problems || configBad) {
    color = "red";
    title = d.totals.problems ? `${d.totals.problems} nicht zuordenbar` : "Konfiguration prüfen";
  } else if (d.totals.changed) {
    color = "yellow";
    title = `${d.totals.changed} übertragene Zeile(n) geändert`;
  }
  el.classList.add(color);
  el.title = title;
}

function loadingOr(el) {
  if (state.loading) { el.innerHTML = `<p class="muted">Lade aus YouTrack …</p>`; return true; }
  if (!state.data) { el.innerHTML = ""; return true; }
  if (!state.data.projects.length) {
    el.innerHTML = `<div class="notice info">Noch kein YouTrack-Projekt eingerichtet – unter
      <a href="#settings" data-goto="settings">Einstellungen</a> hinzufügen.</div>`;
    return true;
  }
  return false;
}

function renderOverview(el) {
  if (loadingOr(el)) return;
  const d = state.data;
  const t = d.totals;
  let html = `<div class="cards">
    <div class="card"><div class="label">Gesamt (gerundet)</div><div class="value">${esc(t.hm)} <small>${esc(t.decimal)}</small></div></div>
    <div class="card"><div class="label">davon für externe Systeme</div><div class="value">${esc(t.external.hm)} <small>${esc(t.external.decimal)}</small></div></div>
    <div class="card ${t.problems ? "bad" : ""}"><div class="label">Nicht zuordenbar</div><div class="value">${t.problems}</div></div>
    <div class="card ${t.changed ? "warn" : ""}"><div class="label">Übertragen, aber geändert</div><div class="value">${t.changed}</div></div>
    <div class="card"><div class="label">Nicht abrechenbar (roh, nicht gebucht)</div><div class="value">${esc(t.nonbillable.hm)} <small>${esc(t.nonbillable.decimal)}</small></div></div>
    <div class="card"><div class="label">Umsatz netto</div><div class="value">${money(t.revenue, "–")}</div></div>
  </div>`;

  if (t.proposals) {
    html += `<div class="notice info">${t.proposals} Vorschlag/Vorschläge (${esc(t.proposals_duration.hm)}) in diesem Monat noch
      nicht übernommen – sie zählen erst nach dem Übernehmen. <a href="#review" data-goto="review">Prüfen</a></div>`;
  }

  if (t.problems) {
    html += `<div class="notice bad">${t.problems} Work Item(s) nicht zuordenbar – sie fehlen in allen Ausgaben.
      <a href="#problems" data-goto="problems">Anzeigen</a></div>`;
  }

  html += `<h2>Summen je Abrechnungsprojekt und Position</h2>`;
  if (!d.overview.length) {
    html += `<div class="table-wrap"><p class="empty">Keine abrechenbaren Zeiten in diesem Monat.</p></div>`;
  } else {
    html += `<div class="table-wrap"><table><thead><tr>
      <th>Abrechnungsprojekt / Position</th><th>Externe Kennung</th><th class="num">Stunden</th><th class="num">Dezimal</th>
      <th class="num">Nicht abrechenbar</th><th class="num">Betrag netto</th>
      </tr></thead><tbody>`;
    for (const p of d.overview) {
      const nb = p.nonbillable.minutes ? `${esc(p.nonbillable.hm)}` : "";
      const title = p.billing_project ? `${issueLink(p.url, p.billing_project)} ${esc(p.label)}` : `<em>${esc(p.label)}</em>`;
      html += `<tr class="group"><td>${title} <span class="muted">· ${esc(p.yt_project)}</span></td>
        <td></td><td class="num">${p.minutes ? esc(p.hm) : ""}</td><td class="num">${p.minutes ? esc(p.decimal) : ""}</td>
        <td class="num muted">${nb}</td><td class="num">${money(p.revenue)}</td></tr>`;
      for (const x of p.targets) {
        const label = x.target_kind === "project" ? `<em>Projektebene</em>` : `${esc(x.target)} ${esc(x.label)}`;
        html += `<tr class="sub"><td>${label}</td><td class="mono">${esc(x.ext_key || "")}</td>
          <td class="num">${esc(x.hm)}</td><td class="num">${esc(x.decimal)}</td><td></td><td></td></tr>`;
      }
    }
    html += `</tbody></table></div>`;
  }

  if (d.nonbillable.length) {
    html += `<h2>Nicht abrechenbar (nur informativ, Rohzeit)</h2><div class="table-wrap"><table><thead><tr>
      <th>Datum</th><th>Ticket</th><th>Abrechnungsprojekt</th><th>Arbeitstyp</th><th>Kommentar</th><th class="num">Dauer</th>
      </tr></thead><tbody>`;
    for (const n of d.nonbillable) {
      html += `<tr><td class="nowrap">${fmtDate(n.work_item.date)}</td>
        <td>${issueLink(n.url, n.work_item.issue)} ${esc(n.issue_summary)}</td>
        <td>${esc(n.billing_project ? `${n.billing_project} ${n.billing_project_label}` : "–")}</td>
        <td>${esc(n.work_item.type || "–")}</td><td>${esc(n.work_item.text)}</td><td class="num">${esc(n.work_item.hm)}</td></tr>`;
    }
    html += `</tbody></table></div>`;
  }
  el.innerHTML = html;
}

function renderExternal(el) {
  if (loadingOr(el)) return;
  const d = state.data;
  const rows = d.rows.filter((r) => r.external);
  const days = [...new Set(rows.map((r) => r.date))];
  const projects = [...new Map(rows.map((r) => [r.billing_project, r.billing_project_label])).entries()];
  if (state.filterDay && !days.includes(state.filterDay)) state.filterDay = "";
  if (state.filterProject && !projects.some(([id]) => id === state.filterProject)) state.filterProject = "";
  const isOpen = (r) => !r.transfer || r.transfer.state === "changed";
  const filtered = rows.filter((r) => (!state.filterDay || r.date === state.filterDay)
    && (!state.filterProject || r.billing_project === state.filterProject));
  const shown = state.onlyOpen ? filtered.filter(isOpen) : filtered;

  let html = `<div class="filters">
    <label>Tag <select id="filter-day"><option value="">alle</option>
      ${days.map((x) => `<option value="${x}" ${x === state.filterDay ? "selected" : ""}>${fmtDate(x)}</option>`).join("")}
    </select></label>
    <label>Abrechnungsprojekt <select id="filter-project"><option value="">alle</option>
      ${projects.map(([id, label]) => `<option value="${esc(id)}" ${id === state.filterProject ? "selected" : ""}>${esc(id)} ${esc(label)}</option>`).join("")}
    </select></label>
    <label><input type="checkbox" id="filter-open" ${state.onlyOpen ? "checked" : ""}> nur offene</label>
    <span class="muted">${shown.length} Zeile(n) angezeigt, ${d.totals.open} offen</span>
  </div>`;

  if (d.removed_transfers.length) {
    html += `<div class="notice warn"><strong>Entfallen:</strong> Diese Zeilen waren als übertragen markiert, gibt es in YouTrack aber nicht mehr.
      Im externen System entfernen und dann bestätigen.<ul>
      ${d.removed_transfers.map((r) => `<li>${fmtDate(r.date)} · ${esc(r.hm)} (${esc(r.decimal)}) · <span class="mono">${esc(r.ext_key || "")}</span> · ${esc(r.label)} – ${esc(r.description)}
        <button class="btn small" type="button" data-unmark="${esc(r.key)}">Entfernt</button></li>`).join("")}
      </ul></div>`;
  }

  if (!shown.length) {
    const none = state.onlyOpen && filtered.length ? "Keine offenen Zeilen – alles übertragen." : "Keine Zeilen für externe Systeme.";
    html += `<div class="table-wrap"><p class="empty">${none}</p></div>`;
    el.innerHTML = html;
    return;
  }

  // Haken vorn, damit er immer sichtbar ist; Kennung und Beschreibung brechen um, nichts scrollt seitlich
  html += `<div class="table-wrap"><table class="ext-table"><thead><tr>
    <th>übertragen</th><th>Datum</th><th class="num">Dauer</th><th>Kennung und Beschreibung</th>
    </tr></thead><tbody>`;
  for (const r of shown) {
    const tr = r.transfer;
    const changed = tr && tr.state === "changed";
    const cls = changed ? "changed" : tr ? "done" : "";
    const old = (field, fmt = (v) => esc(v)) => (changed && tr.old[field] !== r[field]
      ? `<span class="old">alt: <s>${fmt(tr.old[field] || "–")}</s></span>` : "");
    // Steht die Bezeichnung schon in der Kennung, reicht die Ticket-ID als Linktext
    const inKey = r.label && (r.ext_key || "").toLowerCase().includes(r.label.toLowerCase());
    html += `<tr class="${cls}">
      <td class="ext-check">
        <input type="checkbox" data-transfer="${esc(r.key)}" ${tr ? "checked" : ""} aria-label="übertragen">
        ${changed ? `<span class="tag warn">geändert</span> <button class="btn small" type="button" data-confirm="${esc(r.key)}">Neu bestätigen</button>` : ""}
      </td>
      <td class="ext-date">${fmtDate(r.date)} ${copyBtn(shortDate(r.date), "Datum kopieren")}</td>
      <td class="num">${esc(r.hm)} ${copyBtn(r.hm, "Dauer h:mm kopieren")}${old("hm")}
        <span class="ext-dec">${esc(r.decimal)} ${copyBtn(r.decimal, "Dauer dezimal kopieren")}</span>${old("decimal")}</td>
      <td class="ext-main">
        <div class="ext-key"><span class="mono">${esc(r.ext_key)}</span> ${copyBtn(r.ext_key, "Kennung kopieren")}
          <span class="ext-link">${inKey ? issueLink(r.url, r.target) : issueLink(r.url, r.target, r.label)}</span>${old("ext_key")}</div>
        <div class="ext-desc">${esc(r.description)} ${copyBtn(r.description, "Beschreibung kopieren")}${old("description")}</div>
      </td></tr>`;
  }
  html += `</tbody></table></div>`;
  el.innerHTML = html;
}

function renderProblems(el) {
  if (loadingOr(el)) return;
  const p = state.data.problems;
  if (!p.length) {
    el.innerHTML = `<div class="notice ok">Alle Work Items sind zugeordnet.</div>`;
    return;
  }
  let html = `<p class="muted">Diese Work Items gehen in keine Ausgabe, bis sie in YouTrack korrigiert sind.</p>
    <div class="table-wrap"><table><thead><tr>
    <th>Datum</th><th>Ticket</th><th>Arbeitstyp</th><th>Kommentar</th><th class="num">Dauer</th><th>Grund</th>
    </tr></thead><tbody>`;
  for (const x of p) {
    const wi = x.work_item;
    html += `<tr><td class="nowrap">${fmtDate(wi.date)}</td>
      <td>${issueLink(x.url, wi.issue)} ${esc(x.issue_summary)}</td>
      <td>${wi.type ? esc(wi.type) : `<span class="tag bad">leer</span>`}</td>
      <td>${esc(wi.text)}</td><td class="num">${esc(wi.hm)}</td>
      <td>${esc(x.reason)}</td></tr>`;
  }
  html += `</tbody></table></div>`;
  el.innerHTML = html;
}

function renderDolibarr(el) {
  if (state.planBusy) { el.innerHTML = `<p class="muted">Lese YouTrack und Dolibarr …</p>`; return; }
  if (!state.plan || state.planMonth !== state.month) {
    el.innerHTML = `<div class="actions"><button class="btn primary" type="button" data-action="preview">Vorschau laden</button>
      <span class="muted">Liest YouTrack und den Status der Buchungen in Dolibarr. Es wird nichts geschrieben.</span></div>`;
    return;
  }
  const p = state.plan;
  const c = p.counts;
  let html = "";

  if (state.applyResult) {
    const r = state.applyResult;
    const parts = [`${r.tasks_created} Aufgabe(n) angelegt`, `${r.tasks_renamed} umbenannt`,
      `${r.times_created} Buchung(en) angelegt`, `${r.times_updated} geändert`];
    html += `<div class="notice ${r.error ? "bad" : "ok"}">${r.error ? `<strong>Abgebrochen:</strong> ${esc(r.error)}<br>` : ""}
      ${esc(parts.join(", "))}.
      ${r.skipped.length ? `<ul>${r.skipped.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>` : ""}</div>`;
  }

  html += `<div class="actions">
    <button class="btn primary" type="button" data-action="apply" ${p.pending ? "" : "disabled"}>Nach Dolibarr übertragen</button>
    <button class="btn" type="button" data-action="preview">Vorschau neu laden</button>
    <span class="muted">${p.booking_user.id ? `Buchung auf ${esc(p.booking_user.login || `Benutzer ${p.booking_user.id}`)} · ` : "Buchung auf den API-Benutzer · "}${
      p.product.id ? `Produkt/Leistung ${esc(p.product.label || `ID ${p.product.id}`)} · ` : "ohne Produkt/Leistung · "}${c.create_tasks} Aufgabe(n) neu, ${c.rename_tasks} Umbenennung(en), ${c.create} Buchung(en) neu,
      ${c.update} geändert, ${c.unchanged} unverändert, ${c.locked + c.locked_diff} fakturiert</span>
  </div>`;

  // Was oben schon unter „Konfiguration prüfen“ steht, nicht noch einmal zeigen
  const inBanner = new Set((state.info && state.info.check && state.info.check.config) || []);
  const warnings = p.warnings.filter((w) => !inBanner.has(w.text));
  if (warnings.length) {
    html += `<h2>Warnungen und Hinweise</h2><ul class="warnings">${warnings.map((w) => `<li class="${esc(w.level)}">${esc(w.text)}${w.url ? link(w.url, "öffnen") : ""}</li>`).join("")}</ul>`;
  }

  if (p.tasks_create.length || p.tasks_rename.length) {
    html += `<h2>Aufgabenstruktur</h2><div class="table-wrap"><table><thead><tr>
      <th>Aktion</th><th>Aufgabe</th><th>Übergeordnet</th><th>Dolibarr-Projekt</th></tr></thead><tbody>`;
    for (const t of p.tasks_create) {
      html += `<tr><td><span class="tag info">wird angelegt</span></td><td>${esc(t.label)}</td>
        <td>${esc(t.parent_yt_issue || "–")}</td><td>${esc(t.dolibarr_project)}</td></tr>`;
    }
    for (const t of p.tasks_rename) {
      html += `<tr><td><span class="tag warn">wird umbenannt</span></td><td><s class="muted">${esc(t.old)}</s><br>${esc(t.new)}</td>
        <td></td><td>${link(t.url, "Aufgabe öffnen")}</td></tr>`;
    }
    html += `</tbody></table></div>`;
  }

  html += `<h2>Zeitbuchungen</h2>`;
  if (!p.times.length) {
    html += `<div class="table-wrap"><p class="empty">Keine Buchungen für diesen Monat.</p></div>`;
  } else {
    html += `<div class="table-wrap"><table><thead><tr>
      <th>Status</th><th>Datum</th><th class="num">Dauer</th><th>Zielaufgabe</th><th>Notiz</th></tr></thead><tbody>`;
    for (const t of p.times) {
      const [label, cls] = ACTIONS[t.action] || [t.action, ""];
      const showOld = t.old && (t.action === "update" || t.action === "locked_diff");
      const changes = t.action === "update" && t.changes && t.changes.length ? `<span class="old">${esc(t.changes.join(", "))}</span>` : "";
      const productNote = showOld && t.changes && t.changes.includes("Produkt/Leistung")
        ? `<span class="old">Produkt/Leistung in Dolibarr: ${esc(t.old.product_id ? `ID ${t.old.product_id}` : "keins")}</span>` : "";
      html += `<tr><td class="nowrap"><span class="tag ${cls}">${esc(label)}</span>${changes}${t.hint ? `<span class="old">${esc(t.hint)}</span>` : ""}${productNote}</td>
        <td class="nowrap">${fmtDate(t.date)}</td>
        <td class="num">${duration(t)}${showOld && t.old.hm !== t.hm ? `<span class="old">Dolibarr: ${esc(t.old.hm)}</span>` : ""}</td>
        <td>${issueLink(t.yt_url, t.target)} ${esc(t.target_label.slice(t.target.length).trim())}${
          t.task_id ? ` · ${link(t.url, "in Dolibarr")}` : ""}</td>
        <td class="desc">${esc(t.note)}${showOld && t.old.note !== t.note ? `<span class="old">Dolibarr: ${esc(t.old.note)}</span>` : ""}</td></tr>`;
    }
    html += `</tbody></table></div>`;
  }

  if (p.orphans.length) {
    html += `<h2>Verwaiste Buchungen</h2><p class="muted">Von zeitbuch angelegt, die Zeile gibt es in YouTrack nicht mehr.
      zeitbuch löscht nichts – bitte in Dolibarr von Hand entfernen.</p>
      <div class="table-wrap"><table><thead><tr><th>Datum</th><th>Ziel</th><th class="num">Dauer</th><th>Notiz</th><th>Status</th><th></th></tr></thead><tbody>
      ${p.orphans.map((o) => `<tr><td>${fmtDate(o.date)}</td><td>${esc(o.target)}</td><td class="num">${esc(o.hm)}</td>
        <td>${esc(o.note)}</td><td>${o.invoiced ? `<span class="tag ok">fakturiert</span>` : ""}</td><td>${link(o.url, "in Dolibarr öffnen")}</td></tr>`).join("")}
      </tbody></table></div>`;
  }
  el.innerHTML = html;
}

function renderSettings(el) {
  const s = state.settings;
  if (!s) { el.innerHTML = `<p class="muted">Lade …</p>`; return; }
  const mapped = new Set(s.projects.map((p) => p.short_name));
  const ytName = new Map(s.youtrack_projects.map((p) => [p.short_name, p.name]));
  const doliOptions = (selected) => `<option value="">– kein Dolibarr-Projekt –</option>`
    + s.dolibarr_projects.map((p) => `<option value="${p.id}" ${p.id === selected ? "selected" : ""}>${esc(p.ref)} ${esc(p.title)}</option>`).join("")
    + (selected && !s.dolibarr_projects.some((p) => p.id === selected) ? `<option value="${selected}" selected>ID ${selected} (nicht gefunden)</option>` : "");

  let html = `<h2>YouTrack-Projekt → Dolibarr-Projekt</h2>`;
  if (s.youtrack_error) html += `<div class="notice bad">YouTrack: ${esc(s.youtrack_error)}</div>`;
  if (s.dolibarr_error) html += `<div class="notice bad">Dolibarr: ${esc(s.dolibarr_error)}</div>`;
  if (s.dolibarr_hint) html += `<div class="notice warn">${esc(s.dolibarr_hint)}</div>`;
  html += `<div class="table-wrap"><table><thead><tr><th>YouTrack-Projekt</th><th>Dolibarr-Projekt</th><th>Stundensatz netto</th><th></th></tr></thead><tbody>`;
  if (!s.projects.length) html += `<tr><td colspan="4" class="muted">Noch keine Projekte.</td></tr>`;
  for (const p of s.projects) {
    html += `<tr><td><strong>${esc(p.short_name)}</strong> <span class="muted">${esc(ytName.get(p.short_name) || "")}</span></td>
      <td><select data-map="${esc(p.short_name)}">${doliOptions(p.dolibarr_project_id)}</select></td>
      <td class="nowrap"><input class="rate" type="text" inputmode="decimal" data-rate="${esc(p.short_name)}"
        value="${esc(rateInput(s.rates[p.short_name]))}" placeholder="kein Satz" aria-label="Stundensatz in Euro"> €/h</td>
      <td><button class="btn small" type="button" data-remove="${esc(p.short_name)}">Entfernen</button></td></tr>`;
  }
  const free = s.youtrack_projects.filter((p) => !mapped.has(p.short_name));
  html += `</tbody></table></div>
    <div class="actions"><select id="add-project" ${free.length ? "" : "disabled"}>
      ${free.map((p) => `<option value="${esc(p.short_name)}">${esc(p.short_name)} – ${esc(p.name)}</option>`).join("")}
    </select><button class="btn" type="button" data-action="add-project" ${free.length ? "" : "disabled"}>Projekt hinzufügen</button>
    <span class="muted">Ohne Dolibarr-Projekt erscheinen die Zeiten nur in der Anzeige für externe Systeme.
    Der Stundensatz dient nur der Umsatzanzeige; leer = kein Betrag.</span></div>`;

  html += `<h2>Verbindungstest</h2><div class="actions"><button class="btn" type="button" data-action="check">Verbindungen und Konfiguration prüfen</button></div>`;
  const c = state.check;
  if (c) {
    const sys = (name, label) => c[name].ok
      ? `<li>${label}: <span class="tag ok">verbunden</span> als ${esc(c[name].user)}${
        c[name].booking_user ? `, Zeiten werden gebucht auf <strong>${esc(c[name].booking_user)}</strong>` : ""}${
        name === "dolibarr" ? `, Produkt/Leistung: <strong>${esc(c[name].product || "keins")}</strong>` : ""}</li>`
      : `<li>${label}: <span class="tag bad">Fehler</span> ${esc(c[name].error)}</li>`;
    html += `<ul>${sys("youtrack", "YouTrack")}${sys("dolibarr", "Dolibarr")}</ul>`;
    html += c.config.length
      ? `<div class="notice warn"><strong>Konfiguration:</strong><ul>${c.config.map((m) => `<li>${esc(m)}</li>`).join("")}</ul></div>`
      : `<div class="notice ok">Keine Konfigurationsfehler.</div>`;
    if (c.hints && c.hints.length) {
      html += `<div class="notice info"><strong>Hinweise</strong> (sperren nichts):<ul>${c.hints.map((m) => `<li>${esc(m)}</li>`).join("")}</ul></div>`;
    }
  }

  html += `<h2>Aktive Feldkonfiguration</h2><p class="muted">Nur lesend – Änderung über die Env-Variablen im Dockge-Stack.</p>
    <div class="table-wrap"><table><thead><tr><th>Variable</th><th>Wert</th></tr></thead><tbody>
    ${s.field_config.map(([k, v]) => `<tr><td class="mono">${esc(k)}</td><td>${esc(v)}</td></tr>`).join("")}
    </tbody></table></div>`;
  el.innerHTML = html;
}


// ------------------------------------------------------------------ Prüfen

const PERIODS = { day: "Tag", week: "Woche", month: "Monat" };
const MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
  "September", "Oktober", "November", "Dezember"];

function defaultReviewDate() {
  return state.month === currentMonth() ? todayIso() : `${state.month}-01`;
}

function reviewItems() {
  const d = state.review.data;
  return d ? d.days.flatMap((day) => day.items) : [];
}

function findItem(id) {
  return reviewItems().find((i) => i.id === id);
}

function isDirty(item) {
  const ed = state.review.edits[item.id];
  if (!ed) return false;
  return (ed.hm !== undefined && parseHm(ed.hm) !== item.minutes)
    || (ed.text !== undefined && ed.text !== item.text);
}

function dirtyItems() {
  return reviewItems().filter(isDirty);
}

// Vor dem Wechsel des Zeitraums: ungespeicherte Änderungen nur nach Rückfrage verwerfen
function discardEdits() {
  const n = dirtyItems().length;
  if (n && !window.confirm(`${n} ungespeicherte Änderung(en) verwerfen?`)) return false;
  state.review.edits = {};
  return true;
}

async function loadReview(keepResult = false, keepError = false) {
  const rv = state.review;
  if (!rv.busy) finishCounting();
  if (!rv.date) rv.date = defaultReviewDate();
  rv.loading = true;
  if (!keepResult) rv.result = null;
  render();
  try {
    rv.data = await api("GET", `/api/review?period=${encodeURIComponent(rv.period)}&date=${encodeURIComponent(rv.date)}`);
    if (!keepError) showError("");
  } catch (e) {
    rv.data = null;
    showError(`Prüfen nicht ladbar: ${e.message}`);
  } finally {
    rv.loading = false;
  }
  render();
}

function shiftReview(delta) {
  const rv = state.review;
  if (!discardEdits()) return;
  if (rv.period === "day") rv.date = addDaysIso(rv.date, delta);
  else if (rv.period === "week") rv.date = addDaysIso(rv.date, 7 * delta);
  else rv.date = `${shiftMonth(rv.date.slice(0, 7), delta)}-01`;
  loadReview();
}

function setPeriod(period) {
  if (!PERIODS[period] || period === state.review.period) return;
  if (!discardEdits()) return;
  state.review.period = period;
  loadReview();
}

function rangeLabel() {
  const rv = state.review;
  const d = rv.data;
  if (!d) return esc(rv.date ? shortDate(rv.date) : "");
  if (d.period === "day") return fmtDate(d.start);
  if (d.period === "week") return `${shortDate(d.start)} – ${shortDate(d.end)}`;
  return `${MONTHS[Number(d.start.slice(5, 7)) - 1]} ${d.start.slice(0, 4)}`;
}

// Eintrag für /api/review/save; ungespeicherte Änderungen der Zeile gehen mit
function reviewEntry(item, approve) {
  const e = { id: item.id, issue: item.issue, shown: item.shown, approve };
  const ed = state.review.edits[item.id] || {};
  if (ed.hm !== undefined) {
    const minutes = parseHm(ed.hm);
    if (minutes === null || minutes < 1) {
      throw new Error(`${item.issue} (Work Item ${item.id}): Dauer als h:mm eingeben, z. B. 1:30`);
    }
    if (minutes !== item.minutes) e.minutes = minutes;
  }
  if (ed.text !== undefined && ed.text !== item.text) e.text = ed.text;
  return e;
}

// Element, das beim Schreiben an seiner Stelle im Fenster bleiben soll: die Zeile bzw. der Tag
function anchorFor(origin) {
  let sel = null;
  if (origin.kind === "row-save" || origin.kind === "row-approve") sel = `tr[data-item="${CSS.escape(origin.id)}"]`;
  else if (origin.kind === "day") sel = `[data-day-head="${CSS.escape(origin.date)}"]`;
  const el = sel && $(`#tab-review ${sel}`);
  return el ? { sel, top: el.getBoundingClientRect().top } : null;
}

// Nach jedem Neuzeichnen: so scrollen, dass das Anker-Element wieder an derselben Stelle steht,
// auch wenn darüber die Ergebnismeldung erscheint oder sich die Höhe eines Tages ändert
function restoreAnchor() {
  const a = state.review.anchor;
  const el = a && $(`#tab-review ${a.sel}`);
  if (!el) return;
  const delta = el.getBoundingClientRect().top - a.top;
  if (Math.abs(delta) >= 1) window.scrollBy(0, delta);
}

// Fokus nach dem Schreiben: auf der bearbeiteten Zeile bzw. auf der nächsten Zeile mit Vorschlag
function focusAfter(origin) {
  const panel = $("#tab-review");
  const row = origin.id ? panel.querySelector(`tr[data-item="${CSS.escape(origin.id)}"]`) : null;
  let target = null;
  if (origin.kind === "row-save") {
    target = row && (row.querySelector("[data-approve]") || row.querySelector("[data-edit-hm]"));
  } else if (origin.kind === "row-approve" || origin.kind === "day") {
    target = row && row.querySelector("[data-approve]"); // nicht übernommen: bleibt Vorschlag
    const ref = row || panel.querySelector(`[data-day-head="${CSS.escape(origin.date || "")}"]`);
    if (!target && ref) {
      target = [...panel.querySelectorAll("[data-approve]")]
        .find((b) => ref.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) || null;
    }
    if (!target && row) target = row.querySelector("[data-edit-hm]");
    // Kein Vorschlag mehr dahinter: im übernommenen Tag bleiben
    if (!target && ref && !row) {
      const table = ref.nextElementSibling;
      target = table && table.querySelector("[data-edit-hm]");
    }
  }
  if (target) target.focus({ preventScroll: true });
}

async function saveReview(items, approve, question, origin = { kind: "all" }) {
  const rv = state.review;
  let entries;
  try {
    entries = items.map((i) => reviewEntry(i, approve));
  } catch (e) {
    showError(e.message);
    return;
  }
  if (!approve) entries = entries.filter((e) => e.minutes !== undefined || e.text !== undefined);
  if (!entries.length) return;
  // Noch im Klick: Später, nach der Server-Antwort, ließe der Browser keinen Ton mehr zu
  if (approve) prepareSound();
  if (question && !window.confirm(question)) return;
  const from = approve ? buttonRect(origin) : null;
  // Die Liste bleibt stehen; Buttons sind bis nach dem Neuladen gesperrt
  finishCounting();
  const shownBefore = revenueSnapshot();
  rv.countFrom = shownBefore;
  rv.busy = true;
  rv.pending = origin;
  rv.anchor = anchorFor(origin);
  render();
  let error = "";
  try {
    const r = await api("POST", "/api/review/save", { items: entries });
    rv.result = r;
    for (const x of r.results) {
      if (x.status === "approved" || x.status === "saved") delete rv.edits[x.id];
    }
    showError("");
  } catch (e) {
    error = `Speichern fehlgeschlagen: ${e.message}`;
    showError(error);
  }
  // Neuer Stand aus YouTrack; der Monat zählt die offenen Vorschläge für die Navigation
  state.plan = null;
  await Promise.all([loadReview(true, !!error), loadMonth({ keepError: !!error })]);
  rv.busy = false;
  rv.pending = null;
  render();
  focusAfter(origin);
  restoreAnchor();
  rv.anchor = null;
  rv.countFrom = null;
  countUp(shownBefore);
  if (origin.kind === "all") {
    const notice = $("#tab-review .notice");
    if (notice) notice.scrollIntoView({ block: "nearest" });
  }
  if (approve) celebrate(shownBefore.total, rv.data && rv.data.totals.revenue, origin, from);
}

// Ein Work Item in YouTrack löschen (nicht rückgängig zu machen). Dolibarr bleibt unberührt.
async function deleteReviewItem(i) {
  const rv = state.review;
  const text = (i.text || "").trim();
  const question = `Work Item in YouTrack endgültig löschen?\n\n${i.issue} · ${shortDate(i.date)} · ${i.hm} · `
    + `${i.author || "?"}${text ? `\n„${text.length > 80 ? `${text.slice(0, 80)}…` : text}“` : ""}`
    + `${isDirty(i) ? "\n\nNicht gespeicherte Änderungen an dieser Zeile gehen verloren." : ""}`
    + "\n\nDas lässt sich in YouTrack nicht rückgängig machen.";
  if (!window.confirm(question)) return;
  // Die Zeile verschwindet: die nächste Zeile (bzw. der Tag) bleibt an ihrer Stelle im Fenster
  const row = $(`#tab-review tr[data-item="${CSS.escape(i.id)}"]`);
  const next = row && (row.nextElementSibling || row.previousElementSibling);
  const sel = next ? `tr[data-item="${CSS.escape(next.dataset.item)}"]` : `[data-day-head="${CSS.escape(i.date)}"]`;
  const anchorEl = $(`#tab-review ${sel}`);
  rv.anchor = anchorEl ? { sel, top: anchorEl.getBoundingClientRect().top } : null;
  rv.busy = true;
  rv.pending = { kind: "row-delete", id: i.id };
  render();
  let error = "";
  try {
    const r = await api("POST", "/api/review/delete", { item: { id: i.id, issue: i.issue, shown: i.shown } });
    if (r.status === "deleted") delete rv.edits[i.id];
    else error = `Löschen fehlgeschlagen – ${i.issue} (Work Item ${i.id}): ${r.message}`;
  } catch (e) {
    error = `Löschen fehlgeschlagen – ${i.issue} (Work Item ${i.id}): ${e.message}`;
  }
  showError(error);
  state.plan = null;
  await Promise.all([loadReview(false, !!error), loadMonth({ keepError: !!error })]);
  rv.busy = false;
  rv.pending = null;
  render();
  restoreAnchor();
  rv.anchor = null;
  const focus = next && $(`#tab-review tr[data-item="${CSS.escape(next.dataset.item)}"] [data-delete]`);
  if (focus) focus.focus({ preventScroll: true });
}

function proposalsOf(day) {
  return day.items.filter((i) => i.proposal);
}

function approveDay(date) {
  const day = state.review.data && state.review.data.days.find((d) => d.date === date);
  if (!day) return;
  const items = proposalsOf(day);
  saveReview(items, true, `${items.length} Vorschlag/Vorschläge vom ${shortDate(date)} übernehmen?`, { kind: "day", date });
}

function approveAll() {
  const items = reviewItems().filter((i) => i.proposal);
  saveReview(items, true, `Alle ${items.length} Vorschlag/Vorschläge im angezeigten Zeitraum (${rangeLabel()}) übernehmen?`, { kind: "all" });
}

function textRows(text) {
  const lines = String(text || "").split("\n").reduce((n, l) => n + Math.max(1, Math.ceil(l.length / 36)), 0);
  return Math.min(5, Math.max(1, lines));
}

function targetCell(i) {
  const t = i.target;
  if (i.status === "unassignable") {
    return `<span class="tag bad">nicht zuordenbar</span><span class="old">${esc(i.reason)}</span>`;
  }
  if (i.status === "empty") return `<span class="tag">Dauer 0 – wird nicht gebucht</span>`;
  const label = t ? (t.kind === "project" ? `${issueLink(t.url, t.id)} <em>Projektebene</em> ${esc(t.label)}`
    : `${issueLink(t.url, t.id)} ${esc(t.label)}`) : "";
  if (i.status === "nonbillable") {
    return `<span class="tag">nicht abrechenbar</span>${label ? `<span class="old muted">${label}</span>` : ""}`;
  }
  return `${label}${t && t.redirected ? ` <span class="tag info">Abstimmung</span>` : ""}`;
}

function renderReview(el) {
  const rv = state.review;
  const d = rv.data;
  const proposals = d ? d.totals.proposals : 0;
  const off = rv.busy ? "disabled" : "";
  // Der geklickte Button zeigt den laufenden Vorgang
  const running = (kind, key) => rv.busy && rv.pending && rv.pending.kind === kind
    && (rv.pending.id === key || rv.pending.date === key || kind === "all");
  const busyAttr = (kind, key) => (running(kind, key) ? ` aria-busy="true"` : "");
  let html = `<div class="actions">
    <span class="seg" role="group" aria-label="Zeitraum">${Object.entries(PERIODS).map(([k, l]) =>
    `<button class="btn ${k === rv.period ? "active" : ""}" type="button" data-period="${k}" ${off}>${l}</button>`).join("")}</span>
    <button class="btn" type="button" data-review-shift="-1" title="Zurück" aria-label="Zurück" ${off}>‹</button>
    <span class="range">${rangeLabel()}</span>
    <button class="btn" type="button" data-review-shift="1" title="Vor" aria-label="Vor" ${off}>›</button>
    <button class="btn primary" type="button" data-action="approve-all"${busyAttr("all")} ${proposals && !rv.busy && !rv.loading ? "" : "disabled"}>${
      running("all") ? "Übernehme …" : `Alle Vorschläge im Zeitraum übernehmen${proposals ? ` (${proposals})` : ""}`}</button>
    <label class="sound-toggle"><input type="checkbox" id="review-sound" ${soundOn() ? "checked" : ""}> Ton</label>
  </div>`;

  if (rv.result) {
    const c = rv.result.counts;
    const open = rv.result.results.filter((r) => r.status === "skipped" || r.status === "error");
    const cls = c.error ? "bad" : open.length ? "warn" : "ok";
    html += `<div class="notice ${cls}">${c.approved} übernommen, ${c.saved} gespeichert, ${c.skipped} übersprungen, ${c.error} Fehler.
      ${open.length ? `<ul>${open.map((r) => `<li>${esc(r.issue)} · Work Item ${esc(r.id)}: ${esc(r.message)}</li>`).join("")}</ul>` : ""}</div>`;
  }

  if (rv.loading && !d) {
    el.innerHTML = `${html}<p class="muted">Lade aus YouTrack …</p>`;
    return;
  }
  if (!d) { el.innerHTML = html; return; }
  if (!d.projects.length) {
    el.innerHTML = `${html}<div class="notice info">Noch kein YouTrack-Projekt eingerichtet – unter
      <a href="#settings" data-goto="settings">Einstellungen</a> hinzufügen.</div>`;
    return;
  }

  if (d.totals.revenue) {
    html += `<p class="revenue">Umsatz netto im Zeitraum: <strong>${reviewMoney("total", d.totals.revenue)}</strong></p>`;
  }
  html += `<p class="muted">Vorschlag = Work Item, dessen Autor nicht <strong>${esc(d.approved_author)}</strong> ist. Vorschläge zählen erst nach dem
    Übernehmen für Zeitzeilen und Dolibarr. Dauer und Text werden direkt in YouTrack gespeichert.</p>`;
  if (!d.days.length) {
    el.innerHTML = `${html}<div class="table-wrap"><p class="empty">Keine Work Items in diesem Zeitraum.</p></div>`;
    return;
  }

  for (const day of d.days) {
    const n = proposalsOf(day).length;
    html += `<div class="day-head" data-day-head="${esc(day.date)}"><h2>${fmtDate(day.date)}</h2>
      <span class="muted">${day.items.length} Work Item(s), ${n} Vorschlag/Vorschläge</span>
      ${day.revenue ? `<span class="revenue">${reviewMoney(`day:${day.date}`, day.revenue)}</span>` : ""}
      ${n ? `<button class="btn small" type="button" data-approve-day="${esc(day.date)}"${busyAttr("day", day.date)} ${off}>${
        running("day", day.date) ? "Übernehme …" : `Tag übernehmen (${n})`}</button>` : ""}</div>`;
    html += `<div class="table-wrap"><table><thead><tr>
      <th>Ticket</th><th>Ziel</th><th>Arbeitstyp</th><th class="num">Dauer</th><th>Text</th><th>Status</th><th></th>
      </tr></thead><tbody>`;
    for (const i of day.items) {
      const ed = rv.edits[i.id] || {};
      const dirty = isDirty(i);
      const cls = dirty ? "dirty" : i.proposal ? "proposal" : "";
      html += `<tr class="${cls}" data-item="${esc(i.id)}">
        <td>${issueLink(i.url, i.issue)} ${esc(i.issue_summary)}</td>
        <td>${targetCell(i)}</td>
        <td>${i.type ? esc(i.type) : `<span class="tag bad">leer</span>`}</td>
        <td class="num"><input class="dur" type="text" inputmode="numeric" data-edit-hm="${esc(i.id)}"
          value="${esc(ed.hm ?? i.hm)}" aria-label="Dauer h:mm" title="Dauer als h:mm"></td>
        <td class="desc"><textarea class="wi-text" rows="${textRows(ed.text ?? i.text)}" data-edit-text="${esc(i.id)}" aria-label="Text">${esc(ed.text ?? i.text)}</textarea></td>
        <td class="nowrap">${i.proposal ? `<span class="tag info">Vorschlag</span><span class="old muted">von ${esc(i.author || "?")}</span>`
          : `<span class="tag ok">übernommen</span>`}</td>
        <td><div class="row-actions">
          <button class="btn small" type="button" data-save="${esc(i.id)}"${busyAttr("row-save", i.id)} ${dirty && !rv.busy ? "" : "disabled"}>${
            running("row-save", i.id) ? "Speichere …" : "Speichern"}</button>
          ${i.proposal ? `<button class="btn small primary" type="button" data-approve="${esc(i.id)}"${busyAttr("row-approve", i.id)} ${off}>${
            running("row-approve", i.id) ? "Übernehme …" : "Übernehmen"}</button>` : ""}
          <button class="btn small danger" type="button" data-delete="${esc(i.id)}"${busyAttr("row-delete", i.id)} ${off}>${
            running("row-delete", i.id) ? "Lösche …" : "Löschen"}</button>
        </div></td></tr>`;
    }
    html += `</tbody></table></div>`;
    if (day.rows.length) {
      html += `<div class="after"><h3>Zeitzeilen nach dem Übernehmen aller Vorschläge dieses Tages (gerundet)</h3>
        <div class="table-wrap"><table><thead><tr>
        <th>Ziel</th><th>Externe Kennung</th><th class="num">Dauer</th><th class="num">Dezimal</th><th>Beschreibung</th>
        </tr></thead><tbody>
        ${day.rows.map((r) => `<tr><td>${issueLink(r.url, r.target)} ${r.target_kind === "project" ? "<em>Projektebene</em> " : ""}${esc(r.label)}</td>
          <td class="mono">${esc(r.ext_key || "")}</td><td class="num">${esc(r.hm)}</td><td class="num">${esc(r.decimal)}</td>
          <td class="desc">${esc(r.description)}</td></tr>`).join("")}
        </tbody></table></div></div>`;
    }
  }
  el.innerHTML = html;
  restoreAnchor();
}

// Eingaben nur merken und die Zeile markieren – kein Neuzeichnen, sonst ginge der Fokus verloren
function onReviewInput(t) {
  const id = t.dataset.editHm || t.dataset.editText;
  const item = findItem(id);
  if (!item) return;
  const ed = state.review.edits[id] || (state.review.edits[id] = {});
  if (t.dataset.editHm) {
    ed.hm = t.value;
    t.classList.toggle("invalid", parseHm(t.value) === null);
  } else {
    ed.text = t.value;
  }
  const dirty = isDirty(item);
  const tr = t.closest("tr");
  tr.classList.toggle("dirty", dirty);
  tr.classList.toggle("proposal", !dirty && item.proposal);
  const btn = tr.querySelector("[data-save]");
  if (btn) btn.disabled = !dirty || state.review.busy;
}



// ------------------------------------------------------------------ Prüfen: Umsatz zählt hoch

const COUNT_MS = 700;

// Betrag in „Prüfen“: während des Schreibens und Neuladens der zuletzt angezeigte Wert, damit
// das Hochzählen dort beginnt. Der offene Betrag ist immer im Markup, bei 0 versteckt.
function reviewMoney(key, r) {
  const shown = (state.review.countFrom && state.review.countFrom[key]) || r;
  return `<span class="amount" data-amount="${esc(key)}">${esc(fmtEur(shown.cents))}</span> <span class="open"
    data-amount-open="${esc(key)}"${shown.open_cents ? "" : " hidden"}>+ <span class="amount">${esc(fmtEur(shown.open_cents))}</span> offen</span>`;
}

function revenueSnapshot() {
  const d = state.review.data;
  const snap = {};
  if (!d) return snap;
  if (d.totals.revenue) snap.total = { cents: d.totals.revenue.cents, open_cents: d.totals.revenue.open_cents };
  for (const day of d.days) {
    if (day.revenue) snap[`day:${day.date}`] = { cents: day.revenue.cents, open_cents: day.revenue.open_cents };
  }
  return snap;
}

function finishCounting() {
  for (const c of state.review.counting) c.done();
  state.review.counting = [];
}

// Breite während des Zählens festhalten: die breitere von Ziel- und Starttext; danach steht
// wieder der Starttext da
function holdWidth(el, from, to) {
  el.textContent = to;
  const width = el.getBoundingClientRect().width;
  el.textContent = from;
  el.style.minWidth = `${Math.max(width, el.getBoundingClientRect().width)}px`;
}

// Zählt alle geänderten Beträge vom zuletzt angezeigten (from) zum Wert aus den Daten
function countUp(from) {
  const d = state.review.data;
  if (!d) return;
  const now = { total: d.totals.revenue };
  for (const day of d.days) now[`day:${day.date}`] = day.revenue;
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  for (const [key, to] of Object.entries(now)) {
    const old = from[key];
    if (!to || !old || (old.cents === to.cents && old.open_cents === to.open_cents)) continue;
    const el = $(`#tab-review [data-amount="${CSS.escape(key)}"]`);
    const openWrap = $(`#tab-review [data-amount-open="${CSS.escape(key)}"]`);
    if (!el || !openWrap) continue;
    const openEl = openWrap.querySelector(".amount");
    const done = () => {
      el.textContent = to.text; // am Ende exakt der Wert aus den Daten
      openEl.textContent = to.open_text;
      openWrap.hidden = !to.open_cents;
      el.style.minWidth = "";
      openEl.style.minWidth = "";
    };
    if (reduce) { done(); continue; }
    openWrap.hidden = !(old.open_cents || to.open_cents);
    holdWidth(el, fmtEur(old.cents), to.text);
    holdWidth(openEl, fmtEur(old.open_cents), to.open_text);
    let start = null; // Uhr startet mit dem ersten Frame (dessen Zeitstempel kann vor jetzt liegen)
    const entry = { done, frame: 0 };
    const step = (t) => {
      if (start === null) start = t;
      const p = Math.min(1, Math.max(0, (t - start) / COUNT_MS));
      const e = 1 - (1 - p) ** 3; // schnell los, sanft ankommen
      el.textContent = fmtEur(Math.round(old.cents + (to.cents - old.cents) * e));
      openEl.textContent = fmtEur(Math.round(old.open_cents + (to.open_cents - old.open_cents) * e));
      if (p < 1) entry.frame = requestAnimationFrame(step);
      else {
        done();
        state.review.counting = state.review.counting.filter((c) => c !== entry);
      }
    };
    entry.done = () => { cancelAnimationFrame(entry.frame); done(); };
    state.review.counting.push(entry);
    entry.frame = requestAnimationFrame(step);
  }
}

// ------------------------------------------------------------------ Prüfen: Geldscheine und Ka-ching

const SOUND_KEY = "zeitbuch.review.sound";
let audio = null;

function soundOn() {
  try {
    return localStorage.getItem(SOUND_KEY) !== "0";
  } catch {
    return true; // Speicher gesperrt: Standard an
  }
}

function setSound(on) {
  try {
    localStorage.setItem(SOUND_KEY, on ? "1" : "0");
  } catch {
    // nicht speicherbar: gilt nur bis zum Neuladen der Seite
  }
  if (on) prepareSound();
}

// Audio-Kontext im Klick anlegen bzw. fortsetzen (Autoplay-Regeln der Browser)
function prepareSound() {
  if (!soundOn()) return;
  const Ctx = window.AudioContext || window.webkitAudioContext;
  if (!Ctx) return;
  try {
    if (!audio) audio = new Ctx();
    if (audio.state === "suspended") audio.resume();
  } catch {
    audio = null;
  }
}

// Kassen-Ka-ching, im Browser erzeugt: zwei kurze mechanische Klicks (Rauschen), dann eine Glocke
function kaching() {
  if (!audio || !soundOn() || audio.state !== "running") return;
  const t0 = audio.currentTime + 0.02;
  const out = audio.createGain();
  out.gain.value = 0.35;
  out.connect(audio.destination);

  const noise = audio.createBuffer(1, Math.round(audio.sampleRate * 0.05), audio.sampleRate);
  const data = noise.getChannelData(0);
  for (let i = 0; i < data.length; i++) data[i] = Math.random() * 2 - 1;
  for (const [at, freq, vol] of [[0, 2200, 0.9], [0.055, 3200, 0.7]]) {
    const src = audio.createBufferSource();
    src.buffer = noise;
    const band = audio.createBiquadFilter();
    band.type = "bandpass";
    band.frequency.value = freq;
    band.Q.value = 1.2;
    const g = audio.createGain();
    g.gain.setValueAtTime(vol, t0 + at);
    g.gain.exponentialRampToValueAtTime(0.001, t0 + at + 0.045);
    src.connect(band).connect(g).connect(out);
    src.start(t0 + at);
    src.stop(t0 + at + 0.05);
  }

  // Glocke: unharmonische Teiltöne mit unterschiedlich langem Ausklang, zweiter Anschlag leicht versetzt
  const bell = t0 + 0.1;
  for (const [delay, base] of [[0, 2093], [0.07, 2637]]) {
    for (const [ratio, vol, decay] of [[1, 0.32, 0.9], [2.01, 0.14, 0.5], [2.76, 0.1, 0.35], [4.07, 0.05, 0.2]]) {
      const osc = audio.createOscillator();
      osc.type = "sine";
      osc.frequency.value = base * ratio;
      const g = audio.createGain();
      const at = bell + delay;
      g.gain.setValueAtTime(0.0001, at);
      g.gain.exponentialRampToValueAtTime(vol, at + 0.004);
      g.gain.exponentialRampToValueAtTime(0.0001, at + decay);
      osc.connect(g).connect(out);
      osc.start(at);
      osc.stop(at + decay + 0.05);
    }
  }
}

// Position des geklickten Buttons (im Fenster), solange er noch da ist
function originButton(origin) {
  const panel = $("#tab-review");
  if (origin.kind === "row-approve") return panel.querySelector(`[data-approve="${CSS.escape(origin.id)}"]`);
  if (origin.kind === "day") return panel.querySelector(`[data-approve-day="${CSS.escape(origin.date)}"]`);
  if (origin.kind === "all") return panel.querySelector("[data-action=approve-all]");
  return null;
}

function center(el) {
  const r = el.getBoundingClientRect();
  return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
}

function buttonRect(origin) {
  const b = originButton(origin);
  return b ? center(b) : null;
}

// Startpunkt der Scheine: der Button; ist er nach dem Übernehmen weg, die Stelle, an der er stand
// (Zeile und Tag bleiben beim Neuladen an derselben Stelle im Fenster)
function originPoint(origin, from) {
  const panel = $("#tab-review");
  const b = originButton(origin);
  if (b && b.offsetParent) return center(b);
  if (origin.kind === "row-approve") {
    const row = panel.querySelector(`tr[data-item="${CSS.escape(origin.id)}"]`);
    if (row && row.lastElementChild) return center(row.lastElementChild);
  }
  if (origin.kind === "day" && from) {
    const head = panel.querySelector(`[data-day-head="${CSS.escape(origin.date)}"]`);
    if (head) return { x: from.x, y: center(head).y };
  }
  return from;
}

// Nach dem Übernehmen: Steigt der Umsatz im Zeitraum, fliegen Scheine vom Button und es klingelt
function celebrate(before, after, origin, from) {
  if (!before || !after || after.cents <= before.cents) return;
  kaching();
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const at = originPoint(origin, from);
  if (!at) return;
  const count = Math.min(15, Math.max(1, Math.ceil((after.cents - before.cents) / 2500)));
  flyBills(at.x, at.y, count);
  flyAmount(at.x, at.y, after.cents - before.cents);
}

function moneyLayer() {
  let layer = $("#money-layer");
  if (!layer) {
    layer = document.createElement("div");
    layer.id = "money-layer";
    layer.setAttribute("aria-hidden", "true");
    document.body.append(layer);
  }
  return layer;
}

// Der eingenommene Betrag steigt mit auf, langsamer als die Scheine, damit er lesbar bleibt
function flyAmount(x, y, cents) {
  const label = document.createElement("span");
  label.className = "money-gain";
  label.textContent = `+ ${fmtEur(cents)}`;
  moneyLayer().append(label);
  // Ganz im Fenster halten (die Buttons der Zeilen stehen am rechten Rand)
  const half = label.getBoundingClientRect().width / 2 + 8;
  const room = document.documentElement.clientWidth;
  label.style.left = `${Math.min(Math.max(x, half), room - half)}px`;
  label.style.top = `${y}px`;
  const anim = label.animate([
    { transform: "translate(-50%, -50%) scale(.8)", opacity: 0, easing: "ease-out" },
    { transform: "translate(-50%, calc(-50% - 30px)) scale(1)", opacity: 1, offset: 0.12 },
    { transform: "translate(-50%, calc(-50% - 100px)) scale(1)", opacity: 1, offset: 0.65, easing: "ease-in" },
    { transform: "translate(-50%, calc(-50% - 150px)) scale(1)", opacity: 0 },
  ], { duration: 2600, fill: "backwards" }); // ca. 1,4 s voll lesbar, dann langsam weg
  anim.onfinish = () => label.remove();
  anim.oncancel = () => label.remove();
}

function flyBills(x, y, count) {
  const layer = moneyLayer();
  for (let i = 0; i < count; i++) {
    const bill = document.createElement("span");
    bill.className = "bill";
    bill.textContent = "€";
    bill.style.left = `${x}px`;
    bill.style.top = `${y}px`;
    layer.append(bill);
    const spread = (Math.random() - 0.5) * 2; // −1 … 1
    const dx = spread * 130 + (Math.random() - 0.5) * 40;
    const dy = -(160 + Math.random() * 120);
    const rot0 = (Math.random() - 0.5) * 30;
    const rot1 = rot0 + spread * 70 + (Math.random() - 0.5) * 40;
    const anim = bill.animate([
      { transform: `translate(-50%, -50%) rotate(${rot0}deg) scale(.6)`, opacity: 0 },
      { transform: `translate(calc(-50% + ${dx * 0.25}px), calc(-50% + ${dy * 0.25}px)) rotate(${rot0 + (rot1 - rot0) * 0.25}deg) scale(1)`, opacity: 1, offset: 0.2 },
      { transform: `translate(calc(-50% + ${dx * 0.7}px), calc(-50% + ${dy * 0.7}px)) rotate(${rot0 + (rot1 - rot0) * 0.7}deg) scale(.95)`, opacity: 1, offset: 0.6 },
      { transform: `translate(calc(-50% + ${dx}px), calc(-50% + ${dy}px)) rotate(${rot1}deg) scale(.9)`, opacity: 0 },
    ], { duration: 1000 + Math.random() * 400, delay: Math.random() * 250, easing: "cubic-bezier(.2,.7,.4,1)", fill: "backwards" });
    anim.onfinish = () => bill.remove();
    anim.oncancel = () => bill.remove();
  }
}

// ------------------------------------------------------------------ Ticket-Vorschau

const PREVIEW_DELAY = 300;
const previews = new Map(); // Ticket-ID → Promise mit {data} oder {error}, bis zum Neuladen der Seite
const card = { el: null, anchor: null, timer: null };

function previewOf(issue) {
  if (!previews.has(issue)) {
    previews.set(issue, api("GET", `/api/issues/${encodeURIComponent(issue)}/preview`)
      .then((data) => ({ data }))
      .catch((e) => ({ error: e.status === 404 ? "Ticket gibt es in YouTrack nicht (mehr)."
        : `Vorschau nicht ladbar: ${e.message}` })));
  }
  return previews.get(issue);
}

function cardEl() {
  if (!card.el) {
    card.el = document.createElement("div");
    card.el.id = "issue-card";
    card.el.className = "issue-card";
    card.el.setAttribute("role", "tooltip");
    card.el.hidden = true;
    document.body.appendChild(card.el);
  }
  return card.el;
}

function cardHtml(r) {
  if (!r) return `<p class="muted">Lade …</p>`;
  if (r.error) return `<p class="muted">${esc(r.error)}</p>`;
  const d = r.data;
  let html = `<div class="ic-head"><strong>${esc(d.id)}</strong> ${esc(d.summary)}</div>`;
  if (d.path.length) {
    html += `<div class="ic-path">${d.path.map((p) => `${esc(p.id)} ${esc(p.summary)}`).join(" › ")}</div>`;
  }
  html += `<div><span class="tag ${d.resolved ? "ok" : "info"}">${d.resolved ? "erledigt" : "offen"}</span></div>`;
  if (d.fields.length) {
    html += `<dl class="kv">${d.fields.map((f) => `<dt>${esc(f.name)}</dt><dd>${esc(f.value)}</dd>`).join("")}</dl>`;
  }
  if (d.description) html += `<p class="ic-desc">${esc(d.description)}</p>`;
  return html;
}

// Positionieren per CSSOM (erlaubt unter der CSP, anders als style-Attribute im Markup)
function placeCard() {
  const el = card.el;
  if (!el || el.hidden || !card.anchor) return;
  const a = card.anchor.getBoundingClientRect();
  const c = el.getBoundingClientRect();
  const left = Math.max(8, Math.min(a.left, window.innerWidth - c.width - 8));
  let top = a.bottom + 6;
  if (top + c.height > window.innerHeight - 8 && a.top - c.height - 6 > 8) top = a.top - c.height - 6;
  el.style.left = `${Math.round(left)}px`;
  el.style.top = `${Math.round(top)}px`;
}

function showCard(anchor) {
  const issue = anchor.dataset.issue;
  const el = cardEl();
  card.anchor = anchor;
  anchor.setAttribute("aria-describedby", "issue-card");
  el.innerHTML = cardHtml(null);
  el.hidden = false;
  placeCard();
  previewOf(issue).then((r) => {
    if (card.anchor !== anchor || el.hidden) return;
    el.innerHTML = cardHtml(r);
    placeCard();
  });
}

function hideCard() {
  clearTimeout(card.timer);
  card.timer = null;
  if (card.anchor) card.anchor.removeAttribute("aria-describedby");
  card.anchor = null;
  if (card.el) card.el.hidden = true;
}

function scheduleCard(anchor) {
  if (card.anchor === anchor) return;
  hideCard();
  card.timer = setTimeout(() => showCard(anchor), PREVIEW_DELAY);
}

function issueAnchor(target) {
  return target instanceof Element ? target.closest("a[data-issue]") : null;
}

document.addEventListener("mouseover", (ev) => {
  const a = issueAnchor(ev.target);
  if (a) scheduleCard(a);
});
document.addEventListener("mouseout", (ev) => {
  const a = issueAnchor(ev.target);
  if (a && !a.contains(ev.relatedTarget)) hideCard();
});
document.addEventListener("focusin", (ev) => {
  const a = issueAnchor(ev.target);
  if (a) scheduleCard(a);
});
document.addEventListener("focusout", (ev) => {
  if (issueAnchor(ev.target)) hideCard();
});
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && (card.timer || card.anchor)) hideCard();
});
window.addEventListener("scroll", hideCard, true);

// ------------------------------------------------------------------ Aktionen

function findRow(key) {
  return state.data && state.data.rows.find((r) => r.key === key);
}

function recountTransfers() {
  const d = state.data;
  const ext = d.rows.filter((r) => r.external);
  d.totals.open = ext.filter((r) => !r.transfer).length;
  d.totals.changed = ext.filter((r) => r.transfer && r.transfer.state === "changed").length
    + d.removed_transfers.length;
}

async function setTransfer(key, done) {
  const row = findRow(key) || { key };
  try {
    await api("POST", "/api/transfer", { row, done });
    // Lokal nachziehen statt den Monat neu aus YouTrack zu laden
    if (row.date) {
      row.transfer = done ? { state: "ok", old: { hm: row.hm, decimal: row.decimal, ext_key: row.ext_key,
        description: row.description, label: row.label } } : null;
    }
    state.data.removed_transfers = state.data.removed_transfers.filter((r) => r.key !== key || done);
    recountTransfers();
    showError("");
  } catch (e) {
    showError(`Speichern fehlgeschlagen: ${e.message}`);
  }
  render();
}

async function applyPlan() {
  const p = state.plan;
  const c = p.counts;
  const text = `Nach Dolibarr übertragen?\n\n${c.create_tasks} Aufgabe(n) anlegen\n${c.rename_tasks} Aufgabe(n) umbenennen\n`
    + `${c.create} Buchung(en) anlegen\n${c.update} Buchung(en) ändern\n\nEs wird nichts gelöscht.`;
  if (!window.confirm(text)) return;
  state.planBusy = true;
  render();
  try {
    const r = await api("POST", "/api/dolibarr/apply", { month: state.month, fingerprint: p.fingerprint });
    state.applyResult = r.done;
    state.plan = r.plan;
    showError("");
  } catch (e) {
    if (e.status === 409 && e.data && e.data.plan) state.plan = e.data.plan;
    state.applyResult = null;
    showError(e.message);
  } finally {
    state.planBusy = false;
  }
  render();
}

async function saveMapping(short, dolibarrId) {
  try {
    const r = await api("POST", "/api/settings/projects", { short_name: short, dolibarr_project_id: dolibarrId || null });
    state.settings.projects = r.projects;
    state.plan = null;
    showError("");
    await loadMonth();
  } catch (e) {
    showError(`Speichern fehlgeschlagen: ${e.message}`);
  }
  render();
}

async function saveRate(short, value) {
  try {
    const r = await api("POST", "/api/settings/rate", { short_name: short, hourly_rate: value });
    state.settings.rates = r.rates;
    state.review.data = null;
    showError("");
    await loadMonth();
  } catch (e) {
    showError(`Stundensatz nicht gespeichert: ${e.message}`);
  }
  render();
}

async function removeMapping(short) {
  if (!window.confirm(`${short} entfernen? Zeiten aus diesem Projekt werden dann nicht mehr ausgewertet.`)) return;
  try {
    const r = await api("DELETE", `/api/settings/projects/${encodeURIComponent(short)}`, {});
    state.settings.projects = r.projects;
    state.plan = null;
    await loadMonth();
  } catch (e) {
    showError(`Entfernen fehlgeschlagen: ${e.message}`);
  }
  render();
}

async function runCheck() {
  state.check = null;
  render();
  try {
    state.check = await api("POST", "/api/check", {});
    if (state.info) state.info.check = state.check;
    renderConfigBanner(state.check);
  } catch (e) {
    showError(`Verbindungstest fehlgeschlagen: ${e.message}`);
  }
  render();
}

function setTab(tab) {
  if (!TABS.includes(tab)) tab = "overview";
  state.tab = tab;
  if (location.hash !== `#${tab}`) history.replaceState(null, "", `#${tab}`);
  if (tab === "settings" && !state.settings) loadSettings();
  if (tab === "review" && !state.review.data && !state.review.loading) loadReview();
  render();
}

function setMonth(month) {
  if (!/^\d{4}-\d{2}$/.test(month)) return;
  if (!discardEdits()) { $("#month").value = state.month; return; }
  state.month = month;
  state.review.date = defaultReviewDate();
  state.review.data = null;
  if (state.tab === "review") loadReview();
  $("#month").value = month;
  state.applyResult = null;
  loadMonth();
}

document.addEventListener("click", (ev) => {
  const t = ev.target.closest("button, a[data-goto]");
  if (!t) return;
  if (t.dataset.tab) return setTab(t.dataset.tab);
  if (t.dataset.goto) { ev.preventDefault(); return setTab(t.dataset.goto); }
  if (t.dataset.copy !== undefined) return copyText(t.dataset.copy, t);
  if (t.dataset.confirm) return setTransfer(t.dataset.confirm, true);
  if (t.dataset.unmark) return setTransfer(t.dataset.unmark, false);
  if (t.dataset.remove) return removeMapping(t.dataset.remove);
  if (t.dataset.period) return setPeriod(t.dataset.period);
  if (t.dataset.reviewShift) return shiftReview(Number(t.dataset.reviewShift));
  if ((t.dataset.save || t.dataset.approve || t.dataset.approveDay || t.dataset.period || t.dataset.reviewShift
    || t.dataset.delete || t.dataset.action === "approve-all") && state.review.busy) return;
  if (t.dataset.delete) { const i = findItem(t.dataset.delete); return i && deleteReviewItem(i); }
  if (t.dataset.save) { const i = findItem(t.dataset.save); return i && saveReview([i], false, null, { kind: "row-save", id: i.id }); }
  if (t.dataset.approve) { const i = findItem(t.dataset.approve); return i && saveReview([i], true, null, { kind: "row-approve", id: i.id }); }
  if (t.dataset.approveDay) return approveDay(t.dataset.approveDay);
  switch (t.dataset.action) {
    case "preview": state.applyResult = null; return loadPlan();
    case "apply": return applyPlan();
    case "check": return runCheck();
    case "approve-all": return approveAll();
    case "add-project": {
      const sel = $("#add-project");
      if (sel && sel.value) saveMapping(sel.value, null);
      return;
    }
    default:
  }
  if (t.id === "month-prev") return setMonth(shiftMonth(state.month, -1));
  if (t.id === "month-next") return setMonth(shiftMonth(state.month, 1));
  if (t.id === "reload") {
    state.plan = null;
    if (state.tab === "review") { if (!discardEdits()) return; loadReview(); }
    return loadMonth();
  }
});

document.addEventListener("change", (ev) => {
  const t = ev.target;
  if (t.dataset.transfer) return setTransfer(t.dataset.transfer, t.checked);
  if (t.dataset.map) return saveMapping(t.dataset.map, t.value);
  if (t.dataset.rate) return saveRate(t.dataset.rate, t.value);
  if (t.id === "filter-day") { state.filterDay = t.value; return render(); }
  if (t.id === "filter-project") { state.filterProject = t.value; return render(); }
  if (t.id === "filter-open") { state.onlyOpen = t.checked; return render(); }
  if (t.id === "month" && t.value) return setMonth(t.value);
  if (t.id === "review-sound") return setSound(t.checked);
});

document.addEventListener("input", (ev) => {
  const t = ev.target;
  if (t.dataset.editHm || t.dataset.editText) onReviewInput(t);
});

window.addEventListener("hashchange", () => setTab(location.hash.slice(1)));

state.month = currentMonth();
$("#month").value = state.month;
setTab(location.hash.slice(1) || "overview");
loadInfo();
loadMonth();
