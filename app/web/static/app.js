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
const HINT_TAIL = " Если что-то непонятно, нажмите «Как пользоваться» рядом с заголовком раздела и пройдите инструкцию ещё раз.";
const hint = (text) => `<span class="hint" tabindex="0" role="note" data-tip="${esc(text + HINT_TAIL)}" aria-label="${esc(text + HINT_TAIL)}">?</span>`;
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
    const msg = typeof d === "string" ? d : d && d.message ? d.message
      : Array.isArray(d) ? d.map((x) => `${(x.loc || []).slice(-1)[0]}: ${x.msg}`).join("; ")
        : JSON.stringify(d || res.statusText);
    const err = new Error(msg); err.status = res.status; err.detail = d;
    throw err;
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
  // Все направления оценены точно — диапазон схлопывается в точку: рисуем маркер, а не щель.
  const point = q.s_max - q.s_min < 1.5;
  const stop = q.admission === "Стоп";
  const left = Math.max(0, q.s_min), width = Math.max(0.8, q.s_max - q.s_min);
  const range = point ? `ровно ${nf(q.s_min, 0)}` : `${nf(q.s_min, 0)}–${nf(q.s_max, 0)}`;
  const tip = `Оценка ${range} из 100. Данными подтверждено ${nf(q.coverage_pct)}% оценки. Отметки 40 и 65 — пороги очереди.${stop ? " Высокий балл не отменяет стоп: одно из направлений закрывает маршрут." : ""}`;
  return `<div class="bar ${stop ? "is-stop" : ""}" role="img" aria-label="${esc(tip)}" data-tip="${esc(tip)}">
      ${point ? `<div class="dot" style="left:${left}%"></div>` : `<div class="fill" style="left:${left}%;width:${width}%"></div>`}
      <div class="thr" style="left:40%"></div><div class="thr" style="left:65%"></div></div>
    ${legend ? `<div class="bar-legend"><span>0</span><span>${point ? "точная оценка " : ""}${range}${stop ? " · маршрут закрыт" : ""}</span><span>100</span></div>` : ""}`;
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
// Срез по умолчанию: самая свежая версия со сравнением (W01). Срез из адреса (?snap=)
// главнее локального выбора: ссылка открывает ту же версию в любом браузере (W07).
function defaultSnapshot() {
  const withDiff = state.snapshots.filter((s) => s.has_changes);
  const pool = withDiff.length ? withDiff : state.snapshots;
  return [...pool].sort((a, b) => (a.period.to + (a.version || "r1")).localeCompare(b.period.to + (b.version || "r1"))).pop()?.id || null;
}
async function loadSnapshots(selectId) {
  state.snapshots = await api("/snapshots");
  const saved = selectId || sessionStorage.getItem("snap");
  const ids = state.snapshots.map((s) => s.id);
  state.snap = ids.includes(saved) ? saved : defaultSnapshot();
  renderSnapSel();
  state.release = null;
}
function renderSnapSel() {
  snapSel.innerHTML = state.snapshots.map((s) =>
    `<option value="${esc(s.id)}" ${s.id === state.snap ? "selected" : ""}>${esc(s.label)}${s.version && s.version !== "r1" ? "" : " · исходная версия"}</option>`).join("");
}
function useSnap(id) {
  if (!id || id === state.snap) return true;
  if (!state.snapshots.some((s) => s.id === id)) return false;
  state.snap = id; state.release = null; renderSnapSel();
  return true;
}
const withSnap = (hash, snap = state.snap) => hash + (hash.includes("?") ? "&" : "?") + "snap=" + encodeURIComponent(snap);
const dossierHref = (id, snap) => withSnap("#/dossier/" + encodeURIComponent(id), snap);
snapSel.addEventListener("change", () => {
  state.snap = snapSel.value; sessionStorage.setItem("snap", state.snap); state.release = null;
  const [path, query] = (location.hash || "#/release").split("?");
  const p = new URLSearchParams(query || ""); p.set("snap", state.snap); p.delete("offset");
  location.hash = path + "?" + p.toString();
});
async function release() {
  if (!state.release || state.release.id !== state.snap) state.release = await api(`/snapshots/${state.snap}?limit=100`);
  return state.release;
}

