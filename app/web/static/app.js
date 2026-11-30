/* БИОСБОРКА — интерфейс радара. Без сборки и зависимостей: hash-роутинг + fetch к /api/v1/radar.
   UX: минимум текста — числа, бейджи и полосы; пояснения в подсказках (?); всё кликабельно;
   подробности раскрываются по запросу (progressive disclosure). */
"use strict";

const API = "/api/v1/radar";
const view = document.getElementById("view");
const snapSel = document.getElementById("snapshot");
const state = { snapshots: [], snap: null, release: null, method: null, seen: new Set() };

// ---------- движение: transform/opacity, ease-out cubic-bezier(.23,1,.32,1), 300 мс;
// частые действия (фильтры, ползунки) — без анимации; reduced-motion — без анимации ----------
const EASE = "cubic-bezier(0.23, 1, 0.32, 1)";
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
const canAnimate = () => !reduceMotion.matches && typeof Element.prototype.animate === "function";
function enter(el, delay = 0, dy = 8) {
  if (!canAnimate() || !el) return;
  el.animate([{ opacity: 0, transform: `translateY(${dy}px)` }, { opacity: 1, transform: "none" }],
    { duration: 300, delay, easing: EASE, fill: "backwards" });
}
function stagger(nodes, step = 40, max = 10) {
  [...nodes].forEach((el, i) => enter(el, Math.min(i, max) * step));
}
function growBars(root) {
  if (!canAnimate()) return;
  root.querySelectorAll(".bar .fill").forEach((el, i) =>
    el.animate([{ transform: "scaleX(0)" }, { transform: "scaleX(1)" }],
      { duration: 500, delay: 120 + Math.min(i, 10) * 40, easing: EASE, fill: "backwards" }));
}
function countUp(root) {
  if (!canAnimate()) return;
  root.querySelectorAll("[data-count]").forEach((el) => {
    const parts = el.dataset.count.split("/").map(Number);
    if (parts.some(Number.isNaN)) return;
    const t0 = performance.now(), dur = 600;
    const tick = (t) => {
      const k = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - k, 3);
      el.textContent = parts.map((v) => nf(Math.round(v * e))).join(" / ");
      if (k < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  });
}
function moveTabIndicator() {
  const tabs = document.getElementById("tabs");
  let ind = tabs.querySelector(".tab-ind");
  if (!ind) { ind = document.createElement("span"); ind.className = "tab-ind"; tabs.appendChild(ind); }
  const a = tabs.querySelector("a.active");
  if (!a) { ind.style.width = "0"; return; }
  ind.style.width = a.offsetWidth + "px";
  ind.style.transform = `translateX(${a.offsetLeft}px)`;
}
window.addEventListener("resize", moveTabIndicator);
const skeleton = () => `<div class="loading" aria-busy="true" aria-label="Загрузка"><div class="sk h"></div>
  <div class="sk row"><div></div><div></div><div></div><div></div></div><div class="sk"></div><div class="sk" style="width:80%"></div></div>`;

// ---------- утилиты ----------
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const nf = (v, d = 0) => (v === null || v === undefined || Number.isNaN(v)) ? "—"
  : Number(v).toLocaleString("ru-RU", { maximumFractionDigits: d, minimumFractionDigits: 0 });
const pct = (v, d = 0) => (v === null || v === undefined) ? "—" : nf(v * 100, d) + "%";
const mrub = (v) => (v === null || v === undefined) ? "—" : nf(v, 1) + " млн ₽";
const rub = (v) => (v === null || v === undefined) ? "—" : nf(v, 0) + " ₽";
const hint = (text) => `<span class="hint" tabindex="0" role="note" data-tip="${esc(text)}" aria-label="${esc(text)}">?</span>`;
const phaseShort = (p) => (p || "").replace("Registration", "Рег.").replace("Phase 1 (early)", "Ф0").replace(/Phase /g, "Ф");
const shortDate = (s) => (s || "").slice(0, 10).split("-").reverse().join(".");
const debounce = (fn, ms = 160) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

async function api(path, opts = {}) {
  const res = await fetch(API + path, {
    headers: { "Content-Type": "application/json" }, ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = { detail: text }; }
  if (!res.ok) {
    const d = data && data.detail;
    throw new Error(typeof d === "string" ? d : JSON.stringify(d || res.statusText));
  }
  return data;
}

const ROUTES = ["разработка", "лицензирование", "производство", "наблюдать", "снизить приоритет"];
// внутри системы маршрут хранится глаголом из кейса, на экране показываем существительным
const ROUTE_LABEL = { "наблюдать": "наблюдение", "снизить приоритет": "снижение приоритета" };
const routeName = (a) => ROUTE_LABEL[a] || a;
const ROUTE_ACC = { "разработка": "разработку", "наблюдать": "наблюдение", "снизить приоритет": "снижение приоритета" };
const MODALITY = { small_molecule: "малая молекула", antibody: "антитело", peptide: "пептид", cell_gene: "клеточная или генная терапия",
  biologic_other: "биопрепарат", other: "другой тип", unknown: "тип не определён" };
const modalityName = (m) => MODALITY[m] || m;
function actionBadge(a) {
  const cls = a && a.startsWith("снизить") ? "b-снизить" : "b-" + a;
  return `<span class="badge ${esc(cls)}">${esc(routeName(a))}</span>`;
}
function queueBadge(q) {
  if (!q || !q.action) return "";
  const key = { "Стоп маршрута": "q-stop", "Углубить разбор": "q-deepen", "Уточнить решающий факт": "q-clarify", "Проверить ограничение": "q-check" }[q.action] || "q";
  return `<span class="badge q ${key}" data-tip="Что мы советуем сделать эксперту дальше">${esc(q.action)}</span>`;
}
function intervalBar(q, legend = false) {
  if (!q || q.s_min === null || q.s_min === undefined) return "";
  const left = Math.max(0, q.s_min), width = Math.max(0.8, q.s_max - q.s_min);
  const tip = `Оценка от ${nf(q.s_min, 0)} до ${nf(q.s_max, 0)} из 100. Данными подтверждено ${nf(q.coverage_pct)}% оценки. Отметки на полосе обозначают пороги 40 и 65.`;
  return `<div class="bar" role="img" aria-label="${esc(tip)}" data-tip="${esc(tip)}">
      <div class="fill" style="left:${left}%;width:${width}%"></div>
      <div class="thr" style="left:40%"></div><div class="thr" style="left:65%"></div></div>
    ${legend ? `<div class="bar-legend"><span>0</span><span>${nf(q.s_min, 0)}–${nf(q.s_max, 0)}</span><span>100</span></div>` : ""}`;
}
function setActiveTab(name) {
  document.querySelectorAll("#tabs a").forEach((a) => a.classList.toggle("active", a.dataset.tab === name));
  moveTabIndicator();
}
function errorBox(e) { return `<div class="err">${esc(e.message || e)}</div>`; }
const go = (hash) => { location.hash = hash; };
function clickRows(root) {
  root.querySelectorAll("[data-href]").forEach((el) => {
    el.addEventListener("click", (e) => { if (!e.target.closest("a, button, summary")) go(el.dataset.href); });
    el.addEventListener("keydown", (e) => { if (e.key === "Enter") go(el.dataset.href); });
  });
}
const fold = (title, body, open = false, extra = "") =>
  `<details class="fold" ${open ? "open" : ""}><summary><span>${title}</span>${extra}</summary><div class="fold-body">${body}</div></details>`;
const count = (n) => `<span class="count">${n}</span>`;

// ---------- загрузка ----------
async function loadSnapshots(selectId) {
  state.snapshots = await api("/snapshots");
  const saved = selectId || localStorage.getItem("snap");
  const ids = state.snapshots.map((s) => s.id);
  state.snap = ids.includes(saved) ? saved : ids[ids.length - 1] || null;
  snapSel.innerHTML = state.snapshots.map((s) =>
    `<option value="${esc(s.id)}" ${s.id === state.snap ? "selected" : ""}>${esc(s.label)}</option>`).join("");
  state.release = null;
}
snapSel.addEventListener("change", () => {
  state.snap = snapSel.value; localStorage.setItem("snap", state.snap); state.release = null; route();
});
async function release() {
  if (!state.release || state.release.id !== state.snap) state.release = await api(`/snapshots/${state.snap}?limit=100`);
  return state.release;
}

// ---------- Выпуск ----------
async function viewRelease() {
  const r = await release();
  const src = r.sources || {};
  const ct = r.events_by_country || {};
  const srcDots = Object.entries(src).filter(([, v]) => v && typeof v === "object")
    .map(([k, v]) => `<span class="dot ${v.error ? "dot-err" : "dot-ok"}" title="${esc(k)}: ${esc(v.error || "ок")}"></span>${esc(k)}`).join(" ");
  const ch = r.changes;
  const nameOf = (id) => (r.ranking.find((x) => x.id === id) || r.release.find((x) => x.id === id) || { name: id }).name;
  const changes = ch ? `
    <div class="pill-row small">${ch.new_in_release.map((id) => `<a class="chip chip-new" href="#/dossier/${encodeURIComponent(id)}">+ ${esc(nameOf(id))}</a>`).join("")}
      ${ch.dropped_from_release.map((id) => `<span class="chip chip-out">− ${esc(id)}</span>`).join("")}</div>
    <div class="list">${ch.candidates.slice(0, 8).map((x) => `<div class="li" data-href="#/dossier/${encodeURIComponent(x.candidate)}" tabindex="0"
        data-tip="${esc(causeTip(x))}">
        <b>${esc(x.name)}</b><span class="${x.delta > 0 ? "delta-up" : x.delta < 0 ? "delta-down" : "muted"}">${x.delta === null ? "новый" : (x.delta > 0 ? "▲ " : "▼ ") + nf(Math.abs(x.delta), 1)}</span>
        ${x.action_before && x.action_before !== x.action_after ? `<span class="small muted">${esc(routeName(x.action_before))} →</span>` : ""}${actionBadge(x.action_after)}</div>`).join("")}</div>` : `<p class="muted small">Нет предыдущего среза</p>`;
  view.innerHTML = `
    <div class="page-head"><h1>Выпуск</h1><span class="muted small">с ${shortDate(r.period.from)} по ${shortDate(r.period.to)} · ${srcDots}</span></div>
    <div class="kpis">
      <div class="kpi"><b data-count="${src.ctgov ? src.ctgov.records : ""}">${nf(src.ctgov && src.ctgov.records)}</b><span>записей</span></div>
      <div class="kpi"><b data-count="${r.counts.events}">${nf(r.counts.events)}</b><span>событий</span></div>
      <div class="kpi"><b data-count="${r.counts.novel_candidates}">${nf(r.counts.novel_candidates)}</b><span>новых молекул</span></div>
      <div class="kpi"><b data-count="${ct.US || 0}/${ct.JP || 0}/${ct.CN || 0}">${nf(ct.US)} / ${nf(ct.JP)} / ${nf(ct.CN)}</b><span>US / JP / CN</span></div>
    </div>
    <h2>Топ-5 ${hint("Мы отобрали пять новых молекул с самым высоким приоритетом. Нажмите на карточку, чтобы открыть досье.")}</h2>
    <div class="grid g5">${r.release.map((c, i) => candidateCard(c, i + 1)).join("") || "<p class='muted'>Нет новых молекул</p>"}</div>
    <div class="grid g2 mt">
      <section><h2>Отслеживаем ${hint("За этими молекулами мы следим отдельно. BMS-986365 мы рассматриваем как кандидата для компании. MariTide может потеснить препарат «Листата» из портфеля компании.")}</h2>
        <div class="grid g2">${Object.values(r.watchlist || {}).map((c) => candidateCard(c)).join("") || "<p class='muted'>—</p>"}</div></section>
      <section><h2>Изменения ${hint(ch ? `Мы сравнили этот срез со срезом «${ch.previous_label}». Наведите курсор на строку, чтобы увидеть событие, которое изменило оценку.` : "Предыдущего среза для сравнения нет.")}</h2>${changes}</section>
    </div>`;
  clickRows(view);
}
const causeTip = (x) => x.caused_by.length ? "Оценку изменило событие " + shortDate(x.caused_by[0].event_date) + ": " + x.caused_by[0].title
  : "Новых событий не было. Оценка изменилась после уточнения данных.";
function candidateCard(c, rank) {
  return `<div class="card cand-card" data-route="${esc(c.action)}" data-href="#/dossier/${encodeURIComponent(c.id)}" tabindex="0"
      data-tip="${esc(c.main_reason)}">
    <div class="title"><span class="name">${rank ? `<span class="rank">${rank}</span>` : ""}${esc(c.name)}</span><span class="prio" title="Приоритет маршрута">${nf(c.priority, 0)}</span></div>
    <div class="pill-row">${actionBadge(c.action)}<span class="chip" title="${esc(c.max_phase)}">${esc(phaseShort(c.max_phase))}</span><span class="chip">${esc((c.countries || []).join("·"))}</span></div>
    ${intervalBar(c.queue)}
  </div>`;
}

// ---------- Кандидаты ----------
async function viewCandidates(params) {
  const q = new URLSearchParams(params);
  const data = await api(`/snapshots/${state.snap}/candidates?limit=100&${q.toString()}`);
  const link = (k, v) => { const p = new URLSearchParams(q); if (p.get(k) === v || !v) p.delete(k); else p.set(k, v); return "#/candidates?" + p.toString(); };
  const seg = (k, vals, labels) => `<div class="seg">${vals.map((v, i) => `<a href="${link(k, v)}" class="${q.get(k) === v ? "on" : ""}">${esc(labels ? labels[i] : v)}</a>`).join("")}</div>`;
  view.innerHTML = `
    <div class="page-head"><h1>Кандидаты</h1><span class="muted small">${nf(data.total)}</span></div>
    <div class="toolbar">
      <form id="cf" class="search"><input name="q" type="search" value="${esc(q.get("q") || "")}" placeholder="Поиск: код, МНН, спонсор" aria-label="Поиск"></form>
      ${seg("action", ROUTES, ["разработка", "лицензирование", "производство", "наблюдение", "снижение"])}
      ${seg("country", ["US", "JP", "CN"])}
    </div>
    <div class="table-wrap"><table><thead><tr><th>Молекула</th><th>Фаза</th><th>Маршрут</th><th style="width:28%">Шкала 0–100</th><th class="num">Приоритет</th></tr></thead><tbody>
    ${data.items.map((c) => `<tr class="click" data-href="#/dossier/${encodeURIComponent(c.id)}" tabindex="0" data-tip="${esc(modalityName(c.modality))}">
      <td><b>${esc(c.name)}</b> <span class="muted small">${esc(c.countries.join("·"))}</span></td><td>${esc(phaseShort(c.max_phase))}</td>
      <td>${actionBadge(c.action)}</td><td>${intervalBar(c.queue)}</td><td class="num"><b>${nf(c.priority, 0)}</b></td></tr>`).join("")}
    </tbody></table></div>`;
  document.getElementById("cf").addEventListener("submit", (e) => {
    e.preventDefault();
    const p = new URLSearchParams(q); const v = new FormData(e.target).get("q");
    if (v) p.set("q", v); else p.delete("q");
    go("#/candidates?" + p.toString());
  });
  clickRows(view);
}

// ---------- События ----------
const TYPE_SHORT = { trial_registered: "Протокол", enrollment_started: "Набор", results_posted: "Результаты", primary_completion: "Первичная точка", trial_stopped: "Остановка", approval: "Одобрение", new_indication: "Новое показание", submission: "Подача", rejection: "Отказ" };
async function viewEvents(params) {
  const q = new URLSearchParams(params);
  const data = await api(`/snapshots/${state.snap}/events?limit=300&${q.toString()}`);
  const link = (k, v) => { const p = new URLSearchParams(q); if (p.get(k) === v) p.delete(k); else p.set(k, v); return "#/events?" + p.toString(); };
  view.innerHTML = `
    <div class="page-head"><h1>События</h1><span class="muted small">${nf(data.total)} ${hint("Для каждого события мы храним три даты: когда оно произошло, когда о нём сообщили и когда мы его загрузили. Наведите курсор на дату, чтобы увидеть все три.")}</span></div>
    <div class="toolbar">
      <form id="ef" class="search"><input name="q" type="search" value="${esc(q.get("q") || "")}" placeholder="Препарат или название" aria-label="Поиск"></form>
      <div class="seg">${Object.keys(TYPE_SHORT).filter((k) => k in data.types).map((k) => `<a href="${link("type", k)}" class="${q.get("type") === k ? "on" : ""}">${esc(TYPE_SHORT[k])}</a>`).join("")}</div>
      <div class="seg">${["US", "JP", "CN"].map((c) => `<a href="${link("country", c)}" class="${q.get("country") === c ? "on" : ""}">${c}</a>`).join("")}</div>
    </div>
    <div class="table-wrap"><table><thead><tr><th>Дата</th><th>Событие</th><th>Тип</th><th>Страны</th></tr></thead><tbody>
    ${data.items.map((e) => `<tr>
      <td class="dates" data-tip="Событие ${esc(shortDate(e.event_date) || "нет даты")}. Сообщение ${esc(shortDate(e.source.published_at) || "нет даты")}. Загрузка ${esc(shortDate(e.source.fetched_at))}.">${shortDate(e.event_date)}</td>
      <td><a href="${esc(e.source.url)}" target="_blank" rel="noopener" title="${esc(e.source.record_id + " · " + (e.sponsor || ""))}">${esc(e.title)}</a>
        ${(e.candidate_ids || []).slice(0, 3).map((id) => `<a class="chip" href="#/dossier/${encodeURIComponent(id)}">${esc(id)}</a>`).join("")}</td>
      <td><span class="chip" title="${esc((data.types[e.type] || e.type) + (e.details && e.details.why_stopped ? " — " + e.details.why_stopped : ""))}">${esc(TYPE_SHORT[e.type] || e.type)}${e.stop_reason ? " · " + esc(e.stop_reason) : ""}</span></td>
      <td>${esc(e.countries.join("·"))}</td></tr>`).join("")}
    </tbody></table></div>`;
  document.getElementById("ef").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const p = new URLSearchParams(q); const v = new FormData(ev.target).get("q");
    if (v) p.set("q", v); else p.delete("q");
    go("#/events?" + p.toString());
  });
}

