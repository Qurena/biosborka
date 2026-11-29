/* БИОСБОРКА — интерфейс радара. Без сборки и зависимостей: hash-роутинг + fetch к /api/v1/radar. */
"use strict";

const API = "/api/v1/radar";
const view = document.getElementById("view");
const snapSel = document.getElementById("snapshot");
const state = { snapshots: [], snap: null, release: null, method: null, seen: new Set() };

// ---------- движение (правила: transform/opacity, ease-out cubic-bezier(.23,1,.32,1),
// появление 300 мс; частые действия — фильтры, пересчёты — без анимации; reduced-motion — без) ----------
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
const skeleton = () => `<div class="loading" aria-busy="true" aria-label="Загрузка"><div class="sk h"></div><div class="sk" style="width:70%"></div>
  <div class="sk row"><div></div><div></div><div></div><div></div></div><div class="sk"></div><div class="sk" style="width:85%"></div></div>`;

// ---------- утилиты ----------
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const nf = (v, d = 0) => (v === null || v === undefined || Number.isNaN(v)) ? "н/д"
  : Number(v).toLocaleString("ru-RU", { maximumFractionDigits: d, minimumFractionDigits: 0 });
const pct = (v, d = 0) => (v === null || v === undefined) ? "н/д" : nf(v * 100, d) + "%";
const mrub = (v) => (v === null || v === undefined) ? "н/д" : nf(v, 2) + " млн ₽";
const rub = (v) => (v === null || v === undefined) ? "н/д" : nf(v, 0) + " ₽";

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

function actionBadge(a) {
  const cls = a && a.startsWith("снизить") ? "b-снизить" : "b-" + a;
  return `<span class="badge ${esc(cls)}">${esc(a)}</span>`;
}
function queueBadge(q) {
  if (!q || !q.action) return "";
  const key = { "Стоп маршрута": "q-stop", "Углубить разбор": "q-deepen", "Уточнить решающий факт": "q-clarify", "Проверить ограничение": "q-check" }[q.action] || "q";
  return `<span class="badge q ${key}" title="Очередь экспертизы по шкале 0–100">${esc(q.action)}</span>`;
}
function intervalBar(q, thresholds = [40, 65]) {
  if (!q || q.s_min === null || q.s_min === undefined) return "";
  const left = Math.max(0, q.s_min), width = Math.max(0.8, q.s_max - q.s_min);
  return `<div class="bar" role="img" aria-label="Интервал ${q.s_min}–${q.s_max} из 100">
      <div class="fill" style="left:${left}%;width:${width}%"></div>
      ${thresholds.map((t) => `<div class="thr" style="left:${t}%" title="порог ${t}"></div>`).join("")}
    </div>
    <div class="bar-legend"><span>0</span><span>интервал ${nf(q.s_min, 1)}–${nf(q.s_max, 1)} · покрытие ${nf(q.coverage_pct)}%</span><span>100</span></div>`;
}
function setActiveTab(name) {
  document.querySelectorAll("#tabs a").forEach((a) => a.classList.toggle("active", a.dataset.tab === name));
  moveTabIndicator();
}
function errorBox(e) { return `<div class="err">Ошибка: ${esc(e.message || e)}</div>`; }
const dossierLink = (id, label) => `<a href="#/dossier/${encodeURIComponent(id)}">${esc(label || id)}</a>`;

// ---------- загрузка ----------
async function loadSnapshots(selectId) {
  state.snapshots = await api("/snapshots");
  const saved = selectId || localStorage.getItem("snap");
  const ids = state.snapshots.map((s) => s.id);
  state.snap = ids.includes(saved) ? saved : ids[ids.length - 1] || null;
  snapSel.innerHTML = state.snapshots.map((s) =>
    `<option value="${esc(s.id)}" ${s.id === state.snap ? "selected" : ""}>${esc(s.label)} · ${esc(s.period.from)}…${esc(s.period.to)}</option>`).join("");
  state.release = null;
}
snapSel.addEventListener("change", () => {
  state.snap = snapSel.value; localStorage.setItem("snap", state.snap); state.release = null; route();
});
async function release() {
  if (!state.release || state.release.id !== state.snap) state.release = await api(`/snapshots/${state.snap}?limit=100`);
  return state.release;
}

// ---------- экраны ----------
async function viewRelease() {
  const r = await release();
  const src = r.sources || {};
  const countries = r.events_by_country || {};
  const cards = r.release.map((c, i) => candidateCard(c, i + 1)).join("");
  const watch = Object.entries(r.watchlist || {}).map(([k, c]) => candidateCard(c, null, k)).join("");
  const ch = r.changes;
  let changes = `<p class="muted">Предыдущий срез для сравнения не задан.</p>`;
  if (ch) {
    const nameOf = (id) => (r.ranking.find((x) => x.id === id) || r.release.find((x) => x.id === id) || { name: id }).name;
    changes = `<p>Сравнение со срезом «${esc(ch.previous_label)}». В выпуск вошли: ${ch.new_in_release.map((id) => dossierLink(id, nameOf(id))).join(", ") || "—"}; выбыли: ${ch.dropped_from_release.map((id) => esc(id)).join(", ") || "—"}.</p>
    <div class="table-wrap"><table><thead><tr><th>Кандидат</th><th class="num">Приоритет было</th><th class="num">стало</th><th class="num">Δ</th><th>Маршрут было → стало</th><th>Какое событие изменило</th></tr></thead><tbody>
    ${ch.candidates.slice(0, 15).map((x) => `<tr><td>${dossierLink(x.candidate, x.name)}</td><td class="num">${nf(x.priority_before, 1)}</td><td class="num">${nf(x.priority_after, 1)}</td>
      <td class="num ${x.delta > 0 ? "delta-up" : x.delta < 0 ? "delta-down" : ""}">${x.delta === null ? "новый" : (x.delta > 0 ? "+" : "") + nf(x.delta, 1)}</td>
      <td>${esc(x.action_before || "—")} → ${esc(x.action_after)}</td>
      <td class="small">${x.caused_by.slice(0, 2).map((e) => `<a href="${esc(e.url)}" target="_blank" rel="noopener">${esc(e.event_date)} · ${esc(e.title.slice(0, 70))}</a>`).join("<br>") || "<span class='muted'>пересчёт баллов</span>"}</td></tr>`).join("")}
    </tbody></table></div>`;
  }
  view.innerHTML = `
    <h1>Выпуск радара</h1>
    <p class="lead">Срез «${esc(r.label)}», период ${esc(r.period.from)} — ${esc(r.period.to)}, построен ${esc(r.run_at)}.
      События I/II фазы (включая совмещённые) и регистрационные события в США, Японии и Китае, склеенные по молекуле.</p>
    <div class="kpis">
      <div class="kpi"><b data-count="${src.ctgov ? src.ctgov.records : ""}">${nf(src.ctgov && src.ctgov.records)}</b><span>записей CT.gov</span></div>
      <div class="kpi"><b data-count="${r.counts.events}">${nf(r.counts.events)}</b><span>событий после дедупликации</span></div>
      <div class="kpi"><b data-count="${r.counts.candidates}">${nf(r.counts.candidates)}</b><span>кандидатов (молекул)</span></div>
      <div class="kpi"><b data-count="${r.counts.novel_candidates}">${nf(r.counts.novel_candidates)}</b><span>новых молекул</span></div>
      <div class="kpi"><b data-count="${countries.US || 0}/${countries.JP || 0}/${countries.CN || 0}">${nf(countries.US)} / ${nf(countries.JP)} / ${nf(countries.CN)}</b><span>событий US / JP / CN</span></div>
      <div class="kpi"><b data-count="${r.counts.manual_review_pairs}">${nf(r.counts.manual_review_pairs)}</b><span>пар на ручную проверку склейки</span></div>
    </div>
    ${sourceStatus(src)}
    <h2>Топ-5 кандидатов выпуска</h2>
    <div class="grid g3">${cards || "<p class='muted'>В периоде нет новых молекул.</p>"}</div>
    <h2>Отслеживаемые командой</h2>
    <p class="lead">Досье команды прикрепляются к кандидатам по алиасам. Исследования из списка отслеживания попадают в каждый срез, но учитываются только события с датой не позже конца периода.</p>
    <div class="grid g2">${watch || "<p class='muted'>Нет.</p>"}</div>
    <h2>Что изменилось с прошлого среза</h2>${changes}`;
}
function sourceStatus(src) {
  const items = [];
  for (const [k, v] of Object.entries(src)) {
    if (!v || typeof v !== "object") continue;
    const err = v.error ? `<span class="badge b-снизить">недоступен</span> ${esc(v.error)}` : `<span class="badge b-разработка">ок</span>`;
    const n = v.records ?? v.events ?? "";
    items.push(`<span class="chip">${esc(k)}: ${err} ${n !== "" ? nf(n) : ""}</span>`);
  }
  return `<div class="pill-row small">Источники: ${items.join("")}</div>`;
}
function candidateCard(c, rank, watchKey) {
  return `<div class="card cand-card" data-route="${esc(c.action)}">
    <div class="title"><span class="name">${rank ? rank + ". " : ""}${dossierLink(c.id, c.name)}</span>${actionBadge(c.action)}</div>
    <div class="meta">${esc(c.max_phase)} · ${esc(c.modality)} · ${esc((c.areas || []).join(", "))} · ${esc((c.countries || []).join("/"))}</div>
    <div class="meta">Алиасы: ${esc(c.aliases.join(", "))}</div>
    <div>${esc(c.main_reason)}</div>
    ${intervalBar(c.queue)}
    <div class="pill-row">${queueBadge(c.queue)} <span class="chip">приоритет ${nf(c.priority, 1)}</span>
      ${watchKey ? `<span class="chip">досье команды: ${esc(watchKey)}</span>` : ""}
      ${(c.stop_factors || []).map((s) => `<span class="chip">стоп: ${esc(s)}</span>`).join("")}</div>
  </div>`;
}