// ---------- Выпуск ----------
const SRC_STATUS = { checked: ["dot-ok", "проверено"], has_events: ["dot-ok", "есть события"], not_checked: ["dot-none", "не проверено"], error: ["dot-err", "запрос не удался"] };
const SRC_NAME = { ctgov: "CT.gov", openfda: "FDA", watchlist: "отслеживание", manual: "Япония и Китай (вручную)", enrichment: "открытые базы", results: "первичные точки" };
function sourceChips(src) {
  return Object.entries(src || {}).filter(([k, v]) => v && typeof v === "object" && SRC_NAME[k]).map(([k, v]) => {
    const st = v.error ? "error" : (v.status || "checked");
    const [cls, label] = SRC_STATUS[st] || SRC_STATUS.checked;
    const extra = v.partial ? ", частично" : "";
    return `<span class="src"><span class="dot ${cls}"></span>${esc(SRC_NAME[k])}: ${esc(label + extra)}</span>`;
  }).join("");
}
const CAUSE_LABEL = { new: "Впервые в выпуске", "событие кандидата": "Событие кандидата", "состав выборки": "Изменился состав выборки", "метод или словарь": "Метод или словарь", "ручное решение": "Ручное решение", "уточнение данных": "Уточнение данных", "группа сравнения": "Изменилась группа сравнения", "причина не установлена": "Причина не установлена" };
function changeRow(x, prevId) {
  const causes = (x.causes || []).map((c) => `<span class="chip cause">${esc(CAUSE_LABEL[c.kind] || c.kind)}${c.axis ? ": " + esc(AXIS_RU[c.axis] || c.axis) + " " + esc(fmtAx(c.before)) + " → " + esc(fmtAx(c.after)) : ""}</span>`).join("");
  const kind = x.kind === "new" ? "Впервые в выпуске" : x.kind === "action" ? "Изменилось действие" : "Изменился приоритет";
  return `<details class="li change"><summary><b>${esc(x.name)}</b>
      <span class="${x.delta > 0 ? "delta-up" : x.delta < 0 ? "delta-down" : "muted"}">${x.delta === null ? "новый" : (x.delta > 0 ? "▲ " : "▼ ") + nf(Math.abs(x.delta), 1)}</span>
      ${x.action_before && x.action_before !== x.action_after ? `<span class="small muted">${esc(routeName(x.action_before))} →</span>` : ""}${actionBadge(x.action_after)}<span class="small muted">${esc(kind)}</span></summary>
    <div class="change-body"><p class="small">Было: ${x.priority_before === null ? "в предыдущем срезе записи не было" : nf(x.priority_before, 1) + ", " + esc(routeName(x.action_before))}. Стало: ${nf(x.priority_after, 1)}, ${esc(routeName(x.action_after))}.</p>
      <div class="pill-row">${causes}</div>
      ${x.caused_by.length ? `<p class="small muted">События в этом окне (связь с изменением не доказана): ${x.caused_by.slice(0, 4).map((e) => `<a href="${esc(e.url)}" target="_blank" rel="noopener">${esc(TYPE_SHORT[e.type] || e.type)} ${esc(shortDate(e.event_date))}</a>`).join(", ")}</p>` : ""}
      <p class="small"><a href="${dossierHref(x.candidate)}">Досье в этой версии</a>${x.priority_before !== null && prevId ? ` · <a href="${dossierHref(x.candidate, prevId)}">в предыдущей версии</a>` : ""}</p></div></details>`;
}
const AXIS_RU = { clinical: "клиника", competition: "конкуренты", rf_need: "потребность РФ", rights: "права", feasibility: "площадка" };
const fmtAx = (v) => v === null || v === undefined ? "нет" : nf(v, 2);
async function viewRelease() {
  const r = await release();
  const src = r.sources || {};
  const ct = r.events_by_site_country || r.events_by_country || {};
  const dec = r.decisions_by_jurisdiction || {};
  const ch = r.changes;
  const nameOf = (id) => (r.ranking.find((x) => x.id === id) || r.release.find((x) => x.id === id) || { name: id }).name;
  const prevId = r.previous || (ch && ch.previous_id);
  const SHOW = 8;
  const changes = ch ? `
    <div class="pill-row small">${ch.new_in_release.map((id) => `<a class="chip chip-new" href="${dossierHref(id)}">+ ${esc(nameOf(id))}</a>`).join("")}
      ${ch.dropped_from_release.map((id) => `<a class="chip chip-out" href="${prevId ? dossierHref(id, prevId) : "#"}">− ${esc(id)}</a>`).join("")}</div>
    <p class="small muted">Показано ${Math.min(SHOW, ch.candidates.length)} из ${nf(ch.total ?? ch.candidates.length)}. Нажмите строку, чтобы увидеть, что изменилось и почему.</p>
    <div class="list" id="chlist">${ch.candidates.slice(0, SHOW).map((x) => changeRow(x, prevId)).join("")}</div>
    ${ch.candidates.length > SHOW ? `<button class="ghost sm" id="chmore">Показать все ${nf(ch.candidates.length)}</button>` : ""}` : `<p class="muted small">Предыдущего среза для сравнения нет.</p>`;
  const novelSignal = r.counts.novel_signal, eligible = r.counts.novel_candidates;
  view.innerHTML = `
    <div class="page-head"><h1>Выпуск</h1><span class="muted small">${r.mode && r.mode.kind === "as_known" ? `<span class="badge st st-check">${esc(r.mode.label)}</span> ` : ""}с ${shortDate(r.period.from)} по ${shortDate(r.period.to)} · версия ${esc(r.version || "r1")}${r.method ? " · метод " + esc(r.method.version) : " · исходный метод до исправлений"}</span></div>
    ${fold("Охват и счётчики", `<div class="src-row small">${sourceChips(src)}</div><div class="kpis">
      <div class="kpi"><b data-count="${src.ctgov ? src.ctgov.records : ""}">${nf(src.ctgov && src.ctgov.records)}</b><span>записей CT.gov: исследования I и II фазы, обновлённые в периоде</span></div>
      <div class="kpi"><b data-count="${r.counts.events}">${nf(r.counts.events)}</b><span>событий</span></div>
      <div class="kpi"><b>${nf(novelSignal)}</b><span>сигнал новизны ${hint("Код разработки или основа международного названия. Это ещё не фильтр: часть таких веществ уже одобрена в США.")}</span></div>
      <a class="kpi" href="${withSnap("#/candidates")}"><b data-count="${eligible}">${nf(eligible)}</b><span>прошли фильтр новых кандидатов →</span></a>
      <div class="kpi"><b>${nf(ct.US)} / ${nf(ct.JP)} / ${nf(ct.CN)}</b><span>площадки исследований US / JP / CN ${hint("Страна площадки в CT.gov. Это не решение регулятора этой страны.")}</span></div>
      <div class="kpi"><b>${nf(Object.values(dec).reduce((a, b) => a + b, 0))}</b><span>решений регуляторов: FDA ${nf(dec["FDA (США)"] || 0)} · Япония и Китай: ${(src.manual || {}).status === "has_events" ? "есть" : "не проверено"}</span></div>
    </div>`)}
    <h2>Найдены в этом выпуске ${hint("Пять кандидатов с самым высоким приоритетом разбора. Приоритет показывает очередь просмотра и не означает вероятность успеха.")}</h2>
    <div class="grid g5 release">${r.release.map((c, i) => candidateCard(c, i + 1)).join("") || "<p class='muted'>Нет кандидатов, прошедших правила</p>"}</div>
    ${r.release.length < 5 ? `<p class="note">Правила прошли ${r.release.length} кандидатов. Места не заполняем искусственно.</p>` : ""}
    <div class="grid g2 mt">
      <section id="watch"><h2>Наблюдение команды ${hint("Эти молекулы команда разбирает вручную. Решение команды подписано, автоматическая гипотеза видна в досье.")}</h2>
        <div class="grid g2">${Object.values(r.watchlist || {}).map((c) => candidateCard(c)).join("") || "<p class='muted'>Нет</p>"}</div></section>
      <section id="changes"><h2>Почему изменился выпуск ${hint(ch ? `Мы сравнили этот срез со срезом «${ch.previous_label}». Причину называем, только если она подтверждена пересчётом.` : "Предыдущего среза для сравнения нет.")}</h2>${changes}</section>
    </div>`;
  const more = document.getElementById("chmore");
  if (more) more.addEventListener("click", () => {
    document.getElementById("chlist").innerHTML = ch.candidates.map((x) => changeRow(x, prevId)).join("");
    more.remove();
  });
  clickRows(view);
}
const SOURCE_LABEL = { team: "Эксперт", auto: "Автоматическая гипотеза" };
function decisionBadge(c) {
  const label = c.action_source === "team" ? "Решение команды" : (c.status || "Автоматическая гипотеза");
  const cls = c.action_source === "team" ? "st-team" : c.status === "Требует проверки" ? "st-check" : "st-auto";
  return `<span class="badge st ${cls}">${esc(label)}</span>`;
}
const PREC = { month: "месяц", year: "год" };
function candidateCard(c, rank) {
  const ev = c.event;
  const cohort = (c.conditions || [])[0];
  const limit = (c.route_limits || [])[0];
  const status = c.action_source === "team" ? "решение команды" : c.status === "Требует проверки" ? "автоматическая гипотеза, требует проверки" : "автоматическая гипотеза";
  return `<article class="card cand-card" data-route="${esc(c.action)}" aria-label="${esc(c.name)}">
    <div class="title"><span class="name">${rank ? `<span class="rank">${rank}</span>` : ""}${esc(c.name)}</span>
      <span class="prio" title="Приоритет разбора в этой версии среза: очередь просмотра от 0 до 100, не вероятность успеха">${nf(c.priority, 0)}<small>приоритет</small></span></div>
    <p class="small cohort">${esc(cohort || "показание не указано в записи")} · ${esc(phaseShort(c.max_phase))}</p>
    ${ev ? `<div class="blk"><span class="k">Событие</span><p>${esc(TYPE_SHORT[ev.type] || ev.label)}, ${esc(shortDate(ev.date))}${ev.date_basis === "last_update" ? " (обновление записи)" : ""}${ev.date && ev.date.length === 7 ? " (точность: месяц)" : ""}. <a href="${esc(ev.url)}" target="_blank" rel="noopener">${esc(ev.record_id || "Источник")} ↗</a></p>
      ${ev.why_stopped ? `<p class="small muted quote">«${esc(ev.why_stopped.slice(0, 110))}${ev.why_stopped.length > 110 ? "…" : ""}»</p>` : ""}</div>` : ""}
    <div class="blk"><span class="k">Статус вывода</span><p>${actionBadge(c.action)} <span class="small">${esc(status)}</span></p></div>
    <div class="blk"><span class="k">Следующий шаг</span><p>${esc(c.next_action || "")}</p></div>
    ${limit ? `<p class="small stop-line">Закрыт маршрут «${esc(limit.route)}»: ${esc(limit.reason)}</p>` : ""}
    <details class="why small"><summary>Почему так</summary><p>${esc(c.main_reason)}</p></details>
    <a class="btn-link primary wide" href="${dossierHref(c.id)}">Разобрать досье →</a>
  </article>`;
}

// ---------- Кандидаты ----------
const PAGE = 100;
// Страница списка: «Показано 1–100 из N» и «Показать ещё»; фильтры и смещение живут в адресе.
function pager(total, shown, id) {
  return `<div class="pager small"><span class="muted">Показано 1–${nf(shown)} из ${nf(total)}</span>${shown < total ? `<button class="ghost sm" id="${id}">Показать ещё ${nf(Math.min(PAGE, total - shown))}</button>` : ""}</div>`;
}
const candRow = (c) => `<tr class="click" data-href="${dossierHref(c.id)}" tabindex="0">
      <td><a href="${dossierHref(c.id)}"><b>${esc(c.name)}</b></a> <span class="muted small">${esc(c.countries.join("·"))}</span></td><td>${esc(phaseShort(c.max_phase))}</td>
      <td>${actionBadge(c.action)} ${decisionBadge(c)}</td><td>${intervalBar(c.queue)}</td><td class="num"><b>${nf(c.priority, 0)}</b></td></tr>`;
async function viewCandidates(params) {
  const q = new URLSearchParams(params); q.delete("snap");
  const limit = PAGE * (Number(q.get("pages")) || 1);
  const qs = new URLSearchParams(q); qs.delete("pages");
  const data = await api(`/snapshots/${state.snap}/candidates?limit=${limit}&${qs.toString()}`);
  const link = (k, v) => { const p = new URLSearchParams(q); p.delete("pages"); if (p.get(k) === v || !v) p.delete(k); else p.set(k, v); return withSnap("#/candidates?" + p.toString()); };
  const seg = (k, vals, labels) => `<div class="seg">${vals.map((v, i) => `<a href="${link(k, v)}" class="${q.get(k) === v ? "on" : ""}">${esc(labels ? labels[i] : v)}</a>`).join("")}</div>`;
  view.innerHTML = `
    <div class="page-head"><h1>Кандидаты</h1><span class="muted small">прошли фильтр новых кандидатов: ${nf(data.total)}</span></div>
    <div class="toolbar">
      <form id="cf" class="search"><input name="q" type="search" value="${esc(q.get("q") || "")}" placeholder="Поиск: код, МНН, спонсор" aria-label="Поиск"></form>
      ${seg("action", ROUTES, ["разработка", "лицензирование", "производство", "наблюдение", "снижение"])}
      ${seg("country", ["US", "JP", "CN"])}
    </div>
    <div class="table-wrap"><table><thead><tr><th>Молекула</th><th>Фаза</th><th>Совет</th><th style="width:26%">Диапазон оценки 0–100</th><th class="num">Приоритет разбора</th></tr></thead><tbody>
    ${data.items.map(candRow).join("")}
    </tbody></table></div>${pager(data.total, data.items.length, "cmore")}`;
  document.getElementById("cf").addEventListener("submit", (e) => {
    e.preventDefault();
    const p = new URLSearchParams(q); p.delete("pages"); const v = new FormData(e.target).get("q");
    if (v) p.set("q", v); else p.delete("q");
    go(withSnap("#/candidates?" + p.toString()));
  });
  const more = document.getElementById("cmore");
  if (more) more.addEventListener("click", () => { const p = new URLSearchParams(q); p.set("pages", String((Number(q.get("pages")) || 1) + 1)); go(withSnap("#/candidates?" + p.toString())); });
  clickRows(view);
}

// ---------- События ----------
const TYPE_SHORT = { trial_registered: "Протокол", enrollment_started: "Набор", results_posted: "Результаты", primary_completion: "Первичная точка", trial_stopped: "Остановка", approval: "Одобрение", new_indication: "Новое показание", submission: "Подача", rejection: "Отказ" };
const STOP_RU = { safety: "вред назван прямо", safety_unclear: "безопасность без названного вреда", efficacy: "недостаточная эффективность", positive: "цель достигнута", business: "деловая причина", enrollment: "набор", interim: "анализ без итога", sponsor_decision: "решение спонсора без мотива", other: "другая", unknown: "не указана" };
async function viewEvents(params) {
  const q = new URLSearchParams(params); q.delete("snap");
  const limit = PAGE * (Number(q.get("pages")) || 1);
  const qs = new URLSearchParams(q); qs.delete("pages");
  const data = await api(`/snapshots/${state.snap}/events?limit=${limit}&${qs.toString()}`);
  const link = (k, v) => { const p = new URLSearchParams(q); p.delete("pages"); if (p.get(k) === v) p.delete(k); else p.set(k, v); return withSnap("#/events?" + p.toString()); };
  view.innerHTML = `
    <div class="page-head"><h1>События</h1><span class="muted small">${nf(data.total)}</span></div>
    <div class="toolbar">
      <form id="ef" class="search"><input name="q" type="search" value="${esc(q.get("q") || "")}" placeholder="Препарат или название" aria-label="Поиск"></form>
      <div class="seg">${Object.keys(TYPE_SHORT).filter((k) => k in data.types).map((k) => `<a href="${link("type", k)}" class="${q.get("type") === k ? "on" : ""}">${esc(TYPE_SHORT[k])}</a>`).join("")}</div>
      <div class="seg">${["US", "JP", "CN"].map((c) => `<a href="${link("country", c)}" class="${q.get("country") === c ? "on" : ""}">${c}</a>`).join("")}</div>
    </div>
    <div class="table-wrap"><table><thead><tr><th>Даты: событие / сообщение / загрузка</th><th>Событие и вещества</th><th>Тип</th><th>Площадки</th></tr></thead><tbody>
    ${data.items.map((e) => `<tr>
      <td class="dates small">${shortDate(e.event_date) || "нет"}<br><span class="muted">${shortDate(e.source.published_at) || "нет"} / ${shortDate(e.source.fetched_at)}</span></td>
      <td><a href="${esc(e.source.url)}" target="_blank" rel="noopener">${esc(e.title)}</a> <span class="muted small">${esc(e.source.record_id)}</span>
        <div class="pill-row mt-s">${(e.candidate_ids || []).map((id) => `<a class="chip" href="${dossierHref(id)}">${esc(id)}</a>`).join("")}</div>
        ${e.details && e.details.why_stopped ? `<p class="small muted">Причина дословно: «${esc(e.details.why_stopped)}»</p>` : ""}</td>
      <td><span class="chip">${esc(TYPE_SHORT[e.type] || e.type)}</span>${e.stop_reason ? `<br><span class="small">${esc(STOP_RU[e.stop_reason] || e.stop_reason)}</span>` : ""}</td>
      <td>${esc(e.countries.join("·"))}</td></tr>`).join("")}
    </tbody></table></div>${pager(data.total, data.items.length, "emore")}`;
  document.getElementById("ef").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const p = new URLSearchParams(q); p.delete("pages"); const v = new FormData(ev.target).get("q");
    if (v) p.set("q", v); else p.delete("q");
    go(withSnap("#/events?" + p.toString()));
  });
  const more = document.getElementById("emore");
  if (more) more.addEventListener("click", () => { const p = new URLSearchParams(q); p.set("pages", String((Number(q.get("pages")) || 1) + 1)); go(withSnap("#/events?" + p.toString())); });
}

// ---------- Досье ----------
function domainBars(contribs) {
  return `<div class="domains">${Object.values(contribs).map((v) => `
      <div class="dom" data-tip="${esc(v.why || "Данных по этому направлению пока нет.")}"><span>${esc(v.label)}</span>
        <div class="mini"><div style="left:${v.from / v.weight * 100}%;width:${Math.max(2, (v.to - v.from) / v.weight * 100)}%" class="${v.lo === null ? "unknown" : "g" + Math.round((v.lo + v.hi) / 2)}"></div></div>
        <b class="score-pill ${v.lo === null ? "g-q" : "g" + Math.round((v.lo + v.hi) / 2)}">${v.lo === null ? "?" : nf(v.lo, 1) + (v.hi !== v.lo ? "–" + nf(v.hi, 1) : "")}</b></div>`).join("")}</div>
    <div class="g-legend small muted" aria-hidden="true"><span class="score-pill g-q">?</span>нет данных<span class="score-pill g0">0</span><span class="score-pill g1">1</span><span class="score-pill g2">2</span><span class="score-pill g3">3</span><span class="score-pill g4">4</span>чем темнее, тем сильнее</div>`;
}
const GAP_CLS = { not_checked: "g-nc", not_found: "g-nf", not_published: "g-np", not_extracted: "g-ne", conflict: "g-cf", not_applicable: "g-na", confirmed_zero: "g-z" };
function evidenceItem(f) {
  const dates = `событие ${shortDate(f.event_date) || "нет"} · сообщение ${shortDate(f.published_at) || "нет"} · загрузка ${shortDate((f.fetched_at || "").slice(0, 10)) || "нет"}`;
  const st = f.stop;
  const po = f.primary_outcome;
  return `<li class="${f.kind === "external" ? "ext" : ""}">
    <div><a href="${esc(f.url)}" target="_blank" rel="noopener">${esc(f.text)}</a>
      ${f.kind === "external" ? `<span class="badge st st-check">${esc(f.status === "requires_check" ? "Требует проверки" : f.status || "")}</span>` : f.role_label ? `<span class="chip">роль: ${esc(f.role_label)}</span>` : ""}</div>
    <div class="small muted">${esc(f.source || "")} · ${dates}${f.date_note ? ". " + esc(f.date_note) : ""}</div>
    ${st ? `<div class="small quote">Дословно: «${esc(st.quote || "причина не указана")}». Наш разбор: ${esc(st.interpretation)}${st.excluded.length ? `. Прямо исключено: ${esc(st.excluded.join(", "))}` : ""}.</div>` : ""}
    ${f.quote ? `<div class="small quote">Цитата: «${esc(f.quote)}»${f.checked_by ? ` · ${esc(f.checked_by)}` : ""}</div>` : ""}
    ${po && po.status === "posted" ? `<div class="small">Первичная точка: ${esc(po.title || "")} (${esc(po.timepoint || "")}). ${po.groups.map((g) => `${esc(g.title)}: n=${esc(g.n ?? "нет")}, ${esc(g.value ?? "нет")}`).join("; ")}. ${po.analyses.length ? "Анализ: " + po.analyses.map((a) => "p=" + esc(a.p ?? "нет")).join(", ") : "Статистического сравнения в реестре нет, вывод делает клиницист."}</div>` : ""}
  </li>`;
}
function readoutCard(ro) {
  if (!ro) return "";
  return `<div class="card readout"><div class="story-head">Первичная точка ${esc(ro.trial)} <span class="badge st st-check">${ro.status === "requires_check" ? "Требует проверки" : esc(ro.status)}</span></div>
    <p class="small"><b>${esc(ro.primary_endpoint)}</b>, срок ${esc(ro.timepoint)}. Включено ${nf(ro.enrolled)}, в анализе ${nf(ro.analysed)}.</p>
    <div class="table-wrap"><table><thead><tr><th>Группа</th><th class="num">n в анализе</th><th class="num">Значение</th></tr></thead><tbody>
      ${ro.groups.map((g) => `<tr><td>${esc(g.name)}</td><td class="num">${nf(g.n)}</td><td class="num">${esc(String(g.value).replace(".", ","))}</td></tr>`).join("")}</tbody></table></div>
    <p class="small">${esc(ro.result)}</p>
    <p class="small muted">Источник: <a href="${esc(ro.url)}" target="_blank" rel="noopener">${esc(ro.source)}</a> · <a href="${esc(ro.registry_url)}" target="_blank" rel="noopener">таблица результатов CT.gov</a></p></div>`;
}
function comparatorBlock(comp, protocolControl, controlSource) {
  if (!comp) return fold("С кем сравниваем", `<p class="small">Справочник организаторов охватывает только рак предстательной железы. Для этого показания сопоставимые исследования мы не подбирали: их нужно искать вручную.</p>`);
  const ctrl = protocolControl ? `<div class="protocol-ctrl"><b>Контроль в протоколе:</b> ${esc(protocolControl)}${controlSource ? ` <span class="muted">(${esc(controlSource)})</span>` : ""}</div>` : "";
  const head = ctrl + `<p class="small"><b>Состояние:</b> ${esc((comp.state_labels || []).join(", ") || "не определено")} · <b>Линия:</b> ${esc(comp.line_label || "не определена")} · <b>Биомаркер:</b> ${esc((comp.biomarkers || []).join(", ") || "нет")}</p>
    ${comp.ask ? `<p class="note">${esc(comp.ask)} <a href="#/reference">Открыть справочник →</a></p>` : ""}`;
  const row = (t) => `<details class="trial"><summary><b>${esc(t.name)}</b> <span class="muted small">${esc(t.phase)} · n=${nf(t.n)}</span> <span class="small">${esc(t.experimental)} против ${esc(t.control)}</span></summary>
      <div class="small"><p><b>Почему включено:</b> ${esc(t.why)}.${t.limits ? ` <b>Ограничения:</b> ${esc(t.limits)}.` : ""} ${esc(t.design)}.</p>
      <p><b>Популяция:</b> ${esc(t.population)}</p><p><b>Прогрессирование:</b> ${esc(t.progression_result)}</p><p><b>OS:</b> ${esc(t.os)}</p><p><b>Безопасность:</b> ${esc(t.safety)}</p>
      <p>${(t.sources || []).map((u, i) => `<a href="${esc(u)}" target="_blank" rel="noopener">источник ${i + 1}</a>`).join(" · ")} · проверено ${esc(t.checked_at || "дата не указана")}</p></div></details>`;
  const grp = (title, rows) => rows && rows.length ? `<h4>${title} ${count(rows.length)}</h4>${rows.map(row).join("")}` : "";
  return fold("С кем сравниваем", head + grp("Клинически сопоставимы", comp.comparable) + grp("Косвенное сравнение", comp.indirect)
    + (comp.status === "ok" && !comp.comparable.length ? `<p class="small muted">Клинически сопоставимых исследований с той же линией в справочнике нет.</p>` : "")
    + `<p class="small muted">Стандарт в России: ${esc(comp.rf_standard)}</p>`, false, count((comp.comparable || []).length + (comp.indirect || []).length));
}
async function viewDossier(cid) {
  const d = await api(`/snapshots/${state.snap}/candidates/${encodeURIComponent(cid)}/dossier`);
  const c = d.candidate, s = d.sections, h = s.product_hypothesis, sc = d.scale;
  const ctx = d.rf_context || {};
  const dec = d.decision || {};
  const trials = s.drug_and_regimen.trials.map((t) => `<tr><td><a href="${esc(t.url)}" target="_blank" rel="noopener">${esc(t.nct_id)}</a></td><td>${esc(t.phase)}</td><td class="small">${esc(t.status)}</td><td class="num">${nf(t.enrollment)}</td><td class="small">${esc(t.role_label)}</td><td class="small">${esc(t.title)}</td></tr>`).join("");
  const evidence = s.clinical_evidence.map(evidenceItem).join("");
  const team = d.team_dossier;
  const teamItems = team ? (team.steps || []).length + (team.rows || []).length : 0;
  const teamHtml = team ? fold("Досье команды", `<div class="steps">${(team.steps || []).map((st) => `<div class="step" title="${esc(st.source)}"><b>${esc(st.step)}</b><p>${esc(st.established)}</p></div>`).join("")}
      ${(team.rows || []).map((r) => `<div class="step" title="${esc(r.check)}"><b>${esc(r.question)}</b><p>${esc(r.data)}</p><p class="muted">${esc(r.implication)}</p></div>`).join("")}</div>`, false, count(teamItems)) : "";
  const dm = s.rf_demand_monthly;
  const calcHref = withSnap(`#/calc?cid=${encodeURIComponent(c.id)}`);
  const demandHtml = dm ? demandYears(dm) + `<p><a href="${calcHref}">Открыть расчёт по ${esc(c.name)} →</a></p>`
    : `<p class="small">Собственных вводов для России у ${esc(c.name)} нет. <a href="${calcHref}">Что нужно для расчёта →</a></p>`;
  const limits = dec.route_limits || [], checks = dec.checks || [];
  const gapRows = (d.gap_items || []).map((g) => `<tr><td><span class="gap ${GAP_CLS[g.status] || ""}">${esc(g.status_label)}</span></td><td class="small">${esc(g.why)}${g.question ? `<br><b>Вопрос:</b> ${esc(g.question)}` : ""}</td><td class="small">${esc(g.ask || "не назначен")}</td><td class="small">${esc(g.affects || "")}</td></tr>`).join("");
  const established = [];
  if (s.clinical_readout) established.push(s.clinical_readout.result);
  const firstEv = s.clinical_evidence.find((f) => f.kind !== "external");
  if (firstEv) established.push(`${firstEv.text} (${shortDate(firstEv.event_date)})`);
  const cf = d.conflict;
  view.innerHTML = `
    <a class="back" href="javascript:history.back()">← Назад к результатам</a>
    <div class="dossier-head"><div><h1>${esc(c.name)}</h1>
      <p class="small muted">${esc(c.aliases.filter((x) => x !== c.name).slice(0, 4).join(" · "))}${(c.conditions || [])[0] ? " · " + esc(c.conditions[0]) : ""} · стадия ${esc(phaseShort(c.max_phase))} по CT.gov (${esc((c.trial_ids || [])[0] || "openFDA")})</p></div>
      <div class="pill-row">${actionBadge(h.action)}${decisionBadge({ action_source: dec.source === "Эксперт" ? "team" : "auto", status: dec.status })}<span class="chip">${esc(modalityName(c.modality))}</span>
      ${d.watchlist ? `<span class="chip">наблюдение команды</span>` : ""}<button class="ghost sm" id="copy">Скопировать ссылку</button><button class="ghost sm" id="fb">Сообщить о неточности</button><button class="ghost sm" id="md">Скачать досье (.md)</button></div></div>
    <nav class="onpage small" aria-label="На этой странице">На этой странице: <a href="#d-decision">Совет</a><a href="#d-evidence">Доказательства</a><a href="#d-gaps">Что уточнить</a><a href="#d-comp">С кем сравниваем</a><a href="#d-calc">Расчёт РФ</a></nav>
    <p class="small muted">Срез ${esc(d.snapshot.id || d.snapshot.label)} · метод ${esc((d.snapshot.method || {}).version || "исходный")} · ручные данные: ${esc(d.rf_context_version)}</p>
    <div class="grid g2">
      <div class="card story" id="d-decision">
        <div class="story-head">${dec.source === "Эксперт" ? "Решение команды" : "Автоматическая гипотеза"}: ${actionBadge(h.action)}</div>
        <p class="story-main">${esc(h.main_reason)}</p>
        <div class="story-row"><span>Что установлено</span><p>${esc(established.join(" ") || "Подтверждённых клинических фактов в срезе нет.")}</p></div>
        <div class="story-row"><span>Насколько надёжно</span><p>${esc(dec.status || "")}. ${esc(h.main_risk)}</p></div>
        <div class="story-row"><span>Следующее действие</span><p>${esc(h.next_action || "")}</p></div>
        <div class="story-row"><span>Что изменит решение</span><p>${esc(h.revision_trigger)}</p></div>
        ${limits.map((x) => `<div class="story-row stop"><span>Ограничение маршрута «${esc(x.route)}»</span><p>${esc(x.reason)}${x.source ? ` <span class="muted">(${esc(x.source)}${x.date ? ", " + esc(shortDate(x.date)) : ""})</span>` : ""}</p></div>`).join("")}
        ${checks.length ? `<div class="story-row check"><span>Требует проверки</span><p>${checks.map((x) => esc(x.reason)).join(". ")}.</p></div>` : ""}
        ${dec.team_route_blocked ? `<div class="story-row stop"><span>Решение команды не применено</span><p>Маршрут «${esc(dec.team_route_blocked.route)}» закрыт: ${esc(dec.team_route_blocked.reason)}.</p></div>` : ""}
        ${dec.auto_action ? fold("История решения", `<p class="small">Автоматическая гипотеза: ${esc(routeName(dec.auto_action))}. ${esc(dec.auto_reason || "")}</p><p class="small">Действующее решение: ${esc(routeName(h.action))}${dec.decided_by ? `, ${esc(dec.decided_by)}` : ""}${dec.decided_at ? `, ${esc(shortDate(dec.decided_at))}` : ""}. Метод ${esc(dec.method_version || "")}.</p>`) : ""}
        ${ctx.team_action ? fold("Заметки аналитика из рабочей книги", `<p class="small">${esc(ctx.team_action)}</p>`) : ""}
      </div>
      <div class="card"><div class="score-head"><span class="big">${nf(h.priority, 0)}</span><span class="muted small">приоритет разбора ${hint("Очередь просмотра: насколько срочно смотреть кандидата. Это не вероятность клинического успеха.")}</span></div>
        <p class="small muted">Диапазон оценки ${sc ? `${nf(sc.s_min, 0)}–${nf(sc.s_max, 0)}` : "нет"} из 100 · заполнено ${sc ? nf(sc.coverage_pct) : "0"}% · сужено ${sc && sc.informative_pct !== undefined ? nf(sc.informative_pct) : "нет данных"}% ${hint("Заполнено: доля направлений с оценкой. Сужено: насколько данные сузили диапазон. Широкий диапазон без документа не означает клинической уверенности.")}</p>
        ${intervalBar(sc, true)}${sc ? domainBars(sc.contributions) : ""}</div>
    </div>
    ${cf ? `<div class="card conflict"><div class="story-head">Источники расходятся <span class="badge st st-check">Требует проверки</span></div>
      <div class="grid g2">${cf.registry.map((r) => `<div><b>Реестр ${esc(r.nct)}</b><p class="small">«${esc(r.quote || "причина не указана")}»</p><a class="small" href="${esc(r.url)}" target="_blank" rel="noopener">Открыть запись ↗</a></div>`).join("")}
        ${cf.external.map((x) => `<div><b>${esc(x.source)}, ${esc(shortDate(x.date))}</b><p class="small">${esc(x.summary)}</p><a class="small" href="${esc(x.url)}" target="_blank" rel="noopener">Открыть сообщение ↗</a></div>`).join("")}</div>
      <p class="small"><b>Действие:</b> ${esc(cf.action)} Остановка исследования доступность прав не подтверждает.</p></div>` : ""}
    ${readoutCard(s.clinical_readout)}
    ${moleculeCard(d.molecule, c)}
    <div class="folds">
      <div id="d-evidence">${fold("Доказательства", `<ul class="ev">${evidence}</ul>`, true, count(s.clinical_evidence.length))}</div>
      <div id="d-gaps">${fold("Что нужно уточнить", `<div class="table-wrap"><table><thead><tr><th>Вид пропуска</th><th>Что и какой вопрос</th><th>Кому</th><th>От ответа зависит</th></tr></thead><tbody>${gapRows}</tbody></table></div>`, true, count((d.gap_items || []).length))}</div>
      ${fold("Когорта", `<p>${esc(s.cohort || "Не описана: это пробел, см. «Что нужно уточнить».")}</p>${ctx.cohort_source ? `<p class="muted small">${esc(ctx.cohort_source)}</p>` : ""}`)}
      ${fold("Препарат и схема", `<div class="table-wrap"><table><thead><tr><th>КИ</th><th>Фаза</th><th>Статус</th><th class="num">N</th><th>Роль вещества</th><th>Название</th></tr></thead><tbody>${trials || "<tr><td class='muted'>Нет</td></tr>"}</tbody></table></div>
        ${d.used_with && d.used_with.length ? `<p class="small"><b>Применяется вместе с:</b> ${d.used_with.map((x) => `<a class="chip" href="${dossierHref(x)}">${esc(x)}</a>`).join("")}</p>` : ""}
        <p class="small"><b>Компаратор в РФ:</b> ${esc(s.drug_and_regimen.comparator_rf || "не указан")}</p>`, false, count(s.drug_and_regimen.trials.length))}
      <div id="d-comp">${comparatorBlock(s.comparators, s.drug_and_regimen.comparator_rf, ctx.comparator_source)}</div>
      <div id="d-calc">${fold("Потребность и расчёт РФ", demandHtml, !!dm)}</div>
      ${fold("Права и патенты", `<p>${esc(h.rights_and_patents || "Не проверены.")}</p>${ctx.patents_source ? `<p class="muted small">${esc(ctx.patents_source)}</p>` : ""}${d.deal_profile ? `<p class="small muted">${esc(d.deal_profile.rights_note || "")}</p>` : ""}`)}
      ${teamHtml}
      ${d.merge_evidence.length ? fold("Почему записи объединены", `<ul class="small">${d.merge_evidence.map((m) => `<li>${esc(m.a)} ↔ ${esc(m.b)} <span class="muted">${esc(m.why)}</span></li>`).join("")}</ul>`, false, count(d.merge_evidence.length)) : ""}
    </div>`;
  document.getElementById("md").addEventListener("click", async () => {
    const r = await api(`/snapshots/${state.snap}/candidates/${encodeURIComponent(cid)}/dossier?format=md`);
    const blob = new Blob([r.markdown], { type: "text/markdown;charset=utf-8" });
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = r.filename || `dossier_${cid}.md`; a.click();
  });
  document.getElementById("fb").addEventListener("click", () => feedbackDialog({ snapshot: state.snap, candidate: c.id, name: c.name }));
  document.getElementById("copy").addEventListener("click", async (e) => {
    const url = location.origin + location.pathname + dossierHref(c.id);
    try { await navigator.clipboard.writeText(url); e.target.textContent = "Ссылка скопирована"; }
    catch { e.target.textContent = url; }
  });
}
// Замечание эксперта (W07): предзаполнено срезом и кандидатом, показывается до отправки;
// «Отправлено» — только после ответа сервиса с ID; при ошибке текст сохраняется.
function feedbackDialog(ctx) {
  const dlg = document.createElement("dialog");
  dlg.className = "fb-dialog";
  const key = "fb:" + ctx.snapshot + ":" + ctx.candidate;
  const clientId = (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random()).replace(/[^A-Za-z0-9_-]/g, "").slice(0, 40);
  dlg.innerHTML = `<form method="dialog" class="form">
    <h3>Сообщить о неточности</h3>
    <p class="small muted">Срез ${esc(ctx.snapshot)} · ${esc(ctx.name)}</p>
    <label>Раздел<select name="section"><option>Решение</option><option>Доказательства</option><option>Препарат и схема</option><option>С кем сравниваем</option><option>Расчёт РФ</option><option>Другое</option></select></label>
    <label>Тип<select name="kind"><option value="interpretation">Интерпретация</option><option value="role">Роль вещества</option><option value="merge">Склейка</option><option value="other">Другое</option></select></label>
    <label>Комментарий<textarea name="comment" rows="5" required minlength="3">${esc(localStorage.getItem(key) || "")}</textarea></label>
    <label>Ссылка на источник (необязательно)<input name="link" type="url"></label>
    <div class="fb-preview small muted"></div>
    <div class="pill-row"><button type="button" class="sm" data-a="send">Отправить</button><button type="button" class="ghost sm" data-a="copy">Скопировать замечание</button><button type="button" class="ghost sm" data-a="close">Закрыть</button></div>
    <p class="fb-status small" role="status"></p></form>`;
  document.body.appendChild(dlg);
  const f = dlg.querySelector("form");
  const text = () => `Срез: ${ctx.snapshot}\nКандидат: ${ctx.candidate}\nРаздел: ${f.section.value}\nТип: ${f.kind.selectedOptions[0].textContent}\nКомментарий: ${f.comment.value}${f.link.value ? "\nСсылка: " + f.link.value : ""}`;
  const preview = () => { dlg.querySelector(".fb-preview").textContent = text(); localStorage.setItem(key, f.comment.value); };
  f.addEventListener("input", preview); preview();
  const status = dlg.querySelector(".fb-status");
  dlg.addEventListener("click", async (e) => {
    const a = e.target.dataset.a;
    if (a === "close") { dlg.close(); dlg.remove(); }
    if (a === "copy") { try { await navigator.clipboard.writeText(text()); status.textContent = "Скопировано в буфер."; } catch { status.textContent = "Скопируйте текст из предпросмотра."; } }
    if (a === "send") {
      if (!f.reportValidity()) return;
      status.textContent = "Отправляем…";
      try {
        const r = await api("/feedback", { method: "POST", body: { client_id: clientId, snapshot: ctx.snapshot, candidate: ctx.candidate, section: f.section.value, kind: f.kind.value, comment: f.comment.value, link: f.link.value || null } });
        status.textContent = `Отправлено, номер ${r.id}.`;
        localStorage.removeItem(key);
      } catch (err) { status.textContent = `Не отправлено: ${err.message}. Текст сохранён, можно повторить или скопировать.`; }
    }
  });
  dlg.showModal();
}