// ---------- Досье ----------
function domainBars(contribs) {
  return `<div class="domains">${Object.values(contribs).map((v) => `
      <div class="dom" data-tip="${esc(v.why || "Данных по этому направлению пока нет.")}"><span>${esc(v.label)}</span>
        <div class="mini"><div style="left:${v.from / v.weight * 100}%;width:${Math.max(2, (v.to - v.from) / v.weight * 100)}%" class="${v.lo === null ? "unknown" : ""}"></div></div>
        <b>${v.lo === null ? "?" : nf(v.lo, 1) + (v.hi !== v.lo ? "–" + nf(v.hi, 1) : "")}</b></div>`).join("")}</div>`;
}
async function viewDossier(cid) {
  const d = await api(`/snapshots/${state.snap}/candidates/${encodeURIComponent(cid)}/dossier`);
  const c = d.candidate, s = d.sections, h = s.product_hypothesis, sc = d.scale;
  const ctx = d.rf_context || {};
  const trials = s.drug_and_regimen.trials.map((t) => `<tr><td><a href="${esc(t.url)}" target="_blank" rel="noopener">${esc(t.nct_id)}</a></td><td>${esc(t.phase)}</td><td class="small">${esc(t.status)}</td><td class="num">${nf(t.enrollment)}</td><td class="small" title="${esc(t.title)}">${esc(t.title.slice(0, 80))}${t.title.length > 80 ? "…" : ""}</td></tr>`).join("");
  const evidence = s.clinical_evidence.map((f) => `<li><a href="${esc(f.url)}" target="_blank" rel="noopener">${esc(f.text)}</a> <span class="dates" title="событие / публикация / загрузка: ${esc(f.event_date || "—")} / ${esc(f.published_at || "—")} / ${esc((f.fetched_at || "").slice(0, 10))}">${shortDate(f.event_date)}</span></li>`).join("");
  const team = d.team_dossier;
  const teamItems = team ? (team.steps || []).length + (team.rows || []).length : 0;
  const teamHtml = team ? fold("Досье команды", `<div class="steps">${(team.steps || []).map((st) => `<div class="step" title="${esc(st.source)}"><b>${esc(st.step)}</b><p>${esc(st.established)}</p></div>`).join("")}
      ${(team.rows || []).map((r) => `<div class="step" title="${esc(r.check)}"><b>${esc(r.question)}</b><p>${esc(r.data)}</p><p class="muted">${esc(r.implication)}</p></div>`).join("")}</div>`, false, count(teamItems)) : "";
  const comp = s.comparators;
  const compHtml = comp ? fold(`Конкуренты · ${esc(comp.states.join(", "))}`, `<div class="table-wrap"><table><thead><tr><th>КИ</th><th class="num">N</th><th>Схема</th><th>Прогрессирование</th></tr></thead><tbody>
    ${comp.trials.map((t) => `<tr title="${esc("OS: " + t.os + "\nБезопасность: " + t.safety)}"><td><b>${esc(t.name)}</b> <span class="muted small">${esc(t.phase)}</span></td><td class="num">${nf(t.n)}</td>
      <td class="small">${esc(t.experimental)} <span class="muted">vs ${esc(t.control)}</span></td><td class="small">${esc(t.progression_result.slice(0, 70))}</td></tr>`).join("")}</tbody></table></div>`, false, count(comp.trials.length)) : "";
  const dm = s.rf_demand_monthly;
  const demandHtml = dm ? demandYears(dm) + `<p><a href="#/calc">Открыть расчёт →</a></p>` : `<p class="muted">Нет параметров РФ</p>`;
  view.innerHTML = `
    <a class="back" href="#/release">← Выпуск</a>
    <div class="page-head"><h1 title="${esc(c.aliases.join(", "))}">${esc(c.name)}</h1>
      <div class="pill-row">${actionBadge(h.action)}${queueBadge(sc)}<span class="chip">${esc(phaseShort(c.max_phase))}</span><span class="chip">${esc(modalityName(c.modality))}</span><span class="chip">${esc(c.countries.join("·"))}</span>
      ${d.watchlist ? `<span class="chip">отслеживаем</span>` : ""}<button class="ghost sm" id="md" title="Скачать досье в Markdown">.md</button></div></div>
    <div class="grid g2">
      <div class="card story">
        <div class="story-head">Мы советуем ${actionBadge(h.action)}</div>
        <p class="story-main">${esc(h.main_reason)}</p>
        <div class="story-row"><span>Главный риск</span><p>${esc(h.main_risk)}</p></div>
        <div class="story-row"><span>Когда вернёмся к решению</span><p>${esc(h.revision_trigger)}</p></div>
        ${h.auto_action ? `<div class="story-row"><span>Оценка радара</span><p>Автоматическая оценка предлагала ${esc(ROUTE_ACC[h.auto_action] || h.auto_action)}. Мы изменили совет после ручного разбора.</p></div>` : ""}
        ${h.stop_factors.length ? `<div class="story-row stop"><span>Ограничение</span><p>${esc(h.stop_factors.join(". "))}.</p></div>` : ""}
        ${ctx.team_action ? fold("Заметки аналитика из рабочей книги", `<p class="small">${esc(ctx.team_action)}</p>`) : ""}
      </div>
      <div class="card"><div class="score-head"><span class="big">${nf(h.priority, 0)}</span><span class="muted small">приоритет ${hint("Приоритет показывает, насколько срочно стоит заняться молекулой. Полоса ниже показывает оценку от 0 до 100 по шести направлениям. Наведите курсор на направление, чтобы узнать основание.")}</span></div>
        ${intervalBar(sc, true)}${sc ? domainBars(sc.contributions) : ""}</div>
    </div>
    ${moleculeCard(d.molecule)}
    <div class="folds">
      ${fold("Когорта", `<p>${esc(s.cohort || "— пробел")}</p>${ctx.cohort_source ? `<p class="muted small">${esc(ctx.cohort_source)}</p>` : ""}`)}
      ${fold("Препарат и схема", `<div class="table-wrap"><table><tbody>${trials || "<tr><td class='muted'>—</td></tr>"}</tbody></table></div><p class="small"><b>Компаратор РФ:</b> ${esc(s.drug_and_regimen.comparator_rf || "—")}</p>`, false, count(s.drug_and_regimen.trials.length))}
      ${fold("Доказательства", `<ul class="ev">${evidence}</ul>`, false, count(s.clinical_evidence.length))}
      ${fold("Потребность РФ", demandHtml, !!dm)}
      ${fold("Права и патенты", `<p>${esc(h.rights_and_patents || "Не проверены")}</p>${ctx.patents_source ? `<p class="muted small">${esc(ctx.patents_source)}</p>` : ""}`)}
      ${compHtml}${teamHtml}
      ${fold("Пробелы", `<ul class="gap-list">${d.gaps.map((g) => `<li>${esc(g)}</li>`).join("") || "<li>Нет</li>"}</ul>`, false, count(d.gaps.length))}
      ${d.merge_evidence.length ? fold("Склейка", `<ul class="small">${d.merge_evidence.map((m) => `<li>${esc(m.a)} ↔ ${esc(m.b)} <span class="muted">${esc(m.why)}</span></li>`).join("")}</ul>`, false, count(d.merge_evidence.length)) : ""}
    </div>`;
  document.getElementById("md").addEventListener("click", async () => {
    const r = await api(`/snapshots/${state.snap}/candidates/${encodeURIComponent(cid)}/dossier?format=md`);
    const blob = new Blob([r.markdown], { type: "text/markdown;charset=utf-8" });
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `dossier_${cid}.md`; a.click();
  });
}
// Что мы узнали о молекуле из открытых баз: ChEMBL, Europe PMC, FDA Orange Book.
const ROMAN = { 1: "I", 2: "II", 3: "III", 4: "IV" };
const cap = (t) => t ? t[0].toUpperCase() + t.slice(1) : t;
function moleculeCard(m) {
  if (!m) return "";
  const ch = m.chembl, comp = m.competitors, pubs = m.publications, ob = m.orange_book;
  const rows = [];
  if (ch) {
    const world = ch.first_approval ? `Молекула одобрена в ${ch.first_approval} году.`
      : ch.max_phase ? `Самая поздняя стадия в мире: ${ROMAN[Math.floor(ch.max_phase)] || ch.max_phase} фаза.` : "";
    rows.push(["Тип и стадия", `${esc(cap(modalityName(ch.modality || "unknown")))}. ${world} <a href="${esc(ch.url)}" target="_blank" rel="noopener">ChEMBL</a>`]);
  }
  const mech = (m.mechanisms || [])[0];
  if (mech && mech.moa) {
    rows.push(["Механизм", `${esc(mech.moa)}.${mech.from_text ? ` <span class="muted small">Мы определили механизм по ${mech.basis === "описание исследования" ? "описанию исследования" : "основе международного названия"}.</span>` : ""}`]);
  }
  if ((m.indications || []).length) {
    rows.push(["Показания", m.indications.slice(0, 4).map((x) => `<span class="chip">${esc(x.name)}</span>`).join("")]);
  }
  if (comp) {
    const lead = comp.n_late ? `С тем же механизмом мы нашли ${comp.n_late} препаратов на поздних стадиях, из них ${comp.n_approved} уже одобрены.`
      : "Препаратов поздних стадий с тем же механизмом мы не нашли.";
    rows.push(["Конкуренты", `${lead}<div class="pill-row mt-s">${comp.top.slice(0, 6).map((x) => `<span class="chip ${x.phase >= 4 ? "chip-new" : ""}" data-tip="${x.phase >= 4 ? "Одобрен" + (x.approved ? " в " + x.approved + " году" : "") : (ROMAN[Math.floor(x.phase)] || "ранняя") + " фаза"}">${esc((x.name || x.id).toLowerCase())}</span>`).join("")}</div>`]);
  }
  if (pubs && pubs.query) {
    rows.push(["Публикации", pubs.count
      ? `Мы нашли ${nf(pubs.count)} публикаций. <a href="${esc(pubs.search_url)}" target="_blank" rel="noopener">Все в Europe PMC</a>
         <ul class="pubs">${pubs.items.map((p) => `<li><a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.title)}</a> <span class="dates">${esc(shortDate(String(p.date || "")))}</span></li>`).join("")}</ul>`
      : "Публикаций о молекуле мы пока не нашли."]);
  }
  const rp = m.rospatent;
  if (rp) {
    const ruea = rp.hits.filter((h) => h.office === "RU" || h.office === "EA");
    rows.push(["Патенты РФ и ЕАПВ", ruea.length
      ? `Мы нашли ${rp.n_ru_ea} документов, из них выданных патентов ${rp.n_granted}.
         <ul class="pubs">${ruea.slice(0, 3).map((h) => `<li><a href="${esc(h.url)}" target="_blank" rel="noopener">${esc(h.title || h.id)}</a> <span class="dates">${esc(h.office)} ${esc(h.kind)} · ${esc(shortDate(h.published))}</span></li>`).join("")}</ul>`
      : "В базе Роспатента патентов с этим названием мы не нашли."]);
  }
  if (ob) {
    rows.push(["Патенты США", `Действуют до ${esc(shortDate(ob.last_expiry))}, всего ${ob.n_patents}${ob.substance_patent ? ", есть патент на само вещество" : ""}. <a href="https://www.accessdata.fda.gov/scripts/cder/ob/" target="_blank" rel="noopener">FDA Orange Book</a>`]);
  }
  if (!rows.length) rows.push(["Итог", "В открытых базах мы пока ничего не нашли об этой молекуле."]);
  return `<div class="card molecule"><div class="story-head">Что мы узнали о молекуле ${hint("Мы собрали эти данные автоматически из открытых баз ChEMBL, Europe PMC, FDA Orange Book и поисковой платформы Роспатента. Российский реестр ГРЛС из нашей сети недоступен, регистрацию в России мы проверяем вручную.")}</div>
    ${rows.map(([k, v]) => `<div class="story-row"><span>${k}</span><div>${v}</div></div>`).join("")}</div>`;
}
function demandYears(dm) {
  return `<div class="table-wrap"><table><thead><tr><th>Год</th><th class="num">Старты</th><th class="num">Пац.-мес.</th><th class="num">Упаковки</th><th class="num">Оборот, ₽</th><th class="num" title="1 пациенто-месяц = 1 условная единица">Усл. оборот, ₽</th></tr></thead><tbody>
    ${dm.years.map((y, i) => { const cv = (dm.conventional || [])[i] || {}; return `<tr><td>${y.year}</td><td class="num">${nf(y.new, 1)}</td><td class="num">${nf(y.patient_months, 1)}</td><td class="num">${nf(y.packs, 0)}</td><td class="num">${nf(y.revenue_rub)}</td><td class="num">${nf(cv.revenue_rub)}</td></tr>`; }).join("")}
  </tbody></table></div>${dm.missing.length ? `<p class="note">Нет вводов: ${esc(dm.missing.join(", "))}</p>` : ""}`;
}