async function viewCandidates(params) {
  const q = new URLSearchParams(params);
  const qs = q.toString();
  const data = await api(`/snapshots/${state.snap}/candidates?limit=100&${qs}`);
  const opt = (name, vals, cur) => `<select name="${name}"><option value="">все</option>${vals.map((v) => `<option ${v === cur ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>`;
  view.innerHTML = `
    <h1>Кандидаты</h1>
    <p class="lead">Все новые молекулы среза, по убыванию приоритета маршрута. Интервал — шкала 0–100 очереди экспертизы.</p>
    <form class="filters" id="cf">
      <label>Поиск <input name="q" value="${esc(q.get("q") || "")}" placeholder="код, МНН, спонсор, показание"></label>
      <label>Маршрут ${opt("action", ["разработка", "лицензирование", "производство", "наблюдать", "снизить приоритет"], q.get("action"))}</label>
      <label>Модальность ${opt("modality", ["small_molecule", "peptide", "antibody", "biologic_other", "cell_gene", "other", "unknown"], q.get("modality"))}</label>
      <label>Страна ${opt("country", ["US", "JP", "CN"], q.get("country"))}</label>
      <button>Применить</button>
    </form>
    <p class="muted small">Найдено: ${nf(data.total)} (показаны первые 100)</p>
    <div class="table-wrap"><table><thead><tr><th>Кандидат</th><th>Фаза</th><th>Модальность</th><th>Направление</th><th>Страны</th><th>Маршрут</th><th class="num">Приоритет</th><th>Шкала 0–100</th><th>Очередь</th></tr></thead><tbody>
    ${data.items.map((c) => `<tr class="click" data-id="${esc(c.id)}"><td><b>${esc(c.name)}</b><div class="meta">${esc(c.aliases.slice(0, 3).join(", "))}</div></td>
      <td>${esc(c.max_phase)}</td><td>${esc(c.modality)}</td><td>${esc(c.areas.join(", "))}</td><td>${esc(c.countries.join("/"))}</td>
      <td>${actionBadge(c.action)}</td><td class="num">${nf(c.priority, 1)}</td>
      <td class="num">${nf(c.queue.s_min, 1)}–${nf(c.queue.s_max, 1)}</td><td>${queueBadge(c.queue)}</td></tr>`).join("")}
    </tbody></table></div>`;
  document.getElementById("cf").addEventListener("submit", (e) => {
    e.preventDefault();
    const p = new URLSearchParams(new FormData(e.target));
    for (const [k, v] of [...p]) if (!v) p.delete(k);
    location.hash = "#/candidates?" + p.toString();
  });
  view.querySelectorAll("tr.click").forEach((tr) => tr.addEventListener("click", () => { location.hash = "#/dossier/" + encodeURIComponent(tr.dataset.id); }));
}

async function viewEvents(params) {
  const q = new URLSearchParams(params);
  const data = await api(`/snapshots/${state.snap}/events?limit=300&${q.toString()}`);
  const types = data.types;
  view.innerHTML = `
    <h1>События</h1>
    <p class="lead">Каждое событие несёт три даты: события, публикации в источнике и загрузки радаром, и ссылку на первоисточник.</p>
    <form class="filters" id="ef">
      <label>Тип <select name="type"><option value="">все</option>${Object.entries(types).map(([k, v]) => `<option value="${k}" ${q.get("type") === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
      <label>Страна <select name="country"><option value="">все</option>${["US", "JP", "CN"].map((c) => `<option ${q.get("country") === c ? "selected" : ""}>${c}</option>`).join("")}</select></label>
      <label>С <input type="date" name="date_from" value="${esc(q.get("date_from") || "")}"></label>
      <label>По <input type="date" name="date_to" value="${esc(q.get("date_to") || "")}"></label>
      <label>Поиск <input name="q" value="${esc(q.get("q") || "")}" placeholder="препарат или название"></label>
      <button>Применить</button>
    </form>
    <p class="muted small">Найдено: ${nf(data.total)} (показаны первые 300)</p>
    <div class="table-wrap"><table><thead><tr><th>Событие</th><th>Тип</th><th>Фаза</th><th>Вмешательства</th><th>Страны</th><th>Даты: событие / публикация / загрузка</th></tr></thead><tbody>
    ${data.items.map((e) => `<tr><td><a href="${esc(e.source.url)}" target="_blank" rel="noopener">${esc(e.title)}</a><div class="meta">${esc(e.source.record_id)} · ${esc(e.sponsor || "")}${e.details && e.details.why_stopped ? " · причина: " + esc(e.details.why_stopped) : ""}</div></td>
      <td>${esc(types[e.type] || e.type)}${e.stop_reason ? `<div class="meta">${esc(e.stop_reason)}</div>` : ""}</td><td>${esc(e.phase)}</td>
      <td class="small">${(e.candidate_ids && e.candidate_ids.length ? e.candidate_ids : []).map((id) => dossierLink(id)).join(", ") || esc(e.interventions.slice(0, 4).join(", "))}</td>
      <td>${esc(e.countries.join("/"))}</td>
      <td class="dates">${esc(e.event_date || "—")} / ${esc(e.source.published_at || "—")} / ${esc((e.source.fetched_at || "").slice(0, 10))}</td></tr>`).join("")}
    </tbody></table></div>`;
  document.getElementById("ef").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const p = new URLSearchParams(new FormData(ev.target));
    for (const [k, v] of [...p]) if (!v) p.delete(k);
    location.hash = "#/events?" + p.toString();
  });
}

async function viewDossier(cid) {
  const d = await api(`/snapshots/${state.snap}/candidates/${encodeURIComponent(cid)}/dossier`);
  const c = d.candidate, s = d.sections, h = s.product_hypothesis, sc = d.scale;
  const ctx = d.rf_context || {};
  const domains = sc ? Object.entries(sc.contributions).map(([k, v]) => `<tr><td>${esc(v.label)}</td><td class="num">${nf(v.weight)}</td>
      <td class="num">${v.lo === null ? "нет данных" : nf(v.lo, 2) + (v.hi !== v.lo ? "–" + nf(v.hi, 2) : "")}</td>
      <td class="num">${nf(v.from, 2)}–${nf(v.to, 2)}</td><td>${esc(v.basis)}</td><td class="small">${esc(v.why)}</td></tr>`).join("") : "";
  const trials = s.drug_and_regimen.trials.map((t) => `<tr><td><a href="${esc(t.url)}" target="_blank" rel="noopener">${esc(t.nct_id)}</a></td><td>${esc(t.phase)}</td><td>${esc(t.status)}</td><td class="num">${nf(t.enrollment)}</td><td>${esc(t.allocation || "")}</td><td>${esc(t.countries.join("/"))}</td><td class="small">${esc(t.title)}</td></tr>`).join("");
  const evidence = s.clinical_evidence.map((f) => `<li>${esc(f.text)} — <a href="${esc(f.url)}" target="_blank" rel="noopener">${esc(f.source)}</a> <span class="dates">${esc(f.event_date || "—")} / ${esc(f.published_at || "—")} / ${esc((f.fetched_at || "").slice(0, 10))}</span></li>`).join("");
  const team = d.team_dossier;
  let teamHtml = "";
  if (team) {
    const rows = (team.steps || []).map((st) => `<tr><td><b>${esc(st.step)}</b></td><td>${esc(st.established)}</td><td class="small">${esc(st.source)}</td><td class="small">${esc(st.decision)}</td></tr>`).join("")
      + (team.rows || []).map((r) => `<tr><td><b>${esc(r.question)}</b></td><td>${esc(r.data)}</td><td class="small">${esc(r.implication)}</td><td class="small">${esc(r.check)}</td></tr>`).join("");
    teamHtml = `<h2>Досье команды: ${esc(team.title)}</h2><p class="lead">${esc(team.subtitle)}</p>
      <div class="table-wrap"><table><thead><tr><th>Шаг</th><th>Установлено или рассчитано</th><th>Источник</th><th>Решение / проверка</th></tr></thead><tbody>${rows}</tbody></table></div>`;
  }
  const comp = s.comparators;
  const compHtml = comp ? `<h2>Конкуренты и опорные КИ (справочник организаторов)</h2>
    <p class="lead">Состояние: ${esc(comp.states.join(", "))}. ${esc(comp.note || "")}</p>
    <div class="table-wrap"><table><thead><tr><th>КИ</th><th>Фаза</th><th>Состояние</th><th class="num">N</th><th>Схема vs контроль</th><th>Прогрессирование</th><th>OS</th><th>Безопасность</th></tr></thead><tbody>
    ${comp.trials.map((t) => `<tr><td><b>${esc(t.id)}</b> ${esc(t.name)}<div class="meta">${esc(t.publications)}</div></td><td>${esc(t.phase)}</td><td class="small">${esc(t.disease_state)}</td><td class="num">${nf(t.n)}</td>
      <td class="small">${esc(t.experimental)}<br><span class="muted">vs ${esc(t.control)}</span></td><td class="small">${esc(t.progression_endpoint)}: ${esc(t.progression_result)}</td><td class="small">${esc(t.os)}</td><td class="small">${esc(t.safety)}</td></tr>`).join("")}
    </tbody></table></div>
    <details><summary>Онкостатистика РФ 2024 (Каприн и соавт., табл. 51)</summary><ul>${comp.rf_2024.map((x) => `<li>${esc(x.indicator)}: <b>${nf(x.value, 1)}</b> ${esc(x.unit)} <a href="${esc(x.source)}" target="_blank" rel="noopener">с. ${esc(x.page)}</a></li>`).join("")}</ul></details>` : "";
  let demandHtml = "";
  const dm = s.rf_demand_monthly;
  if (dm) {
    demandHtml = `<h3>Помесячная модель спроса (вводы команды)</h3>${demandYears(dm)}
      <p><a href="#/calc">Открыть редактируемый расчёт →</a></p>`;
  } else if (s.rf_demand) {
    demandHtml = `<pre class="small">${esc(JSON.stringify(s.rf_demand.scenarios.base.years, null, 1))}</pre>`;
  } else demandHtml = `<p class="muted">Расчёт не выполнен: нет параметров РФ (см. пробелы).</p>`;
  view.innerHTML = `
    <p class="small"><a href="#/release">← выпуск</a></p>
    <div class="section-title"><h1>${esc(c.name)}</h1><button class="ghost" id="md">Скачать досье (.md)</button></div>
    <p class="meta">Алиасы: ${esc(c.aliases.join(", "))} · ${esc(c.modality)} · ${esc(c.areas.join(", "))} · макс. фаза ${esc(c.max_phase)} · страны ${esc(c.countries.join("/"))} · спонсоры ${esc(c.sponsors.join(", "))}</p>
    <p class="meta">Срез «${esc(d.snapshot.label)}» (${esc(d.snapshot.period.from)}…${esc(d.snapshot.period.to)})${d.watchlist ? " · в списке отслеживания команды" : ""}</p>
    <div class="rec">
      <div class="card"><h3>Рекомендация по маршруту: ${actionBadge(h.action)}</h3>
        <dl><dt>Главное основание</dt><dd>${esc(h.main_reason)}</dd><dt>Основной риск</dt><dd>${esc(h.main_risk)}</dd>
        <dt>Условие пересмотра</dt><dd>${esc(h.revision_trigger)}</dd>
        <dt>Приоритет / балл / покрытие</dt><dd>${nf(h.priority, 1)} / ${nf(h.score, 1)} / ${pct(h.coverage)}</dd>
        ${h.stop_factors.length ? `<dt>Стоп-факторы</dt><dd>${esc(h.stop_factors.join("; "))}</dd>` : ""}
        ${ctx.team_action ? `<dt>Решение команды</dt><dd>${esc(ctx.team_action)}</dd>` : ""}</dl></div>
      <div class="card"><h3>Очередь экспертизы: ${queueBadge(sc)}</h3>${intervalBar(sc)}
        <p class="small muted">Допуск: ${esc(sc && sc.admission)}. Пропущенный домен даёт от 0 до полного веса — середина интервала не заменяет данные.</p></div>
    </div>
    <h2>Шкала по доменам</h2>
    <div class="table-wrap"><table><thead><tr><th>Домен</th><th class="num">Вес</th><th class="num">Оценка 0–4</th><th class="num">Вклад</th><th>Основание</th><th>Почему</th></tr></thead><tbody>${domains}</tbody></table></div>
    <h2>1. Когорта пациентов</h2><p>${esc(s.cohort || "— пробел, см. ниже")}</p>${ctx.cohort_source ? `<p class="meta">Источник: ${esc(ctx.cohort_source)}</p>` : ""}
    <h2>2. Препарат и схема</h2>
    <div class="table-wrap"><table><thead><tr><th>NCT</th><th>Фаза</th><th>Статус</th><th class="num">N</th><th>Дизайн</th><th>Страны</th><th>Название</th></tr></thead><tbody>${trials || "<tr><td colspan=7 class='muted'>Нет исследований CT.gov</td></tr>"}</tbody></table></div>
    <p><b>Компаратор в РФ:</b> ${esc(s.drug_and_regimen.comparator_rf || "— не указан")}</p>
    <h2>3. Клинические доказательства</h2><p class="small muted">Дата события / публикации / загрузки</p><ul>${evidence}</ul>
    <h2>4. Потребность и выручка в РФ</h2>${demandHtml}
    <h2>5. Продуктовая гипотеза, права и патенты</h2>
    <p>${esc(h.rights_and_patents || "Патенты и права не проверены (пробел).")}</p>${ctx.patents_source ? `<p class="meta">Источник: ${esc(ctx.patents_source)}</p>` : ""}
    ${compHtml}${teamHtml}
    <h2>Пробелы в данных</h2><ul class="gap-list">${d.gaps.map((g) => `<li>${esc(g)}</li>`).join("") || "<li>Нет</li>"}</ul>
    ${d.merge_evidence.length ? `<details><summary>Почему записи объединены в одного кандидата (${d.merge_evidence.length})</summary><ul>${d.merge_evidence.map((m) => `<li>${esc(m.a)} ↔ ${esc(m.b)}: ${esc(m.why)}</li>`).join("")}</ul></details>` : ""}`;
  document.getElementById("md").addEventListener("click", async () => {
    const r = await api(`/snapshots/${state.snap}/candidates/${encodeURIComponent(cid)}/dossier?format=md`);
    const blob = new Blob([r.markdown], { type: "text/markdown;charset=utf-8" });
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `dossier_${cid}.md`; a.click();
  });
}
function demandYears(dm) {
  return `<div class="table-wrap"><table><thead><tr><th>Год</th><th class="num">Новые старты</th><th class="num">Пациенто-месяцы</th><th class="num">Упаковки</th><th class="num">Оборот, ₽</th><th class="num">Условные ед.</th><th class="num">Условный оборот, ₽</th></tr></thead><tbody>
    ${dm.years.map((y, i) => { const cv = (dm.conventional || [])[i] || {}; return `<tr><td>${y.year}</td><td class="num">${nf(y.new, 1)}</td><td class="num">${nf(y.patient_months, 1)}</td><td class="num">${nf(y.packs, 1)}</td><td class="num">${nf(y.revenue_rub)}</td><td class="num">${nf(cv.units, 1)}</td><td class="num">${nf(cv.revenue_rub)}</td></tr>`; }).join("")}
  </tbody></table></div>${dm.missing.length ? `<p class="note">Не заполнены вводы: ${esc(dm.missing.join(", "))} — расчёт остановлен на этом шаге.</p>` : ""}`;
}

// ---------- Расчёт РФ ----------
const DEMAND_FIELDS = [
  ["annual_new_entries", "IN01", "Новые входы в линию, чел./год"], ["access_share", "IN02", "Доступ к оплате, доля"],
  ["uptake_share", "IN03", "Доля назначений, доля"], ["months_on_therapy", "IN04", "Время на терапии, мес."],
  ["launch_year", "IN05", "Год запуска"], ["launch_month", "IN06", "Месяц запуска (1–12)"],
  ["mg_per_dose", "IN07", "мг на приём"], ["doses_per_day", "IN08", "Приёмов в сутки"],
  ["mg_per_unit", "IN09", "мг в единице формы"], ["units_per_pack", "IN10", "Единиц в упаковке"],
  ["net_price_per_pack", "IN11", "Чистая цена упаковки, ₽"], ["conventional_price_per_patient_month", "v0.5", "Цена условного пациенто-месяца, ₽"],
  ["horizon_years", "", "Горизонт, лет"],
];
const DEAL_FIELDS = [
  ["net_price_rub", "Чистая цена, ₽ / усл. упаковка"], ["uptake_share", "Доля назначений"], ["launch_year", "Год запуска"],
  ["access_share", "Доля доступа"], ["annual_new_entries", "Новые входы, чел./год"], ["months_on_therapy", "Длительность курса, мес."],
  ["royalty_share", "Роялти, доля выручки"], ["variable_cost_rub", "Переменные затраты, ₽/уп."], ["upfront_mrub", "Аванс, млн ₽"],
  ["preparation_mrub", "Подготовка, млн ₽"], ["fixed_cost_mrub_per_year", "Постоянные расходы, млн ₽/год"], ["discount_rate", "Ставка дисконтирования"],
];
async function viewCalc() {
  const [teamData, meth, rel] = await Promise.all([api("/team"), state.method ? state.method : api("/methodology"), release()]);
  state.method = meth;
  const inputs = Object.fromEntries((teamData.demand_inputs_bms || []).map((r) => [r.code, r]));
  const bms = (rel.watchlist || {})["bms-986365"];
  const base = meth.license_scenarios.base;
  const defaults = { annual_new_entries: 2000, access_share: 0.5, uptake_share: 0.15, months_on_therapy: 6, launch_year: 2028, launch_month: 1, mg_per_dose: 300, doses_per_day: 2, mg_per_unit: 100, units_per_pack: 60, net_price_per_pack: "", conventional_price_per_patient_month: 90000, horizon_years: 3 };
  view.innerHTML = `
    <h1>Расчёт по России</h1>
    <p class="lead">Подробный расчёт для одного кандидата — <b>BMS-986365 (dezandrodeg)</b>, мКРРПЖ после одного ARPI.
      Вводы IN01–IN11 из рабочей книги команды. Все значения учебные, пока не заполнен российский ввод: источник каждого поля указан под ним.
      Измените цену, долю назначений или год запуска — внизу видно, как меняется вывод.</p>
    <h2>A. Помесячный спрос: когорта → старты → упаковки → оборот</h2>
    <form class="form card" id="dform">${DEMAND_FIELDS.map(([k, code, label]) => `<label>${code ? `<b>${code}</b> ` : ""}${esc(label)}
      <input name="${k}" type="number" step="any" value="${defaults[k]}">${inputs[code] ? `<span class="src">${esc((inputs[code].basis || "").slice(0, 140))}</span>` : ""}</label>`).join("")}
      <div><button>Пересчитать спрос</button></div></form>
    <div id="dres"></div>
    <h2>B. Сделка: лицензия BMS-986365 и пересчёт вывода</h2>
    <div class="filters"><label>Сценарий <select id="dscen"><option value="base">базовый</option><option value="low">низкий</option><option value="high">высокий</option></select></label></div>
    <form class="form card" id="lform">${DEAL_FIELDS.map(([k, label]) => `<label>${esc(label)}<input name="${k}" type="number" step="any" placeholder="${base[k]}"></label>`).join("")}
      <div><button>Пересчитать вывод</button> <button type="button" class="ghost" id="lreset">Сбросить</button></div></form>
    <p class="small muted">Пустое поле — значение сценария (подсказка в поле). Сценарии и формулы: лист «Сценарий лицензии» v0.5, дата оценки 30.06.2025.</p>
    <div id="lres"></div>
    <h2>C. Фармакоэкономика (формулы организаторов)</h2>
    <div class="grid g2" id="pe"></div>`;
  const dform = document.getElementById("dform");
  const runDemand = async () => {
    const fd = new FormData(dform); const inp = {};
    for (const [k] of DEMAND_FIELDS) { const v = fd.get(k); inp[k] = v === "" ? null : Number(v); }
    for (const k of ["months_on_therapy", "launch_year", "launch_month", "horizon_years"]) if (inp[k] !== null) inp[k] = Math.round(inp[k]);
    const box = document.getElementById("dres");
    try {
      const r = await api("/demand", { method: "POST", body: { inputs: inp } });
      const ready = Object.entries(r.readiness).map(([k, v]) => `<span class="chip">${v ? "✓" : "✗"} ${esc({ duration: "длительность", regimen: "режим", unit: "единица формы", pack: "фасовка", price: "цена", starts: "старты" }[k])}</span>`).join("");
      const m = r.months.slice(0, 12);
      box.innerHTML = `<div class="pill-row small">Готовность вводов: ${ready} · стартов в месяц: <b>${nf(r.monthly_starts, 2)}</b></div>${demandYears(r)}
        <details open><summary>Первые 12 месяцев</summary><div class="table-wrap"><table><thead><tr><th>Месяц</th><th class="num">Дней</th><th class="num">Новые</th><th class="num">Продолжают</th><th class="num">На терапии</th><th class="num">Потребность, мг</th><th class="num">Ед. формы</th><th class="num">Новые упаковки</th><th class="num">Оборот, ₽</th></tr></thead><tbody>
        ${m.map((x) => `<tr><td>${esc(x.label)}</td><td class="num">${x.days}</td><td class="num">${nf(x.new, 2)}</td><td class="num">${nf(x.continuing, 2)}</td><td class="num">${nf(x.on_therapy, 2)}</td><td class="num">${nf(x.mg)}</td><td class="num">${nf(x.units)}</td><td class="num">${nf(x.packs, 2)}</td><td class="num">${nf(x.revenue_rub)}</td></tr>`).join("")}</tbody></table></div></details>
        <p class="small muted">Пациент входит 1-го числа, лечится без пауз заданное число месяцев. Упаковки выдаются целыми на пациента, остаток переносится между месяцами курса. Цена упаковки IN11 пуста, пока нет документа: оборот по физическим упаковкам не считается. Условный режим v0.5: 1 пациенто-месяц = 1 условная упаковка.</p>`;
    } catch (e) { box.innerHTML = errorBox(e); }
  };
  dform.addEventListener("submit", (e) => { e.preventDefault(); runDemand(); });
  runDemand();

  const lform = document.getElementById("lform");
  const runDeal = async () => {
    const fd = new FormData(lform); const ov = {};
    for (const [k] of DEAL_FIELDS) { const v = fd.get(k); if (v !== "") ov[k] = Number(v); }
    const scen = document.getElementById("dscen").value;
    const box = document.getElementById("lres");
    try {
      const r = bms
        ? await api(`/snapshots/${state.snap}/candidates/${encodeURIComponent(bms.id)}/recalc`, { method: "POST", body: { scenario: scen, overrides: ov } })
        : { after: { deal: await api("/deal", { method: "POST", body: { scenario: scen, overrides: ov } }) }, before: null, changes: [], explanation: ["Кандидат BMS-986365 не найден в срезе — показан расчёт сделки без шкалы."] };
      const a = r.after.deal;
      if (!a.ok) { box.innerHTML = `<div class="err">${esc((a.errors || []).join("; "))}</div>`; return; }
      box.innerHTML = `
        <div class="kpis">
          <div class="kpi"><b>${mrub(a.launch_year_revenue_mrub)}</b><span>выручка в год запуска</span></div>
          <div class="kpi"><b>${mrub(a.max_upfront_mrub)}</b><span>предельный аванс</span></div>
          <div class="kpi"><b>${mrub(a.contribution_after_upfront_mrub)}</b><span>вклад после аванса</span></div>
          <div class="kpi"><b>${rub(a.breakeven_price_rub)}</b><span>безубыточная цена</span></div>
          <div class="kpi"><b>${nf(a.threshold_flow_ceil)}</b><span>порог новых входов / год</span></div>
          <div class="kpi"><b>${esc(a.next_step)}</b><span>следующий шаг по сделке</span></div>
        </div>
        <div class="card"><h3>Как поменялся вывод</h3><ul class="explain">${r.explanation.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>
          ${r.after.scale ? intervalBar(r.after.scale) + `<div class="pill-row">${queueBadge(r.after.scale)}</div>` : ""}</div>
        <details><summary>Годовой план и дисконтирование</summary><div class="table-wrap"><table><thead><tr><th>Год</th><th class="num">Усл. упаковки</th><th class="num">Выручка, млн ₽</th><th class="num">Удельный вклад, млн ₽</th><th class="num">Пост. расходы, млн ₽</th><th class="num">DF</th><th class="num">Упаковки × DF</th></tr></thead><tbody>
        ${a.rows.map((x) => `<tr><td>${x.year}</td><td class="num">${nf(x.units, 1)}</td><td class="num">${nf(x.revenue_mrub, 3)}</td><td class="num">${nf(x.unit_contribution_mrub, 3)}</td><td class="num">${nf(x.fixed_mrub, 2)}</td><td class="num">${nf(x.df, 4)}</td><td class="num">${nf(x.pv_units, 1)}</td></tr>`).join("")}</tbody></table></div>
        <p class="small muted">Предельный аванс = Σ упаковки×DF × (цена×(1−роялти) − перем. затраты) − PV(пост. расходов) − подготовка. Потоки — на 31.12, дисконт от даты оценки.</p></details>`;
    } catch (e) { box.innerHTML = errorBox(e); }
  };
  lform.addEventListener("submit", (e) => { e.preventDefault(); runDeal(); });
  document.getElementById("lreset").addEventListener("click", () => { lform.reset(); runDeal(); });
  document.getElementById("dscen").addEventListener("change", () => {
    const sc = meth.license_scenarios[document.getElementById("dscen").value];
    lform.querySelectorAll("input").forEach((i) => { i.placeholder = sc[i.name]; }); runDeal();
  });
  runDeal();
  renderPharmaco();
}

function renderPharmaco() {
  const box = document.getElementById("pe");
  const blocks = [
    { kind: "funnel", title: "Кейс 2. Воронка: от группы к стартам", fields: [["base", "Исходная группа", 10000], ["s1", "Пригодный тест", 0.7], ["s2", "Нужный вариант", 0.12], ["s3", "Клинические критерии", 0.6], ["s4", "Начало терапии", 0.8]],
      build: (v) => ({ base: v.base, steps: [{ label: "пригодный тест", share: v.s1 }, { label: "нужный вариант", share: v.s2 }, { label: "клинические критерии", share: v.s3 }, { label: "начало терапии", share: v.s4 }] }),
      show: (r) => r.map((x) => `${esc(x.step)}: <b>${nf(x.n, 1)}</b>`).join("<br>") },
    { kind: "icer", title: "Кейс 3. CER и ICER", fields: [["cost_ref", "Затраты A, ₽", 1200000], ["effect_ref", "Эффект A, годы жизни", 2], ["cost_new", "Затраты Б, ₽", 1800000], ["effect_new", "Эффект Б, годы жизни", 2.5]],
      build: (v) => v, show: (r) => `CER A: <b>${rub(r.cer_ref)}</b> за год жизни<br>CER Б: <b>${rub(r.cer_new)}</b><br>ICER: <b>${rub(r.icer)}</b> за доп. год жизни<br>${esc(r.position)}` },
    { kind: "qaly", title: "QALY на пациента", fields: [["pf_years", "Лет без прогрессирования", 1.5], ["pp_years", "Лет после прогрессирования", 1], ["u_pf", "Utility без прогр.", 0.8], ["u_pp", "Utility после", 0.6], ["ae_loss", "Потери из-за НЯ", 0]],
      build: (v) => v, show: (r) => `QALY: <b>${nf(r.qaly, 3)}</b>` },
    { kind: "cycles", title: "Кейс 4. Пациенто-циклы", fields: [["starts", "Начали лечение", 100], ["c2", "Доля на 2-м цикле", 0.8], ["c3", "Доля на 3-м цикле", 0.6]],
      build: (v) => ({ starts: v.starts, continuation: [1, v.c2, v.c3] }), show: (r) => `Пациенто-циклов: <b>${nf(r.patient_cycles, 1)}</b> (при 1 уп./цикл — столько же упаковок)` },
    { kind: "budget", title: "Влияние на бюджет за год", fields: [["eligible", "Подходящие пациенты", 1000], ["switch_share", "Доля замещения", 0.2], ["extra_cost_per_patient", "Доп. затраты на пациента, ₽", 300000]],
      build: (v) => v, show: (r) => `На новой схеме: <b>${nf(r.patients_on_new)}</b><br>Доп. бюджет: <b>${rub(r.extra_budget_rub)}</b>` },
    { kind: "cagr", title: "Кейс 1. CAGR", fields: [["n_start", "N в начале", 58847], ["n_end", "N в конце", 59405], ["years", "Лет между наблюдениями", 1]],
      build: (v) => v, show: (r) => `CAGR: <b>${r.cagr === null ? "не рассчитывается" : pct(r.cagr, 2)}</b>` },
  ];
  box.innerHTML = blocks.map((b, i) => `<form class="card" data-i="${i}"><h3>${esc(b.title)}</h3><div class="form">${b.fields.map(([k, l, v]) => `<label>${esc(l)}<input name="${k}" type="number" step="any" value="${v}"></label>`).join("")}</div>
    <p><button>Посчитать</button></p><div class="res"></div></form>`).join("")
    + `<p class="small muted">Учебные числа организаторов (DOCX и лист «Пример ФЭ»). Для CAGR: 58 847 случаев C61 в 2023 г. и 59 405 пациентов, взятых на учёт в 2024 г., — разные знаменатели. Пример показывает механику, а не тренд.</p>`;
  box.querySelectorAll("form").forEach((f) => {
    const b = blocks[Number(f.dataset.i)];
    const go = async () => {
      const v = Object.fromEntries([...new FormData(f)].map(([k, x]) => [k, Number(x)]));
      try { f.querySelector(".res").innerHTML = b.show(await api("/pharmacoecon", { method: "POST", body: { kind: b.kind, args: b.build(v) } })); }
      catch (e) { f.querySelector(".res").innerHTML = errorBox(e); }
    };
    f.addEventListener("submit", (e) => { e.preventDefault(); go(); });
    go();
  });
}

// ---------- Шкала ----------
async function viewScale() {
  const meth = state.method || (state.method = await api("/methodology"));
  const doms = Object.keys(meth.weights);
  const profiles = [
    ["Все на среднем уровне", [2, 2, 2, 2, 2, 2]], ["Сильная клиника", [4, 1, 2, 1, 2, 2]], ["Неизвестна экономика", [2, 2, 2, null, 2, 2]],
    ["Нет права на действие", [4, 4, 4, 4, 0, 4]], ["BMS-986365 · лицензия", [[1, 2], null, null, null, null, null]], ["Все верхние ориентиры", [4, 4, 4, 4, 4, 4]],
  ];
  view.innerHTML = `
    <h1>Шкала 0–100: очередь экспертизы</h1>
    <p class="lead">Методика команды: шесть доменов с весами из 100, оценка каждого 0–4, неизвестное хранится коридором.
      Вклад домена = вес × оценка / 4. Пропуск даёт от 0 до полного веса. Подтверждённый ноль в клинике, правах или исполнении — стоп маршрута.
      Пороги ${meth.thresholds.join(" и ")}. Если интервал пересекает порог — «уточнить решающий факт».</p>
    <form class="card" id="sf"><div class="table-wrap"><table><thead><tr><th>Домен</th><th class="num">Вес</th><th>Нижняя оценка 0–4</th><th>Верхняя оценка 0–4</th></tr></thead><tbody>
      ${doms.map((d) => `<tr><td>${esc(meth.labels[d])}</td><td class="num"><input name="w_${d}" type="number" step="any" value="${meth.weights[d]}" style="width:80px"></td>
        <td><input name="lo_${d}" type="number" min="0" max="4" step="0.5" value="2"></td><td><input name="hi_${d}" type="number" min="0" max="4" step="0.5" value="2"></td></tr>`).join("")}
    </tbody></table></div>
    <p class="pill-row small">Профили: ${profiles.map((p, i) => `<button type="button" class="ghost" data-p="${i}">${esc(p[0])}</button>`).join("")}</p>
    <p><button>Оценить</button> <span class="small muted">Пустые поля — нет данных.</span></p></form>
    <div id="sres"></div>
    <h2>Денежная шкала экономики</h2>
    <p>Вклад маршрута при успехе переводится в 0–4 линейно между порогами ${meth.money_scale_mrub.join(" и ")} млн ₽ (12,5 млн ₽ → 1, 25 → 2, 37,5 → 3) с насыщением. Пороги — допущение команды, их согласует инвесткомитет.</p>`;
  const f = document.getElementById("sf");
  f.querySelectorAll("[data-p]").forEach((b) => b.addEventListener("click", () => {
    const vals = profiles[Number(b.dataset.p)][1];
    doms.forEach((d, i) => {
      const v = vals[i];
      f.elements["lo_" + d].value = v === null ? "" : Array.isArray(v) ? v[0] : v;
      f.elements["hi_" + d].value = v === null ? "" : Array.isArray(v) ? v[1] : v;
    });
    f.requestSubmit();
  }));
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const scores = {}, weights = {};
    for (const d of doms) {
      weights[d] = Number(f.elements["w_" + d].value);
      const lo = f.elements["lo_" + d].value, hi = f.elements["hi_" + d].value;
      scores[d] = lo === "" && hi === "" ? null : { lo: lo === "" ? 0 : Number(lo), hi: hi === "" ? Number(lo) : Number(hi) };
    }
    const box = document.getElementById("sres");
    try {
      const r = await api("/scale", { method: "POST", body: { scores, weights } });
      box.innerHTML = `<div class="card"><h3>Результат: ${queueBadge(r)} · допуск «${esc(r.admission)}»</h3>${intervalBar(r)}
        <div class="table-wrap"><table><thead><tr><th>Домен</th><th class="num">Вклад от</th><th class="num">до</th></tr></thead><tbody>
        ${Object.values(r.contributions).map((c) => `<tr><td>${esc(c.label)}</td><td class="num">${nf(c.from, 2)}</td><td class="num">${nf(c.to, 2)}</td></tr>`).join("")}</tbody></table></div>
        ${r.stops.length ? `<p class="err">Стоп маршрута: ${esc(r.stops.join(", "))}</p>` : ""}</div>`;
    } catch (err) { box.innerHTML = errorBox(err); }
  });
  f.requestSubmit();
}