// Что мы узнали о молекуле из открытых баз: ChEMBL, Europe PMC, FDA Orange Book.
const ROMAN = { 1: "I", 2: "II", 3: "III", 4: "IV" };
const cap = (t) => t ? t[0].toUpperCase() + t.slice(1) : t;
function moleculeCard(m, cand) {
  if (!m) return "";
  const names = cand ? [cand.name, ...(cand.aliases || [])].map((x) => x.toLowerCase()).filter((x) => x.length >= 4) : [];
  const relevant = (t) => !names.length || names.some((n) => (t || "").toLowerCase().includes(n));
  const ch = m.chembl, comp = m.competitors, pubs = m.publications, ob = m.orange_book;
  const rows = [];
  if (ch) {
    const world = ch.first_approval ? `Молекула одобрена в ${ch.first_approval} году.`
      : ch.max_phase ? `По ChEMBL самая поздняя стадия: ${ROMAN[Math.floor(ch.max_phase)] || ch.max_phase} фаза${cand && cand.max_phase && phaseShort(cand.max_phase) !== "Ф" + Math.floor(ch.max_phase) ? ` (в CT.gov у программы уже ${esc(phaseShort(cand.max_phase))}: ChEMBL обновляется с задержкой)` : ""}.` : "";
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
    const rel = (pubs.items || []).filter((p) => relevant(p.title));
    rows.push(["Публикации", pubs.count
      ? `По запросу в Europe PMC ${nf(pubs.count)} записей. <a href="${esc(pubs.search_url)}" target="_blank" rel="noopener">Открыть поиск</a>
         ${rel.length ? `<ul class="pubs">${rel.map((p) => `<li><a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.title)}</a> <span class="dates">${esc(shortDate(String(p.date || "")))}</span></li>`).join("")}</ul>`
           : `<p class="small muted">В заголовках свежих статей название молекулы не встречается, поэтому связь с ней мы не подтверждаем.</p>`}`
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
        ${d.gap || d.value === null || d.value === undefined ? `<div class="colgap" aria-label="нет данных"></div>` : `<div class="colbar ${d.muted ? "muted" : ""}" style="height:${Math.max(d.value > 0 ? 2 : 0, d.value / max * 100)}%"></div>`}</div>`).join("")}</div>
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
  ["net_price_rub", "Цена за пациенто-месяц (единица модели)", 40000, 140000, 1000, (v) => rub(v)],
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

// Расчёт привязан к кандидату и версии среза (W03). Чужая модель открывается только явным
// переходом «Посмотреть учебный пример BMS-986365» со сменой названия.
async function viewCalc(params) {
  const tab = (params && params.tab) || "deal";
  const [teamData, meth, rel] = await Promise.all([api("/team"), state.method ? state.method : api("/methodology"), release()]);
  state.method = meth;
  const bms = (rel.watchlist || {})["bms-986365"];
  const cid = params.cid || (bms && bms.id);
  const tabs = [["deal", "Сделка"], ["demand", "Спрос"], ["pe", "Фармакоэкономика"]];
  const tabHref = (k) => withSnap(`#/calc?tab=${k}${cid ? "&cid=" + encodeURIComponent(cid) : ""}`);
  let probe = null;
  if (cid) {
    try { probe = await api(`/snapshots/${state.snap}/candidates/${encodeURIComponent(cid)}/recalc`, { method: "POST", body: { scenario: "base" } }); }
    catch (e) { probe = { status: "error", message: e.message }; }
  }
  const own = probe && probe.status === "ready";
  const title = probe ? (probe.name || cid) : "кандидат не выбран";
  view.innerHTML = `
    <div class="page-head"><h1>Расчёт РФ</h1>
      <span class="chip">${esc(title)}${own && probe.profile ? " · " + esc(probe.profile.indication || "") : ""}</span>
      <div class="seg big tabs-calc">${tabs.map(([k, l]) => `<a href="${tabHref(k)}" class="${tab === k ? "on" : ""}">${l}</a>`).join("")}</div></div>
    ${own && probe.label ? `<div class="note training"><b>${esc(probe.label)}</b> ${probe.profile && probe.profile.rights_note ? esc(probe.profile.rights_note) : ""} Версия сценария: ${esc((probe.profile || {}).version || "")}. Срез ${esc(state.snap)}.</div>` : ""}
    <div id="calcbody"></div>`;
  const body = document.getElementById("calcbody");
  if (tab === "pe") { renderPharmaco(body); return; }
  if (!cid) {
    body.innerHTML = `<div class="card"><p>Выберите кандидата в досье или откройте доступный профиль.</p>${bms ? `<a class="btn-link primary" href="${withSnap("#/calc?cid=" + encodeURIComponent(bms.id))}">Учебный пример BMS-986365 →</a>` : ""}</div>`;
    return;
  }
  if (!own) {
    body.innerHTML = `<div class="card empty-calc"><h3>Нет собственных вводов для расчёта</h3>
      <p class="small">Для ${esc(title)} нет согласованного профиля России: ниже поля, которые нужно получить. Денег по чужой модели мы не показываем.</p>
      ${probe && probe.missing ? `<div class="table-wrap"><table><thead><tr><th>Поле</th><th>Кому задать вопрос</th></tr></thead><tbody>${probe.missing.map((m) => `<tr><td>${esc(m.label)}</td><td class="small">${esc(m.ask)}</td></tr>`).join("")}</tbody></table></div>` : `<p class="err">${esc((probe && probe.message) || "")}</p>`}
      <div class="card-actions"><a class="btn-link" href="${dossierHref(cid)}">← Досье ${esc(title)}</a>${bms ? `<a class="btn-link" href="${withSnap("#/calc?cid=" + encodeURIComponent(bms.id) + "&tab=" + tab)}">Посмотреть учебный пример BMS-986365 →</a>` : ""}</div></div>`;
    return;
  }
  if (tab === "deal") renderDeal(body, meth, cid);
  else renderDemand(body, teamData, probe);
}

// порог потока — целые пациенты вверх (как в книге команды), рубли — без копеек, млн — 2 знака
const fmtChange = (c, v) => c.unit === "чел." ? nf(Math.ceil(v - 1e-9)) : nf(v, c.unit === "₽" ? 0 : 2);
function renderDeal(body, meth, cid) {
  let scen = "base";
  let seq = 0;  // быстрые изменения: показываем результат только последнего запроса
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
    const my = ++seq;
    box.classList.add("stale");
    try {
      const r = await api(`/snapshots/${state.snap}/candidates/${encodeURIComponent(cid)}/recalc`, { method: "POST", body: { scenario: scen, overrides: ov } });
      if (my !== seq) return;
      box.classList.remove("stale");
      const a = r.after.deal;
      const pos = a.contribution_after_upfront_mrub > 0;
      const b = r.before && r.before.deal;
      const delta = b ? a.contribution_after_upfront_mrub - b.contribution_after_upfront_mrub : 0;
      const changed = Object.keys(r.overrides || {}).length > 0;
      const horizon = `${a.params.first_year}–${a.params.first_year + a.params.horizon_years - 1}`;
      box.innerHTML = `
        <p class="small state-line">${changed ? `<span class="badge st st-check">Изменены допущения</span> ${esc((r.explanation || [])[0] || "")}` : `<span class="badge st st-auto">Расчёт готов</span> базовые допущения сценария`} · горизонт ${horizon}, оценка на ${esc(shortDate(a.params.valuation))}, ставка ${pct(a.params.discount_rate)}</p>
        <div class="result-grid">
          <div class="card verdict ${pos ? "ok" : "bad"}" id="verdict">
            <span class="small muted">Дисконтированный вклад после аванса ${hint("Столько компания заработает после всех расходов и аванса правообладателю за горизонт расчёта, если запуск пройдёт успешно. Суммы приведены к дате оценки.")}</span>
            <span class="huge">${nf(a.contribution_after_upfront_mrub, 2)} <small>млн ₽</small></span>
            ${b && Math.abs(delta) > 0.005 ? `<span class="small ${delta > 0 ? "delta-up" : "delta-down"}">${delta > 0 ? "▲" : "▼"} ${nf(Math.abs(delta), 2)} млн ₽ к сценарию</span>` : `<span class="small muted">как в сценарии</span>`}
            <b class="next">Портфельное действие по сделке: ${esc(a.next_step)}</b>
            <span class="small muted">Действующее решение по кандидату в досье не меняется.</span>
          </div>
          <div class="kpi"><b>${a.threshold_flow_ceil === null ? (a.threshold_reason === "no_volume" ? "нет объёма" : "нет маржи") : nf(a.threshold_flow_ceil)}</b><span>порог потока, новых пациентов в год ${hint("Столько новых входов в линию в год нужно, чтобы вклад стал положительным. Эту цифру мы проверим у врача.")}</span></div>
          <div class="kpi"><b>${rub(a.breakeven_price_rub)}</b><span>безубыточная цена за пациенто-месяц</span></div>
          <div class="kpi"><b>${nf(a.launch_year_revenue_mrub, 3)} млн ₽</b><span>выручка года запуска (${a.params.launch_year}), без дисконта</span></div>
        </div>
        ${b ? `<div class="card mt"><h3>База, сценарий и разница</h3><div class="table-wrap"><table class="cmp-table"><thead><tr><th>Показатель</th><th class="num">База</th><th class="num">Сценарий</th><th class="num">Разница</th></tr></thead><tbody>
          ${[["Выручка года запуска, млн ₽", "launch_year_revenue_mrub", 3], ["Вклад после аванса, млн ₽", "contribution_after_upfront_mrub", 2], ["Порог потока, пациентов в год", "threshold_flow_ceil", 0], ["Безубыточная цена, ₽ за пациенто-месяц", "breakeven_price_rub", 0]].map(([l, k, dgt]) => { const x = b[k], y = a[k]; const dd = x !== null && y !== null ? y - x : null; return `<tr class="${dd ? "changed" : ""}"><td>${l}</td><td class="num">${nf(x, dgt)}</td><td class="num"><b>${nf(y, dgt)}</b></td><td class="num ${dd > 0 ? "delta-up" : dd < 0 ? "delta-down" : "muted"}">${dd === null ? "нет" : (dd > 0 ? "+" : "") + nf(dd, dgt)}</td></tr>`; }).join("")}
          <tr class="${b.next_step !== a.next_step ? "changed" : ""}"><td>Действие по сделке</td><td class="num">${esc(b.next_step)}</td><td class="num"><b>${esc(a.next_step)}</b></td><td class="num">${b.next_step !== a.next_step ? "изменилось" : "то же"}</td></tr>
        </tbody></table></div></div>` : ""}
        <div class="grid g2 mt">
          <div class="card"><h3>Выручка по годам</h3>${barChart(a.rows.map((x) => ({ label: String(x.year).slice(2), value: x.revenue_mrub, muted: x.units === 0, tip: `${x.year}: ${nf(x.revenue_mrub, 1)} млн ₽ · ${nf(x.units, 0)} пациенто-месяцев` })), { unit: "млн ₽", fmt: (v) => nf(v, 0) })}</div>
          <div class="card"><h3>Что изменилось</h3>
            ${r.changes && r.changes.length ? `<div class="cmp">${r.changes.map((c) => `<span>${esc(c.metric)}</span><span class="muted">${fmtChange(c, c.before)}</span><span>→</span><b>${fmtChange(c, c.after)}</b><span class="muted small">${esc(c.unit)}</span>`).join("")}</div>`
              : `<p class="muted small">Сдвиньте любой ползунок, и здесь появится сравнение со сценарием.</p>`}
            ${r.after.scale ? `<div class="pill-row mt">${queueBadge(r.after.scale)}<span class="small muted">очередь экспертизы</span></div>${intervalBar(r.after.scale, true)}` : ""}
          </div>
        </div>`;
    } catch (e) {
      if (my !== seq) return;
      box.classList.remove("stale");
      // Ошибка ввода: прежний результат не выдаём за актуальный.
      box.innerHTML = `<div class="err"><b>Некорректный ввод или ошибка пересчёта.</b> ${esc(e.message)}</div>`;
    }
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
  let dseq = 0;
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
      const my = ++dseq;
      const r = await api("/demand", { method: "POST", body: { inputs: inp } });
      if (my !== dseq) return;
      const y0 = r.years[0] || {};
      const conv = ((r.conventional || [])[0] || {}).revenue_rub;
      const physical = r.revenue_basis === "physical";
      const ready = Object.entries(r.readiness).map(([k, v]) => `<span class="chip ${v ? "chip-new" : "chip-out"}">${v ? "✓" : "✗"} ${esc({ duration: "длительность", regimen: "режим", unit: "единица", pack: "фасовка", price: "цена", starts: "старты" }[k])}</span>`).join("");
      box.innerHTML = `
        <div class="kpis">
          <div class="kpi"><b>${nf(r.monthly_starts, 1)}</b><span>стартов в месяц</span></div>
          <div class="kpi"><b>${nf(y0.patient_months, 1)}</b><span>пациенто-месяцев в ${y0.year || ""}</span></div>
          <div class="kpi"><b>${nf(y0.packs, 0)}</b><span>физических упаковок в ${y0.year || ""}</span></div>
          <div class="kpi ${physical ? "main" : ""}"><b>${physical ? nf(y0.revenue_rub / 1e6, 3) + " млн ₽" : "нет цены"}</b><span>оборот по физическим упаковкам ${physical ? "" : "(нужны " + esc((r.missing_revenue || []).join(", ")) + ")"}</span></div>
          <div class="kpi muted-kpi"><b>${conv === undefined || conv === null ? "нет" : nf(conv / 1e6, 3) + " млн ₽"}</b><span>условный оборот для сравнения ${hint("Месяц лечения одного пациента считается одной условной единицей по цене пациенто-месяца. Это допущение модели, не физическая упаковка.")}</span></div>
        </div>
        <div class="card mt"><h3>От потока пациентов к обороту, ${y0.year || ""}</h3><div class="funnel-steps">
          ${[["Новые входы в линию", nf(inp.annual_new_entries), "чел./год"], ["С доступом к оплате", nf(inp.annual_new_entries * inp.access_share, 0), "чел./год"], ["Начали лечение", nf(r.monthly_starts * 12, 1), "чел./год"], ["На терапии", nf(y0.patient_months, 1), "пациенто-месяцев"], ["Упаковки", nf(y0.packs, 0), "физических"], ["Оборот", physical ? nf(y0.revenue_rub / 1e6, 3) : "нет цены", physical ? "млн ₽" : "нужна цена упаковки"]].map(([l, v, u]) => `<div class="fstep"><span class="small muted">${l}</span><b>${v}</b><span class="small muted">${u}</span></div>`).join("")}</div></div>
        <div class="card mt"><div class="section-title"><h3>Пациенты на терапии по месяцам</h3><div class="pill-row small">${ready}</div></div>
          ${barChart(r.months.map((m) => ({ label: m.month === 1 ? String(m.year) : "", value: m.on_therapy, gap: m.on_therapy === null, tip: m.on_therapy === null ? `${m.label}: нет данных` : `${m.label}: на терапии ${nf(m.on_therapy, 1)} (новые ${nf(m.new, 1)}, продолжают ${nf(m.continuing, 1)})${m.packs !== null ? " · упаковок " + nf(m.packs, 1) : ""}` })), { height: 170, fmt: (v) => nf(v, 0) })}
          ${r.missing.length ? `<p class="note">Нам не хватает вводов ${esc(r.missing.join(", "))}, поэтому расчёт остановлен на этом шаге.</p>` : ""}</div>
        <div class="folds">${fold("Таблица по годам", demandYears(r))}</div>`;
    } catch (e) { box.innerHTML = `<div class="err"><b>Некорректный ввод.</b> ${esc(e.message)}</div>`; }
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
    <div class="page-head"><h1>Шкала 0–100</h1><span class="badge st st-check">Учебный расчёт</span>${hint("Каждое направление мы оцениваем от 0 до 4. Чем больше вес направления, тем сильнее оно влияет на итог. Знак вопроса означает, что данных нет. Ноль по клинике, правам или производству останавливает рекомендацию.")}</div>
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
        ${intervalBar(r, true)}<p class="small muted">Заполнено ${nf(r.coverage_pct)}% · сужено ${nf(r.informative_pct)}% · допуск «${esc(r.admission)}». Ручной подбор значений: это не решение по кандидату и не вероятность успеха.</p>${domainBars(r.contributions)}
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
const JOB_STATUS = { running: "Выполняется", done: "Завершено", partial: "Частичный результат", error: "Не удалось", interrupted: "Прерван перезапуском", unknown: "Статус недоступен" };
async function viewRun() {
  const today = new Date().toISOString().slice(0, 10);
  const runs = await api("/runs");
  const presets = [["7 дней", 7], ["30 дней", 30], ["90 дней", 90]];
  view.innerHTML = `
    <div class="page-head"><h1>Новый срез</h1>${hint("Каждый запуск создаёт новую версию среза. Прежние версии не перезаписываются.")}</div>
    <form class="card" id="rf">
      <div class="seg" id="pre">${presets.map(([l, d]) => `<a data-d="${d}">${l}</a>`).join("")}</div>
      <div class="form mt">
        <label>С<input type="date" name="date_from" required value="${new Date(Date.now() - 27 * 864e5).toISOString().slice(0, 10)}"></label>
        <label>По<input type="date" name="date_to" required value="${today}" max="${today}"></label>
        <label>Сравнить с<select name="previous"><option value="">нет</option>${state.snapshots.map((s) => `<option value="${esc(s.id)}">${esc(s.label)}</option>`).join("")}</select></label>
      </div>
      <fieldset class="modes"><legend class="small muted">Источник данных</legend>
        <label class="radio"><input type="radio" name="mode" value="fetch" checked> Обновить из источников <span class="small muted">CT.gov и openFDA запрашиваются заново, время получения записывается в срез</span></label>
        <label class="radio"><input type="radio" name="mode" value="replay"> Повтор по сохранённым данным <span class="small muted">реестры читаются только из архива ответов, сеть не используется</span></label>
        <label class="radio"><input type="checkbox" name="as_known"> Только то, что было публично известно на дату окончания <span class="small muted">события и сообщения, опубликованные позже, отбрасываются</span></label>
      </fieldset>
      ${fold("Ещё", `<div class="form"><label>Название<input name="label" placeholder="Срез эксперта"></label><label>Лимит страниц<input type="number" name="max_pages" min="1" max="200"></label></div>`)}
      <p class="small muted" id="rsum"></p>
      <p class="small muted">Покрытие: Япония и Китай в CT.gov означают площадки исследований, а не решения регуляторов. Национальные решения вносятся вручную с цитатой.</p>
      <button id="rbtn">Построить</button>
    </form>
    <div id="rlog" class="mt" aria-live="polite"></div>
    ${runs.length ? `<div class="list mt">${runs.map(runRow).join("")}</div>` : ""}`;
  const f = document.getElementById("rf");
  const summary = () => {
    const days = Math.round((new Date(f.elements.date_to.value) - new Date(f.elements.date_from.value)) / 864e5) + 1;
    document.getElementById("rsum").textContent = `Период ${shortDate(f.elements.date_from.value)}–${shortDate(f.elements.date_to.value)}: ${days} календарных дней, обе даты включаются. База сравнения: ${f.elements.previous.selectedOptions[0].textContent}.`;
  };
  f.addEventListener("input", summary); f.addEventListener("change", summary); summary();
  document.querySelectorAll("#pre a").forEach((a) => a.addEventListener("click", () => {
    // «7 дней» = выбранная дата и шесть календарных дней до неё (обе границы включаются)
    const end = f.elements.date_to.value || today;
    const d = new Date(end + "T00:00:00Z"); d.setUTCDate(d.getUTCDate() - (Number(a.dataset.d) - 1));
    f.elements.date_from.value = d.toISOString().slice(0, 10);
    document.querySelectorAll("#pre a").forEach((x) => x.classList.toggle("on", x === a));
    summary();
  }));
  const box = document.getElementById("rlog");
  const follow = async (job) => {
    while (job.status === "running") {
      box.innerHTML = `<div class="progress"><div></div></div><p class="small">Задача ${esc(job.id)} · ${JOB_STATUS.running}</p><div class="log">${esc(job.log.slice(-6).join("\n") || "запуск…")}</div>`;
      await new Promise((r) => setTimeout(r, 2000));
      try { job = await api("/runs/" + job.id); }
      catch (err) {
        box.innerHTML = `<div class="err">${JOB_STATUS.unknown}: связь потеряна (${esc(err.message)}). Задача ${esc(job.id)} продолжает работать на сервере.</div><button class="ghost sm" id="recheck">Проверить статус</button>`;
        document.getElementById("recheck").addEventListener("click", () => follow(job));
        return;
      }
    }
    if (job.status === "done" || job.status === "partial") {
      await loadSnapshots(job.snapshot); sessionStorage.setItem("snap", job.snapshot);
      box.innerHTML = `<div class="${job.status === "done" ? "ok-note" : "note"}">${JOB_STATUS[job.status]}${job.partial_sources && job.partial_sources.length ? ": неполные источники " + esc(job.partial_sources.join(", ")) : ""} · версия ${esc(job.snapshot)} · <a href="${withSnap("#/release", job.snapshot)}">открыть выпуск →</a></div>`;
    } else box.innerHTML = `<div class="err">${esc(JOB_STATUS[job.status] || job.status)}: ${esc(job.error || "")}</div>`;
  };
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const body = { date_from: fd.get("date_from"), date_to: fd.get("date_to"), label: fd.get("label") || null, previous: fd.get("previous") || null, max_pages: fd.get("max_pages") ? Number(fd.get("max_pages")) : null, mode: fd.get("mode"), as_known: fd.get("as_known") === "on" };
    try {
      document.getElementById("rbtn").disabled = true;
      await follow(await api("/runs", { method: "POST", body }));
    } catch (err) {
      if (err.status === 409 && err.detail && err.detail.job_id) {
        box.innerHTML = `<div class="note">Уже идёт построение среза. Показываем эту задачу, новую не создаём.</div>`;
        await follow(await api("/runs/" + err.detail.job_id));
      } else box.innerHTML = errorBox(err);
    } finally { const b = document.getElementById("rbtn"); if (b) b.disabled = false; }
  });
}
const runRow = (j) => `<div class="li small"><b>${shortDate(j.request.date_from)}–${shortDate(j.request.date_to)}</b><span class="chip ${j.status === "done" ? "chip-new" : ["error", "interrupted"].includes(j.status) ? "chip-out" : ""}">${esc(JOB_STATUS[j.status] || j.status)}</span><span class="muted">${esc(j.request.mode === "replay" ? "повтор" : "обновление")}${j.request.as_known ? ", на дату" : ""} · ${esc(j.started_at.slice(11, 16))}</span>${j.snapshot ? `<a href="${withSnap("#/release", j.snapshot)}">${esc(j.snapshot)}</a>` : ""}</div>`;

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

// ---------- Инструкции по разделам ----------
// У каждого раздела своя инструкция. При первом заходе в раздел с этого устройства она
// запускается сама, потом открывается кнопкой «Как пользоваться» рядом с заголовком.
// Подсветка элемента и карточка с пояснением; шаг без элемента на экране пропускается.
// Esc закрывает, стрелки листают.
const watchId = (key) => (state.release && (state.release.watchlist || {})[key] || {}).id;
const openFold = (title) => () => {
  const d = [...document.querySelectorAll("details.fold")].find((x) => x.querySelector("summary span")?.textContent.startsWith(title));
  if (d) d.open = true;
  return d || null;
};
const openFirst = (sel) => () => { const d = document.querySelector(sel); if (d) d.open = true; return d; };
const TOURS = {
  release: [
    { sel: "#snapshot", title: "Версия среза", text: "Здесь выбирается срез: период и версия сборки. Версия записывается в адрес страницы, поэтому коллега по ссылке увидит ту же картину." },
    { sel: ".page-head", title: "Шапка выпуска", text: "В шапке указан период, версия среза и версия метода. Если метод обновился, мы пересобираем срез и сохраняем прежнюю версию рядом." },
    { pick: openFold("Охват и счётчики"), title: "Охват и счётчики", text: "Мы раскрыли счётчики. Записи CT.gov показывают исследования I и II фазы, обновлённые за период. Сигнал новизны считает вещества с кодом разработки или основой международного названия. Фильтр новых кандидатов дополнительно убирает уже одобренные в США. Площадки в Японии и Китае означают центры исследований, решения регуляторов этих стран считаются отдельно. Серая точка у источника значит, что его ещё не проверяли." },
    { sel: ".release .cand-card", title: "Карточка кандидата", text: "Каждая карточка отвечает на три вопроса: что произошло, насколько обоснован вывод и что сделать дальше. Карточки стоят по убыванию приоритета разбора." },
    { sel: ".release .cand-card .prio", title: "Приоритет разбора", text: "Число от 0 до 100 показывает очередь просмотра в этой версии среза. Это не вероятность успеха и не оценка выгоды. В списке кандидатов и в досье оно считается так же." },
    { sel: ".release .cand-card .blk", title: "Событие", text: "Мы показываем одно решающее событие периода с датой и ссылкой на первоисточник. Если запись CT.gov хранит только месяц, мы так и пишем. Для остановки исследования рядом стоит дословная причина из реестра." },
    { sel: ".release .cand-card .badge.st", title: "Статус вывода", text: "Цветной ярлык показывает маршрут: разработка, лицензирование, производство, наблюдение или снижение приоритета. Рядом статус: автоматическая гипотеза, требует проверки или решение команды. Решение команды всегда подписано автором и датой." },
    { pick: openFirst(".release .cand-card details.why"), title: "Почему так", text: "Мы раскрыли обоснование совета. В нём перечислено, какие направления оценки сильные и что мешает решению." },
    { sel: ".release .cand-card .btn-link.wide", title: "Разобрать досье", text: "Главный переход ведёт в досье кандидата. Там собраны доказательства, пробелы, сравнение и расчёт для России." },
    { sel: "#watch", title: "Наблюдение команды", text: "Эти молекулы команда разбирает вручную, поэтому они стоят отдельно от автоматического выпуска. Их решения не пересчитываются радаром." },
    { sel: "#changes", title: "Почему изменился выпуск", text: "Мы сравниваем срез с предыдущим. Плюс отмечает новых участников пятёрки, минус отмечает выбывших. Нажмите строку, чтобы увидеть было и стало, изменившееся направление оценки и его причину. События окна мы перечисляем отдельно и причиной без пересчёта не называем." },
  ],
  candidates: [
    { sel: ".page-head", title: "Все кандидаты", text: "Здесь собраны все вещества, прошедшие фильтр новых кандидатов в выбранном срезе. Число справа от заголовка показывает их количество." },
    { sel: "#cf", title: "Поиск", text: "Ищите по коду разработки, международному названию, спонсору или показанию. Нажмите Enter, и фильтр сохранится в адресе страницы." },
    { sel: ".toolbar .seg", title: "Фильтры", text: "Переключатели сужают список по нашему совету и по стране площадки исследования. Повторное нажатие снимает фильтр." },
    { sel: "table thead", title: "Колонки таблицы", text: "Фаза взята из CT.gov или из решения FDA. Совет показан вместе со статусом вывода. Диапазон оценки и приоритет разбора объяснены на следующих шагах." },
    { sel: "table .bar", title: "Диапазон оценки", text: "Полоса показывает, где может оказаться итог по шкале команды от 0 до 100. Чем меньше данных, тем шире полоса. Две отметки обозначают пороги 40 и 65. Точная оценка рисуется точкой." },
    { sel: "table .badge.st", title: "Статус вывода", text: "Автоматическая гипотеза ещё не проверена экспертом. Требует проверки значит, что у кандидата есть ограничение или спорный источник." },
    { sel: "tr.click", title: "Строка ведёт в досье", text: "Нажмите на строку или на название, чтобы открыть досье. Кнопка назад в браузере вернёт к тому же фильтру." },
    { sel: ".pager", title: "Сколько показано", text: "Мы показываем по 100 строк. Кнопка «Показать ещё» добавляет следующую сотню, число страниц сохраняется в адресе." },
  ],
  events: [
    { sel: ".page-head", title: "События периода", text: "Здесь каждое событие из реестров: регистрация исследования, начало набора, результаты, завершение сбора данных, остановка и решения FDA." },
    { sel: "#ef", title: "Поиск", text: "Ищите по названию исследования или препарата. Фильтр сохраняется в адресе страницы." },
    { sel: ".toolbar .seg", title: "Тип события и страна", text: "Переключатели оставляют один тип события или одну страну площадки. Страна площадки не означает решение регулятора этой страны." },
    { sel: "td.dates", title: "Три даты", text: "Верхняя дата показывает, когда событие произошло. Ниже стоит дата сообщения в источнике и дата нашей загрузки. Для остановки датой служит обновление записи, сама остановка могла случиться раньше." },
    { sel: "tbody td a", title: "Первоисточник", text: "Название ведёт на запись в реестре. Номер записи стоит рядом серым цветом." },
    { sel: "tbody .chip", title: "Связанные вещества", text: "Под событием перечислены все вещества исследования. Каждое ведёт в своё досье. Комбинации разделены, поэтому у события может быть несколько веществ." },
    { sel: ".pager", title: "Сколько показано", text: "Мы показываем по 100 событий. Кнопка «Показать ещё» добавляет следующие." },
  ],
  dossier: [
    { sel: ".dossier-head", title: "Шапка досье", text: "Шапка остаётся наверху при прокрутке. В ней каноническое имя, алиасы, показание и стадия с источником. Кнопки справа копируют ссылку, принимают замечание и выгружают досье в Markdown." },
    { sel: ".onpage", title: "Навигация", text: "Ссылки переносят к нужной части досье: совет, доказательства, пробелы, сравнение и расчёт." },
    { sel: "#d-decision", title: "Совет", text: "Сверху указан источник решения: автоматическая гипотеза или решение команды. Ниже ответы на четыре вопроса: что установлено, насколько надёжно, какое следующее действие и что изменит решение. Красным отмечены закрытые маршруты." },
    { sel: ".score-head", title: "Приоритет разбора", text: "Крупное число показывает очередь просмотра. Строка ниже говорит, сколько направлений заполнено и насколько данные сузили диапазон. Это не вероятность успеха." },
    { sel: ".domains", title: "Шесть направлений", text: "Оценка собирается из клиники, доступа в России, конкурентов, экономики, прав и исполнения. Наведите курсор на строку или выберите её клавишей Tab, чтобы прочитать основание." },
    { sel: ".g-legend", title: "Цвет оценок", text: "Оценки от 0 до 4 окрашены в зелёный: чем темнее, тем сильнее направление. Штриховка со знаком вопроса означает, что данных нет, и мы не подставляем вместо них ноль." },
    { sel: ".conflict", title: "Источники расходятся", text: "Если реестр и сообщение компании говорят разное, мы показываем оба источника рядом и советуем проверку." },
    { sel: ".readout", title: "Первичная точка", text: "Здесь главный показатель исследования по группам: сколько пациентов вошло в анализ и какое значение получено. Вывод о значимости взят из источника." },
    { sel: ".molecule", title: "Что мы узнали о молекуле", text: "Мы собираем этот блок из открытых баз: ChEMBL, Europe PMC, FDA Orange Book и поисковой платформы Роспатента. У каждой строки есть ссылка на источник." },
    { sel: "#d-evidence", title: "Доказательства", text: "Каждый факт ведёт на первоисточник. Рядом роль вещества в исследовании, три даты и дословная причина остановки. Сообщения компаний отмечены статусом проверки." },
    { sel: "#d-gaps", title: "Что нужно уточнить", text: "Мы прямо показываем пробелы: вид пропуска, вопрос, кому его задать и какой маршрут зависит от ответа. Эти вопросы мы передаём клиницисту и бизнесу." },
    { sel: "#d-comp", title: "С кем сравниваем", text: "Сначала идёт контроль из протокола исследования. Ниже клинически сопоставимые исследования с тем же состоянием и линией, затем косвенные с указанием ограничений. Нажмите на исследование, чтобы раскрыть подробности." },
    { sel: "#d-calc", title: "Расчёт для России", text: "Ссылка открывает расчёт именно для этого кандидата. Если своих вводов нет, мы покажем, каких полей не хватает." },
    { sel: "#fb", title: "Сообщить о неточности", text: "Если вы нашли ошибку, отправьте замечание. Срез и кандидат подставятся сами, перед отправкой вы увидите текст." },
  ],
  calc: [
    { sel: ".tabs-calc", title: "Три расчёта", text: "Сделка оценивает лицензию. Спрос считает пациентов, упаковки и оборот по месяцам. Фармакоэкономика собирает формулы из материалов организаторов." },
    { sel: ".empty-calc", title: "Нет собственных вводов", text: "У этого кандидата нет профиля для России, поэтому денег мы не показываем. Таблица перечисляет поля и адресатов вопросов. Учебный пример BMS-986365 открывается отдельной кнопкой." },
    { sel: ".note.training", title: "Чей это расчёт", text: "Плашка называет актив, дату оценки и версию сценария. Учебный сценарий BMS-986365 построен на допущениях команды и решением по сделке не является." },
    { sel: "#scen", title: "Сценарий", text: "Низкий, базовый и высокий сценарии меняют все допущения разом. Кнопка «Сбросить» возвращает значения выбранного сценария." },
    { sel: "#sliders", title: "Попробуйте изменить", text: "Цена указана за пациенто-месяц, это единица модели. Меняйте цену, долю назначений или год запуска, и расчёт обновится сам. Нажмите кнопку ниже, и мы снизим цену до 70 000 ₽.",
      action: ["Снизить цену до 70 000 ₽", () => { const s = document.querySelector("input[name=net_price_rub]"); if (s) { s.value = 70000; s.dispatchEvent(new Event("input", { bubbles: true })); } }] },
    { sel: "#verdict", wait: 700, title: "Главный итог", text: "Здесь дисконтированный вклад после аванса за весь горизонт. Зелёная карточка значит, что сделка окупается при этих допущениях. Действие по сделке на решение в досье не влияет." },
    { sel: ".cmp-table", title: "База, сценарий, разница", text: "Таблица сравнивает базовый сценарий с вашими изменениями. Подсвечены строки, которые изменились. Порог потока показывает, сколько новых пациентов в год нужно для окупаемости." },
    { sel: ".funnel-steps", title: "От пациентов к обороту", text: "Во вкладке спроса шаги идут от новых входов в линию через доступ и назначения к пациенто-месяцам, упаковкам и обороту. Пустая цена, ноль и положительная цена считаются по-разному." },
  ],
  scale: [
    { sel: ".page-head", title: "Шкала команды", text: "Это учебный расчёт по методике Андрея. Здесь можно вручную собрать оценку и посмотреть, как веса и пробелы меняют итог. Решения по кандидатам эта вкладка не меняет." },
    { sel: "#domains-input", title: "Шесть направлений", text: "Слева названия направлений, рядом их вес из 100. Клиника весит 20, доступ в России 15, конкуренты 10, экономика 25, права 15, исполнение 15." },
    { sel: ".pick", title: "Оценка от 0 до 4", text: "Нажмите цифру, чтобы поставить оценку направлению. Знак вопроса значит, что данных нет. Выбранная оценка подсвечивается зелёным: чем выше, тем темнее." },
    { sel: "#mode", title: "Точная оценка или коридор", text: "В режиме коридора первое нажатие задаёт нижнюю границу, второе верхнюю. Так отражается неуверенность: например, клиника от 1 до 2." },
    { sel: "#prof", title: "Готовые примеры", text: "Примеры заполняют все направления разом. Нажмите кнопку ниже, и мы загрузим пример «Нет прав»: при высоком балле он показывает стоп маршрута.",
      action: ["Загрузить пример «Нет прав»", () => { const a = [...document.querySelectorAll("#prof a")].find((x) => x.textContent.includes("Нет прав")); if (a) a.click(); }] },
    { sel: "#sres .score-head", wait: 500, title: "Итог", text: "Крупное число показывает итог по шкале. Если все направления точные, мы показываем одно число. Если есть пробелы или коридоры, показываем диапазон от худшего до лучшего случая." },
    { sel: "#sres .bar", title: "Полоса и пороги", text: "Отметки 40 и 65 делят очередь: ниже 40 отложить, выше 65 углубить разбор. Если диапазон пересекает порог, мы советуем уточнить решающий факт. Точная оценка рисуется точкой, красный цвет означает стоп." },
    { sel: "#sres .small.muted", title: "Заполнено и сужено", text: "Заполнено показывает долю веса с оценками. Сужено показывает, насколько данные сузили диапазон. Коридор от 0 до 4 ничего не сужает и в заполнение не идёт." },
    { sel: "#sres .domains", title: "Вклад направлений", text: "Полоски показывают вклад каждого направления в итог. Цвет оценки тот же, что в досье." },
    { sel: "#sres .err", title: "Стоп маршрута", text: "Ноль по клинике, правам или исполнению закрывает маршрут при любом итоге. Поэтому высокий балл не отменяет стоп." },
  ],
  reference: [
    { sel: ".kpis", title: "Онкостатистика России", text: "Мы взяли эти числа из справочника организаторов кейса за 2024 год. Число 59 405 считает пациентов, число 65 200 считает опухоли." },
    { sel: ".seg", title: "Состояние болезни", text: "Переключатель оставляет исследования одного состояния рака простаты. Выбор сохраняется в адресе страницы." },
    { sel: "table", title: "Опорные исследования", text: "В таблице 35 исследований из справочника. Наведите курсор на строку, чтобы прочитать общую выживаемость и ограничения. Цифры в скобках ведут на источники." },
    { sel: ".folds", title: "Регистрация и критерии", text: "Ниже раскрываются регистрация в России, онкостатистика и критерии ответа. Статус регистрации пока не сверен с ГРЛС." },
  ],
  run: [
    { sel: "#pre", title: "Быстрый выбор периода", text: "Кнопки ставят начало периода от выбранной даты окончания. Обе даты включаются, поэтому семь дней означают семь календарных дат." },
    { sel: "#rf .form", title: "Период и база", text: "Выберите даты и срез для сравнения. С базой сравнения выпуск покажет, что изменилось и почему." },
    { sel: "fieldset.modes", title: "Источник данных", text: "Обновление заново запрашивает реестры. Повтор читает только сохранённые ответы и даёт тот же результат. Отметка «на дату» отбрасывает всё, что опубликовано позже даты окончания." },
    { sel: "#rsum", title: "Проверка перед запуском", text: "Мы показываем число календарных дней и базу сравнения, чтобы ошибку периода было видно до запуска." },
    { sel: "#rbtn", title: "Построить", text: "Сборка идёт на сервере несколько минут. Каждый запуск создаёт новую версию среза, прежняя не перезаписывается." },
    { sel: ".list", title: "Журнал запусков", text: "Здесь статусы прошлых сборок: завершено, частичный результат, не удалось или прервано перезапуском. Ссылка открывает собранную версию." },
  ],
  method: [
    { sel: ".kpis", title: "Коротко о радаре", text: "Мы показываем число автотестов, отсутствие нейросетей в расчётах и дату последнего прогона тестов." },
    { sel: ".pipeline", title: "Семь шагов", text: "Нажмите на шаг, чтобы прочитать, как он устроен. Радар работает по правилам и формулам, поэтому любой результат можно повторить." },
    { sel: "#pdetail", title: "Описание шага", text: "Здесь появляется описание выбранного шага простыми словами." },
    { sel: ".folds", title: "Тесты и ограничения", text: "Ниже раскрываются автотесты по разделам, матрица приёмки кейса и честный список ограничений." },
  ],
};
const tour = { i: -1, spot: null, pop: null, steps: [], name: null };
function tourStart(name, i = 0) {
  const steps = TOURS[name];
  if (!steps) return;
  tour.steps = steps; tour.name = name;
  if (!tour.spot) {
    tour.spot = Object.assign(document.createElement("div"), { className: "tour-spot" });
    tour.pop = Object.assign(document.createElement("div"), { className: "tour-pop" });
    tour.pop.setAttribute("role", "dialog");
    tour.pop.setAttribute("aria-live", "polite");
    document.body.append(tour.spot, tour.pop);
  }
  document.body.classList.add("touring");
  tourShow(i, 1);
}
function tourEnd() {
  tour.i = -1; tour.name = null;
  document.body.classList.remove("touring");
  if (tour.spot) { tour.spot.remove(); tour.pop.remove(); tour.spot = tour.pop = null; }
}
async function waitFor(sel, ms = 1200) {
  const t0 = performance.now();
  while (performance.now() - t0 < ms) {
    const el = document.querySelector(sel);
    if (el && el.getBoundingClientRect().height > 0) return el;
    await new Promise((r) => setTimeout(r, 100));
  }
  return null;
}
async function tourShow(i, dir = 1) {
  const steps = tour.steps;
  if (i < 0) i = 0;
  if (i >= steps.length) { tourEnd(); return; }
  tour.i = i;
  const st = steps[i];
  tour.pop.innerHTML = `<div class="tour-wait">…</div>`;
  const el = st.pick ? st.pick() : await waitFor(st.sel);
  if (tour.i !== i) return;
  // элемента нет на этом экране (например, нет противоречия источников): шаг пропускаем
  if (!el || el.getBoundingClientRect().height === 0) { tourShow(i + dir, dir); return; }
  await new Promise((r) => setTimeout(r, st.wait || 200));
  if (tour.i !== i) return;
  el.scrollIntoView({ block: "center", behavior: canAnimate() ? "smooth" : "auto" });
  await new Promise((r) => setTimeout(r, canAnimate() ? 380 : 0));
  tour.target = el;
  tour.pop.innerHTML = `
    <div class="tour-top"><span class="tour-n">${i + 1} / ${steps.length}</span><button class="tour-x" aria-label="Закрыть">×</button></div>
    <h3>${esc(st.title)}</h3><p>${esc(st.text)}</p>
    ${st.action ? `<button class="tour-act">${esc(st.action[0])}</button>` : ""}
    <div class="tour-dots">${steps.map((_, k) => `<i class="${k === i ? "on" : k < i ? "past" : ""}"></i>`).join("")}</div>
    <div class="tour-nav"><button class="ghost sm tour-prev" ${i === 0 ? "disabled" : ""}>Назад</button>
      <button class="sm tour-next">${i === steps.length - 1 ? "Готово" : "Далее"}</button></div>`;
  tour.pop.querySelector(".tour-x").onclick = tourEnd;
  tour.pop.querySelector(".tour-prev").onclick = () => tourShow(i - 1, -1);
  tour.pop.querySelector(".tour-next").onclick = () => tourShow(i + 1, 1);
  const act = tour.pop.querySelector(".tour-act");
  if (act) act.onclick = () => { st.action[1](); act.disabled = true; act.textContent = "✓ Готово, смотрите результат"; };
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
  else if (e.key === "ArrowRight") tourShow(tour.i + 1, 1);
  else if (e.key === "ArrowLeft") tourShow(tour.i - 1, -1);
});
// Кнопка «Как пользоваться» справа от заголовка раздела; первый заход с устройства
// запускает инструкцию раздела сам (отметка в localStorage: howto:<раздел>).
function mountHowto(name) {
  if (!TOURS[name]) return;
  const h1 = view.querySelector("h1");
  if (h1 && !view.querySelector(".howto")) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "howto ghost sm";
    b.innerHTML = `<span aria-hidden="true">▶</span> Как пользоваться`;
    b.addEventListener("click", () => tourStart(name));
    h1.insertAdjacentElement("afterend", b);
  }
  const key = "howto:" + name;
  if (!localStorage.getItem(key) && tour.i < 0) {
    localStorage.setItem(key, "1");
    setTimeout(() => { if (currentSection() === name) tourStart(name); }, 700);
  }
}
const currentSection = () => ((location.hash || "#/release").slice(2).split("?")[0].split("/")[0]) || "release";

// ---------- роутер ----------
async function route() {
  const hash = location.hash || "#/release";
  const [path, query] = hash.slice(2).split("?");
  const [name, arg] = path.split("/");
  const tab = name === "dossier" ? "candidates" : name;
  if (tour.i >= 0 && tour.name !== (name || "release")) tourEnd();
  setActiveTab(tab);
  view.innerHTML = skeleton();
  try {
    if (!state.snapshots.length) await loadSnapshots();
    const urlSnap = new URLSearchParams(query || "").get("snap");
    if (urlSnap && !useSnap(urlSnap)) {
      view.innerHTML = `<div class="err">Срез «${esc(urlSnap)}» недоступен. Выберите другой срез в списке сверху.</div>`;
      return;
    }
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
    mountHowto(name || "release");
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