// ---------- Расчёт РФ ----------
// Компоновка: панель управления (ползунки) → вывод (цвет = знак вклада) → график → детали по запросу.
// Кнопок «пересчитать» нет: любое изменение пересчитывается само (debounce 160 мс).

// Мини-график столбцами (dataviz: один ряд — без легенды, тонкие столбцы со скруглением 4px у
// данных, приглушённые оси, подсказка при наведении на каждый столбец).
function barChart(items, { height = 150, unit = "", fmt = (v) => nf(v, 0), every = 1 } = {}) {
  const max = Math.max(1e-9, ...items.map((d) => d.value || 0));
  const w = 100 / items.length;
  return `<div class="chart" style="height:${height}px">
    <div class="chart-max">${esc(fmt(max))}${unit ? " " + esc(unit) : ""}</div>
    <div class="chart-plot">${items.map((d, i) => `<div class="col" style="width:${w}%" data-tip="${esc(d.tip || `${d.label}: ${fmt(d.value)} ${unit}`)}">
        <div class="colbar ${d.muted ? "muted" : ""}" style="height:${Math.max(d.value > 0 ? 2 : 0, (d.value || 0) / max * 100)}%"></div></div>`).join("")}</div>
    <div class="chart-x">${items.map((d, i) => `<span style="width:${w}%">${i % every === 0 ? esc(d.label) : ""}</span>`).join("")}</div>
  </div>`;
}
const tipEl = (() => { const t = document.createElement("div"); t.className = "tip"; t.hidden = true; document.body.appendChild(t); return t; })();
// Подсказки: та же карточка при наведении мыши и при фокусе с клавиатуры.
const showTip = (e) => {
  const el = e.target.closest && e.target.closest("[data-tip]");
  if (!el || !el.dataset.tip) { tipEl.hidden = true; return; }
  tipEl.textContent = el.dataset.tip; tipEl.hidden = false;
  const r = el.getBoundingClientRect();
  tipEl.style.left = Math.min(window.innerWidth - tipEl.offsetWidth - 8, Math.max(8, r.left + r.width / 2 - tipEl.offsetWidth / 2)) + "px";
  const above = r.top - tipEl.offsetHeight - 10;
  tipEl.classList.toggle("below", above < 8);
  tipEl.style.top = (above < 8 ? r.bottom + 10 : above) + "px";
  tipEl.style.setProperty("--ax", Math.max(12, Math.min(tipEl.offsetWidth - 12, r.left + r.width / 2 - parseFloat(tipEl.style.left))) + "px");
};
document.addEventListener("mouseover", showTip);
document.addEventListener("focusin", showTip);
document.addEventListener("focusout", () => { tipEl.hidden = true; });
window.addEventListener("scroll", () => { tipEl.hidden = true; }, { passive: true });

