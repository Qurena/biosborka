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
      el.textContent = parts.map((v) => nf(Math.round(v * e))).join(el.dataset.sep || " / ");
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
  // Все направления оценены точно, диапазон схлопывается в точку: рисуем маркер, а не щель.
  const point = q.s_max - q.s_min < 1.5;
  const stop = q.admission === "Стоп";
  const left = Math.max(0, q.s_min), width = Math.max(0.8, q.s_max - q.s_min);
  const range = point ? `ровно ${nf(q.s_min, 0)}` : `${nf(q.s_min, 0)}–${nf(q.s_max, 0)}`;
  const tip = `Оценка ${range} из 100. Данными подтверждено ${nf(q.coverage_pct)}% оценки. Отметки 40 и 65 показывают пороги очереди.${stop ? " Высокий балл не отменяет стоп, потому что одно из направлений закрывает маршрут." : ""}`;
  return `<div class="bar ${stop ? "is-stop" : ""}" role="img" aria-label="${esc(tip)}" data-tip="${esc(tip)}">
      ${point ? `<div class="dot" style="left:${left}%"></div>` : `<div class="fill" style="left:${left}%;width:${width}%"></div>`}
      <div class="thr" style="left:40%"></div><div class="thr" style="left:65%"></div></div>
    ${legend ? `<div class="bar-legend"><span>0</span><span>${point ? "точная оценка " : ""}${range}${stop ? ", маршрут закрыт" : ""}</span><span>100</span></div>` : ""}`;
}
function setActiveTab(name) {
  document.querySelectorAll("#tabs a").forEach((a) => a.classList.toggle("active", a.dataset.tab === name));
  moveTabIndicator();
}
function errorBox(e) { return `<div class="err">${esc(e.message || e)}</div>`; }
const go = (hash) => { location.hash = hash; };
function clickRows(root) {
  root.querySelectorAll("[data-href]").forEach((el) => {
    el.addEventListener("click", (e) => { if (!e.target.closest("a, button, details")) go(el.dataset.href); });
  });
}
const fold = (title, body, open = false, extra = "") =>
  `<details class="fold" ${open ? "open" : ""}><summary><span>${title}</span>${extra}</summary><div class="fold-body">${body}</div></details>`;
const count = (n) => `<span class="count">${n}</span>`;

// ---------- загрузка ----------
// Срез по умолчанию: самая свежая версия. Срез из адреса (?snap=)
// главнее локального выбора: ссылка открывает ту же версию в любом браузере (W07).
function defaultSnapshot() {
  const revision = (s) => Number((s.version || "r1").slice(1));
  return [...state.snapshots].sort((a, b) => a.period.to.localeCompare(b.period.to)
    || revision(a) - revision(b) || a.run_at.localeCompare(b.run_at)).pop()?.id || null;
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
    `<option value="${esc(s.id)}" ${s.id === state.snap ? "selected" : ""}>${esc(snapshotOptionLabel(s))}</option>`).join("");
}
// Подпись среза в списке: буква среза, период словами и номер версии, без служебных строк.
const MONTHS_GEN = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"];
function humanPeriod(from, to) {
  const [fy, fm, fd] = from.split("-").map(Number), [ty, tm, td] = to.split("-").map(Number);
  if (fy === ty && fm === tm) return `${fd}–${td} ${MONTHS_GEN[tm - 1]} ${ty}`;
  if (fy === ty) return `${fd} ${MONTHS_GEN[fm - 1]}–${td} ${MONTHS_GEN[tm - 1]} ${ty}`;
  return `${fd} ${MONTHS_GEN[fm - 1]} ${fy}–${td} ${MONTHS_GEN[tm - 1]} ${ty}`;
}
function snapshotOptionLabel(s) {
  const letter = (s.label.match(/^Срез ([A-ZА-Я])\b/) || [])[1];
  const version = Number(String(s.version || "r1").replace(/\D/g, "")) || 1;
  return `${letter ? "Срез " + letter + ", " : ""}${humanPeriod(s.period.from, s.period.to)}, версия ${version}`;
}
function useSnap(id) {
  if (!id || id === state.snap) return true;
  if (!state.snapshots.some((s) => s.id === id)) return false;
  state.snap = id; state.release = null; renderSnapSel();
  return true;
}
const withSnap = (hash, snap = state.snap) => hash + (hash.includes("?") ? "&" : "?") + "snap=" + encodeURIComponent(snap);
const dossierHref = (id, snap) => withSnap("#/dossier/" + encodeURIComponent(id), snap);
const releaseHref = (params = {}, snap = state.snap) => withSnap("#/release?" + new URLSearchParams(params), snap);
snapSel.addEventListener("change", () => {
  state.snap = snapSel.value; sessionStorage.setItem("snap", state.snap); state.release = null;
  const [path, query] = (location.hash || "#/release").split("?");
  const p = new URLSearchParams(query || ""); p.set("snap", state.snap); p.delete("offset");
  location.hash = path + "?" + p.toString();
});
async function release() {
  const snap = state.snap;
  if (state.release?.id === snap) return state.release;
  const data = await api(`/snapshots/${encodeURIComponent(snap)}?limit=1`);
  if (state.snap === snap) state.release = data;
  return data;
}

// ---------- Выпуск ----------
const COVERAGE_STATUS = {
  checked: "Проверено",
  has_events: "Есть сверенные записи",
  not_checked: "Не проверено",
  partial: "Частично проверено",
  error: "Источник недоступен",
};
const COVERAGE_COUNTRY = { US: "США", JP: "Япония", CN: "Китай" };
const COVERAGE_SCOPE = { trial: "Исследования", decision: "Регистрация" };

function coverageLabel(row) {
  if (row.status === "checked" && row.events === 0) return "После проверки — 0 событий";
  return COVERAGE_STATUS[row.status] || "Статус неизвестен";
}

// Реестры без открытого API или с запретом выгрузки: их проверяют вручную по прямым ссылкам.
const MANUAL_REGISTRIES = {
  "jRCT / JPRN": { why: "Условия сайтов запрещают автоматическую выгрузку", links: [["jRCT", "https://jrct.mhlw.go.jp/"], ["JPRN (UMIN-CTR)", "https://center6.umin.ac.jp/cgi-open-bin/ctr_e/index.cgi"]] },
  "PMDA / MHLW": { why: "Открытого API нет, решения публикуются списками", links: [["Одобренные препараты PMDA", "https://www.pmda.go.jp/english/review-services/reviews/approved-information/drugs/0002.html"], ["Отчёты экспертизы PMDA", "https://www.pmda.go.jp/english/review-services/reviews/approved-information/drugs/0001.html"]] },
  "CDE / ChiCTR": { why: "Открытого API нет, поиск закрыт проверкой на робота", links: [["ChiCTR", "https://www.chictr.org.cn/searchprojEN.html"], ["CDE", "https://www.cde.org.cn/"]] },
  "NMPA": { why: "Открытого API нет", links: [["NMPA", "https://english.nmpa.gov.cn/"]] },
};
const RF_MANUAL = [["ГРЛС", "https://grls.minzdrav.gov.ru/GRLS.aspx", "регистрация в России, поиск закрыт капчей"],
  ["Реестр разрешённых КИ", "https://grls.minzdrav.gov.ru/CIPermitionReg.aspx", "исследования в России"],
  ["Предельные цены ЖНВЛП", "https://grls.minzdrav.gov.ru/PriceLims.aspx", "цены в России"],
  ["Рубрикатор клинических рекомендаций", "https://cr.minzdrav.gov.ru/", "стандарт лечения в России"]];