// ---------- Справочник ----------
async function viewReference(params) {
  const ref = await api("/case/reference");
  const q = new URLSearchParams(params);
  const st = q.get("state") || "";
  const trials = ref.trials.filter((t) => !st || t.disease_state.toLowerCase().includes(st.toLowerCase()));
  view.innerHTML = `
    <h1>Справочник по раку предстательной железы</h1>
    <p class="lead">Материалы организаторов (QR на последнем слайде кейса): ${nf(ref.trials.length)} ключевых КИ, препараты, регистрация в РФ, онкостатистика 2024 и критерии ответа.
      ${esc(ref.meta.note || "")}</p>
    <div class="filters"><label>Состояние болезни <select id="rs"><option value="">все</option>${["mHSPC", "mCRPC", "нмКРРПЖ", "рецидив"].map((x) => `<option ${x === st ? "selected" : ""}>${x}</option>`).join("")}</select></label></div>
    <div class="table-wrap"><table><thead><tr><th>КИ</th><th>Фаза</th><th>Состояние / популяция</th><th class="num">N</th><th>Схема vs контроль</th><th>Прогрессирование</th><th>OS</th><th>Ограничения</th></tr></thead><tbody>
    ${trials.map((t) => `<tr><td><b>${esc(t.id)}</b> ${esc(t.name)}<div class="meta">${t.sources.map((u, i) => `<a href="${esc(u)}" target="_blank" rel="noopener">[${i + 1}]</a>`).join(" ")}</div></td><td>${esc(t.phase)}</td>
      <td class="small"><b>${esc(t.disease_state)}</b><br>${esc(t.population)}</td><td class="num">${nf(t.n)}</td><td class="small">${esc(t.experimental)}<br><span class="muted">vs ${esc(t.control)}</span></td>
      <td class="small">${esc(t.progression_endpoint)}: ${esc(t.progression_result)} <span class="chip">${esc(t.status_pfs)}</span></td><td class="small">${esc(t.os)} <span class="chip">${esc(t.status_os)}</span></td><td class="small">${esc(t.context)}</td></tr>`).join("")}
    </tbody></table></div>
    <h2>Россия, 2024</h2>
    <div class="table-wrap"><table><thead><tr><th>Показатель</th><th class="num">Значение</th><th>Единица</th><th>Источник</th></tr></thead><tbody>
    ${ref.rf_2024.map((x) => `<tr><td>${esc(x.indicator)}</td><td class="num">${nf(x.value, 1)}</td><td>${esc(x.unit)}</td><td><a href="${esc(x.source)}" target="_blank" rel="noopener">Каприн и соавт., с. ${esc(x.page)}</a></td></tr>`).join("")}</tbody></table></div>
    <p class="note">59 405 — пациенты, взятые на учёт; 65 200 — зарегистрированные ЗНО. Знаменатели не взаимозаменяемы. IV стадия ≠ M1. Контингент 343 636 не равен числу получателей системного лечения.</p>
    <h2>Регистрация в РФ (статус ГРЛС не сверен организаторами)</h2>
    <div class="table-wrap"><table><thead><tr><th>МНН / режим</th><th>Препарат и реквизиты</th><th>Показание</th><th>Уровень проверки</th></tr></thead><tbody>
    ${ref.rf_registration.map((x) => `<tr><td><b>${esc(x.inn)}</b></td><td class="small">${esc(x.product)}</td><td class="small">${esc(x.indication)}</td><td class="small">${esc(x.check_level)}</td></tr>`).join("")}</tbody></table></div>
    <details><summary>Критерии ответа и коды статусов</summary><ul>${ref.criteria.map((c) => `<li><b>${esc(c.code)}</b> — ${esc(c.name)}: ${esc(c.definition)} <span class="muted">${esc(c.context)}</span></li>`).join("")}</ul></details>`;
  document.getElementById("rs").addEventListener("change", (e) => { location.hash = "#/reference" + (e.target.value ? "?state=" + encodeURIComponent(e.target.value) : ""); });
}