const SLIDERS = [
  ["net_price_rub", "Цена за условную упаковку", 40000, 140000, 1000, (v) => rub(v)],
  ["uptake_share", "Доля назначений", 0.02, 0.4, 0.01, (v) => pct(v)],
  ["launch_year", "Год запуска", 2026, 2033, 1, (v) => String(v)],
];
const DEAL_MORE = [
  ["annual_new_entries", "Новые входы, чел./год"], ["access_share", "Доступ, доля"], ["months_on_therapy", "Курс, мес."],
  ["royalty_share", "Роялти, доля"], ["variable_cost_rub", "Перем. затраты, ₽"], ["upfront_mrub", "Аванс, млн ₽"],
  ["preparation_mrub", "Подготовка, млн ₽"], ["fixed_cost_mrub_per_year", "Пост. расходы, млн ₽/год"], ["discount_rate", "Ставка дисконта"],
];
const DEMAND_SLIDERS = [
  ["annual_new_entries", "IN01 · Новые входы в линию, чел./год", 200, 6000, 50, (v) => nf(v)],
  ["access_share", "IN02 · Доступ к оплате", 0.05, 1, 0.05, (v) => pct(v)],
  ["uptake_share", "IN03 · Доля назначений", 0.01, 0.5, 0.01, (v) => pct(v)],
  ["months_on_therapy", "IN04 · Месяцев терапии", 1, 24, 1, (v) => v + " мес."],
  ["launch_month", "IN06 · Месяц запуска", 1, 12, 1, (v) => MONTHS[v - 1]],
];
const MONTHS = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];
const DEMAND_FORM = [
  ["launch_year", "IN05 · Год запуска"], ["mg_per_dose", "IN07 · мг на приём"], ["doses_per_day", "IN08 · Приёмов в сутки"],
  ["mg_per_unit", "IN09 · мг в единице"], ["units_per_pack", "IN10 · Единиц в упаковке"], ["net_price_per_pack", "IN11 · Цена упаковки, ₽"],
  ["conventional_price_per_patient_month", "Цена пациенто-месяца (v0.5), ₽"], ["horizon_years", "Горизонт, лет"],
];
const DEMAND_DEFAULTS = { annual_new_entries: 2000, access_share: 0.5, uptake_share: 0.15, months_on_therapy: 6, launch_year: 2028, launch_month: 1, mg_per_dose: 300, doses_per_day: 2, mg_per_unit: 100, units_per_pack: 60, net_price_per_pack: "", conventional_price_per_patient_month: 90000, horizon_years: 3 };
const sliderHtml = ([k, l, mn, mx, st], val) => `<label class="slider"><span>${esc(l)}</span><b id="v_${k}"></b>
  <input type="range" name="${k}" min="${mn}" max="${mx}" step="${st}" value="${val}" aria-label="${esc(l)}"></label>`;

async function viewCalc(params) {
  const tab = (params && params.tab) || "deal";
  const [teamData, meth, rel] = await Promise.all([api("/team"), state.method ? state.method : api("/methodology"), release()]);
  state.method = meth;
  const bms = (rel.watchlist || {})["bms-986365"];
  const tabs = [["deal", "Сделка"], ["demand", "Спрос"], ["pe", "Фармакоэкономика"]];
  view.innerHTML = `
    <div class="page-head"><h1>Расчёт РФ</h1>
      <span class="chip">BMS-986365 · рак простаты после гормональной терапии</span>${hint("Мы считаем на учебных допущениях из финансовой модели команды. Реальные российские данные о пациентах мы получим у врача. Все числа пересчитываются сами при любом изменении.")}
      <div class="seg big tabs-calc">${tabs.map(([k, l]) => `<a href="#/calc?tab=${k}" class="${tab === k ? "on" : ""}">${l}</a>`).join("")}</div></div>
    <div id="calcbody"></div>`;
  const body = document.getElementById("calcbody");
  if (tab === "deal") renderDeal(body, meth, bms);
  else if (tab === "demand") renderDemand(body, teamData);
  else renderPharmaco(body);
}

// порог потока — целые пациенты вверх (как в книге команды), рубли — без копеек, млн — 2 знака
const fmtChange = (c, v) => c.unit === "чел." ? nf(Math.ceil(v - 1e-9)) : nf(v, c.unit === "₽" ? 0 : 2);
function renderDeal(body, meth, bms) {
  let scen = "base";
  const sc0 = meth.license_scenarios.base;
  body.innerHTML = `
    <div class="card controls" id="sliders">
      <div class="controls-head"><div class="seg" id="scen"><a data-s="low">Низкий</a><a data-s="base" class="on">Базовый</a><a data-s="high">Высокий</a></div>
        <a class="link-btn" id="reset" role="button" tabindex="0">↺ Сбросить</a></div>
      <div class="slider-grid">${SLIDERS.map((s) => sliderHtml(s, sc0[s[0]])).join("")}</div>
      ${fold("Остальные допущения сделки", `<form class="form tight" id="more">${DEAL_MORE.map(([k, l]) => `<label>${esc(l)}<input name="${k}" type="number" step="any" placeholder="${sc0[k]}"></label>`).join("")}</form>`)}
    </div>
    <div id="lres" class="mt"></div>`;
  const sliders = [...body.querySelectorAll("#sliders input[type=range]")];
  const showVals = () => SLIDERS.forEach(([k, , , , , f]) => { document.getElementById("v_" + k).textContent = f(Number(body.querySelector(`[name=${k}]`).value)); });
  const run = async () => {
    showVals();
    const sc = meth.license_scenarios[scen];
    const ov = {};
    sliders.forEach((s) => { if (Number(s.value) !== sc[s.name]) ov[s.name] = Number(s.value); });
    body.querySelectorAll("#more input").forEach((i) => { if (i.value !== "") ov[i.name] = Number(i.value); });
    const box = document.getElementById("lres");
    try {
      const r = bms
        ? await api(`/snapshots/${state.snap}/candidates/${encodeURIComponent(bms.id)}/recalc`, { method: "POST", body: { scenario: scen, overrides: ov } })
        : { before: null, after: { deal: await api("/deal", { method: "POST", body: { scenario: scen, overrides: ov } }), scale: null }, changes: [], explanation: [] };
      const a = r.after.deal;
      if (!a.ok) { box.innerHTML = errorBox({ message: (a.errors || []).join("; ") }); return; }
      const pos = a.contribution_after_upfront_mrub > 0;
      const b = r.before && r.before.deal;
      const delta = b ? a.contribution_after_upfront_mrub - b.contribution_after_upfront_mrub : 0;
      box.innerHTML = `
        <div class="result-grid">
          <div class="card verdict ${pos ? "ok" : "bad"}" id="verdict">
            <span class="small muted">Вклад после аванса ${hint("Столько компания заработает после всех расходов и аванса правообладателю, если запуск пройдёт успешно. Суммы приведены к дате оценки.")}</span>
            <span class="huge">${nf(a.contribution_after_upfront_mrub, 2)} <small>млн ₽</small></span>
            ${b && Math.abs(delta) > 0.005 ? `<span class="small ${delta > 0 ? "delta-up" : "delta-down"}">${delta > 0 ? "▲" : "▼"} ${nf(Math.abs(delta), 2)} млн ₽ к сценарию</span>` : `<span class="small muted">как в сценарии</span>`}
            <b class="next">${pos ? "✓" : "!"} ${esc(a.next_step)}</b>
          </div>
          <div class="kpi"><b>${nf(a.threshold_flow_ceil)}</b><span>порог новых пациентов в год ${hint("Столько новых пациентов в год нужно, чтобы сделка окупилась. Эту цифру мы проверим у врача.")}</span></div>
          <div class="kpi"><b>${rub(a.breakeven_price_rub)}</b><span>безубыточная цена</span></div>
          <div class="kpi"><b>${nf(a.launch_year_revenue_mrub, 1)} млн ₽</b><span>выручка в ${a.params.launch_year} г.</span></div>
        </div>
        <div class="grid g2 mt">
          <div class="card"><h3>Выручка по годам</h3>${barChart(a.rows.map((x) => ({ label: String(x.year).slice(2), value: x.revenue_mrub, muted: x.units === 0, tip: `${x.year}: ${nf(x.revenue_mrub, 1)} млн ₽ · ${nf(x.units, 0)} усл. уп.` })), { unit: "млн ₽", fmt: (v) => nf(v, 0) })}</div>
          <div class="card"><h3>Что изменилось</h3>
            ${r.changes && r.changes.length ? `<div class="cmp">${r.changes.map((c) => `<span>${esc(c.metric)}</span><span class="muted">${fmtChange(c, c.before)}</span><span>→</span><b>${fmtChange(c, c.after)}</b><span class="muted small">${esc(c.unit)}</span>`).join("")}</div>`
              : `<p class="muted small">Сдвиньте любой ползунок, и здесь появится сравнение со сценарием.</p>`}
            ${r.after.scale ? `<div class="pill-row mt">${queueBadge(r.after.scale)}<span class="small muted">очередь экспертизы</span></div>${intervalBar(r.after.scale, true)}` : ""}
          </div>
        </div>`;
    } catch (e) { box.innerHTML = errorBox(e); }
  };
  const runSoon = debounce(run);
  sliders.forEach((s) => s.addEventListener("input", () => { showVals(); runSoon(); }));
  body.querySelectorAll("#more input").forEach((i) => i.addEventListener("input", runSoon));
  const setScen = (name) => {
    scen = name;
    body.querySelectorAll("#scen a").forEach((x) => x.classList.toggle("on", x.dataset.s === name));
    const sc = meth.license_scenarios[scen];
    sliders.forEach((s) => { s.value = sc[s.name]; });
    body.querySelectorAll("#more input").forEach((i) => { i.value = ""; i.placeholder = sc[i.name]; });
    run();
  };
  body.querySelectorAll("#scen a").forEach((a) => a.addEventListener("click", () => setScen(a.dataset.s)));
  const reset = document.getElementById("reset");
  reset.addEventListener("click", () => setScen(scen));
  reset.addEventListener("keydown", (e) => { if (e.key === "Enter") setScen(scen); });
  run();
}