function renderCoverage(r, open) {
  const all = r.coverage || [];
  const rows = all.filter((x) => x.status !== "not_checked");
  const manual = all.filter((x) => x.status === "not_checked");
  const partial = !rows.length || rows.some((x) => x.status !== "checked");
  const src = r.sources || {};
  const period = shortDate(r.period.from) + "–" + shortDate(r.period.to);
  const filterLink = (row) => withSnap("#/events?" + new URLSearchParams({
    ...row.filter, back: releaseHref({ coverage: "1" }, r.id),
  }), r.id);
  const table = rows.map((row) => `<tr>
    <td>${esc(COVERAGE_COUNTRY[row.country])}</td><td>${esc(COVERAGE_SCOPE[row.scope])}</td>
    <td>${esc(row.source)}</td><td>${esc(coverageLabel(row))}</td>
    <td class="num">${row.events > 0 ? `<a href="${esc(filterLink(row))}" aria-label="События: ${esc(COVERAGE_COUNTRY[row.country])}, ${esc(row.source)}">${nf(row.events)}</a>` : nf(row.events)}</td>
  </tr>`).join("");
  const counts = r.counts;
  return `<details id="release-coverage" class="fold" ${open ? "open" : ""}>
    <summary><span>Как собраны данные</span><span class="coverage-status">${partial ? "есть сбои загрузки" : `${rows.length} источника загружены автоматически`}</span></summary>
    <div class="fold-body">
      ${r.derived_from ? `<p class="small muted">Исходная версия: <a href="${withSnap("#/release", r.derived_from)}">${esc(r.derived_from)}</a></p>` : ""}
      <div class="table-wrap"><table class="coverage-table"><thead><tr><th>Страна</th><th>Тип событий</th><th>Источник</th><th>Статус</th><th class="num">События в срезе</th></tr></thead>
      <tbody>${table || '<tr><td colspan="5">Сведения об охвате отсутствуют.</td></tr>'}</tbody></table></div>
      ${manual.length ? `<h3 class="sub">Проверить вручную</h3>
      <p class="small muted">Эти реестры радар не читает сам. Исследования Японии и Китая он всё равно видит через ClinicalTrials.gov, если спонсор их там зарегистрировал.</p>
      <ul class="manual-src">${manual.map((row) => { const m = MANUAL_REGISTRIES[row.source] || { why: "", links: [] }; return `<li><b>${esc(COVERAGE_COUNTRY[row.country])}, ${esc(COVERAGE_SCOPE[row.scope].toLowerCase())}</b><span class="small muted">${esc(m.why)}</span><span>${m.links.map(([t, u]) => `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(t)} ↗</a>`).join(" ")}</span></li>`; }).join("")}
        <li><b>Россия</b><span class="small muted">Сверяется по каждому кандидату в досье</span><span>${RF_MANUAL.map(([t, u, why]) => `<a href="${esc(u)}" target="_blank" rel="noopener" title="${esc(why)}">${esc(t)} ↗</a>`).join(" ")}</span></li></ul>` : ""}
      <dl class="coverage-metrics small">
        <div><dt>Получено записей ClinicalTrials.gov</dt><dd>${nf(src.ctgov?.records)}${src.ctgov?.total_reported != null ? " из " + nf(src.ctgov.total_reported) : ""}</dd></div>
        <div><dt>Событий после дедупликации по ID</dt><dd>${nf(counts.events)}</dd></div>
        <div><dt>Молекул с сигналом новизны</dt><dd>${nf(counts.novel_signal)} из ${nf(counts.candidates)} распознанных</dd></div>
        <div><dt>Прошли правила новизны и одобрения в США</dt><dd><a href="${withSnap("#/candidates", r.id)}">${nf(counts.novel_candidates)}</a> из ${nf(counts.novel_signal)} с сигналом новизны</dd></div>
        <div><dt>Исключено повторов</dt><dd>записи с одинаковым хешем: ${nf(src.ctgov?.duplicate_records)}; события с одинаковым ID: ${nf(src.events_deduplicated)}</dd></div>
      </dl>
      ${r.manual_review_total ? fold(`Несопоставленные пары, ${nf(r.manual_review_total)}`, `<p class="small muted">Связи с конфликтом МНН и неподтверждённые совпадения остаются на ручной проверке.</p>
        <ul id="review-list" class="small"></ul><button type="button" id="review-more" class="ghost sm">Показать пары</button>`) : ""}
    </div>
  </details>`;
}

function attachReview(id) {
  const button = document.getElementById("review-more");
  if (!button) return;
  const list = document.getElementById("review-list");
  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      const result = await api(`/snapshots/${id}/review?limit=10&offset=${list.children.length}`);
      list.insertAdjacentHTML("beforeend", result.items.map((x) =>
        `<li><b>${esc(x.a)} ↔ ${esc(x.b)}</b>, ${esc(x.why)}</li>`).join(""));
      if (list.children.length >= result.total) button.hidden = true;
      else button.textContent = "Показать ещё пары";
    } catch (e) {
      button.textContent = "Повторить загрузку пар";
      button.insertAdjacentHTML("afterend", errorBox(e));
    } finally {
      button.disabled = false;
    }
  });
}

function exportRelease(r) {
  const md = (s) => esc(s).replace(/[\\`*_\[\]{}#|]/g, "\\$&").replace(/\s+/g, " ");
  const line = (e) => e ? `${md(eventLabel(e))}, ${md(eventDateLabel(e))}
Источник: ${md(e.url || "нет ссылки")}, публикация ${md(e.published_at || "дата не указана")}, загрузка ${md(e.fetched_at || "дата не указана")}
` : "Решающее событие не выделено.";
  const items = r.release.map((c) => `## ${md(c.name)}

Показание: ${md(c.conditions?.[0] || "нет данных")}, ${md(c.max_phase || "фаза не указана")}

${line(c.event)}

- Вывод: ${md(routeName(c.action))}, ${md(decisionLabel(c))}
- Следующий шаг: ${md(c.next_action || "не указан")}
- Главное основание: ${md(c.main_reason || "не указано")}

`).join("");
  const rows = (r.coverage || []).map((x) =>
    `- ${COVERAGE_COUNTRY[x.country]}, ${COVERAGE_SCOPE[x.scope]}, ${x.source}: ${coverageLabel(x)} (${x.events ?? "—"})`).join("\n");
  const text = `# Выпуск радара

- Период: ${r.period.from} — ${r.period.to}
- Срез: ${r.id}
- SHA-256: ${r.sha256 || "не указан"}
- Метод: ${r.method?.version || "исходный"}

${items || "Нет кандидатов, прошедших правила.\n"}
## Охват выпуска

${rows}
`;
  const url = URL.createObjectURL(new Blob([text], { type: "text/markdown;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `release_${r.id.replace(/\.json$/, "")}.md`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function viewRelease(params = {}) {
  const requestHash = location.hash;
  const r = await release();
  if (location.hash !== requestHash) return;
  if (!params.snap) history.replaceState(history.state, "", releaseHref(params, r.id));
  const watches = Object.values(r.watchlist || {});
  const selectedWatch = watches.some((c) => c.id === params.item);
  const title = "Кандидаты выпуска";
  view.innerHTML = `
    <div class="page-head release-head"><div><h1>Выпуск</h1>
      <span class="muted small">${humanPeriod(r.period.from, r.period.to)}${r.mode?.kind === "as_known" ? ", " + esc(r.mode.label) : ""}</span>
    </div><div class="release-tools">
      <a class="btn-link" href="${withSnap("#/compare", r.id)}">Сравнить срезы</a>
      <button class="ghost sm" type="button" id="release-export">Скачать выпуск</button>
    </div></div>
    <section aria-label="${title}"><h2>${title}</h2>
      ${mobileList(r.release, releaseHref({}, r.id))}
      <div class="release-list d-only">${r.release.map((c) => candidateCard(c, r.id)).join("") || "<p class='muted'>За этот период нет кандидатов, прошедших правила выпуска.</p>"}</div>
    </section>
    ${watches.length ? fold("На контроле у аналитиков", mobileList(watches, releaseHref({}, r.id)) + '<div class="release-list d-only">' + watches.map((c) => candidateCard(c, r.id)).join("") + "</div>", selectedWatch, count(watches.length)) : ""}
    ${renderCoverage(r, params.coverage === "1")}`;
  attachReview(r.id);
  bindSheets(view);
  document.getElementById("release-export").addEventListener("click", () => exportRelease(r));
  if (params.item) {
    const row = [...view.querySelectorAll("[data-candidate]")].find((el) => el.dataset.candidate === params.item);
    row?.scrollIntoView({ block: "nearest" });
  }
}
const SOURCE_LABEL = { team: "Эксперт", auto: "Автоматическая гипотеза" };
function decisionBadge(c) {
  const label = c.action_source === "team" ? "Решение аналитика" : (c.status || "Автоматическая гипотеза");
  const cls = c.action_source === "team" ? "st-team" : c.status === "Требует проверки" ? "st-check" : "st-auto";
  return `<span class="badge st ${cls}">${esc(label)}</span>`;
}
const eventLabel = (event) => ({
  enrollment_started: "Начало набора", results_posted: "Опубликованы результаты",
  trial_stopped: "Остановка исследования", trial_registered: "Зарегистрирован протокол",
}[event.type] || event.label);
const eventDateLabel = (event) => {
  const date = shortDate(event.date);
  if (!date) return "дата события не указана";
  if (event.date_basis === "last_update") return date + " (обновление записи)";
  return date + (event.in_period === false ? " (вне периода выпуска)" : "");
};

function evidenceLink(url, label) {
  return /^https?:\/\//i.test(url || "")
    ? `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(label)}</a>`
    : esc(label);
}

// Название реестра по адресу записи: на первой странице вместо кода записи стоит ссылка.
function registryName(url) {
  const host = (/^https?:\/\/([^/]+)/i.exec(url || "") || [])[1] || "";
  if (host.includes("clinicaltrials.gov")) return "ClinicalTrials.gov";
  if (host.includes("fda.gov")) return "FDA";
  if (host.includes("ema.europa.eu")) return "EMA";
  return host.replace(/^www\./, "") || "Источник";
}
function sourceDisclosure(event) {
  if (!event) return "";
  const quote = event.quote || event.title;
  const excerpt = quote?.length > 240 ? quote.slice(0, 240) + "…" : quote;
  const expected = [
    ["start_date", "Ожидаемое начало набора"],
    ["primary_completion", "Ожидаемая дата первичной точки"],
  ].filter(([key]) => event.expected?.[key]).map(([key, label]) =>
    `<div><dt>${label}</dt><dd>${shortDate(event.expected[key])}</dd></div>`).join("");
  const signals = (event.program_signals || []).map((signal) => `<section class="program-signal">
    <b>Сообщение о программе, ${shortDate(signal.date)}</b>
    <p>${esc(signal.summary || signal.quote)}</p>
    <p>${evidenceLink(signal.url, signal.source || "Сообщение спонсора")}</p>
  </section>`).join("");
  const link = /^https?:\/\//i.test(event.url || "") ? `<a class="src-link" href="${esc(event.url)}" target="_blank" rel="noopener" title="${esc(event.record_id || "")}">${esc(registryName(event.url))} ↗</a>` : "";
  return `<div class="src">${link}<details class="source-disclosure">
    <summary>Цитата и даты</summary>
    ${excerpt ? `<p class="quote">${event.quote ? "«" + esc(excerpt) + "»" : esc(excerpt)}</p>` : ""}
    <dl class="source-dates">
      <div><dt>${event.date_basis === "last_update" ? "Обновление реестра" : "Событие"}</dt><dd>${shortDate(event.date) || "нет даты"}</dd></div>
      <div><dt>Публикация</dt><dd>${shortDate(event.published_at) || "нет даты"}</dd></div>
      <div><dt>Загрузка</dt><dd>${shortDate(event.fetched_at) || "нет даты"}</dd></div>${expected}
    </dl>
    ${signals}
  </details></div>`;
}

function decisionLabel(c) {
  if (c.action_source === "team") return "Решение аналитика";
  if (c.status === "Требует проверки") return "Автоматическая гипотеза, требует проверки";
  return c.status || "Автоматическая гипотеза";
}

function candidateCard(c, snap) {
  const ev = c.event;
  const limit = c.route_limits?.[0];
  const query = new URLSearchParams({ back: releaseHref({ item: c.id }, snap) });
  return `<article class="candidate-release-row" data-candidate="${esc(c.id)}" aria-label="${esc(c.name)}">
    <div><h3>${esc(c.name)}</h3><p class="small muted">${esc(c.conditions?.[0] || "Показание не указано")}${c.max_phase ? ", " + esc(phaseShort(c.max_phase)) : ""}</p></div>
    <div><b>${ev ? esc(eventLabel(ev)) : "Решающее событие не выделено"}</b>
      ${ev ? `<p class="small muted">${esc(eventDateLabel(ev))}</p>${sourceDisclosure(ev)}` : ""}</div>
    <div>${actionBadge(c.action)}<p class="small muted">${esc(decisionLabel(c))}</p></div>
    <div><span class="small muted">Следующий шаг</span><p>${esc(c.next_action || "Не указан")}</p>
      ${limit ? `<p class="small release-risk">Маршрут «${esc(limit.route)}» закрыт, ${esc(limit.reason)}</p>` : ""}</div>
    <a class="btn-link primary" href="${esc(dossierHref(c.id, snap) + "&" + query)}">Открыть досье<span class="sr-only"> ${esc(c.name)}</span></a>
  </article>`;
}

// ---------- Телефон: список «название и оценка», по нажатию шторка с полным досье ----------
const MOBILE = window.matchMedia("(max-width: 640px)");
function scoreTone(q) {
  if (!q || q.s_min === null || q.s_min === undefined) return "t-q";
  if (q.admission === "Стоп") return "t-stop";
  const m = (q.s_min + q.s_max) / 2;
  return m >= 65 ? "t3" : m >= 40 ? "t2" : "t1";
}
// Число в списке и в шапке: приоритет разбора, по нему отсортирован выпуск. Цвет берётся из диапазона оценки.
function scoreBadge(q, priority, cls = "m-score") {
  const v = priority === null || priority === undefined ? null : Math.round(priority);
  const tip = v === null ? "Приоритета пока нет" : `Приоритет разбора ${v} из 100`;
  return `<span class="${cls} ${scoreTone(q)}" aria-label="${esc(tip)}"${v === null ? "" : ` data-count="${v}"`}>${v === null ? "?" : v}</span>`;
}
function mobileList(items, back) {
  if (!items.length) return "";
  return `<ul class="m-list m-only">${items.map((c) => `<li><a class="m-row" href="${esc(dossierHref(c.id) + "&" + new URLSearchParams({ back }))}" data-sheet="${esc(c.id)}" data-back="${esc(back)}">
    <span class="m-name">${esc(c.name)}</span>${scoreBadge(c.queue, c.priority)}</a></li>`).join("")}</ul>`;
}
const sheet = { el: null, closing: false };
const SHEET_EASE = "cubic-bezier(0.32, 0.72, 0, 1)";
function bindSheets(root) {
  root.querySelectorAll("[data-sheet]").forEach((a) => a.addEventListener("click", (e) => {
    if (!MOBILE.matches || e.metaKey || e.ctrlKey) return;
    e.preventDefault();
    openSheet(a.dataset.sheet, a.dataset.back);
  }));
}
function openSheet(cid, back) {
  closeSheet(true);
  const wrap = document.createElement("div");
  wrap.className = "sheet-wrap";
  wrap.innerHTML = `<div class="sheet-scrim"></div><section class="sheet" role="dialog" aria-modal="true" aria-label="Досье" tabindex="-1">
    <div class="sheet-head"><span class="sheet-grip" aria-hidden="true"></span><button type="button" class="sheet-x" aria-label="Закрыть">×</button></div>
    <div class="sheet-body">${skeleton()}</div></section>`;
  document.body.appendChild(wrap);
  document.body.classList.add("sheet-open");
  sheet.el = wrap; sheet.closing = false;
  history.pushState({ sheet: cid }, "");
  const panel = wrap.querySelector(".sheet"), body = wrap.querySelector(".sheet-body");
  if (canAnimate()) {
    panel.animate([{ transform: "translateY(100%)" }, { transform: "none" }], { duration: 500, easing: SHEET_EASE });
    wrap.querySelector(".sheet-scrim").animate([{ opacity: 0 }, { opacity: 1 }], { duration: 400, easing: "ease-out" });
  }
  panel.focus({ preventScroll: true });
  wrap.querySelector(".sheet-scrim").addEventListener("click", () => history.back());
  wrap.querySelector(".sheet-x").addEventListener("click", () => history.back());
  dragToClose(panel, wrap.querySelector(".sheet-head"));
  renderDossier(body, cid, { back: back || "" }, true)
    .then(() => { enter(body.firstElementChild, 0, 6); countUp(body); growBars(body); })
    .catch((err) => { body.innerHTML = errorBox(err); });
}
// Закрытие: быстрее открытия и с той же кривой; при instant — без анимации (смена адреса).
function closeSheet(instant = false) {
  const wrap = sheet.el;
  if (!wrap || sheet.closing) return;
  sheet.closing = true;
  const done = () => { wrap.remove(); if (sheet.el === wrap) sheet.el = null; document.body.classList.remove("sheet-open"); };
  if (instant || !canAnimate()) { done(); return; }
  const panel = wrap.querySelector(".sheet");
  const from = getComputedStyle(panel).transform;
  panel.animate([{ transform: from === "none" ? "none" : from }, { transform: "translateY(100%)" }], { duration: 280, easing: SHEET_EASE, fill: "forwards" });
  wrap.querySelector(".sheet-scrim").animate([{ opacity: 1 }, { opacity: 0 }], { duration: 280, easing: "ease-out", fill: "forwards" }).finished.then(done, done);
}
// Шторку тянут вниз за верхнюю полосу. Закрываем по расстоянию или по скорости броска.
function dragToClose(panel, handle) {
  let y0 = 0, t0 = 0, dy = 0, active = false;
  handle.addEventListener("pointerdown", (e) => {
    if (e.target.closest("button")) return;
    active = true; y0 = e.clientY; t0 = performance.now(); dy = 0;
    handle.setPointerCapture(e.pointerId);
  });
  handle.addEventListener("pointermove", (e) => {
    if (!active) return;
    dy = e.clientY - y0;
    // Вверх тянется туго, вниз свободно
    panel.style.transform = `translateY(${dy > 0 ? dy : -Math.sqrt(-dy) * 2}px)`;
  });
  const end = () => {
    if (!active) return;
    active = false;
    const v = dy / Math.max(1, performance.now() - t0);
    if (dy > 120 || v > 0.6) { history.back(); return; }
    if (canAnimate() && dy) panel.animate([{ transform: panel.style.transform }, { transform: "none" }], { duration: 300, easing: SHEET_EASE });
    panel.style.transform = "";
  };
  handle.addEventListener("pointerup", end);
  handle.addEventListener("pointercancel", end);
}
window.addEventListener("popstate", () => { if (sheet.el && !(history.state && history.state.sheet)) closeSheet(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && sheet.el && !sheet.closing) history.back(); });

// ---------- Кандидаты ----------
const PAGE = 100;
// Страница списка: «Показано 1–100 из N» и «Показать ещё»; фильтры и смещение живут в адресе.
function pager(total, shown, id) {
  return `<div class="pager small"><span class="muted">Показано 1–${nf(shown)} из ${nf(total)}</span>${shown < total ? `<button class="ghost sm" id="${id}">Показать ещё ${nf(Math.min(PAGE, total - shown))}</button>` : ""}</div>`;
}
const candRow = (c, back) => {
  const href = dossierHref(c.id) + "&" + new URLSearchParams({ back });
  return `<tr class="click" data-href="${esc(href)}">
    <td><a href="${esc(href)}"><b>${esc(c.name)}</b></a> <span class="muted small">${esc(c.countries.join(", "))}</span></td><td>${esc(phaseShort(c.max_phase))}</td>
    <td class="catalog-event">${c.event ? `<b>${esc(eventLabel(c.event))}</b><p class="small muted">${esc(eventDateLabel(c.event))}</p>${sourceDisclosure(c.event)}` : "—"}</td>
    <td><div class="badges">${actionBadge(c.action)}${decisionBadge(c)}</div></td><td>${intervalBar(c.queue)}</td><td class="num"><b>${nf(c.priority, 1)}</b></td></tr>`;
};
// ---------- Сравнение версий ----------
const COMPARE_KIND = {
  added: "Появился в срезе", removed: "Выбыл из среза", eligibility: "Изменился допуск к отбору",
  action: "Изменилось действие", release: "Изменилось место в выпуске", priority: "Изменился приоритет",
  factors: "Изменились основания", events: "Изменились записи событий",
};
const COMPARE_AXIS = { clinical: "Клиника", competition: "Конкуренты", rf_need: "Потребность в РФ", rights: "Права", feasibility: "Площадка" };
const COMPARE_BASIS = { fact: "данные источников", proxy: "косвенная оценка", manual: "ручная оценка", missing: "нет данных" };
const compareNumber = (value) => value == null ? "нет данных" : nf(value, 3);
const compareHash = (params) => `#/compare?${new URLSearchParams(Object.entries(params).filter(([, value]) => value)).toString()}`;
function compareLink(url, label) {
  return /^https?:\/\//i.test(url || "") ? `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(label)} ↗</a>` : esc(label);
}
function compareFactor(factor) {
  const { kind, axis, before, after } = factor;
  const label = { sample: "Состав выборки", comparison_group: "Группа сравнения", coverage: "Доля данных в расчёте", stop_factors: "Стоп-факторы", team: "Решение аналитика" }[kind] || COMPARE_AXIS[axis] || axis;
  const axisValue = (x) => [compareNumber(x.value), COMPARE_BASIS[x.basis]].filter(Boolean).join(", ");
  const teamValue = (x) => x ? [routeName(x.action), x.decided_by, shortDate(x.decided_at)].filter(Boolean).join(", ") : "нет решения команды";
  const value = kind === "coverage" ? (x) => x == null ? "нет данных" : pct(x)
    : kind === "stop_factors" ? (x) => (x || []).join(". ") || "нет"
    : kind === "team" ? teamValue : axisValue;
  const beforeWhy = axis ? before.why : kind === "team" ? before?.main_reason : "";
  const afterWhy = axis ? after.why : kind === "team" ? after?.main_reason : "";
  const counts = factor.comparison_counts;
  const sources = (factor.sources || []).map((s) => compareLink(s.url, [s.label || "Источник", shortDate(s.date)].filter(Boolean).join(", ")));
  return `<li><b>${esc(label)}</b>, ${esc(value(before))} → ${esc(value(after))}
    ${counts ? `<p class="muted">Число других кандидатов того же направления и типа, ${nf(counts[0])} → ${nf(counts[1])}</p>` : ""}
    ${!counts && beforeWhy && beforeWhy !== afterWhy ? `<p class="muted">До — ${esc(beforeWhy)}</p>` : ""}
    ${!counts && afterWhy ? `<p class="muted">После — ${esc(afterWhy)}</p>` : ""}
    ${sources.length ? `<p>${sources.join(", ")}</p>` : ""}</li>`;
}
function compareEvent(edit) {
  const event = edit.after || edit.before;
  const label = edit.before && edit.after ? "Запись изменилась" : edit.after ? "Появилось в срезе" : "Выбыло из среза";
  const record = (e) => `${compareLink(e.url, e.record_id || "Источник")}
    ${e.phase ? `, ${esc(phaseShort(e.phase))}` : ""}${e.status ? `, ${esc(e.status)}` : ""}${e.stop_reason ? `, ${esc(STOP_RU[e.stop_reason] || e.stop_reason)}` : ""}
    <span class="muted">, ${e.date_basis === "last_update" ? "обновление записи" : "дата события"} ${esc(shortDate(e.event_date) || "не указана")}, публикация ${esc(shortDate(e.published_at) || "не указана")}, загрузка ${esc(shortDate(e.fetched_at) || "не указана")}</span>`;
  return `<li><p><b>${esc(label)}</b>, ${esc(TYPE_SHORT[event.type] || event.type)}, ${esc(event.title)}</p>
    ${edit.before ? `<p>До — ${record(edit.before)}</p>` : ""}${edit.after ? `<p>После — ${record(edit.after)}</p>` : ""}</li>`;
}
function compareRow(row, params) {
  const { candidate, before, after, delta, factors, events } = row;
  const rowHash = compareHash({ ...params, candidate });
  const dossierLink = (id, label) => `<a href="${dossierHref(candidate, id)}&back=${encodeURIComponent(rowHash)}">${label}</a>`;
  const versionState = (s) => s ? `${nf(s.priority, 1)}, ${routeName(s.action)}${s.status ? ", " + s.status : ""}` : "записи нет";
  const releaseState = (s) => s ? s.in_release ? "в выпуске" : s.eligible ? "в каталоге" : s.excluded_why || "не прошёл отбор" : "записи нет";
  return `<details class="li change" name="snapshot-comparison" data-candidate="${esc(candidate)}" ${params.candidate === candidate ? "open" : ""}>
    <summary><b>${esc(row.name)}</b><span class="small muted">${esc(COMPARE_KIND[row.kind])}</span>
      ${delta ? `<span class="${delta > 0 ? "delta-up" : "delta-down"}" aria-label="Изменение приоритета ${esc(nf(delta, 1))}">${delta > 0 ? "+" : ""}${nf(delta, 1)}</span>` : ""}</summary>
    <div class="change-body small">
      <p><b>Приоритет и действие</b>, ${esc(versionState(before))} → ${esc(versionState(after))}</p>
      ${(!before || !after || before.in_release !== after.in_release || before.eligible !== after.eligible) ? `<p><b>Отбор</b>, ${esc(releaseState(before))} → ${esc(releaseState(after))}</p>` : ""}
      ${factors.length ? `<p><b>Изменившиеся факторы</b></p><ul>${factors.map(compareFactor).join("")}</ul>` : ""}
      ${((delta && !factors.some((f) => f.kind !== "team")) || row.kind === "action" && !factors.length) ? `<p>Причина сдвига не установлена по сохранённым основаниям.</p>` : ""}
      ${events.length ? `<p><b>Записи о событиях</b>, связь с изменением приоритета требует проверки</p><ul>${events.map(compareEvent).join("")}</ul>` : ""}
      <p>${[before && dossierLink(params.before, "Досье до"), after && dossierLink(params.snap, "Досье после")].filter(Boolean).join(", ")}</p>
    </div></details>`;
}

async function viewCompare(params) {
  const after = state.snapshots.find((s) => s.id === state.snap);
  if (!after) {
    view.innerHTML = `<h1>Сравнение срезов</h1><p><a href="#/run">Построить первый срез</a></p>`;
    return;
  }
  const before = [params.before, after.previous].map((id) => state.snapshots.find((s) => s.id === id)).find(Boolean)
    || state.snapshots.find((s) => s.id !== after.id) || after;
  const pair = { before: before.id, snap: after.id };
  const missingVersion = params.before && params.before !== before.id;
  const requestedPage = Number(params.page || 1);
  const page = Number.isSafeInteger(requestedPage) && requestedPage > 0 ? requestedPage : 1;
  const offset = (page - 1) * PAGE;
  const query = new URLSearchParams({ full: "true", limit: PAGE, offset });
  if (params.q) query.set("q", params.q);
  if (params.candidate) query.set("candidate", params.candidate);
  const requestHash = location.hash;
  const data = missingVersion ? null : await api(`/snapshots/${encodeURIComponent(pair.snap)}/diff/${encodeURIComponent(pair.before)}?${query}`);
  if (location.hash !== requestHash) return;
  const context = { ...pair, q: params.q, page: page > 1 ? page : null, candidate: data?.selected?.candidate };
  if (data) history.replaceState(history.state, "", compareHash(context));
  const choices = (selected) => state.snapshots.map((s) => `<option value="${esc(s.id)}" ${s.id === selected ? "selected" : ""}>
    ${esc(snapshotOptionLabel(s))}</option>`).join("");
  const rows = data?.candidates || [];
  const selectedOutsidePage = data?.selected && !rows.some((c) => c.candidate === data.selected.candidate);
  const methodValue = (method) => method ? [method.version, method.weights].filter(Boolean).join(", ") : "нет отметки версии";
  const beforeMethod = methodValue(data?.before.method), afterMethod = methodValue(data?.after.method);
  const pageLink = (n) => compareHash({ ...pair, q: params.q, page: n > 1 ? n : null });
  view.innerHTML = `<a class="back" href="${withSnap("#/release", pair.snap)}">← К выпуску</a>
    <div class="page-head"><h1>Сравнение срезов</h1></div>
    <form class="filters" id="compare-form">
      <label><span id="compare-before-label">Срез до</span><select name="before" aria-labelledby="compare-before-label">${choices(pair.before)}</select></label>
      <label><span id="compare-after-label">Срез после</span><select name="snap" aria-labelledby="compare-after-label">${choices(pair.snap)}</select></label>
      <label>Кандидат <input name="q" type="search" value="${esc(params.q || "")}" placeholder="Название или код"></label>
      <button type="submit" class="primary sm">Сравнить</button>
    </form>
    ${missingVersion ? `<p class="note">Запрошенный срез «${esc(params.before)}» недоступен. Выберите сохранённую версию и нажмите «Сравнить».</p>` : ""}
    ${beforeMethod !== afterMethod ? `<p class="note small"><b>Различаются сведения о методе</b>, ${esc(beforeMethod)} → ${esc(afterMethod)}. Их отдельный вклад в приоритет не установлен. <a href="${withSnap("#/method", pair.snap)}">Методология</a></p>` : ""}
    ${data ? `<p class="muted small">${pair.before === pair.snap ? "Выберите две разные версии." : rows.length ? `Показано ${nf(offset + 1)}–${nf(offset + rows.length)} из ${nf(data.total)}` : "На этой странице изменений нет."}</p>` : ""}
    <div class="list">
      ${selectedOutsidePage ? compareRow(data.selected, context) : ""}
      ${rows.map((row) => compareRow(row, context)).join("")}
    </div>
    ${data && (page > 1 || offset + rows.length < data.total) ? `<nav class="pill-row mt-s" aria-label="Страницы сравнения">${page > 1 ? `<a class="btn-link" href="${pageLink(page - 1)}">← Предыдущая</a>` : ""}${offset + rows.length < data.total ? `<a class="btn-link" href="${pageLink(page + 1)}">Следующая →</a>` : ""}</nav>` : ""}`;
  document.getElementById("compare-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    go(compareHash({ before: values.get("before"), snap: values.get("snap"), q: values.get("q").trim() }));
  });
  view.querySelectorAll("details[data-candidate]").forEach((detail) => detail.addEventListener("toggle", () => {
    if (!detail.isConnected) return;
    if (detail.open) context.candidate = detail.dataset.candidate;
    else if (context.candidate === detail.dataset.candidate) delete context.candidate;
    history.replaceState(history.state, "", compareHash(context));
  }));
  view.querySelector("details[data-candidate][open]")?.scrollIntoView({ block: "nearest" });
}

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
    ${mobileList(data.items, withSnap("#/candidates?" + q.toString()))}
    <div class="table-wrap d-only"><table><thead><tr><th>Молекула</th><th>Фаза</th><th>Событие</th><th>Совет</th><th style="width:16%">Диапазон оценки 0–100</th><th class="num">Приоритет разбора</th></tr></thead><tbody>
    ${data.items.map((c) => candRow(c, withSnap("#/candidates?" + q.toString()))).join("") || '<tr><td colspan="6">По этим фильтрам кандидатов нет.</td></tr>'}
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
  bindSheets(view);
}

// ---------- События ----------
const TYPE_SHORT = { trial_registered: "Протокол", enrollment_started: "Набор", results_posted: "Результаты", primary_completion: "Первичная точка", trial_stopped: "Остановка", approval: "Одобрение", new_indication: "Новое показание", submission: "Подача", rejection: "Отказ" };
const STOP_RU = { safety: "вред назван прямо", safety_unclear: "безопасность без названного вреда", efficacy: "недостаточная эффективность", positive: "цель достигнута", business: "деловая причина", enrollment: "набор", interim: "анализ без итога", sponsor_decision: "решение спонсора без мотива", other: "другая", unknown: "не указана" };
async function viewEvents(params) {
  const q = new URLSearchParams(params); q.delete("snap");
  const limit = PAGE * (Number(q.get("pages")) || 1);
  const qs = new URLSearchParams(q); qs.delete("pages"); qs.delete("back");
  const data = await api(`/snapshots/${state.snap}/events?limit=${limit}&${qs.toString()}`);
  const link = (k, v) => { const p = new URLSearchParams(q); p.delete("pages"); if (p.get(k) === v) p.delete(k); else p.set(k, v); return withSnap("#/events?" + p.toString()); };
  view.innerHTML = `
    <div class="page-head"><h1>События</h1><span class="muted small">${nf(data.total)}</span></div>
    ${params.back?.startsWith("#/release?") ? `<p class="small"><a href="${esc(params.back)}">← К охвату выпуска</a></p>` : ""}
    ${params.scope ? `<p class="small muted">${esc(COVERAGE_SCOPE[params.scope])}${params.source ? `, ${esc(params.source.replaceAll("manual:", ""))}` : ""}</p>` : ""}
    <div class="toolbar">
      <form id="ef" class="search"><input name="q" type="search" value="${esc(q.get("q") || "")}" placeholder="Препарат или название" aria-label="Поиск"></form>
      <div class="seg">${Object.keys(TYPE_SHORT).filter((k) => k in data.types).map((k) => `<a href="${link("type", k)}" class="${q.get("type") === k ? "on" : ""}">${esc(TYPE_SHORT[k])}</a>`).join("")}</div>
      <div class="seg">${["US", "JP", "CN"].map((c) => `<a href="${link("country", c)}" class="${q.get("country") === c ? "on" : ""}">${c}</a>`).join("")}</div>
    </div>
    <div class="table-wrap"><table><thead><tr><th>Даты: событие / сообщение / загрузка</th><th>Событие и вещества</th><th>Тип</th><th>${params.scope === "decision" ? "Юрисдикция" : params.scope === "trial" ? "Площадки" : "Площадки или юрисдикция"}</th></tr></thead><tbody>
    ${data.items.map((e) => `<tr>
      <td class="dates small">${shortDate(e.event_date) || "нет"}<br><span class="muted">${shortDate(e.source.published_at) || "нет"} / ${shortDate(e.source.fetched_at)}</span></td>
      <td><a href="${esc(e.source.url)}" target="_blank" rel="noopener" title="${esc(e.source.record_id)}">${esc(e.title)}</a>
        <div class="pill-row mt-s">${(e.candidate_ids || []).map((id) => `<a class="chip" href="${dossierHref(id)}">${esc(id)}</a>`).join("")}</div>
        ${e.details && e.details.why_stopped ? `<p class="small muted">Причина дословно: «${esc(e.details.why_stopped)}»</p>` : ""}</td>
      <td><span class="chip">${esc(TYPE_SHORT[e.type] || e.type)}</span>${e.stop_reason ? `<br><span class="small">${esc(STOP_RU[e.stop_reason] || e.stop_reason)}</span>` : ""}</td>
      <td>${esc(e.countries.join(", "))}</td></tr>`).join("") || '<tr><td colspan="4">По этим фильтрам событий нет.</td></tr>'}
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
const GAP_CLS = { not_checked: "g-nc", not_found: "g-nf", not_published: "g-np", not_extracted: "g-ne", conflict: "g-cf", not_applicable: "g-na", confirmed_zero: "g-z", unavailable: "g-ne" };
const dossierSource = (url, label) => url && /^https?:\/\//i.test(url)
  ? `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(label)}</a>` : esc(label);
function evidenceItem(f) {
  const dates = `событие ${shortDate(f.event_date) || "нет"}, сообщение ${shortDate(f.published_at) || "нет"}, загрузка ${shortDate((f.fetched_at || "").slice(0, 10)) || "нет"}`;
  const scope = f.registration_jurisdictions?.length ? `, юрисдикция решения: ${f.registration_jurisdictions.join(", ")}`
    : f.study_countries?.length ? `, страны исследования: ${f.study_countries.join(", ")}` : "";
  const st = f.stop;
  const po = f.primary_outcome;
  return `<li class="${f.kind === "external" ? "ext" : ""}">
    <div><a href="${esc(f.url)}" target="_blank" rel="noopener">${esc(f.text)}</a>
      ${f.kind === "external" ? `<span class="badge st st-check">${esc(f.status === "requires_check" ? "Требует проверки" : f.status || "")}</span>` : f.role_label ? `<span class="chip">роль: ${esc(f.role_label)}</span>` : ""}</div>
    <div class="small muted">${esc(f.source || "")}, ${dates}${esc(scope)}${f.date_note ? ". " + esc(f.date_note) : ""}</div>
    ${st ? `<div class="small quote">Дословно: «${esc(st.quote || "причина не указана")}». Наш разбор: ${esc(st.interpretation)}${st.excluded.length ? `. Прямо исключено: ${esc(st.excluded.join(", "))}` : ""}.</div>` : ""}
    ${f.quote ? `<div class="small quote">Цитата: «${esc(f.quote)}»${f.checked_by ? `, ${esc(f.checked_by)}` : ""}</div>` : ""}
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
    <p class="small muted">Источник: <a href="${esc(ro.url)}" target="_blank" rel="noopener">${esc(ro.source)}</a>, <a href="${esc(ro.registry_url)}" target="_blank" rel="noopener">таблица результатов CT.gov</a></p></div>`;
}
function russianAlternatives(comp, controls) {
  const scope = controls.concat((comp?.trials || []).map((t) => `${t.experimental} ${t.control}`)).join(" ").toLowerCase();
  const rows = (comp?.registration_rf || []).filter((r) => scope.includes(r.inn.toLowerCase()));
  if (!rows.length) return `<p class="small">Какие препараты этой линии зарегистрированы и реально доступны пациентам в России? Проверьте ГРЛС, рекомендации и закупки.</p>`;
  return fold("Российская практика", `<p class="small">${esc(comp.rf_standard)}</p>${rows.map((r) => `
    <details class="trial"><summary><b>${esc(r.inn)}</b> <span class="muted small">ГРЛС ${esc(r.grls_status || "не сверен")}</span></summary>
      <dl class="dossier-data small"><dt>Препарат и форма в источнике</dt><dd>${esc(r.product || "не извлечены")}</dd>
      <dt>Показание</dt><dd>${esc(r.indication || "не проверено")}</dd><dt>Проверка регистрации</dt><dd>${esc(r.check_level || "не проверена")}</dd>
      <dt>Доступ и финансирование</dt><dd>Требуют проверки для этой когорты</dd><dt>Цена за упаковку или курс</dt><dd>Данные о цене, канале или плательщике пока отсутствуют</dd></dl>
      <p class="small muted">${(r.sources || "").split(/\s+/).filter((u) => /^https?:\/\//i.test(u)).map((u, i) => dossierSource(u, `Документ ${i + 1}`)).join(", ") || "Документ не получен"}, проверка ${esc(shortDate(r.checked_at) || "без даты")}</p>
    </details>`).join("")}`);
}
function comparatorBlock(s, c, ctx) {
  const comp = s.comparators, regimen = s.drug_and_regimen, readout = s.clinical_readout;
  const trials = regimen.trials.filter((t) => t.controls.length && ["investigational", "combination"].includes(t.role));
  const controlSource = (t) => regimen.comparator_rf && t.nct_id === regimen.program_stage?.nct_id
    ? ctx.comparator_source : null;
  const controlNames = trials.map((t) => controlSource(t) ? regimen.comparator_rf : t.controls.join(", "));
  const direct = trials.map((t, i) => `<div class="protocol-ctrl"><b>Контроль внутри протокола ${dossierSource(t.url, t.nct_id)}</b><br>${esc(controlNames[i])}
    ${controlSource(t) ? `<br><span class="small muted">${esc(controlSource(t))}</span>` : ""}
    ${readout?.trial === t.nct_id ? `<br><span class="small">${esc(readout.primary_endpoint)}, ${nf(readout.analysed)} в анализе, ${esc(readout.timepoint)}, ${dossierSource(readout.registry_url, "Группы и результаты")}</span>` : ""}</div>`).join("");
  const population = s.cohort?.split(". ")[0] || (c.conditions || []).join(", ");
  const head = `<p class="small"><b>Когорта кандидата</b> ${esc(population || "требует уточнения")}${comp?.line_label ? `, ${esc(comp.line_label)}` : ""}${comp?.biomarkers?.length ? `, ${esc(comp.biomarkers.join(", "))}` : ""}</p>`
    + (direct || `<p class="small">Контроль внутри исследования не установлен. Какие группы сравнивали по первичной точке?</p>`);
  const row = (t) => `<details class="trial"><summary><b>${esc(t.name)}</b> <span class="muted small">${esc(t.phase)}, N исследования ${nf(t.n)}</span><br>
      <span class="small">${esc(t.experimental)} против ${esc(t.control)}, ${esc(t.line_label || "линия требует уточнения")}, ${esc(t.progression_endpoint || "точка не извлечена")}</span></summary>
      <p class="small"><b>Почему включено</b> ${esc(t.why)}. <b>Граница сопоставления</b> ${esc(t.limits || t.context || "Сравнение между исследованиями требует проверки дизайна")}. ${esc(t.design)}.</p>
      <dl class="dossier-data small"><dt>Популяция и предшествующая терапия</dt><dd>${esc(t.population || "не извлечены")}</dd>
      <dt>Биомаркеры в описании</dt><dd>${esc((t.biomarkers || []).join(", ") || "не указаны")}</dd>
      <dt>Число оценённых</dt><dd>${Number.isFinite(t.analysed) ? nf(t.analysed) : "Не извлечено отдельно"}</dd>
      <dt>Период наблюдения</dt><dd>${esc(t.follow_up || "Не извлечён отдельно")}</dd>
      <dt>Прогрессирование</dt><dd>${esc(t.progression_result)}</dd><dt>Общая выживаемость</dt><dd>${esc(t.os)}</dd>
      <dt>Безопасность</dt><dd>${esc(t.safety)}</dd></dl>
      <p class="small muted">${(t.sources || []).map((u, i) => dossierSource(u, `Источник ${i + 1}`)).join(", ")}, проверка ${esc(shortDate(t.checked_at) || "без даты")}</p></details>`;
  const group = (title, rows) => rows?.length ? fold(title, rows.map(row).join(""), false, count(rows.length)) : "";
  const matches = comp ? group("Сходная когорта в других исследованиях", comp.comparable) + group("Косвенное сравнение", comp.indirect) : "";
  return fold("С кем сравниваем", head + (comp?.ask ? `<p class="note">${esc(comp.ask)} <a href="#/reference">Открыть справочник</a></p>` : "")
    + (matches || `<p class="small muted">Нет подобранных внешних компараторов. Какие исследования охватывают ту же линию и популяцию?</p>`)
    + russianAlternatives(comp, controlNames));
}
function stageSummary(mol, program) {
  const registry = program ? `<p class="small"><b>Стадия в протоколе</b> ${esc(phaseShort(program.phase))}, ${dossierSource(program.url, `CT.gov ${program.nct_id}`)}, запись ${esc(shortDate(program.published_at) || "без даты")}</p>` : "";
  const ch = mol?.chembl;
  if (!ch?.max_phase && !ch?.first_approval) return registry;
  const loaded = mol.sources?.find((src) => src.name === "ChEMBL")?.fetched_at;
  const stage = ch.first_approval ? `первое одобрение — ${ch.first_approval}` : `фаза ${ROMAN[ch.max_phase] || ch.max_phase}`;
  return registry + `<p class="small"><b>Запись о молекуле</b> ${esc(stage)}, ${dossierSource(ch.url, "ChEMBL")}, загрузка ${esc(shortDate(loaded) || "без даты")}</p>`;
}
const ENTRY_CLS = { "быстрый вход": "e-fast", "нужны доп. инвестиции": "e-invest", "партнёр": "e-partner", "нужна оценка": "e-unknown" };
function rightsBlock(s, ctx, profile, calcHref, rightsLimit, tech) {
  const docs = (s.patent_documents || []).map((p) => `<li>${dossierSource(p.url, p.title || p.id || "Патентный документ")}<br>
      <span class="muted">${esc(p.basis)}, ${p.published ? `публикация ${esc(shortDate(p.published))}, ` : ""}загрузка ${esc(shortDate(p.fetched_at) || "без даты")}</span>
      ${p.holders?.length ? `<br>Указаны в документе: ${esc(p.holders.join(", "))}` : ""}</li>`).join("");
  return fold("Права и путь реализации", `<p class="protocol-ctrl"><b>Территория оценки: Россия</b><br>${esc(rightsLimit?.reason || profile?.rights_note || "Доступность прав на Россию требует подтверждения правообладателя.")}</p>
    <dl class="dossier-data small"><dt>Правообладатель и территория лицензии</dt><dd>Кто распоряжается правами и входит ли Россия в лицензию?</dd>
    <dt>Патентный статус</dt><dd>${esc(s.product_hypothesis.rights_and_patents || "Какие притязания действуют в России и охватывают кандидата?")}</dd>
    <dt>Технология</dt><dd>${tech ? `<span class="entry ${ENTRY_CLS[tech.entry] || "e-unknown"}">${esc(tech.entry)}</span> ${esc(tech.route)}` : "Проверить площадку и условия трансфера"}</dd>
    <dt>Срок запуска</dt><dd>Зависит от прав и переноса технологии, в расчёте РФ задаётся допущением</dd>
    <dt>Условия лицензии</dt><dd>Какие условия готов подтвердить правообладатель?</dd>
    <dt>Аванс</dt><dd>${profile?.kind === "training" ? `Допущение <a href="${calcHref}">в учебной модели</a>` : "Не подтверждён"}</dd>
    <dt>Условные выплаты</dt><dd>Нет подтверждённых условий</dd><dt>Фактические платежи</dt><dd>Нет подтверждённых данных</dd></dl>
    ${ctx.patents_source ? `<p class="small muted">${esc(ctx.patents_source)}</p>` : ""}
    ${docs ? `<ul class="small ev">${docs}</ul>` : ""}
    <p class="small"><b>Что может изменить действие</b> ${esc(ctx.team_action || "Подтверждённая территория и условия лицензии, подходящая технология и срок запуска.")}</p>`);
}
const viewDossier = (cid, params = {}) => renderDossier(view, cid, params, false);
async function renderDossier(root, cid, params = {}, inSheet = false) {
  const d = await api(`/snapshots/${state.snap}/candidates/${encodeURIComponent(cid)}/dossier`);
  const c = d.candidate, s = d.sections, h = s.product_hypothesis, sc = d.scale;
  const ctx = d.rf_context || {};
  const dec = d.decision || {};
  const trials = s.drug_and_regimen.trials.map((t) => `<tr><td><a href="${esc(t.url)}" target="_blank" rel="noopener">${esc(t.nct_id)}</a></td><td>${esc(t.phase)}</td><td class="small">${esc(t.status)}</td><td class="num">${nf(t.enrollment)}</td><td class="small">${esc(t.role_label)}</td><td class="small">${esc(t.title)}</td></tr>`).join("");
  const evidence = s.clinical_evidence.map(evidenceItem).join("");
  const team = d.team_dossier;
  const teamItems = team ? (team.steps || []).length + (team.rows || []).length : 0;
  const teamHtml = team ? fold("Разбор аналитиков", `<div class="steps">${(team.steps || []).map((st) => `<div class="step" title="${esc(st.source)}"><b>${esc(st.step)}</b><p>${esc(st.established)}</p></div>`).join("")}
      ${(team.rows || []).map((r) => `<div class="step" title="${esc(r.check)}"><b>${esc(r.question)}</b><p>${esc(r.data)}</p><p class="muted">${esc(r.implication)}</p></div>`).join("")}</div>`, false, count(teamItems)) : "";
  const dm = s.rf_demand_monthly;
  const calcHref = withSnap(`#/calc?cid=${encodeURIComponent(c.id)}`);
  const linkedRfModel = d.rf_scenario;
  const demandHtml = dm ? demandYears(dm) + `<p><a href="${calcHref}">Открыть расчёт по ${esc(c.name)} →</a></p>`
    : linkedRfModel ? `<p class="small muted">Расчёт потребности по когорте ${esc(linkedRfModel.anchor_trial)}. Цена, доступ, длительность и срок запуска заданы допущениями.</p>
      <a class="btn-link primary" href="${esc(calcHref + "&" + new URLSearchParams({ model: linkedRfModel.id }))}">Открыть сценарный расчёт РФ</a>`
    : `<p class="small">Собственных вводов для России у ${esc(c.name)} нет. <a href="${calcHref}">Что нужно для расчёта →</a></p>`;
  const limits = dec.route_limits || [], checks = dec.checks || [];
  const back = /^#\/(compare|release|candidates)(\?|$)/.test(params.back || "") ? params.back : withSnap("#/release");
  const backLabel = back.startsWith("#/compare") ? "К сравнению срезов" : back.startsWith("#/candidates") ? "К списку кандидатов" : "К выпуску";
  const gapRows = (d.gap_items || []).map((g) => `<tr><td><span class="gap ${GAP_CLS[g.status] || ""}">${esc(g.status_label)}</span></td><td class="small">${esc(g.why)}${g.question ? `<br><b>Вопрос</b> ${esc(g.question)}` : ""}</td><td class="small" data-label="Кому">${esc(g.ask || "не назначен")}</td><td class="small" data-label="От ответа зависит">${esc(g.affects || "")}</td></tr>`).join("");
  const cohort = s.cohort?.split(". ")[0] || (c.conditions || [])[0];
  const aliases = c.aliases.filter((name) => name !== c.name);
  const ref = dec.reference;
  const decAuthor = dec.decided_by ? `${dec.decided_by}${dec.decided_at ? `, ${shortDate(dec.decided_at)}` : ""}` : "Автоматическая гипотеза";
  const cf = d.conflict;
  root.innerHTML = `
    <a class="back" href="${esc(back)}">← ${backLabel}</a>
    <div class="dossier-head"><div><h1>${esc(c.name)}</h1>
      ${aliases.length ? `<details class="dossier-aliases small muted"><summary>Алиасы</summary>${esc(aliases.join(", "))}</details>` : ""}</div>
      <div class="pill-row"><button class="ghost sm" id="copy">Скопировать ссылку</button><button class="ghost sm" id="md">Скачать досье (.md)</button></div></div>
    <div class="m-hero m-only">${scoreBadge(sc, h.priority, "m-hero-score")}<div class="m-hero-side"><b>Приоритет разбора</b><span class="small muted">из 100. Полоса ниже показывает диапазон оценки</span></div>${intervalBar(sc, true)}</div>
    <p class="dossier-cohort">${esc(cohort || "Когорта требует уточнения")}</p>
    <div class="card story" id="d-decision">
        <div class="story-head">${actionBadge(h.action)}${dec.status === "Требует проверки" ? decisionBadge({status: dec.status}) : ""}<span class="small muted">${esc(decAuthor)}</span></div>
        <p class="story-main">${esc(h.main_reason)}${ref ? ` ${dossierSource(ref.url, "Источник основания")}` : ""}</p>
        <div class="story-row"><span>Главный риск</span><p>${esc(h.main_risk)}</p></div>
        <div class="story-row"><span>Следующее действие</span><p>${esc(h.next_action || "Следующее действие требует уточнения.")}</p></div>
        <div class="story-row"><span>Что изменит решение</span><p>${esc(h.revision_trigger)}</p></div>
        ${limits.map((x) => `<div class="story-row stop"><span>Ограничение маршрута «${esc(x.route)}»</span><p>${esc(x.reason)}${x.source ? ` <span class="muted">(${esc(x.source)}${x.date ? ", " + esc(shortDate(x.date)) : ""})</span>` : ""}</p></div>`).join("")}
        ${dec.team_route_blocked ? `<div class="story-row stop"><span>Решение аналитика не применено</span><p>Маршрут «${esc(dec.team_route_blocked.route)}» закрыт: ${esc(dec.team_route_blocked.reason)}.</p></div>` : ""}
    </div>
    <nav class="onpage small" aria-label="Разделы досье"><a data-dossier-jump href="#d-evidence">Доказательства</a><a data-dossier-jump href="#d-comp">С кем сравниваем</a><a data-dossier-jump href="#d-rights">Права и путь реализации</a><a data-dossier-jump href="#d-calc">Расчёт РФ</a><a data-dossier-jump href="#d-gaps">Что уточнить</a></nav>
    <div class="dossier-stages">${stageSummary(d.molecule, s.drug_and_regimen.program_stage)}</div>
    <div class="folds">
      <div id="d-evidence">${fold("Доказательства", `
    ${cf ? `<div class="card conflict"><div class="story-head">Источники расходятся <span class="badge st st-check">Требует проверки</span></div>
      <div class="grid g2">${cf.registry.map((r) => `<div><b>Реестр ${esc(r.nct)}</b><p class="small">«${esc(r.quote || "причина не указана")}»</p><a class="small" href="${esc(r.url)}" target="_blank" rel="noopener">Открыть запись ↗</a></div>`).join("")}
        ${cf.external.map((x) => `<div><b>${esc(x.source)}, ${esc(shortDate(x.date))}</b><p class="small">${esc(x.summary)}</p><a class="small" href="${esc(x.url)}" target="_blank" rel="noopener">Открыть сообщение ↗</a></div>`).join("")}</div>
      <p class="small"><b>Действие</b> ${esc(cf.action)} Остановка исследования доступность прав не подтверждает.</p></div>` : ""}
    ${readoutCard(s.clinical_readout)}${evidence ? `<ul class="ev">${evidence}</ul>` : `<p class="small">В срезе нет подтверждённых записей. Где опубликованы результаты для целевой когорты?</p>`}`, !!cf, count(s.clinical_evidence.length))}</div>
      <div id="d-comp">${comparatorBlock(s, c, ctx)}</div>
      <div id="d-rights">${rightsBlock(s, ctx, d.deal_profile, calcHref, limits.find((x) => x.route === "лицензирование"), d.technology)}</div>
      <div id="d-calc">${fold("Потребность и расчёт РФ", demandHtml)}</div>
      <div id="d-gaps">${fold("Что нужно уточнить", gapRows ? `<div class="table-wrap"><table class="stack"><thead><tr><th>Вид пропуска</th><th>Что и какой вопрос</th><th>Кому</th><th>От ответа зависит</th></tr></thead><tbody>${gapRows}</tbody></table></div>` : `<p class="small">В срезе не отмечены открытые вопросы.</p>`, false, count((d.gap_items || []).length))}</div>
      ${fold("Когорта", `<p>${esc(s.cohort || "Не описана: это пробел, см. «Что нужно уточнить».")}</p>${ctx.cohort_source ? `<p class="muted small">${esc(ctx.cohort_source)}</p>` : ""}`)}
      ${fold("Препарат и схема", `<div class="table-wrap"><table><thead><tr><th>КИ</th><th>Фаза</th><th>Статус</th><th class="num">N</th><th>Роль вещества</th><th>Название</th></tr></thead><tbody>${trials || "<tr><td class='muted'>Нет</td></tr>"}</tbody></table></div>
        ${d.used_with && d.used_with.length ? `<p class="small"><b>Применяется вместе с</b> ${d.used_with.map((x) => `<a class="chip" href="${dossierHref(x)}">${esc(x)}</a>`).join("")}</p>` : ""}
        `, false, count(s.drug_and_regimen.trials.length))}
      ${fold("История решения и оценка", `<p>Приоритет разбора ${nf(h.priority, 0)} из 100. Диапазон оценки ${sc ? `${nf(sc.s_min, 0)}–${nf(sc.s_max, 0)}` : "не определён"}.</p>
        ${sc ? `<p class="small muted">Заполнено ${nf(sc.coverage_pct)}%, сужено ${nf(sc.informative_pct)}% ${hint("Заполнено: доля направлений с оценкой. Сужено: насколько данные сузили диапазон.")}</p>` : ""}
        ${intervalBar(sc, true)}${sc ? domainBars(sc.contributions) : ""}
        ${dec.auto_action ? `<p class="small">Исходная автоматическая гипотеза: ${esc(routeName(dec.auto_action))}. ${esc(dec.auto_reason || "")}</p>` : ""}
        ${checks.map((x) => `<p class="small">${esc(x.reason)} ${dossierSource(x.url, x.source || "Источник")}</p>`).join("")}`)}
      ${moleculeCard(d.molecule)}
      ${teamHtml}
      ${d.merge_evidence.length ? fold("Почему записи объединены", `<ul class="small">${d.merge_evidence.map((m) => `<li>${esc(m.a)} ↔ ${esc(m.b)} <span class="muted">${esc(m.why)}</span></li>`).join("")}</ul>`, false, count(d.merge_evidence.length)) : ""}
    </div><details class="tech small"><summary>Как собраны данные</summary><p class="muted">Данные за ${humanPeriod(d.snapshot.period.from, d.snapshot.period.to)}. Файл среза ${esc(d.snapshot.id || d.snapshot.label)}, версия метода ${esc((d.snapshot.method || {}).version || "исходная")}, ручные данные ${esc(d.rf_context_version)}${d.snapshot.sha256 ? `, контрольная сумма ${esc(d.snapshot.sha256.slice(0, 12))}` : ""}.</p></details>
    <button class="ghost sm" id="fb">Сообщить о неточности</button>`;
  root.querySelectorAll("[data-dossier-jump]").forEach((link) => link.addEventListener("click", (event) => {
    event.preventDefault();
    const section = root.querySelector(link.hash);
    if (inSheet && section) { section.querySelector(":scope > details").open = true; section.scrollIntoView({ block: "start", behavior: canAnimate() ? "smooth" : "auto" }); return; }
    const details = section?.querySelector(":scope > details");
    if (!details) return;
    details.open = true;
    details.querySelector(":scope > summary")?.focus({ preventScroll: true });
    section.scrollIntoView({ block: "start" });
  }));
  root.querySelector("#md").addEventListener("click", async () => {
    const r = await api(`/snapshots/${state.snap}/candidates/${encodeURIComponent(cid)}/dossier?format=md`);
    const blob = new Blob([r.markdown], { type: "text/markdown;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = r.filename || `dossier_${cid}.md`; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  });
  root.querySelector("#fb").addEventListener("click", () => feedbackDialog({ snapshot: state.snap, candidate: c.id, name: c.name }));
  root.querySelector("#copy").addEventListener("click", async (e) => {
    const url = new URL(location.href);
    const q = new URLSearchParams(params);
    q.set("snap", state.snap);
    url.hash = `#/dossier/${encodeURIComponent(c.id)}?${q}`;
    try { await navigator.clipboard.writeText(url.href); e.target.textContent = "Ссылка скопирована"; }
    catch { e.target.textContent = url.href; }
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
    <p class="small muted">Срез ${esc(ctx.snapshot)}, ${esc(ctx.name)}</p>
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
function moleculeCard(m) {
  if (!m) return "";
  const comp = m.competitors, pubs = m.publications, ob = m.orange_book;
  const rows = [];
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
    rows.push(["Публикации", `${pubs.count
      ? `<ul class="pubs">${pubs.items.map((p) => `<li>${dossierSource(p.url, p.title)} <span class="dates">${esc(shortDate(p.date))}</span></li>`).join("")}</ul>`
      : "Среди сохранённых результатов нет статей с названием кандидата в заголовке."} ${dossierSource(pubs.search_url, "Поиск в Europe PMC")}`]);
  }
  if (ob) {
    rows.push(["Патенты США", `Действуют до ${esc(shortDate(ob.last_expiry))}, всего ${ob.n_patents}${ob.substance_patent ? ", есть патент на само вещество" : ""}. <a href="https://www.accessdata.fda.gov/scripts/cder/ob/" target="_blank" rel="noopener">FDA Orange Book</a>`]);
  }
  // Дополнительные открытые источники: CT.gov по миру и России, Open Targets, PubChem, EMA, FDA
  const x = m.extra || {};
  const tw = x.trials_world;
  if (tw && tw.total) {
    const top = Object.entries(tw.countries || {}).slice(0, 5).map(([c, n]) => `${esc(c)} ${n}`).join(", ");
    rows.push(["Исследования в мире", `${nf(tw.total)} исследований в ${nf(tw.n_countries)} странах, чаще всего ${top}.
      ${tw.n_russia ? `В России ${tw.n_russia}, например ${tw.russia.slice(0, 3).map((r) => `<a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.nct)}</a>`).join(", ")}.` : "Площадок в России нет."}
      <a href="${esc(tw.search_url)}" target="_blank" rel="noopener">Все в CT.gov ↗</a>`]);
  }
  const ot = x.opentargets;
  if (ot) {
    rows.push(["Показания в мире", `Самая поздняя стадия ${esc(ot.stage_ru)}. ${ot.n_indications ? `Изучается в ${ot.n_indications} показаниях.` : ""}
      <div class="pill-row mt-s">${ot.indications.slice(0, 5).map((i) => `<span class="chip">${esc(i.name)}, ${esc(i.stage)}</span>`).join("")}</div>
      ${ot.warnings.length ? `<p class="small stop-line">Предупреждения регуляторов ${ot.warnings.map((w) => esc(w.type + (w.country ? ", " + w.country : ""))).join("; ")}</p>` : ""}
      <a href="${esc(ot.url)}" target="_blank" rel="noopener">Open Targets ↗</a>`]);
  }
  const pc = x.pubchem;
  if (pc) rows.push(["Вещество", `Формула ${esc(pc.formula)}, масса ${esc(pc.weight)}${pc.cas ? `, CAS ${esc(pc.cas)}` : ""}. <a href="${esc(pc.url)}" target="_blank" rel="noopener">PubChem ↗</a>`]);
  if (x.ema) rows.push(["Европейский союз", x.ema.records.map((r) => `${esc(r.name)}, ${esc(r.status_ru)}`).join("; ") + `. <a href="${esc(x.ema.url)}" target="_blank" rel="noopener">EMA ↗</a>`]);
  if (x.fda_label) rows.push(["Инструкция FDA", `${esc(x.fda_label.indication.slice(0, 280))}${x.fda_label.indication.length > 280 ? "…" : ""}${x.fda_label.boxed_warning ? ` <span class="stop-line">Есть предупреждение в рамке.</span>` : ""} <a href="${esc(x.fda_label.url)}" target="_blank" rel="noopener">DailyMed ↗</a>`]);
  if (x.russia) rows.push(["Проверить в России", `<a href="${esc(x.russia.grls)}" target="_blank" rel="noopener">ГРЛС по названию «${esc(x.russia.query)}» ↗</a>, <a href="${esc(x.russia.trials)}" target="_blank" rel="noopener">реестр разрешённых КИ ↗</a>, <a href="${esc(x.russia.prices)}" target="_blank" rel="noopener">предельные цены ↗</a>, <a href="${esc(x.russia.guidelines)}" target="_blank" rel="noopener">клинические рекомендации ↗</a>. <span class="muted small">${esc(x.russia.note)}</span>`]);
  if (!rows.length) rows.push(["Итог", "В открытых базах мы пока ничего не нашли об этой молекуле."]);
  return fold("Молекула и мировой контекст", rows.map(([k, v]) => `<div class="story-row"><span>${k}</span><div>${v}</div></div>`).join(""));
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
let tipHiddenAt = 0;
const hideTip = () => { if (!tipEl.hidden) tipHiddenAt = performance.now(); tipEl.hidden = true; };
const showTip = (e) => {
  const el = e.target.closest && e.target.closest("[data-tip]");
  if (!el || !el.dataset.tip) { hideTip(); return; }
  const wasHidden = tipEl.hidden;
  tipEl.textContent = el.dataset.tip; tipEl.hidden = false;
  if (wasHidden && canAnimate() && performance.now() - tipHiddenAt > 300) {
    tipEl.animate([{ opacity: 0, transform: "scale(.97)" }, { opacity: 1, transform: "none" }], { duration: 150, easing: EASE });
  }
  const r = el.getBoundingClientRect();
  tipEl.style.left = Math.min(window.innerWidth - tipEl.offsetWidth - 8, Math.max(8, r.left + r.width / 2 - tipEl.offsetWidth / 2)) + "px";
  const above = r.top - tipEl.offsetHeight - 10;
  tipEl.classList.toggle("below", above < 8);
  tipEl.style.top = (above < 8 ? r.bottom + 10 : above) + "px";
  tipEl.style.setProperty("--ax", Math.max(12, Math.min(tipEl.offsetWidth - 12, r.left + r.width / 2 - parseFloat(tipEl.style.left))) + "px");
};
document.addEventListener("mouseover", showTip);
document.addEventListener("focusin", showTip);
document.addEventListener("focusout", hideTip);
window.addEventListener("scroll", hideTip, { passive: true });

const SLIDERS = [
  ["net_price_rub", "Цена, ₽ за пациенто-месяц", 0, 140000, 1000, (v) => rub(v)],
  ["uptake_share", "Доля назначений", 0, 1, 0.01, (v) => pct(v)],
  ["launch_year", "Год запуска", 2020, 2060, 1, (v) => String(v)],
];
const DEAL_MORE = [
  ["annual_new_entries", "Новые входы, чел./год"], ["access_share", "Доступ, доля"], ["months_on_therapy", "Курс, мес."],
  ["royalty_share", "Роялти, доля"], ["variable_cost_rub", "Переменные затраты, ₽ за пациенто-месяц"], ["upfront_mrub", "Аванс, млн ₽"],
  ["preparation_mrub", "Подготовка, млн ₽"], ["fixed_cost_mrub_per_year", "Постоянные расходы, млн ₽/год"], ["discount_rate", "Ставка дисконтирования"],
];
const DEMAND_FORM = [
  ["net_price_per_pack", "Цена физической упаковки, ₽", "IN11"],
  ["uptake_share", "Доля назначений (0–1)", "IN03"],
  ["launch_year", "Год запуска", "IN05", 1],
  ["annual_new_entries", "Новые входы в линию, чел./год", "IN01"],
  ["access_share", "Доля с доступом к оплате (0–1)", "IN02"],
  ["months_on_therapy", "Длительность курса, мес.", "IN04", 1],
  ["launch_month", "Месяц запуска (1–12)", "IN06", 1],
  ["mg_per_dose", "Мг на приём", "IN07"],
  ["doses_per_day", "Приёмов в сутки", "IN08"],
  ["mg_per_unit", "Мг в единице", "IN09"],
  ["units_per_pack", "Единиц в упаковке", "IN10"],
  ["conventional_price_per_patient_month", "Цена пациенто-месяца, ₽"],
  ["horizon_years", "Горизонт, лет", null, 1],
];
const CALC_PRESETS = { low: "Низкий", base: "Базовый", high: "Высокий" };
const CONDITIONAL_PRICE = DEMAND_FORM.find(([key]) => key === "conventional_price_per_patient_month");
const CONDITIONAL_FIELDS = [
  [CONDITIONAL_PRICE[0], "Цена условной упаковки, ₽"],
  ...DEMAND_FORM.slice(1, 7),
  DEMAND_FORM.at(-1),
];
const sliderHtml = ([k, l, mn, mx, st], val) => `<label class="slider"><span>${esc(l)}</span><b id="v_${k}"></b>
  <input type="range" name="${k}" min="${Math.min(mn, val)}" max="${Math.max(mx, val)}" step="${st}" value="${val}" aria-label="${esc(l)}"></label>`;
const demandRequest = (inputs) => api("/demand", { method: "POST", body: { inputs } });
const dealRequest = (snap, cid, mode, scenario = "base", overrides = {}, model) =>
  api(`/snapshots/${encodeURIComponent(snap)}/candidates/${encodeURIComponent(cid)}/recalc`, {
    method: "POST", body: { mode, scenario, overrides, ...(model && { model_version: model }) },
  });

function calcDownload(button, report) {
  button.disabled = false;
  button.onclick = () => {
    const blob = new Blob([JSON.stringify(report, null, 2) + "\n"], { type: "application/json;charset=utf-8" });
    const href = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = href;
    const modelTag = report.model?.id ? `_${report.model.id}` : "";
    a.download = `raschet_rf_${report.candidate}_${report.snapshot.replace(/\.json$/, "")}${modelTag}_${report.scenario}.json`.replace(/[^a-z0-9._-]/gi, "_");
    a.click();
    setTimeout(() => URL.revokeObjectURL(href), 1000);
  };
}

function calcSource(text) {
  return String(text).split(/(https?:\/\/[^\s()<>"']+)/).map((part, index) => index % 2
    ? `<a href="${esc(part)}" target="_blank" rel="noopener">${esc(part)}</a>`
    : esc(part)).join("");
}

function assumptionsList(sources = {}) {
  if (!Object.keys(sources).length) return "";
  const labels = Object.fromEntries(DEMAND_FORM.map(([key, label, code]) => [code || key, label]));
  return `<dl class="calc-sources">${Object.entries(sources).map(([key, source]) =>
    `<dt>${esc(labels[key] || key)}</dt><dd>${calcSource(source)}</dd>`).join("")}</dl>`;
}

function scenarioNotice(model) {
  const trial = /^NCT\d{8}$/.test(model.anchor_trial) ? `<a href="https://clinicaltrials.gov/study/${model.anchor_trial}" target="_blank" rel="noopener">${model.anchor_trial}</a>` : esc(model.anchor_trial);
  const assessment = [esc(model.territory), esc(shortDate(model.assessed_at)), trial].filter(Boolean).join(", ");
  return `<div class="note training"><b>${esc(model.label)}</b>
    ${assessment ? `<p class="small">${assessment}</p>` : ""}
    ${model.summary ? `<p>${esc(model.summary)}</p>` : ""}
    <p class="small">Единица спроса — ${esc(model.unit_label)}.</p>
    <small class="muted">Версия ${esc(model.id)}${model.observed_snapshot ? `, сигнал в срезе ${esc(model.observed_snapshot)}` : ""}</small>
  </div>`;
}

async function viewCalc(params) {
  const snap = state.snap;
  const hash = location.hash;
  const makeHref = (query) => withSnap("#/calc?" + new URLSearchParams(query).toString(), snap);
  const rel = snap ? await release() : null;
  const bms = rel?.watchlist?.["bms-986365"];
  const requestedTraining = params.mode === "training";
  const cid = !snap ? null : requestedTraining ? bms?.id : params.cid;
  const mode = requestedTraining ? "training" : "own";
  const origin = params.origin;
  const requestedModel = requestedTraining ? null : params.model;
  const probe = cid ? await dealRequest(snap, cid, mode, "base", {}, requestedModel) : null;
  if (state.snap !== snap || location.hash !== hash) return;
  const model = probe?.model;
  const training = requestedTraining || probe?.profile?.kind === "training";
  const title = probe?.name || cid;
  const hasResult = Boolean(probe?.after?.deal || probe?.demand_profile) && (!training || requestedTraining);
  const tabs = [];
  if (hasResult && probe.after?.deal) tabs.push(["deal", "Сделка"]);
  if (hasResult && probe.demand_profile) tabs.push(["demand", model ? "Сценарный спрос" : "Спрос и упаковки"]);
  if (params.tab === "pe") tabs.push(["pe", "Фармакоэкономика"]);
  const tab = tabs.some(([id]) => id === params.tab) ? params.tab : tabs[0]?.[0];
  const tabHref = (id) => makeHref({ tab: id, ...(cid && { cid }), ...(training && { mode }), ...(origin && { origin }), ...(model?.id && { model: model.id }) });
  const trainingHref = bms ? makeHref({ cid: bms.id, mode: "training", ...(params.tab === "demand" && { tab: "demand" }),
    ...(origin || (cid && cid !== bms.id) ? { origin: origin || cid } : {}) }) : null;
  const cohort = probe?.profile?.indication || probe?.cohort;
  view.innerHTML = `
    <div class="page-head"><h1>Расчёт РФ</h1>
      ${tabs.length > 1 ? `<nav class="seg big tabs-calc" aria-label="Виды расчёта">${tabs.map(([id, label]) =>
        `<a href="${tabHref(id)}" class="${tab === id ? "on" : ""}" ${tab === id ? 'aria-current="page"' : ""}>${label}</a>`).join("")}</nav>` : ""}</div>
    <div class="calc-meta">
      ${title ? `<b>${esc(training && requestedTraining ? probe?.asset || title : title)}</b>` : ""}
      ${cohort ? `<span>${esc(cohort)}</span>` : ""}
      ${snap ? `<small class="muted">Срез ${esc(snap)}</small>` : ""}
      ${model && cid ? `<a class="small" href="${dossierHref(cid, snap)}">К досье</a>` : ""}
      ${origin ? `<a class="small" href="${makeHref({ cid: origin })}">Вернуться к расчёту исходного кандидата</a>` : ""}
    </div>
    ${training && requestedTraining && probe?.label ? `<div class="note training"><b>${esc(probe.label)}</b>
      ${esc(probe.profile?.rights_note || "")} ${probe.profile?.version ? `Версия сценария: ${esc(probe.profile.version)}.` : ""}</div>` : ""}
    ${model ? scenarioNotice(model) : ""}
    ${hasResult && probe.parameter_basis === "current_reference" ? '<p class="note">В этой ранней версии среза расчёт использует текущий справочник. Применённые вводы включены в выгрузку.</p>' : ""}
    <div id="calcbody"></div>`;
  const body = view.querySelector("#calcbody");
  if (tab === "pe") { renderPharmaco(body); return; }
  if (!hasResult) {
    const availableModels = probe?.available_models || [];
    const message = !cid ? "Выберите кандидата в выпуске или досье" : training
      ? "По кандидату доступен учебный сценарий" : "Не хватает вводов для расчёта РФ";
    body.innerHTML = `<div class="card empty-calc"><h2>${message}</h2>
      ${!training && probe?.missing ? `<div class="table-wrap"><table><thead><tr><th>Какие данные нужны</th><th>Кого спросить</th></tr></thead><tbody>${probe.missing.map((m) =>
        `<tr><td>${esc(m.label)}</td><td>${esc(m.ask)}</td></tr>`).join("")}</tbody></table></div>` : ""}
      <div class="card-actions">
        ${availableModels.map((item, i) => `<a class="btn-link${i === 0 ? " primary" : ""}" href="${makeHref({ cid, model: item.id })}">${esc(item.label)}</a>`).join("")}
        ${trainingHref ? `<a class="btn-link${availableModels.length ? "" : " primary"}" href="${trainingHref}">Открыть учебный пример BMS-986365</a>` : ""}
        <a class="btn-link" href="${cid ? dossierHref(cid, snap) : snap ? withSnap("#/release", snap) : "#/run"}">${cid ? "В досье" : snap ? "В выпуск" : "К запуску поиска"}</a>
      </div></div>`;
    return;
  }
  const snapshotInfo = state.snapshots.find((item) => item.id === snap);
  const report = {
    snapshot: snap, snapshot_sha256: snapshotInfo?.sha256 || null,
    snapshot_version: snapshotInfo?.version || null, method_version: snapshotInfo?.method || null,
    parameter_basis: probe.parameter_basis || null,
    candidate: cid, candidate_name: title, mode, cohort,
    profile: probe.profile || null, ...(model && { model }),
    sources: { deal: probe.deal_sources || null, demand: probe.demand_profile?.sources || {} },
  };
  if (tab === "deal") renderDeal(body, probe, report);
  else renderDemand(body, probe.demand_profile, report, probe.demand_scenarios);
}

function calcValueRow(label, before, after, digits = 0) {
  const delta = before == null || after == null ? null : after - before;
  return `<tr><th scope="row">${esc(label)}</th><td class="num">${nf(before, digits)}</td>
    <td class="num"><b>${nf(after, digits)}</b></td><td class="num ${delta > 0 ? "delta-up" : delta < 0 ? "delta-down" : "muted"}">
    ${delta > 0 ? "+" : ""}${nf(delta, digits)}</td></tr>`;
}

function calcComparison(rows) {
  return `<div class="table-wrap"><table class="cmp-table"><thead><tr><th>Показатель</th><th class="num">База</th>
    <th class="num">Сценарий</th><th class="num">Разница</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

function conditionalRevenue(volume, price) {
  return volume == null || price == null ? null : volume * price;
}

function monthlyDemand(result, model) {
  const price = result.inputs.conventional_price_per_patient_month;
  return `<div class="table-wrap"><table><thead><tr><th>Месяц</th><th class="num">Начали, чел.</th>
    <th class="num">Продолжили, чел.</th>${model ? '<th class="num">Условные упаковки</th>' : '<th class="num">На терапии, чел.</th><th class="num">Физические упаковки</th>'}<th class="num">Выручка, ₽</th>
    </tr></thead><tbody>${result.months.map((m) => `<tr><th scope="row">${esc(m.label)}</th>
    ${[m.new, m.continuing, m.on_therapy, ...(model ? [] : [m.packs])].map((value) => `<td class="num">${nf(value, 1)}</td>`).join("")}
    <td class="num">${nf(model ? conditionalRevenue(m.on_therapy, price) : m.revenue_rub)}</td></tr>`).join("")}</tbody></table></div>`;
}

function dealDemandParams(demand, params) {
  return {
    ...demand, annual_new_entries: params.annual_new_entries, access_share: params.access_share,
    uptake_share: params.uptake_share, months_on_therapy: params.months_on_therapy,
    launch_year: params.launch_year, launch_month: params.launch_month,
    conventional_price_per_patient_month: params.net_price_rub,
  };
}

function renderDeal(body, probe, report) {
  const { snapshot, candidate, mode } = report;
  let scenario = "base";
  let sequence = 0;
  const base = probe.after.deal;
  const demand = probe.demand_profile;
  const baseDemand = demand ? demandRequest(dealDemandParams(demand, base.params)) : Promise.resolve(null);
  const baselines = new Map([["base", Promise.resolve(probe)]]);
  const getBaseline = (id) => {
    if (!baselines.has(id)) baselines.set(id, dealRequest(snapshot, candidate, mode, id).catch((error) => {
      baselines.delete(id);
      throw error;
    }));
    return baselines.get(id);
  };
  body.innerHTML = `
    <div class="card controls" id="sliders">
      <div class="controls-head"><div class="seg calc-choice" id="scen" aria-label="Сценарий">
        ${Object.entries(CALC_PRESETS).map(([id, label]) =>
          `<button type="button" data-s="${id}" aria-pressed="${id === "base"}" class="${id === "base" ? "on" : ""}">${label}</button>`).join("")}</div>
        <button class="btn-link" type="button" id="reset">Вернуть базу</button></div>
      <div class="slider-grid">${SLIDERS.map((field) => sliderHtml(field, base.params[field[0]])).join("")}</div>
      ${fold("Остальные допущения сделки", `<div class="form tight" id="more">${DEAL_MORE.map(([key, label]) =>
        `<label>${esc(label)}<input name="${key}" type="number" step="any" placeholder="${esc(base.params[key])}"></label>`).join("")}</div>`)}
    </div>
    <div id="lres" class="mt" aria-busy="true"></div>
    <div class="calc-export"><button type="button" class="btn-link" id="deal-export" disabled>Скачать расчёт JSON</button></div>`;

  const sliders = [...body.querySelectorAll("#sliders input[type=range]")];
  const extra = [...body.querySelectorAll("#more input")];
  const buttons = [...body.querySelectorAll("#scen button")];
  const box = body.querySelector("#lres");
  const exportButton = body.querySelector("#deal-export");
  const showValues = () => SLIDERS.forEach(([key, , , , , format], index) => {
    body.querySelector("#v_" + key).textContent = format(Number(sliders[index].value));
  });
  const start = () => {
    box.classList.add("stale");
    box.setAttribute("aria-busy", "true");
    exportButton.disabled = true;
    return ++sequence;
  };
  const fail = (error, call) => {
    if (call !== sequence) return;
    box.classList.remove("stale");
    box.setAttribute("aria-busy", "false");
    box.innerHTML = errorBox(error);
  };

  const run = async (call) => {
    try {
      const baseline = await getBaseline(scenario);
      if (call !== sequence) return;
      const original = baseline.after.deal.params;
      const overrides = {};
      for (const [index, input] of sliders.entries()) {
        if (input.value !== input.dataset.initial) overrides[SLIDERS[index][0]] = Number(input.value);
      }
      for (const input of extra) {
        if (!input.validity.valid) throw new Error(`Введите числовое значение: ${input.labels[0].textContent}.`);
        if (input.value !== "" && Number(input.value) !== original[input.name]) overrides[input.name] = Number(input.value);
      }
      const result = Object.keys(overrides).length ? await dealRequest(snapshot, candidate, mode, scenario, overrides) : baseline;
      if (call !== sequence) return;
      const current = result.after.deal;
      const [bDemand, cDemand] = await Promise.all([
        baseDemand, demand && current !== base ? demandRequest(dealDemandParams(demand, current.params)) : baseDemand,
      ]);
      if (call !== sequence) return;
      const baseYear = bDemand?.years[0];
      const currentYear = cDemand?.years[0];
      const positive = current.contribution_after_upfront_mrub > 0;
      const range = `${current.params.first_year}–${current.params.first_year + current.params.horizon_years - 1}`;
      const rows = [
        calcValueRow("Условный объём, пациенто-месяцев", base.launch_year_units, current.launch_year_units, 1),
        calcValueRow("Выручка по условному объёму, млн ₽", base.launch_year_revenue_mrub, current.launch_year_revenue_mrub, 3),
      ];
      if (demand) rows.push(
        calcValueRow("Физические упаковки по параметрам модели", baseYear?.packs, currentYear?.packs, 1),
        calcValueRow("Выручка по физическим упаковкам, млн ₽", baseYear?.revenue_rub == null ? null : baseYear.revenue_rub / 1e6,
          currentYear?.revenue_rub == null ? null : currentYear.revenue_rub / 1e6, 3),
      );
      box.classList.remove("stale");
      box.setAttribute("aria-busy", "false");
      box.innerHTML = `
        <div class="card verdict ${positive ? "ok" : "bad"}" id="verdict">
          <b class="next">${esc(current.next_step)}</b><span class="small muted">Следующий шаг по сделке в этом сценарии</span>
        </div>
        <div class="card mt"><h3>Год запуска, база ${base.params.launch_year}, сценарий ${current.params.launch_year}</h3>
          ${calcComparison(rows.join(""))}
          ${cDemand && cDemand.revenue_basis !== "physical" ? "<p class=\"small muted\">Для выручки по физическим упаковкам нужны подтверждённая фасовка и её чистая цена. В условном расчёте единица — месяц лечения одного пациента.</p>" : ""}
        </div>
        <div class="card mt"><h3>Экономика сделки, ${range}</h3>
          ${calcComparison([
            calcValueRow("Дисконтированный вклад после аванса, млн ₽", base.contribution_after_upfront_mrub, current.contribution_after_upfront_mrub, 2),
            calcValueRow("Предельный аванс, млн ₽", base.max_upfront_mrub, current.max_upfront_mrub, 2),
            calcValueRow("Порог окупаемости, новых пациентов в год", base.threshold_flow_ceil, current.threshold_flow_ceil),
            calcValueRow("Безубыточная цена, ₽ за пациенто-месяц", base.breakeven_price_rub, current.breakeven_price_rub),
          ].join("") + `<tr><th scope="row">Следующее действие</th><td>${esc(base.next_step)}</td><td><b>${esc(current.next_step)}</b></td><td>${base.next_step === current.next_step ? "То же" : "Изменилось"}</td></tr>`)}
          ${current.threshold_reason ? `<p class="small muted">Порог не определён: ${current.threshold_reason === "no_volume" ? "нет назначений в горизонте" : "маржа на единицу не положительна"}.</p>` : ""}
        </div>
        <div class="folds">
          ${fold("Потребность по годам", `<div class="table-wrap"><table><thead><tr><th>Год</th><th class="num">Пациенто-месяцы</th><th class="num">Условная выручка, млн ₽</th></tr></thead><tbody>
            ${current.rows.map((row) => `<tr><th scope="row">${row.year}</th><td class="num">${nf(row.units, 1)}</td><td class="num">${nf(row.revenue_mrub, 3)}</td></tr>`).join("")}</tbody></table></div>`)}
          ${cDemand ? fold("Как рассчитаны потребность и упаковки", demandDetail(cDemand)) : ""}
          ${fold("Источники и условия применимости", `<p class="small">Дата оценки ${esc(shortDate(current.params.valuation))}, ставка дисконтирования ${pct(current.params.discount_rate)}.</p>
            ${report.sources.deal ? `<p class="small">${calcSource(report.sources.deal)}</p>` : ""}
            ${assumptionsList(cDemand?.inputs.sources)}`)}
        </div>`;
      calcDownload(exportButton, {
        ...report, scenario, overrides,
        units: { deal_volume: "пациенто-месяц", deal_price: "₽ за пациенто-месяц", deal_revenue_and_contribution: "млн ₽",
          demand_volume: "физическая упаковка", demand_price: "₽ за упаковку", demand_revenue: "₽" },
        base: { deal: base, demand: bDemand }, current: { deal: current, demand: cDemand },
      });
    } catch (error) { fail(error, call); }
  };

  const select = async (id) => {
    const call = start();
    scenario = id;
    buttons.forEach((button) => {
      button.classList.toggle("on", button.dataset.s === id);
      button.setAttribute("aria-pressed", String(button.dataset.s === id));
    });
    sliders.concat(extra).forEach((input) => { input.disabled = true; });
    try {
      const baseline = (await getBaseline(id)).after.deal.params;
      if (call !== sequence) return;
      sliders.forEach((input, index) => {
        const [, , min, max] = SLIDERS[index];
        input.min = Math.min(min, baseline[input.name]);
        input.max = Math.max(max, baseline[input.name]);
        input.value = baseline[input.name];
        input.dataset.initial = input.value;
      });
      extra.forEach((input) => { input.value = ""; input.placeholder = baseline[input.name]; });
      showValues();
      run(call);
    } catch (error) { fail(error, call); }
    finally { if (call === sequence) sliders.concat(extra).forEach((input) => { input.disabled = false; }); }
  };
  const runSoon = debounce(run);
  for (const input of sliders.concat(extra)) input.addEventListener("input", () => { showValues(); runSoon(start()); });
  for (const button of buttons) button.addEventListener("click", () => select(button.dataset.s));
  body.querySelector("#reset").addEventListener("click", () => select("base"));
  select("base");
}

function demandDetail(result, model) {
  const { inputs, years } = result;
  const firstYear = years[0];
  const steps = [
    ["Новые входы", nf(inputs.annual_new_entries, 1), "пациентов в год"],
    ["Доступ к оплате", pct(inputs.access_share, 1), "от новых входов"],
    ["Доля назначений", pct(inputs.uptake_share, 1), "от имеющих доступ"],
    ["Начали лечение", nf(firstYear?.new, 1), "пациентов за год запуска"],
    ["Длительность курса", nf(inputs.months_on_therapy, 1), "мес."],
  ];
  if (model) steps.push(
    ["Условные упаковки", nf(firstYear?.patient_months, 1), "за год запуска"],
    ["Условная выручка", rub(conditionalRevenue(firstYear?.patient_months, inputs.conventional_price_per_patient_month)), "за год запуска"],
  );
  else steps.push(
    ["Расход", nf(firstYear?.mg, 0), "мг за год запуска"],
    ["Физические упаковки", nf(firstYear?.packs, 1), "за год запуска"],
    ["Выручка", rub(firstYear?.revenue_rub), "за год запуска"],
  );
  return `<div class="funnel-steps">${steps.map(([label, value, unit]) => `<div class="fstep"><span class="small muted">${label}</span>
    <b>${value}</b><span class="small muted">${unit}</span></div>`).join("")}</div>
    <p class="small muted">Модель распределяет старты равномерно. ${model ? "Условный объём — сумма пациентов на терапии за каждый месяц." : "Для каждого пациента упаковки округляются вверх с учётом остатка до конца курса."}</p>
    ${monthlyDemand(result, model)}`;
}

function demandField([key, label, , step], basis) {
  return `<label>${esc(label)}<input name="${key}" type="number" step="${step || "any"}" value="${esc(basis[key])}"></label>`;
}

function conditionalDemandYears(years) {
  return `<div class="table-wrap"><table><thead><tr><th>Год</th><th class="num">Начали, чел.</th>
    <th class="num">Условные упаковки</th><th class="num">Условная выручка, ₽</th></tr></thead><tbody>
    ${years.map((year) => `<tr><th scope="row">${year.year}</th><td class="num">${nf(year.starts, 1)}</td>
      <td class="num">${nf(year.packs, 1)}</td><td class="num">${nf(year.revenue_rub)}</td></tr>`).join("")}</tbody></table></div>`;
}

function conditionalDemandResults(result) {
  const price = result.inputs.conventional_price_per_patient_month;
  return result.years.map((year, i) => ({ year: year.year, starts: year.new, packs: year.patient_months,
    revenue_rub: result.conventional?.[i]?.revenue_rub ?? conditionalRevenue(year.patient_months, price) }));
}

function renderDemand(body, basis, report, scenarios) {
  let sequence = 0;
  let preset = "base";
  const model = report.model;
  const fields = model ? CONDITIONAL_FIELDS : DEMAND_FORM;
  const presetList = Object.entries(CALC_PRESETS).filter(([key]) => scenarios?.[key]);
  body.innerHTML = `
    <div class="card controls" id="dform">
      <div class="controls-head">
        ${presetList.length > 1 ? `<div class="seg calc-choice" id="pre" aria-label="Сценарий">${presetList.map(([id, label]) => `<button type="button" data-s="${id}" aria-pressed="${id === "base"}">${label}</button>`).join("")}</div>` : ""}
        <button class="btn-link" type="button" id="demand-reset">Вернуть базу</button></div>
      <div class="form tight">${fields.slice(0, 3).map((field) => demandField(field, basis)).join("")}</div>
      ${fold(model ? "Доступ, курс и остальные допущения" : "Доступ, курс, фасовка и остальные допущения", `<div class="form tight">${fields.slice(3).map((field) => demandField(field, basis)).join("")}</div>`)}
    </div>
    <div id="dres" class="mt" aria-busy="true"></div>
    <div class="calc-export"><button type="button" class="btn-link" id="demand-export" disabled>Скачать расчёт JSON</button></div>`;
  const form = body.querySelector("#dform");
  const inputs = [...form.querySelectorAll("input")];
  const box = body.querySelector("#dres");
  const exportButton = body.querySelector("#demand-export");
  const buttons = [...form.querySelectorAll("#pre button")];
  const base = demandRequest(basis);
  const prepare = () => {
    box.classList.add("stale");
    box.setAttribute("aria-busy", "true");
    exportButton.disabled = true;
    return ++sequence;
  };
  const run = async (call) => {
    try {
      const currentInputs = { ...(scenarios?.[preset] || basis) };
      for (const input of inputs) {
        if (!input.validity.valid) throw new Error(`Проверьте поле «${input.labels[0].textContent}».`);
        if (input.value !== "" || Object.hasOwn(basis, input.name)) currentInputs[input.name] = input.value === "" ? null : Number(input.value);
      }
      const sameAsBase = preset === "base" && inputs.every(({ name }) => currentInputs[name] === basis[name]);
      const [before, current] = await Promise.all([base, sameAsBase ? base : demandRequest(currentInputs)]);
      if (call !== sequence) return;
      const b = before.years[0];
      const y = current.years[0];
      const cb = before.conventional?.[0];
      const cy = current.conventional?.[0];
      const physical = current.revenue_basis === "physical";
      const rows = [calcValueRow("Начали лечение, пациентов", b.new, y.new, 1)];
      let conditional;
      if (model) {
        const baseYears = conditionalDemandResults(before);
        const currentYears = conditionalDemandResults(current);
        rows.push(
          calcValueRow("Условные упаковки", baseYears[0].packs, currentYears[0].packs, 1),
          calcValueRow("Условная выручка, ₽", baseYears[0].revenue_rub, currentYears[0].revenue_rub),
        );
        const baseCalendar = currentYears.find((year) => year.year === b.year);
        const baseCalendarRevenue = y.year > b.year ? 0 : baseCalendar?.revenue_rub ?? null;
        const baseRevenue = baseYears[0].revenue_rub;
        conditional = { base: baseYears, current: currentYears, calendar_comparison: {
          year: b.year, base_revenue_rub: baseRevenue, current_revenue_rub: baseCalendarRevenue,
          delta_revenue_rub: baseRevenue == null || baseCalendarRevenue == null ? null : baseCalendarRevenue - baseRevenue,
        } };
      } else rows.push(
        calcValueRow("Физические упаковки по параметрам модели", b.packs, y.packs, 1),
        calcValueRow("Выручка по физическим упаковкам, ₽", b.revenue_rub, y.revenue_rub),
        calcValueRow("Условный объём, пациенто-месяцев", b.patient_months, y.patient_months, 1),
        calcValueRow("Выручка по условному объёму, ₽", cb?.revenue_rub, cy?.revenue_rub),
      );
      const calendar = conditional?.calendar_comparison;
      box.innerHTML = `
        <div class="card"><h3>Год запуска, база ${b.year}, сценарий ${y.year}</h3>
          ${calcComparison(rows.join(""))}
          ${calendar && b.year !== y.year ? `<h3 class="mt">Календарный ${b.year} год</h3>
            ${calcComparison(calcValueRow("Условная выручка, ₽", calendar.base_revenue_rub, calendar.current_revenue_rub))}
            ${y.year > b.year ? `<p class="small muted">При запуске в ${y.year} г. выручка в год запуска базы равна нулю.</p>` : ""}` : ""}
          ${current.missing.length ? "<p class=\"note\">Для расчёта объёма заполните поток пациентов, доли доступа и назначений, длительность курса.</p>" : ""}
          ${!model && !physical && current.missing_revenue.length ? "<p class=\"small muted\">Для выручки по физическим упаковкам нужны режим, фасовка и чистая цена упаковки.</p>" : ""}
        </div>
        ${model?.decision ? `<div class="card mt"><h3>Проверка гипотезы</h3><p>${esc(model.decision)}</p></div>` : ""}
        <div class="folds">${fold("Как рассчитаны потребность и упаковки", demandDetail(current, model))}
          ${fold("Таблица по годам", conditional ? conditionalDemandYears(conditional.current) : demandYears(current))}
          ${Object.keys(current.inputs.sources || {}).length ? fold("Источники и допущения", assumptionsList(current.inputs.sources)) : ""}
          ${model?.required_evidence?.length ? fold("Что нужно подтвердить", `<ul class="small">${model.required_evidence.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>`) : ""}
        </div>`;
      calcDownload(exportButton, {
        ...report, scenario: model ? preset : "demand",
        units: { ...(model ? {} : { physical_volume: "физические упаковки" }),
          conditional_volume: model?.unit_label || "пациенто-месяцы", revenue: "₽" },
        base: before, current,
        ...(conditional && { conditional_results: conditional }),
      });
    } catch (error) {
      if (call !== sequence) return;
      box.innerHTML = errorBox(error);
    } finally {
      if (call === sequence) {
        box.classList.remove("stale");
        box.setAttribute("aria-busy", "false");
      }
    }
  };
  const runSoon = debounce(run);
  form.addEventListener("input", () => runSoon(prepare()));
  const select = (id) => {
    preset = id;
    const values = scenarios?.[id] || basis;
    inputs.forEach((input) => { input.value = values[input.name] ?? ""; });
    buttons.forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.s === id)));
    run(prepare());
  };
  for (const button of buttons) button.addEventListener("click", () => select(button.dataset.s));
  body.querySelector("#demand-reset").addEventListener("click", () => select("base"));
  select("base");
}

function renderPharmaco(box) {
  const blocks = [
    { kind: "funnel", title: "Воронка пациентов", sub: "сколько начнут лечение", fields: [["base", "Группа", 10000], ["s1", "Пригодный тест", 0.7], ["s2", "Нужный вариант", 0.12], ["s3", "Критерии", 0.6], ["s4", "Начали", 0.8]],
      build: (v) => ({ base: v.base, steps: [{ label: "тест", share: v.s1 }, { label: "вариант", share: v.s2 }, { label: "критерии", share: v.s3 }, { label: "старт", share: v.s4 }] }),
      show: (r) => `<span class="big">${nf(r[r.length - 1].n, 0)}</span><span class="muted small">стартов</span>${barChart(r.map((x, i) => ({ label: ["группа", "тест", "вариант", "критер.", "старт"][i], value: x.n })), { height: 90 })}` },
    { kind: "icer", title: "ICER", sub: "цена за год жизни", fields: [["cost_ref", "Затраты A, ₽", 1200000], ["effect_ref", "Годы жизни A", 2], ["cost_new", "Затраты Б, ₽", 1800000], ["effect_new", "Годы жизни Б", 2.5]],
      build: (v) => v, show: (r) => `<span class="big">${rub(r.icer)}</span><span class="muted small">за дополнительный год жизни</span><div class="cmp small mt"><span>CER A</span><b>${rub(r.cer_ref)}</b><span>CER Б</span><b>${rub(r.cer_new)}</b></div><span class="chip">${esc(r.position)}</span>` },
    { kind: "qaly", title: "QALY", sub: "на пациента", fields: [["pf_years", "Лет без прогрессирования", 1.5], ["pp_years", "Лет после", 1], ["u_pf", "Utility без прогр.", 0.8], ["u_pp", "Utility после", 0.6]],
      build: (v) => v, show: (r) => `<span class="big">${nf(r.qaly, 2)}</span><span class="muted small">QALY</span>` },
    { kind: "cycles", title: "Пациенто-циклы", sub: "сколько упаковок", fields: [["starts", "Начали", 100], ["c2", "Доля на 2-м цикле", 0.8], ["c3", "Доля на 3-м цикле", 0.6]],
      build: (v) => ({ starts: v.starts, continuation: [1, v.c2, v.c3] }), show: (r) => `<span class="big">${nf(r.patient_cycles, 0)}</span><span class="muted small">циклов = упаковок при 1 уп./цикл</span>` },
    { kind: "budget", title: "Влияние на бюджет", sub: "за год", fields: [["eligible", "Подходящие пациенты", 1000], ["switch_share", "Доля замещения", 0.2], ["extra_cost_per_patient", "Доп. затраты на пациента, ₽", 300000]],
      build: (v) => v, show: (r) => `<span class="big">${nf(r.extra_budget_rub / 1e6, 1)} млн ₽</span><span class="muted small">${nf(r.patients_on_new)} пациентов на новой схеме</span>` },
    { kind: "cagr", title: "CAGR", sub: "рост в год", fields: [["n_start", "N в начале", 58847], ["n_end", "N в конце", 59405], ["years", "Лет", 1]],
      build: (v) => v, show: (r) => `<span class="big">${r.cagr === null ? "—" : pct(r.cagr, 1)}</span><span class="muted small">в год ${hint("Мы взяли два разных показателя за 2023 и 2024 годы. Пример показывает механику расчёта и тренд не описывает.")}</span>` },
  ];
  box.innerHTML = `<p class="muted small">Здесь базовые формулы фармакоэкономики. Откройте «Вводы», чтобы изменить числа. Результат пересчитается сам.</p>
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
        ${intervalBar(r, true)}<p class="small muted">Заполнено ${nf(r.coverage_pct)}%, сужено ${nf(r.informative_pct)}%, допуск «${esc(r.admission)}». Ручной подбор значений: это не решение по кандидату и не вероятность успеха.</p>${domainBars(r.contributions)}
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
// ---------- Как читать результаты исследований: схемы вместо списка кодов ----------
const grlsHref = (inn) => "https://grls.minzdrav.gov.ru/GRLS.aspx?" + new URLSearchParams({ MnnR: inn, isfs: "0", regtype: "1,6", pageSize: "10", order: "RegDate", orderType: "desc", pageNum: "1" });
function endpointTimeline() {
  // Одна ось времени от начала лечения; каждый показатель заканчивается своим событием.
  const ev = [[34, "Рост ПСА", "muted"], [52, "Рост по снимкам", "warn"], [70, "Метастазы", "warn"], [92, "Смерть", "bad"]];
  const spans = [
    ["rPFS", "без прогрессирования по снимкам", 52],
    ["MFS", "без метастазов", 70],
    ["OS", "общая выживаемость", 92],
  ];
  return `<svg class="ill" viewBox="0 0 640 196" role="img" aria-label="Схема: все показатели выживаемости считают время от начала лечения до своего события">
    <line x1="24" y1="40" x2="616" y2="40" class="ax"/>
    <circle cx="24" cy="40" r="6" class="start"/><text x="24" y="22" class="lbl" text-anchor="start">Начало лечения</text>
    ${ev.map(([x, t, c]) => `<circle cx="${24 + x * 5.92}" cy="40" r="5" class="ev ${c}"/><text x="${24 + x * 5.92}" y="22" class="lbl" text-anchor="middle">${t}</text>`).join("")}
    ${spans.map(([code, name, x], i) => `<g transform="translate(0 ${64 + i * 42})">
      <rect x="24" y="0" width="${x * 5.92}" height="24" rx="2" class="span s${i}"/>
      <text x="34" y="16" class="lbl ${i === 2 ? "on-dark" : ""}"><tspan class="code">${code}</tspan> ${name}</text></g>`).join("")}
  </svg>`;
}
function recistScale() {
  // Ось изменения суммы очагов от −100% до +40%
  const X = (v) => 20 + (v + 100) / 140 * 600;
  return `<svg class="ill" viewBox="0 0 640 120" role="img" aria-label="Шкала RECIST: уменьшение на 30% и больше считается ответом, рост на 20% и больше считается прогрессированием">
    <rect x="${X(-100)}" y="30" width="${X(-30) - X(-100)}" height="28" class="z-good"/>
    <rect x="${X(-30)}" y="30" width="${X(20) - X(-30)}" height="28" class="z-mid"/>
    <rect x="${X(20)}" y="30" width="${X(40) - X(20)}" height="28" class="z-bad"/>
    <text x="${(X(-100) + X(-30)) / 2}" y="49" class="zl" text-anchor="middle">Частичный ответ</text>
    <text x="${(X(-30) + X(20)) / 2}" y="49" class="zl" text-anchor="middle">Стабилизация</text>
    <text x="${(X(20) + X(40)) / 2}" y="49" class="zl" text-anchor="middle">Рост</text>
    ${[-100, -30, 0, 20, 40].map((v) => `<line x1="${X(v)}" y1="58" x2="${X(v)}" y2="66" class="ax"/><text x="${X(v)}" y="80" class="lbl" text-anchor="middle">${v > 0 ? "+" : ""}${v}%</text>`).join("")}
    <text x="${X(-100)}" y="20" class="lbl" text-anchor="start">Очаги исчезли: полный ответ</text>
    <text x="${X(40)}" y="20" class="lbl" text-anchor="end">или появились новые очаги</text>
    <text x="320" y="108" class="lbl muted" text-anchor="middle">изменение суммы размеров главных очагов</text>
  </svg>`;
}
function psaBars() {
  const rows = [["До лечения", 100, ""], ["PSA50", 50, "снизился вдвое"], ["PSA90", 10, "снизился в 10 раз"]];
  return `<div class="psa">${rows.map(([t, v, note]) => `<div class="psa-row"><span>${t}</span><div class="psa-track"><div class="psa-fill" style="width:${v}%"></div></div><span class="small muted">${note || "уровень ПСА 100%"}</span></div>`).join("")}</div>`;
}
const DATA_STATUS = [
  ["AVAILABLE", "Есть результат", "s-ok", "Число взято из указанного источника."],
  ["AVAILABLE_WITH_NOT_REACHED", "Медиана не достигнута", "s-nr", "Событий пока слишком мало, чтобы посчитать медиану. Это не ноль."],
  ["NO_SIGNIFICANT_DIFFERENCE_WITH_MISSING_ESTIMATE", "Различие незначимо", "s-ns", "Авторы не нашли значимой разницы. Это ещё не доказывает, что схемы равны."],
  ["NOT_EXTRACTED", "Не извлечено", "s-ne", "В проверенном источнике числа нет. Это не значит, что его никогда не публиковали."],
];
function dataStatusBar(trials) {
  const cnt = {};
  trials.forEach((t) => Object.entries(t).forEach(([k, v]) => { if (k.startsWith("status_")) cnt[v] = (cnt[v] || 0) + 1; }));
  const total = Object.values(cnt).reduce((a, b) => a + b, 0) || 1;
  return `<div class="stack-bar" role="img" aria-label="Заполненность справочника">${DATA_STATUS.map(([k, , cls]) => cnt[k] ? `<div class="${cls}" style="width:${cnt[k] / total * 100}%"></div>` : "").join("")}</div>
    <ul class="status-legend">${DATA_STATUS.map(([k, label, cls, text]) => `<li><span class="sw ${cls}"></span><b>${label}</b> <span class="num-strong">${nf(cnt[k] || 0)}</span><p class="small muted">${text}</p></li>`).join("")}</ul>`;
}
function readingGuide(ref) {
  const src = (code) => (ref.criteria.find((c) => c.code === code) || {}).source;
  const link = (code, label) => src(code) && /^https?:/.test(src(code)) ? `<a href="${esc(src(code))}" target="_blank" rel="noopener">${label} ↗</a>` : "";
  return `<section class="guide" aria-label="Как читать результаты исследований"><h2>Как читать результаты исследований</h2>
    <div class="guide-grid">
      <article class="card"><h3>Сколько времени до события</h3>
        <p class="small">Все показатели выживаемости считают время от начала лечения. Различается событие, на котором отсчёт останавливается. PFS останавливается на первом из двух событий: рост болезни или смерть.</p>
        ${endpointTimeline()}
        <p class="small muted">Медиана 33 месяца значит, что у половины пациентов событие наступило раньше. Это не средний срок жизни. ${link("OS", "Руководство FDA")}</p></article>
      <article class="card"><h3>Насколько уменьшилась опухоль</h3>
        <p class="small">Врач измеряет до пяти главных очагов и складывает размеры. Уменьшение сравнивают с началом лечения, рост с самым маленьким размером за время лечения.</p>
        ${recistScale()}
        <p class="small">Доля ответивших (ORR) складывается из полного и частичного ответа. Для иммунотерапии рост подтверждают повторным снимком через 4–8 недель, потому что опухоль может сначала увеличиться. ${link("RECIST 1.1", "RECIST 1.1")} ${link("iRECIST", "iRECIST")}</p></article>
      <article class="card"><h3>Как упал ПСА</h3>
        <p class="small">ПСА измеряют анализом крови. Его падение показывает, что лечение действует, но выживаемость оно не заменяет.</p>
        ${psaBars()}
        <p class="small muted">При раке простаты ПСА, кости и мягкие ткани оценивают раздельно. Рост одного ПСА ещё не повод отменять лечение. ${link("PCWG3", "Правила PCWG3")} ${link("PCWG4", "PCWG4, 2026")}</p></article>
      <article class="card"><h3>Насколько тяжёлые побочные эффекты</h3>
        <div class="grade">${[1, 2, 3, 4, 5].map((g) => `<span class="gr gr${g}">${g}</span>`).join("")}</div>
        <div class="grade-cap small muted"><span>лёгкие</span><span>тяжёлые, 3 и выше</span><span>смерть</span></div>
        <p class="small">Шкала CTCAE. В сравнениях обычно смотрят долю пациентов со степенью 3 и выше. Актуальна версия 6.0, старые исследования используют версии 3–5. ${link("CTCAE", "CTCAE")}</p></article>
    </div>
    <article class="card mt"><h3>Что известно по ${nf(ref.trials.length)} исследованиям справочника</h3>
      <p class="small">По каждому исследованию мы ищем пять чисел: выживаемость без прогрессирования, общую выживаемость, долю ответивших, долю частичных ответов и безопасность.</p>
      ${dataStatusBar(ref.trials)}</article>
  </section>`;
}
async function viewReference(params) {
  const ref = await api("/case/reference");
  const q = new URLSearchParams(params);
  const st = q.get("state") || "";
  const trials = ref.trials.filter((t) => !st || t.disease_state.toLowerCase().includes(st.toLowerCase()));
  const rf = (name) => (ref.rf_2024.find((x) => x.indicator.startsWith(name)) || {}).value;
  view.innerHTML = `
    <div class="page-head"><h1>Справочник РПЖ</h1>${hint("Справочник ключевых исследований по раку простаты. С ним мы сравниваем кандидатов с известными схемами лечения.")}</div>
    <div class="kpis">
      <div class="kpi"><b>${nf(rf("Пациенты с впервые"))}</b><span>новых C61 на учёте, 2024</span></div>
      <div class="kpi"><b>${nf(rf("На учете на конец"))}</b><span>на учёте к концу года</span></div>
      <div class="kpi"><b>${nf(rf("Стадия IV"), 1)}%</b><span>IV стадия при выявлении</span></div>
      <div class="kpi"><b>${nf(ref.trials.length)}</b><span>ключевых КИ</span></div>
    </div>
    <div class="seg">${[["mHSPC", "гормоночувствительный, с метастазами"], ["mCRPC", "кастрационно-резистентный, с метастазами"], ["нмКРРПЖ", "резистентный, без метастазов"], ["рецидив", "биохимический рецидив"]].map(([x, tip]) => `<a href="#/reference${x === st ? "" : "?state=" + encodeURIComponent(x)}" class="${x === st ? "on" : ""}" data-tip="${esc(tip)}">${x} <span class="count">${ref.trials.filter((t) => t.disease_state.toLowerCase().includes(x.toLowerCase())).length}</span></a>`).join("")}</div>
    <div class="table-wrap mt"><table><thead><tr><th>КИ</th><th>Состояние</th><th class="num">N</th><th>Схема vs контроль</th><th>Прогрессирование</th></tr></thead><tbody>
    ${trials.map((t) => `<tr title="${esc("OS: " + t.os + "\nОграничения: " + t.context)}"><td><b>${esc(t.name)}</b> <span class="muted small">${esc(t.phase)}</span>
        ${t.sources.slice(0, 2).map((u, i) => `<a class="small" href="${esc(u)}" target="_blank" rel="noopener">[${i + 1}]</a>`).join(" ")}</td>
      <td class="small">${esc(t.disease_state)}</td><td class="num">${nf(t.n)}</td><td class="small">${esc(t.experimental)} <span class="muted">vs ${esc(t.control)}</span></td>
      <td class="small">${esc(t.progression_result.slice(0, 60))}</td></tr>`).join("")}
    </tbody></table></div>
    <div class="folds mt">
      ${fold("Регистрация в России", `<p class="small muted">Данные взяты с сайтов производителей. Поиск ГРЛС закрыт капчей, поэтому сверку делает человек. Ссылка у названия открывает поиск в ГРЛС.</p><div class="table-wrap"><table class="stack"><thead><tr><th>Вещество</th><th>Препарат</th><th>Показание</th><th>Источник</th></tr></thead><tbody>${ref.rf_registration.map((x) => `<tr><td><a href="${esc(grlsHref(x.inn))}" target="_blank" rel="noopener"><b>${esc(x.inn)}</b> ↗</a></td><td class="small" data-label="Препарат">${esc(x.product)}</td><td class="small" data-label="Показание">${esc(x.indication)}</td><td class="small" data-label="Источник">${(x.sources || "").split(/\s+/).filter((u) => /^https?:\/\//.test(u)).map((u, i) => `<a href="${esc(u)}" target="_blank" rel="noopener">сайт производителя${i ? " " + (i + 1) : ""} ↗</a>`).join(" ")}</td></tr>`).join("")}</tbody></table></div>`, false, count(ref.rf_registration.length))}
      ${fold("Онкостатистика РФ 2024", `<ul>${ref.rf_2024.map((x) => `<li>${esc(x.indicator)}: <b>${nf(x.value, 1)}</b> ${esc(x.unit)}</li>`).join("")}</ul><p class="note">Число 59 405 считает пациентов, число 65 200 считает опухоли. Четвёртая стадия не всегда означает отдалённые метастазы.</p>`)}
    </div>
    ${readingGuide(ref)}`;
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
      <div class="seg" id="pre">${presets.map(([l, d]) => `<button class="ghost sm" type="button" data-d="${d}" aria-pressed="false">${l}</button>`).join("")}</div>
      <div class="form mt">
        <label>С<input type="date" name="date_from" required value="${new Date(Date.now() - 27 * 864e5).toISOString().slice(0, 10)}"></label>
        <label>По<input type="date" name="date_to" required value="${today}" max="${today}"></label>
        <label>Сравнить с<select name="previous"><option value="">Не выбрано</option>${state.snapshots.map((s) => `<option value="${esc(s.id)}">${esc(snapshotOptionLabel(s))}</option>`).join("")}</select></label>
      </div>
      <fieldset class="modes"><legend class="small muted">Источник данных</legend>
        <label class="radio"><input type="radio" name="mode" value="fetch" checked> Поиск с доступом к источникам <span class="small muted">Сохранённые ответы используются повторно, остальные запрашиваются из реестров</span></label>
        <label class="radio"><input type="radio" name="mode" value="replay"> Повтор по сохранённым данным <span class="small muted">реестры читаются только из архива ответов, сеть не используется</span></label>
        <label class="radio"><input type="checkbox" name="as_known"> Только то, что было публично известно на дату окончания <span class="small muted">события и сообщения, опубликованные позже, отбрасываются</span></label>
      </fieldset>
      ${fold("Ещё", `<div class="form"><label>Название<input name="label" placeholder="Срез эксперта"></label><label>Лимит страниц<input type="number" name="max_pages" min="1" max="200"></label></div>`)}
      <p class="small muted" id="rsum"></p>
      <p class="small muted">В CT.gov доступны сведения о площадках в Японии и Китае. Национальные решения регуляторов вносятся вручную с цитатой.</p>
      <button id="rbtn">Построить</button>
    </form>
    <div id="rlog" class="mt" aria-live="polite"></div>
    ${runs.length ? `<div class="list mt">${runs.map(runRow).join("")}</div>` : ""}`;
  const f = document.getElementById("rf");
  const summary = () => {
    const days = Math.round((new Date(f.elements.date_to.value) - new Date(f.elements.date_from.value)) / 864e5) + 1;
    const text = f.querySelector("#rsum");
    text.textContent = days > 0 ? `Период ${shortDate(f.elements.date_from.value)}–${shortDate(f.elements.date_to.value)}, ${days} календарных дней с учётом обеих дат.` : "Укажите начало и конец периода.";
  };
  f.addEventListener("input", summary); f.addEventListener("change", summary); summary();
  const periodButtons = f.querySelectorAll("#pre button");
  periodButtons.forEach((a) => a.addEventListener("click", () => {
    // «7 дней» = выбранная дата и шесть календарных дней до неё (обе границы включаются)
    const end = f.elements.date_to.value || today;
    const d = new Date(end + "T00:00:00Z"); d.setUTCDate(d.getUTCDate() - (Number(a.dataset.d) - 1));
    f.elements.date_from.value = d.toISOString().slice(0, 10);
    periodButtons.forEach((x) => x.setAttribute("aria-pressed", String(x === a)));
    summary();
  }));
  const box = document.getElementById("rlog");
  const submit = document.getElementById("rbtn");
  const readJob = (id) => api("/runs/" + encodeURIComponent(id));
  const follow = async (job) => {
    while (job.status === "running" && box.isConnected) {
      box.innerHTML = `<div class="progress"><div></div></div><p class="small">Задача ${esc(job.id)}, ${JOB_STATUS.running}</p><div class="log">${esc(job.log.slice(-6).join("\n") || "запуск…")}</div>`;
      await new Promise((r) => setTimeout(r, 2000));
      try { job = await readJob(job.id); }
      catch {
        box.innerHTML = `<div class="err">${JOB_STATUS.unknown}. Последний известный статус задачи ${esc(job.id)}: выполнялась.</div><button type="button" class="ghost sm" id="recheck">Проверить статус</button>`;
        box.querySelector("#recheck").addEventListener("click", () => track(() => Promise.resolve(job)));
        return;
      }
    }
    if (!box.isConnected) return;
    if (job.status === "done" || job.status === "partial") {
      await loadSnapshots(job.snapshot);
      if (!box.isConnected) return;
      sessionStorage.setItem("snap", job.snapshot);
      box.innerHTML = `<div class="${job.status === "done" ? "ok-note" : "note"}">${JOB_STATUS[job.status]}${job.partial_sources && job.partial_sources.length ? ": неполные источники " + esc(job.partial_sources.join(", ")) : ""}, версия ${esc(job.snapshot)}, <a href="${withSnap("#/release", job.snapshot)}">открыть выпуск →</a></div>`;
    } else box.innerHTML = `<div class="err">${esc(JOB_STATUS[job.status] || job.status)}: ${esc(job.error || "")}</div>`;
  };
  const track = async (loadJob) => {
    submit.disabled = true;
    try { await follow(await loadJob()); }
    catch (err) { box.innerHTML = errorBox(err); }
    finally { submit.disabled = false; }
  };
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const body = { date_from: fd.get("date_from"), date_to: fd.get("date_to"), label: fd.get("label") || null, previous: fd.get("previous") || null, max_pages: fd.get("max_pages") ? Number(fd.get("max_pages")) : null, mode: fd.get("mode"), as_known: fd.get("as_known") === "on" };
    await track(async () => {
      try { return await api("/runs", { method: "POST", body }); }
      catch (err) {
        if (err.status === 409 && err.detail?.job_id) return readJob(err.detail.job_id);
        throw err;
      }
    });
  });
  const running = runs.find((job) => job.status === "running");
  if (running) track(() => Promise.resolve(running));
}
const runRow = (j) => `<div class="li small"><b>${shortDate(j.request.date_from)}–${shortDate(j.request.date_to)}</b><span class="chip ${j.status === "done" ? "chip-new" : ["error", "interrupted"].includes(j.status) ? "chip-out" : ""}">${esc(JOB_STATUS[j.status] || j.status)}</span><span class="muted">${esc(j.request.mode === "replay" ? "повтор" : "обновление")}${j.request.as_known ? ", на дату" : ""}, ${esc(j.started_at.slice(11, 16))}</span>${j.snapshot ? `<a href="${withSnap("#/release", j.snapshot)}">${esc(j.snapshot)}</a>` : ""}</div>`;

// ---------- Методология и качество ----------
async function viewMethod() {
  const [team, quality, rel, runs] = await Promise.all([api("/team"), fetch("/static/quality.json").then((r) => r.ok ? r.json() : null).catch(() => null),
    state.snap ? release().catch(() => null) : null, api("/runs").catch(() => [])]);
  // Цена запуска: время, деньги и ручной труд (критерий сравнения команд в кейсе)
  const lastRun = (runs || []).find((j) => j.status === "done" && j.finished_at);
  const runMin = lastRun ? Math.max(1, Math.round((new Date(lastRun.finished_at) - new Date(lastRun.started_at)) / 60000)) : null;
  const manualEvents = rel?.sources?.manual?.events ?? 0;
  const analyst = rel ? [...rel.release, ...Object.values(rel.watchlist || {})].filter((c) => c.action_source === "team").length : 0;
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
      <div class="kpi"><b>${acc.length}</b><span>требований проверено</span></div>
      <div class="kpi"><b>${quality ? esc(shortDate(quality.generated_at.slice(0, 10))) : "—"}</b><span>последний прогон тестов</span></div>
    </div>
    <h2>Цена одного запуска</h2>
    <div class="kpis">
      <div class="kpi"><b>${runMin ? nf(runMin) + " мин" : "несколько минут"}</b><span>${runMin ? "заняла последняя сборка среза" : "занимает сборка среза"}</span></div>
      <div class="kpi"><b>0 ₽</b><span>за данные: все источники открытые</span></div>
      <div class="kpi"><b>${nf(manualEvents)}</b><span>событий внесено вручную</span></div>
      <div class="kpi"><b>${nf(analyst)}</b><span>решений аналитика в выпуске</span></div>
    </div>
    <p class="small muted">Для работы хватает обычного сервера без видеокарты. Повторная сборка из сохранённых ответов не обращается к реестрам и даёт тот же результат.</p>
    <div class="pipeline" role="tablist">${steps.map(([t], i) => `<button type="button" class="pstep ${i === 0 ? "on" : ""}" role="tab" data-i="${i}"><span class="pn">${i + 1}</span>${esc(t)}</button>${i < steps.length - 1 ? `<span class="parrow" aria-hidden="true">›</span>` : ""}`).join("")}</div>
    <div class="card pdetail" id="pdetail" role="tabpanel"></div>
    <div class="folds mt">
      ${quality ? fold("Автотесты", `<div class="table-wrap"><table><tbody>${quality.suites.map((x) => `<tr><td>${esc(x.about || x.file)}</td><td class="num">${x.passed} из ${x.total}</td></tr>`).join("")}</tbody></table></div>`, false, count(quality.total)) : ""}
      ${fold("Требования и проверка", `<div class="table-wrap"><table><tbody>${acc.map((x) => `<tr><td>${esc(x.id)}</td><td class="small">${esc(x.requirement.slice(0, 120))}</td><td><span class="chip">${esc(x.status)}</span></td></tr>`).join("")}</tbody></table></div>`, false, count(acc.length))}
      ${fold("Ограничения", `<ul class="small">
        <li>Реестр исследований США хранит только текущую версию записи. Даты событий мы фильтруем по периоду, остальные поля берём на день загрузки.</li>
        <li>Японию и Китай мы видим через центры этих стран в реестре США и через события, внесённые вручную.</li>
        <li>Патенты в России мы ищем через API Роспатента. Права на территорию и условия лицензии выясняются только у правообладателя.</li>
        <li>Регистрацию в России проверяет человек по ссылке на ГРЛС, потому что поиск там закрыт капчей.</li>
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
    { sel: "#snapshot", title: "Версия среза", text: "Здесь выбирается срез, то есть период и версия сборки. Версия записывается в адрес страницы, поэтому коллега по ссылке увидит ту же картину." },
    { sel: ".release-head", title: "Шапка выпуска", text: "В шапке период и версия среза. Справа кнопки сравнения двух версий и выгрузки выпуска в Markdown." },
    { pick: openFirst("#release-coverage"), title: "Как собраны данные", text: "Внизу страницы под кнопкой «Как собраны данные» видно, какие источники проверены по каждой стране. Страна площадки исследования отличается от решения регулятора, поэтому они идут разными строками." },
    { sel: ".release-list .candidate-release-row", title: "Кандидаты выпуска", text: "Строка отвечает на три вопроса. Что произошло, насколько обоснован вывод и что сделать дальше. Строки стоят по убыванию приоритета разбора." },
    { pick: openFirst(".release-list .source-disclosure"), title: "Источник события", text: "Ссылка ведёт прямо на запись в реестре. Под ней можно раскрыть отрывок записи и три даты. Ожидаемые даты подписаны отдельно." },
    { sel: ".release-list .candidate-release-row .badge", title: "Статус вывода", text: "Цветной ярлык показывает маршрут, текст под ним показывает, чьё это решение. Решение аналитика отличается от автоматической гипотезы." },
    { sel: ".release-list .candidate-release-row .btn-link.primary", title: "Открыть досье", text: "Главный переход ведёт в досье кандидата. Кнопка назад в досье вернёт к этой строке." },
    { pick: openFold("На контроле у аналитиков"), title: "На контроле у аналитиков", text: "Эти молекулы аналитики разбирают вручную, поэтому они стоят отдельно." },
  ],
  compare: [
    { sel: ".page-head", title: "Сравнение срезов", text: "Здесь сравниваются две версии выпуска. Мы показываем только то, что изменилось." },
    { sel: "#compare-form", title: "Выбор версий", text: "Выберите прежнюю и новую версию. Ссылка на страницу сохраняет выбранную пару." },
    { sel: "#compare-after-label", title: "Новая версия", text: "Подпись показывает период и версию, с которой мы сравниваем. Даты окна указаны рядом." },
    { sel: ".list", title: "Что изменилось", text: "Откройте строку кандидата. Внутри видны прежние и новые значения, изменившиеся основания и записи событий. Причину мы называем, только если она подтверждена пересчётом." },
  ],
  candidates: [
    { sel: ".page-head", title: "Все кандидаты", text: "Здесь собраны все вещества, прошедшие фильтр новых кандидатов в выбранном срезе. Число справа от заголовка показывает их количество." },
    { sel: "#cf", title: "Поиск", text: "Ищите по коду разработки, международному названию, спонсору или показанию. Нажмите Enter, и фильтр сохранится в адресе страницы." },
    { sel: ".toolbar .seg", title: "Фильтры", text: "Переключатели сужают список по нашему совету и по стране площадки исследования. Повторное нажатие снимает фильтр." },
    { sel: "table thead", title: "Колонки таблицы", text: "Фаза взята из CT.gov или из решения FDA. Совет показан вместе со статусом вывода. Диапазон оценки и приоритет разбора объяснены на следующих шагах." },
    { sel: "table .bar", title: "Диапазон оценки", text: "Полоса показывает, где может оказаться итог по шкале от 0 до 100. Чем меньше данных, тем шире полоса. Две отметки обозначают пороги 40 и 65. Точная оценка рисуется точкой." },
    { sel: "table .badge.st", title: "Статус вывода", text: "Автоматическая гипотеза ещё не проверена экспертом. Требует проверки значит, что у кандидата есть ограничение или спорный источник." },
    { sel: "tr.click", title: "Строка ведёт в досье", text: "Нажмите на строку или на название, чтобы открыть досье. Кнопка назад в браузере вернёт к тому же фильтру." },
    { sel: ".pager", title: "Сколько показано", text: "Мы показываем по 100 строк. Кнопка «Показать ещё» добавляет следующую сотню, число страниц сохраняется в адресе." },
  ],
  events: [
    { sel: ".page-head", title: "События периода", text: "Здесь все события из реестров исследований и решения FDA за выбранный период." },
    { sel: "#ef", title: "Поиск", text: "Ищите по названию исследования или препарата. Фильтр сохраняется в адресе страницы." },
    { sel: ".toolbar .seg", title: "Тип события и страна", text: "Переключатели оставляют один тип события или одну страну площадки. Страна площадки не означает решение регулятора этой страны." },
    { sel: "td.dates", title: "Три даты", text: "Верхняя дата показывает, когда событие произошло. Ниже стоит дата сообщения в источнике и дата нашей загрузки. Для остановки датой служит обновление записи, сама остановка могла случиться раньше." },
    { sel: "tbody td a", title: "Первоисточник", text: "Название ведёт на запись в реестре. Номер записи стоит рядом серым цветом." },
    { sel: "tbody .chip", title: "Связанные вещества", text: "Под событием перечислены все вещества исследования. Каждое ведёт в своё досье. Комбинации разделены, поэтому у события может быть несколько веществ." },
    { sel: ".pager", title: "Сколько показано", text: "Мы показываем по 100 событий. Кнопка «Показать ещё» добавляет следующие." },
  ],
  dossier: [
    { sel: ".dossier-head", title: "Шапка досье", text: "Шапка остаётся наверху при прокрутке. В ней каноническое имя, алиасы, показание и стадии с источником. Кнопки копируют ссылку, принимают замечание и выгружают досье." },
    { sel: ".onpage", title: "Навигация", text: "Ссылки переносят к нужной части досье." },
    { sel: "#d-decision", title: "Совет", text: "Сверху указано, чьё это решение. Автоматическую гипотезу радара мы отличаем от решения аналитика. Ниже строки отвечают на главные вопросы эксперта, красным отмечены закрытые маршруты." },
    { sel: ".conflict", title: "Источники расходятся", text: "Если реестр и сообщение компании говорят разное, мы показываем оба источника рядом и советуем проверку." },
    { pick: openFold("История решения и оценка"), title: "История решения и оценка", text: "Шесть направлений окрашены в зелёный, и чем темнее цвет, тем сильнее направление. Штриховка со знаком вопроса значит, что данных нет. Приоритет разбора показывает очередь просмотра, это не вероятность успеха." },
    { pick: openFold("Молекула и мировой контекст"), title: "Молекула в мире", text: "Здесь сведения из открытых баз и поисковой платформы Роспатента. У каждой строки есть ссылка на источник." },
    { sel: "#d-evidence", title: "Доказательства", text: "Каждый факт ведёт на первоисточник. Рядом роль вещества в исследовании, три даты и дословная причина остановки." },
    { sel: "#d-gaps", title: "Что нужно уточнить", text: "Мы прямо показываем пробелы. У каждого есть вопрос, адресат и маршрут, который зависит от ответа." },
    { sel: "#d-comp", title: "С кем сравниваем", text: "Сначала идёт контроль из протокола. Ниже сопоставимые и косвенные исследования с ограничениями. Нажмите на исследование, чтобы раскрыть подробности." },
    { sel: "#d-rights", title: "Права и сделка", text: "Здесь патенты, территория и условия сделки. Если условия не раскрыты, мы пишем, что нужно запросить у правообладателя." },
    { sel: "#d-calc", title: "Расчёт для России", text: "Ссылка открывает расчёт именно для этого кандидата. Если своих вводов нет, мы покажем, каких полей не хватает." },
    { sel: "#fb", title: "Сообщить о неточности", text: "Если вы нашли ошибку, отправьте замечание. Срез и кандидат подставятся сами, перед отправкой вы увидите текст." },
  ],
  calc: [
    { sel: ".tabs-calc", title: "Три расчёта", text: "Сделка оценивает лицензию. Спрос считает пациентов, упаковки и оборот по месяцам. Фармакоэкономика считает стоимость лечения и бюджет." },
    { sel: ".empty-calc", title: "Нет собственных вводов", text: "У этого кандидата нет профиля для России, поэтому денег мы не показываем. Таблица перечисляет поля и адресатов вопросов. Учебный пример BMS-986365 открывается отдельной кнопкой." },
    { sel: ".note.training", title: "Чей это расчёт", text: "Плашка называет актив, дату оценки и версию сценария. Учебный сценарий BMS-986365 построен на наших допущениях и решением по сделке не является." },
    { sel: "#scen", title: "Сценарий", text: "Низкий, базовый и высокий сценарии меняют все допущения разом. Кнопка «Сбросить» возвращает значения выбранного сценария." },
    { sel: "#sliders", title: "Попробуйте изменить", text: "Цена указана за пациенто-месяц, это единица модели. Меняйте цену, долю назначений или год запуска, и расчёт обновится сам. Нажмите кнопку ниже, и мы снизим цену до 70 000 ₽.",
      action: ["Снизить цену до 70 000 ₽", () => { const s = document.querySelector("input[name=net_price_rub]"); if (s) { s.value = 70000; s.dispatchEvent(new Event("input", { bubbles: true })); } }] },
    { sel: "#verdict", wait: 700, title: "Главный итог", text: "Здесь дисконтированный вклад после аванса за весь горизонт. Зелёная карточка значит, что сделка окупается при этих допущениях. Действие по сделке на решение в досье не влияет." },
    { sel: ".cmp-table", title: "База, сценарий, разница", text: "Таблица сравнивает базовый сценарий с вашими изменениями. Подсвечены строки, которые изменились. Порог потока показывает, сколько новых пациентов в год нужно для окупаемости." },
    { sel: ".funnel-steps", title: "От пациентов к обороту", text: "Во вкладке спроса шаги идут от новых входов в линию через доступ и назначения к пациенто-месяцам, упаковкам и обороту. Пустая цена, ноль и положительная цена считаются по-разному." },
  ],
  scale: [
    { sel: ".page-head", title: "Шкала оценки", text: "Это учебный расчёт. Здесь можно вручную собрать оценку и посмотреть, как веса и пробелы меняют итог. Решения по кандидатам эта вкладка не меняет." },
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
    { sel: ".kpis", title: "Онкостатистика России", text: "Это данные онкологической статистики России за 2024 год. Число 59 405 считает пациентов, число 65 200 считает опухоли." },
    { sel: ".seg", title: "Состояние болезни", text: "Переключатель оставляет исследования одного состояния рака простаты. Выбор сохраняется в адресе страницы." },
    { sel: "table", title: "Опорные исследования", text: "В таблице 35 исследований из справочника. Наведите курсор на строку, чтобы прочитать общую выживаемость и ограничения. Цифры в скобках ведут на источники." },
    { sel: ".folds", title: "Регистрация и онкостатистика", text: "Ниже раскрываются регистрация препаратов в России и онкостатистика. Ссылка у названия вещества открывает поиск в ГРЛС." },
    { sel: ".guide", title: "Как читать результаты", text: "Схемы объясняют показатели из таблицы: выживаемость, ответ опухоли, падение ПСА и тяжесть побочных эффектов. Внизу видно, сколько чисел мы нашли в источниках." },
  ],
  run: [
    { sel: "#pre", title: "Быстрый выбор периода", text: "Кнопки ставят начало периода от выбранной даты окончания. Обе даты включаются, поэтому семь дней означают семь календарных дат." },
    { sel: "#rf .form", title: "Период и база", text: "Выберите даты и срез для сравнения. С базой сравнения выпуск покажет, что изменилось и почему." },
    { sel: "fieldset.modes", title: "Источник данных", text: "Обновление заново запрашивает реестры. Повтор читает только сохранённые ответы и даёт тот же результат. Отметка «на дату» отбрасывает всё, что опубликовано позже даты окончания." },
    { sel: "#rsum", title: "Проверка перед запуском", text: "Мы показываем число календарных дней и базу сравнения, чтобы ошибку периода было видно до запуска." },
    { sel: "#rbtn", title: "Построить", text: "Сборка идёт на сервере несколько минут. Каждый запуск создаёт новую версию среза, прежняя не перезаписывается." },
    { sel: ".list", title: "Журнал запусков", text: "Здесь видно, чем закончилась каждая прошлая сборка. Ссылка открывает собранную версию." },
  ],
  method: [
    { sel: ".kpis", title: "Коротко о радаре", text: "Здесь число автотестов и дата их последнего прогона. Нейросети в расчётах не участвуют." },
    { sel: ".pipeline", title: "Семь шагов", text: "Нажмите на шаг, чтобы прочитать, как он устроен. Радар работает по правилам и формулам, поэтому любой результат можно повторить." },
    { sel: "#pdetail", title: "Описание шага", text: "Здесь появляется описание выбранного шага простыми словами." },
    { sel: ".folds", title: "Тесты и ограничения", text: "Ниже раскрываются автотесты по разделам, список требований и ограничения радара." },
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
  if (act) act.onclick = () => { st.action[1](); act.disabled = true; act.textContent = "Готово, смотрите результат"; };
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
  closeSheet(true);
  const hash = location.hash || "#/release";
  const [path, query] = hash.slice(2).split("?");
  const [name, arg] = path.split("/");
  const tab = name === "dossier" ? "candidates" : name === "compare" ? "release" : name;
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
    const needSnap = ["release", "compare", "candidates", "events", "dossier"].includes(name);
    if (needSnap && !state.snap) { view.innerHTML = `<p><a href="#/run">Построить первый срез</a></p>`; return; }
    const p = Object.fromEntries(new URLSearchParams(query || ""));
    if (name === "release" || !name) await viewRelease(p);
    else if (name === "compare") await viewCompare(p);
    else if (name === "candidates") await viewCandidates(p);
    else if (name === "events") await viewEvents(p);
    else if (name === "dossier") await viewDossier(decodeURIComponent(arg), p);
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
      stagger(view.querySelectorAll(".m-list li, .candidate-release-row, tbody tr.click"), 30, 12);
      growBars(view);
      countUp(view.querySelector(".m-hero") || document.createElement("i"));
    }

  } catch (e) { view.innerHTML = errorBox(e); }
}
window.addEventListener("hashchange", route);
route();