// ---------- Новый срез ----------
async function viewRun() {
  const today = new Date().toISOString().slice(0, 10);
  const runs = await api("/runs");
  view.innerHTML = `
    <h1>Новый срез за выбранный период</h1>
    <p class="lead">На защите период задаёт эксперт. Радар выгружает CT.gov (I/II фаза, центры в США, Японии, Китае) и одобрения FDA за период,
      склеивает молекулы, считает баллы и сравнивает с предыдущим срезом. Ответы API кэшируются: повторный запуск воспроизводит результат.</p>
    <form class="card form" id="rf">
      <label>Начало периода<input type="date" name="date_from" required value="2026-11-01"></label>
      <label>Конец периода<input type="date" name="date_to" required value="${today}" max="${today}"></label>
      <label>Название<input name="label" placeholder="Срез эксперта"></label>
      <label>Сравнить со срезом<select name="previous"><option value="">—</option>${state.snapshots.map((s) => `<option value="${esc(s.id)}">${esc(s.label)}</option>`).join("")}</select></label>
      <label>Лимит страниц CT.gov (пусто — все)<input type="number" name="max_pages" min="1" max="200"></label>
      <div><button id="rbtn">Построить срез</button></div>
    </form>
    <div id="rlog"></div>
    <h2>Запуски в этой сессии сервера</h2>
    <div id="rlist">${runs.length ? runs.map(runRow).join("") : "<p class='muted'>Пока не было.</p>"}</div>`;
  document.getElementById("rf").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const body = { date_from: fd.get("date_from"), date_to: fd.get("date_to"), label: fd.get("label") || null, previous: fd.get("previous") || null, max_pages: fd.get("max_pages") ? Number(fd.get("max_pages")) : null };
    const box = document.getElementById("rlog");
    try {
      document.getElementById("rbtn").disabled = true;
      let job = await api("/runs", { method: "POST", body });
      while (job.status === "running") {
        box.innerHTML = `<div class="log">${esc(job.log.join("\n") || "запуск…")}</div>`;
        await new Promise((r) => setTimeout(r, 2000));
        job = await api("/runs/" + job.id);
      }
      if (job.status === "done") {
        await loadSnapshots(job.snapshot); localStorage.setItem("snap", job.snapshot);
        box.innerHTML = `<div class="ok-note">Готово: ${esc(job.snapshot)}. <a href="#/release">Открыть выпуск →</a></div><div class="log">${esc(job.log.join("\n"))}</div>`;
      } else box.innerHTML = `<div class="err">${esc(job.error)}</div><div class="log">${esc(job.log.join("\n"))}</div>`;
    } catch (err) { box.innerHTML = errorBox(err); }
    finally { const b = document.getElementById("rbtn"); if (b) b.disabled = false; }
  });
}
const runRow = (j) => `<div class="card small"><b>${esc(j.request.date_from)} … ${esc(j.request.date_to)}</b> · ${esc(j.status)} · ${esc(j.started_at)} ${j.snapshot ? "· " + esc(j.snapshot) : ""}${j.error ? " · " + esc(j.error) : ""}</div>`;