function renderDemand(body, teamData) {
  const inputs = Object.fromEntries((teamData.demand_inputs_bms || []).map((r) => [r.code, r]));
  body.innerHTML = `
    <div class="card controls" id="dform">
      <div class="slider-grid">${DEMAND_SLIDERS.map((s) => sliderHtml(s, DEMAND_DEFAULTS[s[0]])).join("")}</div>
      ${fold("Форма выпуска, упаковка, цена", `<div class="form tight">${DEMAND_FORM.map(([k, l]) => { const code = l.split(" ·")[0]; return `<label title="${esc(inputs[code] ? inputs[code].basis : "")}">${esc(l)}<input name="${k}" type="number" step="any" value="${DEMAND_DEFAULTS[k]}"></label>`; }).join("")}</div>`)}
    </div>
    <div id="dres" class="mt"></div>`;
  const form = document.getElementById("dform");
  const showVals = () => DEMAND_SLIDERS.forEach(([k, , , , , f]) => { document.getElementById("v_" + k).textContent = f(Number(form.querySelector(`[name=${k}]`).value)); });
  const run = async () => {
    showVals();
    const inp = {};
    form.querySelectorAll("input").forEach((i) => { inp[i.name] = i.value === "" ? null : Number(i.value); });
    for (const k of ["months_on_therapy", "launch_year", "launch_month", "horizon_years"]) if (inp[k] !== null) inp[k] = Math.round(inp[k]);
    const box = document.getElementById("dres");
    try {
      const r = await api("/demand", { method: "POST", body: { inputs: inp } });
      const y0 = r.years[0] || {};
      const conv = ((r.conventional || [])[0] || {}).revenue_rub;
      const ready = Object.entries(r.readiness).map(([k, v]) => `<span class="chip ${v ? "chip-new" : "chip-out"}">${v ? "✓" : "✗"} ${esc({ duration: "длительность", regimen: "режим", unit: "единица", pack: "фасовка", price: "цена", starts: "старты" }[k])}</span>`).join("");
      box.innerHTML = `
        <div class="kpis">
          <div class="kpi"><b>${nf(r.monthly_starts, 1)}</b><span>стартов в месяц</span></div>
          <div class="kpi"><b>${nf(y0.patient_months, 1)}</b><span>пациенто-месяцев в ${y0.year || ""}</span></div>
          <div class="kpi"><b>${nf(y0.packs, 0)}</b><span>упаковок в ${y0.year || ""}</span></div>
          <div class="kpi"><b>${conv === undefined ? "—" : nf(conv / 1e6, 1) + " млн ₽"}</b><span>условный оборот ${hint("Мы считаем месяц лечения одного пациента одной условной упаковкой. Цены реальной упаковки пока нет, поэтому оборот условный.")}</span></div>
        </div>
        <div class="card mt"><div class="section-title"><h3>Пациенты на терапии по месяцам</h3><div class="pill-row small">${ready}</div></div>
          ${barChart(r.months.map((m) => ({ label: m.month === 1 ? String(m.year) : "", value: m.on_therapy || 0, tip: `${m.label}: на терапии ${nf(m.on_therapy, 1)} (новые ${nf(m.new, 1)}, продолжают ${nf(m.continuing, 1)})${m.packs !== null ? " · упаковок " + nf(m.packs, 1) : ""}` })), { height: 170, fmt: (v) => nf(v, 0) })}
          ${r.missing.length ? `<p class="note">Нам не хватает вводов ${esc(r.missing.join(", "))}, поэтому расчёт остановлен на этом шаге.</p>` : ""}</div>
        <div class="folds">${fold("Таблица по годам", demandYears(r))}</div>`;
    } catch (e) { box.innerHTML = errorBox(e); }
  };
  const runSoon = debounce(run, 160);
  form.addEventListener("input", (e) => { if (e.target.type === "range") showVals(); runSoon(); });
  run();
}

function renderPharmaco(box) {
  const blocks = [
    { kind: "funnel", title: "Воронка пациентов", sub: "кейс 2", fields: [["base", "Группа", 10000], ["s1", "Пригодный тест", 0.7], ["s2", "Нужный вариант", 0.12], ["s3", "Критерии", 0.6], ["s4", "Начали", 0.8]],
      build: (v) => ({ base: v.base, steps: [{ label: "тест", share: v.s1 }, { label: "вариант", share: v.s2 }, { label: "критерии", share: v.s3 }, { label: "старт", share: v.s4 }] }),
      show: (r) => `<span class="big">${nf(r[r.length - 1].n, 0)}</span><span class="muted small">стартов</span>${barChart(r.map((x, i) => ({ label: ["группа", "тест", "вариант", "критер.", "старт"][i], value: x.n })), { height: 90 })}` },
    { kind: "icer", title: "ICER", sub: "кейс 3", fields: [["cost_ref", "Затраты A, ₽", 1200000], ["effect_ref", "Годы жизни A", 2], ["cost_new", "Затраты Б, ₽", 1800000], ["effect_new", "Годы жизни Б", 2.5]],
      build: (v) => v, show: (r) => `<span class="big">${rub(r.icer)}</span><span class="muted small">за дополнительный год жизни</span><div class="cmp small mt"><span>CER A</span><b>${rub(r.cer_ref)}</b><span>CER Б</span><b>${rub(r.cer_new)}</b></div><span class="chip">${esc(r.position)}</span>` },
    { kind: "qaly", title: "QALY", sub: "на пациента", fields: [["pf_years", "Лет без прогрессирования", 1.5], ["pp_years", "Лет после", 1], ["u_pf", "Utility без прогр.", 0.8], ["u_pp", "Utility после", 0.6]],
      build: (v) => v, show: (r) => `<span class="big">${nf(r.qaly, 2)}</span><span class="muted small">QALY</span>` },
    { kind: "cycles", title: "Пациенто-циклы", sub: "кейс 4", fields: [["starts", "Начали", 100], ["c2", "Доля на 2-м цикле", 0.8], ["c3", "Доля на 3-м цикле", 0.6]],
      build: (v) => ({ starts: v.starts, continuation: [1, v.c2, v.c3] }), show: (r) => `<span class="big">${nf(r.patient_cycles, 0)}</span><span class="muted small">циклов = упаковок при 1 уп./цикл</span>` },
    { kind: "budget", title: "Влияние на бюджет", sub: "за год", fields: [["eligible", "Подходящие пациенты", 1000], ["switch_share", "Доля замещения", 0.2], ["extra_cost_per_patient", "Доп. затраты на пациента, ₽", 300000]],
      build: (v) => v, show: (r) => `<span class="big">${nf(r.extra_budget_rub / 1e6, 1)} млн ₽</span><span class="muted small">${nf(r.patients_on_new)} пациентов на новой схеме</span>` },
    { kind: "cagr", title: "CAGR", sub: "кейс 1", fields: [["n_start", "N в начале", 58847], ["n_end", "N в конце", 59405], ["years", "Лет", 1]],
      build: (v) => v, show: (r) => `<span class="big">${r.cagr === null ? "—" : pct(r.cagr, 1)}</span><span class="muted small">в год ${hint("Мы взяли два разных показателя за 2023 и 2024 годы. Пример показывает механику расчёта и тренд не описывает.")}</span>` },
  ];
  box.innerHTML = `<p class="muted small">Здесь мы собрали формулы из материалов организаторов. Откройте «Вводы», чтобы изменить числа. Результат пересчитается сам.</p>
    <div class="grid g3">${blocks.map((b, i) => `<form class="card pe" data-i="${i}"><div class="section-title"><h3>${esc(b.title)}</h3><span class="chip">${esc(b.sub)}</span></div><div class="res"></div>
    ${fold("Вводы", `<div class="form tight">${b.fields.map(([k, l, v]) => `<label>${esc(l)}<input name="${k}" type="number" step="any" value="${v}"></label>`).join("")}</div>`)}</form>`).join("")}</div>`;
  box.querySelectorAll("form").forEach((f) => {
    const b = blocks[Number(f.dataset.i)];
    const calc = async () => {
      const v = Object.fromEntries([...new FormData(f)].map(([k, x]) => [k, Number(x)]));
      try { f.querySelector(".res").innerHTML = b.show(await api("/pharmacoecon", { method: "POST", body: { kind: b.kind, args: b.build(v) } })); }
      catch (e) { f.querySelector(".res").innerHTML = errorBox(e); }
    };
    f.addEventListener("input", debounce(calc, 200));
    f.addEventListener("submit", (e) => e.preventDefault());
    calc();
  });
}

