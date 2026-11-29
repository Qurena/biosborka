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
const hint = (text) => `<span class="hint" tabindex="0" role="note" title="${esc(text)}" aria-label="${esc(text)}">?</span>`;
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
function actionBadge(a) {
  const cls = a && a.startsWith("снизить") ? "b-снизить" : "b-" + a;
  return `<span class="badge ${esc(cls)}">${esc(a)}</span>`;
}
function queueBadge(q) {
  if (!q || !q.action) return "";
  const key = { "Стоп маршрута": "q-stop", "Углубить разбор": "q-deepen", "Уточнить решающий факт": "q-clarify", "Проверить ограничение": "q-check" }[q.action] || "q";
  return `<span class="badge q ${key}" title="Очередь экспертизы (шкала 0–100)">${esc(q.action)}</span>`;
}
function intervalBar(q, legend = false) {
  if (!q || q.s_min === null || q.s_min === undefined) return "";
  const left = Math.max(0, q.s_min), width = Math.max(0.8, q.s_max - q.s_min);
  const tip = `Шкала 0–100: ${nf(q.s_min, 1)}–${nf(q.s_max, 1)} · покрытие ${nf(q.coverage_pct)}% · пороги 40 и 65`;
  return `<div class="bar" role="img" aria-label="${esc(tip)}" title="${esc(tip)}">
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
        title="${esc(causeTip(x))}">
        <b>${esc(x.name)}</b><span class="${x.delta > 0 ? "delta-up" : x.delta < 0 ? "delta-down" : "muted"}">${x.delta === null ? "новый" : (x.delta > 0 ? "▲ " : "▼ ") + nf(Math.abs(x.delta), 1)}</span>
        ${x.action_before && x.action_before !== x.action_after ? `<span class="small muted">${esc(x.action_before)} →</span>` : ""}${actionBadge(x.action_after)}</div>`).join("")}</div>` : `<p class="muted small">Нет предыдущего среза</p>`;
  view.innerHTML = `
    <div class="page-head"><h1>Выпуск</h1><span class="muted small">${shortDate(r.period.from)} — ${shortDate(r.period.to)} · ${srcDots}</span></div>
    <div class="kpis">
      <div class="kpi"><b data-count="${src.ctgov ? src.ctgov.records : ""}">${nf(src.ctgov && src.ctgov.records)}</b><span>записей</span></div>
      <div class="kpi"><b data-count="${r.counts.events}">${nf(r.counts.events)}</b><span>событий</span></div>
      <div class="kpi"><b data-count="${r.counts.novel_candidates}">${nf(r.counts.novel_candidates)}</b><span>новых молекул</span></div>
      <div class="kpi"><b data-count="${ct.US || 0}/${ct.JP || 0}/${ct.CN || 0}">${nf(ct.US)} / ${nf(ct.JP)} / ${nf(ct.CN)}</b><span>US / JP / CN</span></div>
    </div>
    <h2>Топ-5 ${hint("Новые молекулы периода по приоритету маршрута. Клик — досье.")}</h2>
    <div class="grid g5">${r.release.map((c, i) => candidateCard(c, i + 1)).join("") || "<p class='muted'>Нет новых молекул</p>"}</div>
    <div class="grid g2 mt">
      <section><h2>Отслеживаем ${hint("Досье команды: BMS-986365 (кандидат), MariTide (угроза портфелю «Листата»)")}</h2>
        <div class="grid g2">${Object.values(r.watchlist || {}).map((c) => candidateCard(c)).join("") || "<p class='muted'>—</p>"}</div></section>
      <section><h2>Изменения ${hint(ch ? `Против «${ch.previous_label}». Наведите на строку — событие-причина.` : "")}</h2>${changes}</section>
    </div>`;
  clickRows(view);
}
const causeTip = (x) => x.caused_by.slice(0, 2).map((e) => e.event_date + " · " + e.title).join("\n") || "пересчёт баллов";
function candidateCard(c, rank) {
  return `<div class="card cand-card" data-route="${esc(c.action)}" data-href="#/dossier/${encodeURIComponent(c.id)}" tabindex="0"
      title="${esc(c.main_reason)}${c.aliases.length > 1 ? "\nАлиасы: " + c.aliases.join(", ") : ""}">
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
      ${seg("action", ROUTES, ["разработка", "лицензия", "производство", "наблюдать", "снизить"])}
      ${seg("country", ["US", "JP", "CN"])}
    </div>
    <div class="table-wrap"><table><thead><tr><th>Молекула</th><th>Фаза</th><th>Маршрут</th><th style="width:28%">Шкала 0–100</th><th class="num">Приоритет</th></tr></thead><tbody>
    ${data.items.map((c) => `<tr class="click" data-href="#/dossier/${encodeURIComponent(c.id)}" tabindex="0" title="${esc(c.modality + " · " + c.areas.join(", "))}">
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
    <div class="page-head"><h1>События</h1><span class="muted small">${nf(data.total)} ${hint("Три даты: событие / публикация / загрузка — наведите на дату")}</span></div>
    <div class="toolbar">
      <form id="ef" class="search"><input name="q" type="search" value="${esc(q.get("q") || "")}" placeholder="Препарат или название" aria-label="Поиск"></form>
      <div class="seg">${Object.keys(TYPE_SHORT).filter((k) => k in data.types).map((k) => `<a href="${link("type", k)}" class="${q.get("type") === k ? "on" : ""}">${esc(TYPE_SHORT[k])}</a>`).join("")}</div>
      <div class="seg">${["US", "JP", "CN"].map((c) => `<a href="${link("country", c)}" class="${q.get("country") === c ? "on" : ""}">${c}</a>`).join("")}</div>
    </div>
    <div class="table-wrap"><table><thead><tr><th>Дата</th><th>Событие</th><th>Тип</th><th>Страны</th></tr></thead><tbody>
    ${data.items.map((e) => `<tr>
      <td class="dates" title="событие ${esc(e.event_date || "—")} · публикация ${esc(e.source.published_at || "—")} · загрузка ${esc((e.source.fetched_at || "").slice(0, 10))}">${shortDate(e.event_date)}</td>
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
      <div class="dom" title="${esc(v.why || v.basis || "")}"><span>${esc(v.label)}</span>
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
      <div class="pill-row">${actionBadge(h.action)}${queueBadge(sc)}<span class="chip">${esc(c.max_phase)}</span><span class="chip">${esc(c.modality)}</span><span class="chip">${esc(c.countries.join("·"))}</span>
      ${d.watchlist ? `<span class="chip">отслеживаем</span>` : ""}<button class="ghost sm" id="md" title="Скачать досье в Markdown">.md</button></div></div>
    <div class="grid g2">
      <div class="card"><div class="kv">
        <span>Почему</span><b>${esc(h.main_reason)}</b>
        <span>Риск</span><b>${esc(h.main_risk)}</b>
        <span>Пересмотр</span><b>${esc(h.revision_trigger)}</b>
        ${ctx.team_action ? `<span>Команда</span><b>${esc(ctx.team_action)}</b>` : ""}
        ${h.stop_factors.length ? `<span>Стоп</span><b class="delta-down">${esc(h.stop_factors.join("; "))}</b>` : ""}</div></div>
      <div class="card"><div class="score-head"><span class="big">${nf(h.priority, 0)}</span><span class="muted small">приоритет ${hint("Маршрут: пять осей + стоп-факторы. Ниже — шкала 0–100 по шести доменам; пропуск = коридор от 0 до веса.")}</span></div>
        ${intervalBar(sc, true)}${sc ? domainBars(sc.contributions) : ""}</div>
    </div>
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
function demandYears(dm) {
  return `<div class="table-wrap"><table><thead><tr><th>Год</th><th class="num">Старты</th><th class="num">Пац.-мес.</th><th class="num">Упаковки</th><th class="num">Оборот, ₽</th><th class="num" title="1 пациенто-месяц = 1 условная единица">Усл. оборот, ₽</th></tr></thead><tbody>
    ${dm.years.map((y, i) => { const cv = (dm.conventional || [])[i] || {}; return `<tr><td>${y.year}</td><td class="num">${nf(y.new, 1)}</td><td class="num">${nf(y.patient_months, 1)}</td><td class="num">${nf(y.packs, 0)}</td><td class="num">${nf(y.revenue_rub)}</td><td class="num">${nf(cv.revenue_rub)}</td></tr>`; }).join("")}
  </tbody></table></div>${dm.missing.length ? `<p class="note">Нет вводов: ${esc(dm.missing.join(", "))}</p>` : ""}`;
}

// ---------- Расчёт РФ ----------
const DEMAND_FIELDS = [
  ["annual_new_entries", "IN01", "Новые входы, чел./год"], ["access_share", "IN02", "Доступ"],
  ["uptake_share", "IN03", "Доля назначений"], ["months_on_therapy", "IN04", "Мес. терапии"],
  ["launch_year", "IN05", "Год запуска"], ["launch_month", "IN06", "Месяц запуска"],
  ["mg_per_dose", "IN07", "мг/приём"], ["doses_per_day", "IN08", "Приёмов/сут"],
  ["mg_per_unit", "IN09", "мг/ед."], ["units_per_pack", "IN10", "Ед./уп."],
  ["net_price_per_pack", "IN11", "Цена уп., ₽"], ["conventional_price_per_patient_month", "v0.5", "Цена пац.-мес., ₽"],
  ["horizon_years", "", "Горизонт, лет"],
];
const DEAL_MORE = [
  ["access_share", "Доступ"], ["annual_new_entries", "Входы, чел./год"], ["months_on_therapy", "Мес. курса"],
  ["royalty_share", "Роялти"], ["variable_cost_rub", "Перем. затраты, ₽"], ["upfront_mrub", "Аванс, млн ₽"],
  ["preparation_mrub", "Подготовка, млн ₽"], ["fixed_cost_mrub_per_year", "Пост. расходы, млн ₽/год"], ["discount_rate", "Ставка"],
];
const SLIDERS = [
  ["net_price_rub", "Цена", 40000, 140000, 1000, (v) => rub(v)],
  ["uptake_share", "Доля назначений", 0.02, 0.4, 0.01, (v) => pct(v)],
  ["launch_year", "Год запуска", 2026, 2033, 1, (v) => String(v)],
];
async function viewCalc(params) {
  const tab = (params && params.tab) || "deal";
  const [teamData, meth, rel] = await Promise.all([api("/team"), state.method ? state.method : api("/methodology"), release()]);
  state.method = meth;
  const bms = (rel.watchlist || {})["bms-986365"];
  const tabs = [["deal", "Сделка"], ["demand", "Спрос по месяцам"], ["pe", "Фармакоэкономика"]];
  view.innerHTML = `
    <div class="page-head"><h1>Расчёт РФ</h1><span class="muted small">BMS-986365 · мКРРПЖ после ARPI ${hint("Учебные вводы команды (книга Андрея). Российские IN01–IN04 — после касдева.")}</span></div>
    <div class="seg big">${tabs.map(([k, l]) => `<a href="#/calc?tab=${k}" class="${tab === k ? "on" : ""}">${l}</a>`).join("")}</div>
    <div id="calcbody" class="mt"></div>`;
  const body = document.getElementById("calcbody");
  if (tab === "deal") renderDeal(body, meth, bms);
  else if (tab === "demand") renderDemand(body, teamData);
  else renderPharmaco(body);
}

function renderDeal(body, meth, bms) {
  const base = meth.license_scenarios.base;
  body.innerHTML = `
    <div class="grid g2">
      <div class="card">
        <div class="seg" id="scen"><a data-s="low">Низкий</a><a data-s="base" class="on">Базовый</a><a data-s="high">Высокий</a></div>
        ${SLIDERS.map(([k, l, mn, mx, st]) => `<label class="slider"><span>${l}</span><b id="v_${k}"></b>
          <input type="range" name="${k}" min="${mn}" max="${mx}" step="${st}" value="${base[k]}" aria-label="${l}"></label>`).join("")}
        ${fold("Ещё параметры", `<form class="form" id="more">${DEAL_MORE.map(([k, l]) => `<label>${l}<input name="${k}" type="number" step="any" placeholder="${base[k]}"></label>`).join("")}</form>`)}
        <button class="ghost sm" id="reset">Сбросить</button>
      </div>
      <div id="lres"></div>
    </div>`;
  let scen = "base";
  const sliders = [...body.querySelectorAll("input[type=range]")];
  const showVals = () => SLIDERS.forEach(([k, , , , , f]) => { document.getElementById("v_" + k).textContent = f(Number(body.querySelector(`[name=${k}]`).value)); });
  const run = async () => {
    showVals();
    const ov = {};
    const sc = meth.license_scenarios[scen];
    sliders.forEach((s) => { if (Number(s.value) !== sc[s.name]) ov[s.name] = Number(s.value); });
    body.querySelectorAll("#more input").forEach((i) => { if (i.value !== "") ov[i.name] = Number(i.value); });
    const box = document.getElementById("lres");
    try {
      const r = bms
        ? await api(`/snapshots/${state.snap}/candidates/${encodeURIComponent(bms.id)}/recalc`, { method: "POST", body: { scenario: scen, overrides: ov } })
        : { after: { deal: await api("/deal", { method: "POST", body: { scenario: scen, overrides: ov } }), scale: null }, changes: [], explanation: [] };
      const a = r.after.deal;
      if (!a.ok) { box.innerHTML = errorBox({ message: (a.errors || []).join("; ") }); return; }
      const pos = a.contribution_after_upfront_mrub > 0;
      box.innerHTML = `
        <div class="card verdict ${pos ? "ok" : "bad"}"><span class="small muted">Вклад после аванса</span>
          <span class="big">${nf(a.contribution_after_upfront_mrub, 2)} млн ₽</span><b>${esc(a.next_step)}</b></div>
        <div class="kpis k3">
          <div class="kpi"><b>${nf(a.threshold_flow_ceil)}</b><span>порог входов / год ${hint("Минимальный годовой поток новых пациентов, при котором сделка окупается")}</span></div>
          <div class="kpi"><b>${rub(a.breakeven_price_rub)}</b><span>безубыточная цена</span></div>
          <div class="kpi"><b>${mrub(a.launch_year_revenue_mrub)}</b><span>выручка 1-го года</span></div>
        </div>
        ${r.after.scale ? `<div class="card"><div class="pill-row">${queueBadge(r.after.scale)}<span class="small muted">шкала 0–100</span></div>${intervalBar(r.after.scale, true)}</div>` : ""}
        ${r.explanation.length ? fold("Почему так", `<ul class="explain">${r.explanation.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>`) : ""}
        ${fold("План по годам", `<div class="table-wrap"><table><thead><tr><th>Год</th><th class="num">Усл. уп.</th><th class="num">Выручка, млн</th><th class="num">DF</th></tr></thead><tbody>
          ${a.rows.map((x) => `<tr><td>${x.year}</td><td class="num">${nf(x.units, 0)}</td><td class="num">${nf(x.revenue_mrub, 1)}</td><td class="num">${nf(x.df, 3)}</td></tr>`).join("")}</tbody></table></div>`)}`;
    } catch (e) { box.innerHTML = errorBox(e); }
  };
  const runSoon = debounce(run);
  sliders.forEach((s) => s.addEventListener("input", () => { showVals(); runSoon(); }));
  body.querySelectorAll("#more input").forEach((i) => i.addEventListener("input", runSoon));
  body.querySelectorAll("#scen a").forEach((a) => a.addEventListener("click", () => {
    scen = a.dataset.s;
    body.querySelectorAll("#scen a").forEach((x) => x.classList.toggle("on", x === a));
    const sc = meth.license_scenarios[scen];
    sliders.forEach((s) => { s.value = sc[s.name]; });
    body.querySelectorAll("#more input").forEach((i) => { i.value = ""; i.placeholder = sc[i.name]; });
    run();
  }));
  document.getElementById("reset").addEventListener("click", () => body.querySelector(`#scen a[data-s="${scen}"]`).click());
  run();
}

function renderDemand(body, teamData) {
  const inputs = Object.fromEntries((teamData.demand_inputs_bms || []).map((r) => [r.code, r]));
  const defaults = { annual_new_entries: 2000, access_share: 0.5, uptake_share: 0.15, months_on_therapy: 6, launch_year: 2028, launch_month: 1, mg_per_dose: 300, doses_per_day: 2, mg_per_unit: 100, units_per_pack: 60, net_price_per_pack: "", conventional_price_per_patient_month: 90000, horizon_years: 3 };
  body.innerHTML = `
    <div class="card">${fold("Вводы IN01–IN11", `<form class="form" id="dform">${DEMAND_FIELDS.map(([k, code, label]) => `<label title="${esc(inputs[code] ? inputs[code].basis : "")}">${code ? `<b>${code}</b> ` : ""}${esc(label)}
      <input name="${k}" type="number" step="any" value="${defaults[k]}"></label>`).join("")}</form>`)}</div>
    <div id="dres" class="mt"></div>`;
  const dform = document.getElementById("dform");
  const run = async () => {
    const fd = new FormData(dform); const inp = {};
    for (const [k] of DEMAND_FIELDS) { const v = fd.get(k); inp[k] = v === "" ? null : Number(v); }
    for (const k of ["months_on_therapy", "launch_year", "launch_month", "horizon_years"]) if (inp[k] !== null) inp[k] = Math.round(inp[k]);
    const box = document.getElementById("dres");
    try {
      const r = await api("/demand", { method: "POST", body: { inputs: inp } });
      const ready = Object.entries(r.readiness).map(([k, v]) => `<span class="chip ${v ? "chip-new" : "chip-out"}">${v ? "✓" : "✗"} ${esc({ duration: "длительность", regimen: "режим", unit: "единица", pack: "фасовка", price: "цена", starts: "старты" }[k])}</span>`).join("");
      const y0 = r.years[0] || {};
      const conv = ((r.conventional || [])[0] || {}).revenue_rub;
      box.innerHTML = `
        <div class="kpis">
          <div class="kpi"><b>${nf(r.monthly_starts, 1)}</b><span>стартов в месяц</span></div>
          <div class="kpi"><b>${nf(y0.patient_months, 1)}</b><span>пац.-мес., ${y0.year || ""}</span></div>
          <div class="kpi"><b>${nf(y0.packs, 0)}</b><span>упаковок, ${y0.year || ""}</span></div>
          <div class="kpi"><b>${conv === undefined ? "—" : nf(conv / 1e6, 1)}</b><span>млн ₽ усл. оборот ${hint("1 пациенто-месяц = 1 условная упаковка × цена v0.5. Цена реальной упаковки IN11 пока пуста — физический оборот не считается.")}</span></div>
        </div>
        <div class="pill-row small">${ready}</div>
        ${demandYears(r)}
        ${fold("По месяцам", `<div class="table-wrap"><table><thead><tr><th>Месяц</th><th class="num">Новые</th><th class="num">Продолжают</th><th class="num">На терапии</th><th class="num">Ед. формы</th><th class="num">Упаковки</th></tr></thead><tbody>
        ${r.months.slice(0, 12).map((x) => `<tr><td>${esc(x.label)}</td><td class="num">${nf(x.new, 1)}</td><td class="num">${nf(x.continuing, 1)}</td><td class="num">${nf(x.on_therapy, 1)}</td><td class="num">${nf(x.units)}</td><td class="num">${nf(x.packs, 1)}</td></tr>`).join("")}</tbody></table></div>`)}`;
    } catch (e) { box.innerHTML = errorBox(e); }
  };
  dform.addEventListener("input", debounce(run, 250));
  run();
}

function renderPharmaco(box) {
  const blocks = [
    { kind: "funnel", title: "Воронка", fields: [["base", "Группа", 10000], ["s1", "Тест", 0.7], ["s2", "Вариант", 0.12], ["s3", "Критерии", 0.6], ["s4", "Старт", 0.8]],
      build: (v) => ({ base: v.base, steps: [{ label: "тест", share: v.s1 }, { label: "вариант", share: v.s2 }, { label: "критерии", share: v.s3 }, { label: "старт", share: v.s4 }] }),
      show: (r) => `<span class="big">${nf(r[r.length - 1].n, 0)}</span><span class="muted small">стартов · ${r.slice(1).map((x) => nf(x.n, 0)).join(" → ")}</span>` },
    { kind: "icer", title: "CER / ICER", fields: [["cost_ref", "Затраты A", 1200000], ["effect_ref", "Годы A", 2], ["cost_new", "Затраты Б", 1800000], ["effect_new", "Годы Б", 2.5]],
      build: (v) => v, show: (r) => `<span class="big">${rub(r.icer)}</span><span class="muted small">ICER за год жизни · CER ${rub(r.cer_ref)} / ${rub(r.cer_new)} · ${esc(r.position)}</span>` },
    { kind: "qaly", title: "QALY", fields: [["pf_years", "Без прогр., лет", 1.5], ["pp_years", "После, лет", 1], ["u_pf", "Utility 1", 0.8], ["u_pp", "Utility 2", 0.6]],
      build: (v) => v, show: (r) => `<span class="big">${nf(r.qaly, 2)}</span><span class="muted small">QALY на пациента</span>` },
    { kind: "cycles", title: "Пациенто-циклы", fields: [["starts", "Начали", 100], ["c2", "На 2-м", 0.8], ["c3", "На 3-м", 0.6]],
      build: (v) => ({ starts: v.starts, continuation: [1, v.c2, v.c3] }), show: (r) => `<span class="big">${nf(r.patient_cycles, 0)}</span><span class="muted small">циклов = упаковок при 1 уп./цикл</span>` },
    { kind: "budget", title: "Бюджет за год", fields: [["eligible", "Подходят", 1000], ["switch_share", "Замещение", 0.2], ["extra_cost_per_patient", "Доп. ₽/пац.", 300000]],
      build: (v) => v, show: (r) => `<span class="big">${mrub(r.extra_budget_rub / 1e6)}</span><span class="muted small">${nf(r.patients_on_new)} пациентов на новой схеме</span>` },
    { kind: "cagr", title: "CAGR", fields: [["n_start", "Начало", 58847], ["n_end", "Конец", 59405], ["years", "Лет", 1]],
      build: (v) => v, show: (r) => `<span class="big">${r.cagr === null ? "—" : pct(r.cagr, 1)}</span><span class="muted small">в год ${hint("58 847 случаев C61 (2023) и 59 405 взятых на учёт (2024) — разные знаменатели: пример механики, не тренд")}</span>` },
  ];
  box.innerHTML = `<div class="grid g3">${blocks.map((b, i) => `<form class="card pe" data-i="${i}"><h3>${esc(b.title)}</h3><div class="res"></div>
    ${fold("Вводы", `<div class="form tight">${b.fields.map(([k, l, v]) => `<label>${esc(l)}<input name="${k}" type="number" step="any" value="${v}"></label>`).join("")}</div>`)}</form>`).join("")}</div>`;
  box.querySelectorAll("form").forEach((f) => {
    const b = blocks[Number(f.dataset.i)];
    const calc = async () => {
      const v = Object.fromEntries([...new FormData(f)].map(([k, x]) => [k, Number(x)]));
      try { f.querySelector(".res").innerHTML = b.show(await api("/pharmacoecon", { method: "POST", body: { kind: b.kind, args: b.build(v) } })); }
      catch (e) { f.querySelector(".res").innerHTML = errorBox(e); }
    };
    f.addEventListener("input", debounce(calc, 250));
    f.addEventListener("submit", (e) => e.preventDefault());
    calc();
  });
}

// ---------- Шкала ----------
async function viewScale() {
  const meth = state.method || (state.method = await api("/methodology"));
  const doms = Object.keys(meth.weights);
  const profiles = [
    ["Средний", [2, 2, 2, 2, 2, 2]], ["Сильная клиника", [4, 1, 2, 1, 2, 2]], ["Нет экономики", [2, 2, 2, null, 2, 2]],
    ["Нет прав", [4, 4, 4, 4, 0, 4]], ["BMS-986365", [[1, 2], null, null, null, null, null]], ["Максимум", [4, 4, 4, 4, 4, 4]],
  ];
  view.innerHTML = `
    <div class="page-head"><h1>Шкала 0–100</h1>${hint("Вклад домена = вес × оценка / 4. Пропуск — коридор от 0 до веса. Ноль в клинике, правах или исполнении — стоп. Пороги 40 и 65.")}</div>
    <div class="seg" id="prof">${profiles.map((p, i) => `<a data-p="${i}">${esc(p[0])}</a>`).join("")}</div>
    <div class="grid g2 mt">
      <form class="card" id="sf"><div class="dom-row head"><span>Домен · вес</span><span>от</span><span>до</span></div>
        ${doms.map((d) => `<div class="dom-row"><span>${esc(meth.labels[d])} <span class="muted small">${meth.weights[d]}</span></span>
        <input name="lo_${d}" type="number" min="0" max="4" step="0.5" value="2" aria-label="${esc(meth.labels[d])} от">
        <input name="hi_${d}" type="number" min="0" max="4" step="0.5" value="2" aria-label="${esc(meth.labels[d])} до"></div>`).join("")}</form>
      <div id="sres"></div>
    </div>`;
  const f = document.getElementById("sf");
  const calc = async () => {
    const scores = {};
    for (const d of doms) {
      const lo = f.elements["lo_" + d].value, hi = f.elements["hi_" + d].value;
      scores[d] = lo === "" && hi === "" ? null : { lo: lo === "" ? 0 : Number(lo), hi: hi === "" ? Number(lo) : Number(hi) };
    }
    const box = document.getElementById("sres");
    try {
      const r = await api("/scale", { method: "POST", body: { scores, weights: meth.weights } });
      box.innerHTML = `<div class="card"><div class="score-head"><span class="big">${nf(r.s_min, 1)}–${nf(r.s_max, 1)}</span>${queueBadge(r)}</div>${intervalBar(r, true)}
        ${domainBars(r.contributions)}
        ${r.stops.length ? `<p class="err">Стоп: ${esc(r.stops.join(", "))}</p>` : ""}</div>`;
    } catch (err) { box.innerHTML = errorBox(err); }
  };
  document.querySelectorAll("#prof a").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll("#prof a").forEach((x) => x.classList.toggle("on", x === b));
    const vals = profiles[Number(b.dataset.p)][1];
    doms.forEach((d, i) => {
      const v = vals[i];
      f.elements["lo_" + d].value = v === null ? "" : Array.isArray(v) ? v[0] : v;
      f.elements["hi_" + d].value = v === null ? "" : Array.isArray(v) ? v[1] : v;
    });
    calc();
  }));
  f.addEventListener("input", debounce(calc, 200));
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
    <div class="page-head"><h1>Справочник РПЖ</h1>${hint("Материалы организаторов (QR последнего слайда). " + (ref.meta.note || ""))}</div>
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
      ${fold("Онкостатистика РФ 2024", `<ul>${ref.rf_2024.map((x) => `<li>${esc(x.indicator)}: <b>${nf(x.value, 1)}</b> ${esc(x.unit)}</li>`).join("")}</ul><p class="note">59 405 — пациенты, 65 200 — опухоли; IV стадия ≠ M1.</p>`)}
      ${fold("Критерии ответа", `<ul class="small">${ref.criteria.map((c) => `<li><b>${esc(c.code)}</b> ${esc(c.name)} — ${esc(c.definition)}</li>`).join("")}</ul>`)}
    </div>`;
}

// ---------- Новый срез ----------
async function viewRun() {
  const today = new Date().toISOString().slice(0, 10);
  const runs = await api("/runs");
  const presets = [["7 дней", 7], ["30 дней", 30], ["90 дней", 90]];
  view.innerHTML = `
    <div class="page-head"><h1>Новый срез</h1>${hint("Период выбирает эксперт. CT.gov (I/II фаза, US/JP/CN) + FDA → склейка → баллы → сравнение. Ответы кэшируются.")}</div>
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
    ["Сбор", "CT.gov API v2 (I/II фаза, центры US/JP/CN), openFDA (NDA/BLA), NCT из списка отслеживания, ручные события с цитатой. jRCT/JPRN не парсятся (правило реестра)."],
    ["События", "Из структурированных полей: протокол, набор, результаты, первичная точка, остановка (класс причины), одобрение. Три даты раздельно."],
    ["Склейка", "Коды, otherNames, словарь zh/ja/ru, union-find; одобренные в США (4 361) и комбинации известных отсекаются."],
    ["Маршрут", "Стоп-факторы + пять осей → разработка / лицензирование / производство / наблюдать / снизить."],
    ["Шкала 0–100", "Шесть доменов с интервалами (методика команды): пропуск = коридор, не ноль."],
    ["Досье и РФ", "Пять разделов, опорные КИ, помесячный спрос, сделка, CER/ICER."],
    ["Сравнение", "Новые и выбывшие, Δ приоритета, событие-причина."],
  ];
  const acc = team.acceptance || [];
  view.innerHTML = `
    <div class="page-head"><h1>Методология</h1></div>
    <div class="kpis">
      <div class="kpi"><b>${quality ? `${nf(quality.passed)}/${nf(quality.total)}` : "—"}</b><span>автотестов</span></div>
      <div class="kpi"><b>0</b><span>LLM и GPU ${hint("Детерминированные правила и формулы: воспроизводимо, работает на CPU. bge-m3 выбрана бенчмарком, пока не встроена. См. docs/how_it_works.md")}</span></div>
      <div class="kpi"><b>${acc.length}</b><span>требований кейса</span></div>
      <div class="kpi"><b>${quality ? esc(quality.generated_at.slice(0, 10)) : "—"}</b><span>прогон тестов</span></div>
    </div>
    <div class="pipeline">${steps.map(([t, d], i) => `<div class="pstep" tabindex="0" title="${esc(d)}"><span class="pn">${i + 1}</span>${esc(t)}</div>`).join("")}</div>
    <div class="folds mt">
      ${quality ? fold("Автотесты", `<div class="table-wrap"><table><tbody>${quality.suites.map((s) => `<tr title="${esc(s.about || "")}"><td>${esc(s.file)}</td><td class="num">${s.passed}/${s.total}</td></tr>`).join("")}</tbody></table></div>`, false, count(quality.total)) : ""}
      ${fold("Матрица приёмки", `<div class="table-wrap"><table><tbody>${acc.map((a) => `<tr title="${esc(a.acceptance)}"><td>${esc(a.id)}</td><td class="small">${esc(a.requirement.slice(0, 110))}</td><td><span class="chip">${esc(a.status)}</span></td></tr>`).join("")}</tbody></table></div>`, false, count(acc.length))}
      ${fold("Ограничения", `<ul class="small">
        <li>CT.gov отдаёт текущую версию записи: даты событий фильтруются по периоду, поля — на дату загрузки.</li>
        <li>JP/CN-реестры — через центры в CT.gov и ручные события.</li>
        <li>Модальность/область у одобрений FDA — по тексту; права и патенты РФ/ЕАПВ — вручную.</li>
        <li>Российские вводы без документов пусты — расчёт показывает, где остановился.</li>
        <li>В рабочем конвейере нет LLM и эмбеддингов: bge-m3 выбрана бенчмарком (на CPU), но пока не встроена; LLM-разбор пресс-релизов zh/ja — только с дословной цитатой. Подробно — docs/how_it_works.md.</li></ul>`)}
    </div>`;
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
route();