// ---------- Методология и качество ----------
async function viewMethod() {
  const [team, quality] = await Promise.all([api("/team"), fetch("/static/quality.json").then((r) => r.ok ? r.json() : null).catch(() => null)]);
  const r = state.snap ? await release() : null;
  const q = quality ? `<div class="kpis"><div class="kpi"><b>${nf(quality.passed)} / ${nf(quality.total)}</b><span>автотестов пройдено</span></div>
      <div class="kpi"><b>${esc(quality.generated_at)}</b><span>прогон тестов</span></div><div class="kpi"><b>${nf(quality.seconds, 1)} с</b><span>время прогона</span></div></div>
      <div class="table-wrap"><table><thead><tr><th>Набор тестов</th><th class="num">Пройдено</th><th class="num">Всего</th><th>Что проверяет</th></tr></thead><tbody>
      ${quality.suites.map((s) => `<tr><td>${esc(s.file)}</td><td class="num">${s.passed}</td><td class="num">${s.total}</td><td class="small">${esc(s.about || "")}</td></tr>`).join("")}</tbody></table></div>`
    : `<p class="muted">Отчёт о тестах не найден (scripts/quality_report.py).</p>`;
  view.innerHTML = `
    <h1>Методология и качество</h1>
    <h2>Конвейер</h2>
    <ol>
      <li><b>Сбор.</b> ClinicalTrials.gov API v2: интервенционные исследования I/II фазы (включая совмещённые), обновлённые в периоде, с центрами в США, Японии или Китае. openFDA: одобрения NDA/BLA и новые показания. Список отслеживания команды — по номерам NCT. Ручные события — <code>radar_inputs/manual_events.json</code>, с цитатой первоисточника (jRCT, CDE, пресс-релизы). jRCT/JPRN не парсятся: так требуют правила реестра и ответ эксперта.</li>
      <li><b>События.</b> Регистрация протокола, начало набора, результаты, завершение первичной точки, остановка (с классом причины), одобрение и новое показание. Три даты раздельно, хеш содержимого записи.</li>
      <li><b>Склейка сущностей.</b> Коды разработки, otherNames из CT.gov, словарь алиасов (zh/ja/ru), нормализация солей, форм и доз, нечёткое совпадение со справочником одобренных в США (4 361 вещество). Комбинации известных молекул не создают нового кандидата. Сомнительные пары идут на ручную проверку.</li>
      <li><b>Маршрут.</b> Пять осей — клиника, конкуренты, потребность РФ, права, реализуемость на мощностях «Изварино». Стоп-факторы. Рекомендация: разработка / лицензирование / производство / наблюдать / снизить приоритет, с основанием, риском и условием пересмотра.</li>
      <li><b>Очередь экспертизы.</b> Шкала 0–100 с интервалами (методика команды). Нет данных — коридор, а не ноль.</li>
      <li><b>Досье и расчёт РФ.</b> Пять разделов кейса, опорные КИ организаторов, пробелы явно. Помесячная модель спроса до упаковки, модель сделки, CER/ICER/QALY, влияние на бюджет.</li>
      <li><b>Сравнение срезов.</b> Новые и выбывшие кандидаты, сдвиг приоритета, событие-причина.</li>
    </ol>
    <h2>Автотесты</h2>${q}
    ${r ? `<h2>Источники текущего среза</h2><pre class="log">${esc(JSON.stringify(r.sources, null, 1))}</pre>` : ""}
    <h2>Матрица приёмки кейса (рабочая книга команды)</h2>
    <div class="table-wrap"><table><thead><tr><th>ID</th><th>Требование</th><th>Состояние на 29.11</th><th>Критерий приёмки</th></tr></thead><tbody>
    ${(team.acceptance || []).map((a) => `<tr><td>${esc(a.id)}</td><td class="small">${esc(a.requirement)}</td><td class="small"><b>${esc(a.status)}</b><br>${esc(a.evidence)}</td><td class="small">${esc(a.acceptance)}</td></tr>`).join("")}</tbody></table></div>
    <h2>Ограничения</h2>
    <ul>
      <li>CT.gov отдаёт текущую версию записи. Для исторического периода события фильтруются по датам, но поля записи (фаза, статус) — на дату загрузки.</li>
      <li>Японские и китайские национальные реестры покрываются через CT.gov (центры в JP/CN) и ручные события; автоматического парсинга jRCT и CDE нет.</li>
      <li>Модальность и терапевтическая область у одобрений FDA определяются по тексту и требуют проверки. Права и патенты в РФ/ЕАПВ проверяются вручную.</li>
      <li>Российские вводы (когорта, доступ, цена) без документов остаются пустыми — расчёт показывает, на каком шаге остановился.</li>
      <li>В рабочем конвейере нет LLM и эмбеддингов: правила и формулы воспроизводимы, им не нужна видеокарта. Модель bge-m3 выбрана бенчмарком (на CPU), но пока не встроена. LLM-разбор пресс-релизов zh/ja запланирован только с дословной цитатой источника. Подробно — docs/how_it_works.md.</li>
    </ul>`;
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
    if (needSnap && !state.snap) { view.innerHTML = `<p>Срезов пока нет. <a href="#/run">Постройте первый →</a></p>`; return; }
    const p = Object.fromEntries(new URLSearchParams(query || ""));
    if (name === "release" || !name) await viewRelease();
    else if (name === "candidates") await viewCandidates(p);
    else if (name === "events") await viewEvents(p);
    else if (name === "dossier") await viewDossier(decodeURIComponent(arg));
    else if (name === "calc") await viewCalc();
    else if (name === "scale") await viewScale();
    else if (name === "reference") await viewReference(p);
    else if (name === "run") await viewRun();
    else if (name === "method") await viewMethod();
    else view.innerHTML = `<p>Раздел не найден. <a href="#/release">На главную</a></p>`;
    view.focus({ preventScroll: true });
    // Полная хореография — при первом показе экрана для данного среза; повторные заходы
    // и смена фильтров — только короткое проявление, без каскадов.
    const key = `${name}|${state.snap}|${arg || ""}`;
    const first = !state.seen.has(key) && !query;
    state.seen.add(key);
    enter(view, 0, first ? 8 : 4);
    if (first) {
      stagger(view.querySelectorAll(".kpi, .cand-card"));
      growBars(view);
      countUp(view);
    }
  } catch (e) { view.innerHTML = errorBox(e); }
}
window.addEventListener("hashchange", route);
route();