// ---------- Шкала ----------
// Оценка домена — клик по 0–4; «?» = нет данных. Режим «коридор»: первый клик — от, второй — до.
async function viewScale() {
  const meth = state.method || (state.method = await api("/methodology"));
  const doms = Object.keys(meth.weights);
  const profiles = [
    ["Средний", [2, 2, 2, 2, 2, 2]], ["Сильная клиника", [4, 1, 2, 1, 2, 2]], ["Нет экономики", [2, 2, 2, null, 2, 2]],
    ["Нет прав", [4, 4, 4, 4, 0, 4]], ["BMS-986365", [[1, 2], null, null, null, null, null]], ["Максимум", [4, 4, 4, 4, 4, 4]],
  ];
  const val = Object.fromEntries(doms.map((d) => [d, [2, 2]]));
  let corridor = false;
  const pending = {};
  view.innerHTML = `
    <div class="page-head"><h1>Шкала 0–100</h1>${hint("Каждое направление мы оцениваем от 0 до 4. Чем больше вес направления, тем сильнее оно влияет на итог. Знак вопроса означает, что данных нет. Ноль по клинике, правам или производству останавливает рекомендацию.")}</div>
    <div class="toolbar"><span class="small muted">Пример:</span><div class="seg" id="prof">${profiles.map((p, i) => `<a data-p="${i}">${esc(p[0])}</a>`).join("")}</div>
      <div class="seg" id="mode"><a data-m="point" class="on">Точная оценка</a><a data-m="corr">Коридор</a></div></div>
    <div class="grid g2">
      <div class="card" id="domains-input">${doms.map((d) => `<div class="score-row" data-d="${d}"><span>${esc(meth.labels[d])}<span class="w">${meth.weights[d]}</span></span>
        <div class="pick">${["?", 0, 1, 2, 3, 4].map((v) => `<button type="button" data-v="${v}">${v}</button>`).join("")}</div></div>`).join("")}</div>
      <div id="sres"></div>
    </div>`;
  const paint = () => doms.forEach((d) => {
    const [lo, hi] = val[d] || [null, null];
    view.querySelectorAll(`.score-row[data-d="${d}"] button`).forEach((b) => {
      const v = b.dataset.v;
      const on = v === "?" ? lo === null : lo !== null && Number(v) >= lo && Number(v) <= hi;
      b.classList.toggle("on", on);
      b.classList.toggle("edge", pending[d] !== undefined && Number(v) === pending[d]);
    });
  });
  const calc = async () => {
    paint();
    const scores = Object.fromEntries(doms.map((d) => [d, val[d][0] === null ? null : { lo: val[d][0], hi: val[d][1] }]));
    const box = document.getElementById("sres");
    try {
      const r = await api("/scale", { method: "POST", body: { scores, weights: meth.weights } });
      box.innerHTML = `<div class="card"><div class="score-head"><span class="huge">${nf(r.s_min, 1)}${r.s_max !== r.s_min ? "–" + nf(r.s_max, 1) : ""}</span>${queueBadge(r)}</div>
        ${intervalBar(r, true)}<p class="small muted">Покрытие данными ${nf(r.coverage_pct)}% · допуск «${esc(r.admission)}»</p>${domainBars(r.contributions)}
        ${r.stops.length ? `<p class="err">Стоп маршрута: ${esc(r.stops.join(", "))}</p>` : ""}</div>`;
    } catch (err) { box.innerHTML = errorBox(err); }
  };
  view.querySelectorAll(".score-row").forEach((row) => row.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => {
    const d = row.dataset.d, v = b.dataset.v;
    view.querySelectorAll("#prof a").forEach((x) => x.classList.remove("on"));
    if (v === "?") { val[d] = [null, null]; delete pending[d]; }
    else if (!corridor) { val[d] = [Number(v), Number(v)]; }
    else if (pending[d] === undefined) { pending[d] = Number(v); val[d] = [Number(v), Number(v)]; }
    else { const a = pending[d], c = Number(v); val[d] = [Math.min(a, c), Math.max(a, c)]; delete pending[d]; }
    calc();
  })));
  view.querySelectorAll("#mode a").forEach((a) => a.addEventListener("click", () => {
    corridor = a.dataset.m === "corr";
    view.querySelectorAll("#mode a").forEach((x) => x.classList.toggle("on", x === a));
    Object.keys(pending).forEach((k) => delete pending[k]); paint();
  }));
  view.querySelectorAll("#prof a").forEach((b) => b.addEventListener("click", () => {
    view.querySelectorAll("#prof a").forEach((x) => x.classList.toggle("on", x === b));
    profiles[Number(b.dataset.p)][1].forEach((v, i) => { val[doms[i]] = v === null ? [null, null] : Array.isArray(v) ? [...v] : [v, v]; });
    calc();
  }));
  calc();
}

// ---------- Справочник ----------
async function viewReference(params) {
  const ref = await api("/case/reference");
  const q = new URLSearchParams(params);
  const st = q.get("state") || "";
  const trials = ref.trials.filter((t) => !st || t.disease_state.toLowerCase().includes(st.toLowerCase()));
  const rf = (name) => (ref.rf_2024.find((x) => x.indicator.startsWith(name)) || {}).value;
  view.innerHTML = `
    <div class="page-head"><h1>Справочник РПЖ</h1>${hint("Этот справочник дали организаторы кейса. Мы используем его, чтобы сравнивать кандидатов с известными схемами лечения рака простаты.")}</div>
    <div class="kpis">
      <div class="kpi"><b>${nf(rf("Пациенты с впервые"))}</b><span>новых C61 на учёте, 2024</span></div>
      <div class="kpi"><b>${nf(rf("На учете на конец"))}</b><span>на учёте к концу года</span></div>
      <div class="kpi"><b>${nf(rf("Стадия IV"), 1)}%</b><span>IV стадия при выявлении</span></div>
      <div class="kpi"><b>${nf(ref.trials.length)}</b><span>ключевых КИ</span></div>
    </div>
    <div class="seg">${["mHSPC", "mCRPC", "нмКРРПЖ", "рецидив"].map((x) => `<a href="#/reference${x === st ? "" : "?state=" + encodeURIComponent(x)}" class="${x === st ? "on" : ""}">${x}</a>`).join("")}</div>
    <div class="table-wrap mt"><table><thead><tr><th>КИ</th><th>Состояние</th><th class="num">N</th><th>Схема vs контроль</th><th>Прогрессирование</th></tr></thead><tbody>
    ${trials.map((t) => `<tr title="${esc("OS: " + t.os + "\nОграничения: " + t.context)}"><td><b>${esc(t.name)}</b> <span class="muted small">${esc(t.phase)}</span>
        ${t.sources.slice(0, 2).map((u, i) => `<a class="small" href="${esc(u)}" target="_blank" rel="noopener">[${i + 1}]</a>`).join(" ")}</td>
      <td class="small">${esc(t.disease_state)}</td><td class="num">${nf(t.n)}</td><td class="small">${esc(t.experimental)} <span class="muted">vs ${esc(t.control)}</span></td>
      <td class="small">${esc(t.progression_result.slice(0, 60))}</td></tr>`).join("")}
    </tbody></table></div>
    <div class="folds mt">
      ${fold("Регистрация в РФ", `<div class="table-wrap"><table><tbody>${ref.rf_registration.map((x) => `<tr title="${esc(x.check_level)}"><td><b>${esc(x.inn)}</b></td><td class="small">${esc(x.product)}</td><td class="small">${esc(x.indication)}</td></tr>`).join("")}</tbody></table></div>`, false, count(ref.rf_registration.length))}
      ${fold("Онкостатистика РФ 2024", `<ul>${ref.rf_2024.map((x) => `<li>${esc(x.indicator)}: <b>${nf(x.value, 1)}</b> ${esc(x.unit)}</li>`).join("")}</ul><p class="note">Число 59 405 считает пациентов, число 65 200 считает опухоли. Четвёртая стадия не всегда означает отдалённые метастазы.</p>`)}
      ${fold("Критерии ответа", `<ul class="small">${ref.criteria.map((c) => `<li><b>${esc(c.code)}</b> ${esc(c.name)} — ${esc(c.definition)}</li>`).join("")}</ul>`)}
    </div>`;
}

// ---------- Новый срез ----------
async function viewRun() {
  const today = new Date().toISOString().slice(0, 10);
  const runs = await api("/runs");
  const presets = [["7 дней", 7], ["30 дней", 30], ["90 дней", 90]];
  view.innerHTML = `
    <div class="page-head"><h1>Новый срез</h1>${hint("Выберите период, и радар заново соберёт данные из открытых реестров США, Японии и Китая. Повторный запуск за тот же период даст тот же результат.")}</div>
    <form class="card" id="rf">
      <div class="seg" id="pre">${presets.map(([l, d]) => `<a data-d="${d}">${l}</a>`).join("")}</div>
      <div class="form mt">
        <label>С<input type="date" name="date_from" required value="2026-11-01"></label>
        <label>По<input type="date" name="date_to" required value="${today}" max="${today}"></label>
        <label>Сравнить с<select name="previous"><option value="">—</option>${state.snapshots.map((s) => `<option value="${esc(s.id)}">${esc(s.label)}</option>`).join("")}</select></label>
      </div>
      ${fold("Ещё", `<div class="form"><label>Название<input name="label" placeholder="Срез эксперта"></label><label>Лимит страниц<input type="number" name="max_pages" min="1" max="200"></label></div>`)}
      <button id="rbtn">Построить</button>
    </form>
    <div id="rlog" class="mt"></div>
    ${runs.length ? `<div class="list mt">${runs.map(runRow).join("")}</div>` : ""}`;
  const f = document.getElementById("rf");
  document.querySelectorAll("#pre a").forEach((a) => a.addEventListener("click", () => {
    const d = new Date(); d.setDate(d.getDate() - Number(a.dataset.d));
    f.elements.date_from.value = d.toISOString().slice(0, 10); f.elements.date_to.value = today;
    document.querySelectorAll("#pre a").forEach((x) => x.classList.toggle("on", x === a));
  }));
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const body = { date_from: fd.get("date_from"), date_to: fd.get("date_to"), label: fd.get("label") || null, previous: fd.get("previous") || null, max_pages: fd.get("max_pages") ? Number(fd.get("max_pages")) : null };
    const box = document.getElementById("rlog");
    try {
      document.getElementById("rbtn").disabled = true;
      let job = await api("/runs", { method: "POST", body });
      while (job.status === "running") {
        box.innerHTML = `<div class="progress"><div></div></div><div class="log">${esc(job.log.slice(-4).join("\n") || "запуск…")}</div>`;
        await new Promise((r) => setTimeout(r, 2000));
        job = await api("/runs/" + job.id);
      }
      if (job.status === "done") {
        await loadSnapshots(job.snapshot); localStorage.setItem("snap", job.snapshot);
        box.innerHTML = `<div class="ok-note">Готово · <a href="#/release">открыть выпуск →</a></div>`;
      } else box.innerHTML = `<div class="err">${esc(job.error)}</div>`;
    } catch (err) { box.innerHTML = errorBox(err); }
    finally { const b = document.getElementById("rbtn"); if (b) b.disabled = false; }
  });
}
const runRow = (j) => `<div class="li small"><b>${shortDate(j.request.date_from)} — ${shortDate(j.request.date_to)}</b><span class="chip ${j.status === "done" ? "chip-new" : j.status === "error" ? "chip-out" : ""}">${esc(j.status)}</span><span class="muted">${esc(j.started_at.slice(11, 16))}</span></div>`;

// ---------- Методология и качество ----------
async function viewMethod() {
  const [team, quality] = await Promise.all([api("/team"), fetch("/static/quality.json").then((r) => r.ok ? r.json() : null).catch(() => null)]);
  const steps = [
    ["Сбор", "Мы читаем открытые реестры. Это база клинических исследований США с центрами в США, Японии и Китае и база одобрений FDA. Японский и китайский национальные реестры запрещают автоматическую выгрузку, поэтому их события мы вносим вручную с цитатой источника."],
    ["События", "Из каждой записи реестра мы извлекаем события: регистрацию исследования, начало набора, результаты, остановку и одобрение. Для каждого события мы храним три даты: когда оно произошло, когда о нём сообщили и когда мы его загрузили."],
    ["Склейка", "Одна молекула часто живёт под несколькими кодами и названиями. Мы связываем их по синонимам из реестров и по словарю с китайскими и японскими названиями. Уже одобренные в США вещества и сочетания известных препаратов мы отсеиваем."],
    ["Совет", "Для каждой молекулы мы проверяем ограничения и оцениваем клинику, конкурентов, потребность в России, права и возможности площадки. По итогу мы советуем разработку, лицензирование, производство, наблюдение или снижение приоритета."],
    ["Оценка", "Мы считаем оценку от 0 до 100 по шести направлениям. Если данных нет, мы показываем диапазон возможных значений и не подставляем ноль."],
    ["Досье", "Для отобранных молекул мы собираем досье: пациентов, схему лечения, доказательства, расчёт для России и пробелы в данных. Расчёт по месяцам доходит до упаковок и выручки."],
    ["Сравнение", "Каждый новый срез мы сравниваем с предыдущим. Так видно, какие молекулы появились, у каких изменился совет и какое событие на это повлияло."],
  ];
  const acc = team.acceptance || [];
  view.innerHTML = `
    <div class="page-head"><h1>Как устроен радар</h1></div>
    <div class="kpis">
      <div class="kpi"><b>${quality ? `${nf(quality.passed)} из ${nf(quality.total)}` : "—"}</b><span>автотестов пройдено</span></div>
      <div class="kpi"><b>0</b><span>нейросетей в расчётах ${hint("Радар работает по правилам и формулам. Нейросети и видеокарта ему не нужны, поэтому любой результат можно повторить и проверить.")}</span></div>
      <div class="kpi"><b>${acc.length}</b><span>требований кейса в матрице</span></div>
      <div class="kpi"><b>${quality ? esc(shortDate(quality.generated_at.slice(0, 10))) : "—"}</b><span>последний прогон тестов</span></div>
    </div>
    <div class="pipeline" role="tablist">${steps.map(([t], i) => `<button type="button" class="pstep ${i === 0 ? "on" : ""}" role="tab" data-i="${i}"><span class="pn">${i + 1}</span>${esc(t)}</button>${i < steps.length - 1 ? `<span class="parrow" aria-hidden="true">›</span>` : ""}`).join("")}</div>
    <div class="card pdetail" id="pdetail" role="tabpanel"></div>
    <div class="folds mt">
      ${quality ? fold("Автотесты", `<div class="table-wrap"><table><tbody>${quality.suites.map((x) => `<tr><td>${esc(x.about || x.file)}</td><td class="num">${x.passed} из ${x.total}</td></tr>`).join("")}</tbody></table></div>`, false, count(quality.total)) : ""}
      ${fold("Матрица приёмки кейса", `<div class="table-wrap"><table><tbody>${acc.map((x) => `<tr><td>${esc(x.id)}</td><td class="small">${esc(x.requirement.slice(0, 120))}</td><td><span class="chip">${esc(x.status)}</span></td></tr>`).join("")}</tbody></table></div>`, false, count(acc.length))}
      ${fold("Ограничения", `<ul class="small">
        <li>Реестр исследований США хранит только текущую версию записи. Даты событий мы фильтруем по периоду, остальные поля берём на день загрузки.</li>
        <li>Японию и Китай мы видим через центры этих стран в реестре США и через события, внесённые вручную.</li>
        <li>Права и патенты в России мы проверяем вручную.</li>
        <li>Российские данные без документа мы оставляем пустыми. Расчёт показывает, на каком шаге он остановился.</li>
        <li>Языковые модели в радар пока не встроены. Модель для поиска по смыслу на китайском и японском мы уже выбрали и подключим следующим шагом.</li></ul>`)}
    </div>`;
  const detail = document.getElementById("pdetail");
  const select = (i) => {
    view.querySelectorAll(".pstep").forEach((b) => { const on = Number(b.dataset.i) === i; b.classList.toggle("on", on); b.setAttribute("aria-selected", on); });
    detail.innerHTML = `<div class="pd-head"><span class="pn">${i + 1}</span><b>${esc(steps[i][0])}</b></div><p>${esc(steps[i][1])}</p>`;
  };
  view.querySelectorAll(".pstep").forEach((b) => {
    b.addEventListener("click", () => select(Number(b.dataset.i)));
    b.addEventListener("mouseenter", () => select(Number(b.dataset.i)));
    b.addEventListener("focus", () => select(Number(b.dataset.i)));
  });
  select(0);
}

// ---------- Интерактивная инструкция (тур) ----------
// Подсветка элемента + карточка с пояснением; тур сам переходит между экранами и ждёт,
// пока элемент появится. На шагах «Попробуйте» можно действовать самому или нажать кнопку
// действия. Esc — выход, ←/→ — назад/далее. Первый визит — предложение пройти тур.
const watchId = (key) => (state.release && (state.release.watchlist || {})[key] || {}).id;
const dossierHash = () => "#/dossier/" + encodeURIComponent(watchId("bms-986365") || "");
const openFold = (title) => () => {
  const d = [...document.querySelectorAll("details.fold")].find((x) => x.querySelector("summary span")?.textContent.startsWith(title));
  if (d) d.open = true;
  return d || null;
};
const TOUR = [
  { hash: "#/release", sel: "#snapshot", title: "Срез радара",
    text: "Радар регулярно собирает данные о клинических исследованиях и одобрениях препаратов. Каждый такой сбор мы сохраняем как срез с датами. Здесь можно переключаться между срезами." },
  { hash: "#/release", sel: ".kpis", title: "Что мы нашли",
    text: "Сначала мы показываем объём работы. Здесь видно, сколько записей мы прочитали в реестрах, сколько событий извлекли и сколько новых молекул нашли в США, Японии и Китае." },
  { hash: "#/release", sel: ".g5", title: "Пять главных кандидатов",
    text: "Мы отобрали пять новых молекул с самым высоким приоритетом. Цвет карточки показывает наш совет компании. Число справа показывает приоритет. Наведите курсор на карточку, и появится короткое обоснование." },
  { hash: "#/release", sel: ".g5 .cand-card .bar", title: "Оценка от 0 до 100",
    text: "Полоса показывает, насколько молекула подходит компании. Если данных мало, полоса широкая: мы показываем весь диапазон возможных значений. Две отметки на полосе обозначают пороги 40 и 65." },
  { hash: "#/release", sel: ".list", title: "Что изменилось",
    text: "Здесь мы сравниваем текущий срез с предыдущим. Наверху стоят молекулы, для которых изменился наш совет. Наведите курсор на строку, чтобы увидеть событие, из-за которого это произошло." },
  { hash: "#/candidates", sel: ".toolbar", title: "Поиск по всем кандидатам",
    text: "В этом разделе собраны все новые молекулы. Ищите по коду, названию или компании. Переключатели сужают список по нашему совету и по стране." },
  { hash: dossierHash, sel: ".story", title: "Досье начинается с вывода",
    text: "Сверху мы пишем, что советуем сделать и почему. Ниже указан главный риск и момент, когда мы вернёмся к решению." },
  { hash: dossierHash, sel: ".domains", title: "Из чего складывается оценка",
    text: "Оценку мы собираем из шести направлений, от клинических данных до прав и производства. Наведите курсор на строку, чтобы узнать основание. Штриховка означает, что данных пока нет." },
  { hash: dossierHash, sel: ".molecule", title: "Что мы узнали о молекуле",
    text: "Этот блок мы собираем автоматически из открытых баз. Здесь механизм действия, стадия в мире, конкуренты с той же мишенью, свежие публикации и патенты. У каждого пункта есть ссылка на источник." },
  { hash: dossierHash, pick: openFold("Доказательства"), title: "Доказательства с источниками",
    text: "Мы раскрыли раздел с доказательствами. Каждый факт ведёт на первоисточник. Рядом стоит дата события, при наведении видны все три даты." },
  { hash: dossierHash, pick: openFold("Пробелы"), title: "Чего мы пока не знаем",
    text: "Мы прямо показываем пробелы в данных. Так эксперт сразу видит, что нужно проверить до решения. Остальные разделы досье открываются так же, кликом по заголовку." },
  { hash: "#/calc", sel: "#sliders", title: "Попробуйте пересчитать",
    text: "Это подробный расчёт для России по одному кандидату. Меняйте цену, долю назначений или год запуска, и вывод пересчитается сразу. Нажмите кнопку ниже, и мы снизим цену до 70 000 ₽.",
    action: ["Снизить цену до 70 000 ₽", () => { const s = document.querySelector("input[name=net_price_rub]"); if (s) { s.value = 70000; s.dispatchEvent(new Event("input", { bubbles: true })); } }] },
  { hash: "#/calc", sel: "#verdict", wait: 700, title: "Как меняется вывод",
    text: "Если сделка уходит в минус, карточка становится красной, и мы советуем пересмотреть условия. Рядом видно, сколько пациентов в год нужно, чтобы сделка окупилась." },
  { hash: "#/scale", sel: "#domains-input", title: "Соберите оценку сами",
    text: "Здесь можно выставить оценку по каждому направлению кликом от 0 до 4. Знак вопроса означает, что данных нет. Нажмите кнопку, чтобы загрузить наш пример по BMS-986365.",
    action: ["Загрузить пример BMS-986365", () => { const a = [...document.querySelectorAll("#prof a")].find((x) => x.textContent.includes("BMS")); if (a) a.click(); }] },
  { hash: "#/reference", sel: ".kpis", title: "Данные организаторов",
    text: "Организаторы кейса дали справочник по раку простаты. Мы используем его в досье, чтобы сравнивать кандидата с известными схемами лечения." },
  { hash: "#/run", sel: "#rf", title: "Новый срез за любой период",
    text: "Эксперт может выбрать любой период. Радар заново соберёт данные, найдёт новые молекулы и сравнит результат с прошлым срезом." },
  { hash: "#/method", sel: ".pipeline", title: "Как устроен радар",
    text: "Работа радара состоит из семи шагов. Нажмите на любой шаг, и ниже появится описание. Радар работает по правилам и формулам, поэтому результат можно повторить и проверить." },
];

const tour = { i: -1, spot: null, pop: null };
function tourStart(i = 0) {
  if (!tour.spot) {
    tour.spot = Object.assign(document.createElement("div"), { className: "tour-spot" });
    tour.pop = Object.assign(document.createElement("div"), { className: "tour-pop" });
    tour.pop.setAttribute("role", "dialog");
    tour.pop.setAttribute("aria-live", "polite");
    document.body.append(tour.spot, tour.pop);
  }
  document.body.classList.add("touring");
  tourShow(i);
}
function tourEnd() {
  tour.i = -1;
  document.body.classList.remove("touring");
  if (tour.spot) { tour.spot.remove(); tour.pop.remove(); tour.spot = tour.pop = null; }
  localStorage.setItem("tourDone", "1");
}
async function waitFor(sel, ms = 6000) {
  const t0 = performance.now();
  while (performance.now() - t0 < ms) {
    const el = document.querySelector(sel);
    if (el && el.getBoundingClientRect().height > 0) return el;
    await new Promise((r) => setTimeout(r, 100));
  }
  return null;
}
async function waitPick(fn, ms = 6000) {
  const t0 = performance.now();
  while (performance.now() - t0 < ms) {
    const el = fn();
    if (el) return el;
    await new Promise((r) => setTimeout(r, 100));
  }
  return null;
}
async function tourShow(i) {
  if (i < 0 || i >= TOUR.length) { tourEnd(); return; }
  tour.i = i;
  const st = TOUR[i];
  if (!state.release && state.snap) await release();
  const hash = typeof st.hash === "function" ? st.hash() : st.hash;
  if (location.hash !== hash) location.hash = hash;
  tour.pop.innerHTML = `<div class="tour-wait">…</div>`;
  const el = st.pick ? await waitPick(st.pick) : await waitFor(st.sel);
  if (tour.i !== i) return;
  await new Promise((r) => setTimeout(r, st.wait || 350));
  if (tour.i !== i) return;
  if (el) el.scrollIntoView({ block: "center", behavior: canAnimate() ? "smooth" : "auto" });
  await new Promise((r) => setTimeout(r, canAnimate() ? 380 : 0));
  tour.target = el;
  tour.pop.innerHTML = `
    <div class="tour-top"><span class="tour-n">${i + 1} / ${TOUR.length}</span><button class="tour-x" aria-label="Закрыть">×</button></div>
    <h3>${esc(st.title)}</h3><p>${esc(st.text)}</p>
    ${st.action ? `<button class="tour-act">${esc(st.action[0])}</button>` : ""}
    <div class="tour-dots">${TOUR.map((_, k) => `<i class="${k === i ? "on" : k < i ? "past" : ""}"></i>`).join("")}</div>
    <div class="tour-nav"><button class="ghost sm tour-prev" ${i === 0 ? "disabled" : ""}>Назад</button>
      <button class="sm tour-next">${i === TOUR.length - 1 ? "Готово" : "Далее"}</button></div>`;
  tour.pop.querySelector(".tour-x").onclick = tourEnd;
  tour.pop.querySelector(".tour-prev").onclick = () => tourShow(i - 1);
  tour.pop.querySelector(".tour-next").onclick = () => tourShow(i + 1);
  const act = tour.pop.querySelector(".tour-act");
  if (act) act.onclick = () => { st.action[1](); act.disabled = true; act.textContent = "✓ Готово — смотрите результат"; };
  tourPlace();
  tour.pop.querySelector(".tour-next").focus({ preventScroll: true });
}
function tourPlace() {
  if (!tour.spot || tour.i < 0) return;
  const el = tour.target, pad = 8, vw = window.innerWidth, vh = window.innerHeight;
  const r = el ? el.getBoundingClientRect() : { left: vw / 2, top: vh / 2, width: 0, height: 0, bottom: vh / 2 };
  const top = Math.max(4, r.top - pad), h = Math.min(vh - 8, r.height + pad * 2);
  tour.spot.style.transform = `translate(${r.left - pad}px, ${top}px)`;
  tour.spot.style.width = r.width + pad * 2 + "px";
  tour.spot.style.height = h + "px";
  const pw = Math.min(360, vw - 24), ph = tour.pop.offsetHeight || 220;
  let px = Math.min(vw - pw - 12, Math.max(12, r.left));
  let py = top + h + 12;
  if (py + ph > vh - 8) py = top - ph - 12;
  if (py < 8) { py = Math.max(8, vh - ph - 16); px = vw - pw - 16; }
  tour.pop.style.width = pw + "px";
  tour.pop.style.transform = `translate(${px}px, ${py}px)`;
}
window.addEventListener("resize", tourPlace);
window.addEventListener("scroll", () => { if (tour.i >= 0) tourPlace(); }, { passive: true });
document.addEventListener("keydown", (e) => {
  if (tour.i < 0) return;
  if (e.key === "Escape") tourEnd();
  else if (e.key === "ArrowRight") tourShow(tour.i + 1);
  else if (e.key === "ArrowLeft") tourShow(tour.i - 1);
});
document.getElementById("tour-btn").addEventListener("click", () => tourStart(0));
function offerTour() {
  if (localStorage.getItem("tourDone") || document.querySelector(".tour-offer")) return;
  const box = document.createElement("div");
  box.className = "tour-offer";
  box.innerHTML = `<b>Первый раз здесь?</b><span>Мы покажем главное за ${TOUR.length} шагов. Это займёт около двух минут.</span>
    <div class="pill-row"><button class="sm" data-a="go">Начать тур</button><button class="ghost sm" data-a="no">Не сейчас</button></div>`;
  box.addEventListener("click", (e) => {
    const a = e.target.dataset.a;
    if (!a) return;
    box.remove();
    if (a === "go") tourStart(0); else localStorage.setItem("tourDone", "1");
  });
  document.body.appendChild(box);
  enter(box, 400, 12);
}

// ---------- роутер ----------
async function route() {
  const hash = location.hash || "#/release";
  const [path, query] = hash.slice(2).split("?");
  const [name, arg] = path.split("/");
  const tab = name === "dossier" ? "candidates" : name;
  setActiveTab(tab);
  view.innerHTML = skeleton();
  try {
    if (!state.snapshots.length) await loadSnapshots();
    const needSnap = ["release", "candidates", "events", "dossier"].includes(name);
    if (needSnap && !state.snap) { view.innerHTML = `<p><a href="#/run">Постройте первый срез →</a></p>`; return; }
    const p = Object.fromEntries(new URLSearchParams(query || ""));
    if (name === "release" || !name) await viewRelease();
    else if (name === "candidates") await viewCandidates(p);
    else if (name === "events") await viewEvents(p);
    else if (name === "dossier") await viewDossier(decodeURIComponent(arg));
    else if (name === "calc") await viewCalc(p);
    else if (name === "scale") await viewScale();
    else if (name === "reference") await viewReference(p);
    else if (name === "run") await viewRun();
    else if (name === "method") await viewMethod();
    else view.innerHTML = `<p><a href="#/release">На главную</a></p>`;
    view.focus({ preventScroll: true });
    // Полная хореография — при первом показе экрана для данного среза; повторные заходы,
    // фильтры и вкладки — только короткое проявление, без каскадов.
    const key = `${name}|${state.snap}|${arg || ""}`;
    const first = !state.seen.has(key) && !query;
    state.seen.add(key);
    enter(view, 0, first ? 8 : 4);
    if (first) {
      stagger(view.querySelectorAll(".kpi, .cand-card, .pstep"));
      growBars(view);
      countUp(view);
    }
  } catch (e) { view.innerHTML = errorBox(e); }
}
window.addEventListener("hashchange", route);
route().then(() => setTimeout(offerTour, 700));
