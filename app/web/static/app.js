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
function countUp(root, all = false) {
  if (!canAnimate()) return;
  root.querySelectorAll("[data-count]").forEach((el) => {
    if (!all && el.closest("td, .m-list")) return;  // строки таблиц и списков не пересчитываем
    if (!el.dataset.count) return;
    const parts = el.dataset.count.split("/").map(Number);
    if (parts.some((v) => !Number.isFinite(v) || !Number.isInteger(v))) return;
    const t0 = performance.now(), dur = 600;
    const tick = (t) => {
      const k = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - k, 3);
      el.textContent = parts.map((v) => nf(Math.round(v * e))).join(el.dataset.sep || " / ");
      if (k < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  });
}
// Сегментированный переключатель: подложка переезжает к выбранному варианту (Tab pill).
function pillify(group) {
  if (!group || group.querySelector(".seg-pill")) return;
  const pill = document.createElement("span");
  pill.className = "seg-pill"; pill.setAttribute("aria-hidden", "true");
  group.prepend(pill); group.classList.add("has-pill");
  const place = (instant) => {
    const on = group.querySelector('[aria-pressed="true"], a.on');
    if (!on) { pill.style.opacity = "0"; return; }
    pill.style.opacity = "1";
    if (instant || !canAnimate()) pill.style.transition = "none";
    pill.style.width = on.offsetWidth + "px"; pill.style.height = on.offsetHeight + "px";
    pill.style.transform = `translate(${on.offsetLeft}px, ${on.offsetTop}px)`;
    if (instant) requestAnimationFrame(() => { pill.style.transition = ""; });
  };
  place(true);
  new MutationObserver(() => place(false)).observe(group, { subtree: true, attributes: true, attributeFilter: ["aria-pressed", "class"] });
}
// Изменившиеся числа в таблице расчёта коротко подсвечиваются (Number stepper).
function flashChanged(root, memo) {
  root.querySelectorAll("table").forEach((t, ti) => t.querySelectorAll("tbody tr").forEach((tr) => {
    const label = tr.querySelector("th")?.textContent || "";
    tr.querySelectorAll("td").forEach((td, i) => {
      const key = `${ti}|${label}|${i}`, val = td.textContent.trim();
      // Подсветка — отдельный слой, у которого меняется только прозрачность.
      if (memo.has(key) && memo.get(key) !== val && canAnimate()) {
        td.classList.remove("flash"); void td.offsetWidth; td.classList.add("flash");
      }
      memo.set(key, val);
    });
  }));
}
// Первый показ графика на странице рисует линию, повторные пересчёты не анимируются.
let chartDrawn = false;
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
const RU_MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"];
const ruDate = (s) => { const m = /^(\d{4})-(\d\d)-(\d\d)/.exec(s || ""); return m ? `${Number(m[3])} ${RU_MONTHS[Number(m[2]) - 1]} ${m[1]}` : ""; };
// Склонение по числу: plural(2, ["день", "дня", "дней"]) → «дня».
const plural = (n, [one, few, many]) => {
  const a = Math.abs(Math.trunc(n)) % 100, b = a % 10;
  return a > 10 && a < 20 ? many : b === 1 ? one : b >= 2 && b <= 4 ? few : many;
};
const shortDate = (s) => ruDate(s) || (s || "").slice(0, 10).split("-").reverse().join(".");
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
const ROUTE_LABEL = { "разработка": "своя разработка", "лицензирование": "лицензия", "производство": "производство", "наблюдать": "ждать данных", "снизить приоритет": "отложить" };
const ROUTE_TIP = {
  "разработка": "Молекула ещё в исследованиях. Компания может довести её сама: синтез, исследования, регистрация в России.",
  "лицензирование": "Права у другой компании. Нужно договориться о лицензии на Россию.",
  "производство": "Препарат уже одобрен в США. Компания может выпускать его в России по договору или после окончания патентов.",
  "наблюдать": "Данных пока мало для решения. Следим за следующими результатами.",
  "снизить приоритет": "Есть закрывающий фактор: остановка по безопасности, нет прав или нет мощностей. Вернёмся, если он снимется.",
};
const routeName = (a) => ROUTE_LABEL[a] || a;
const ROUTE_ACC = { "разработка": "свою разработку", "лицензирование": "лицензию", "наблюдать": "ожидание данных", "снизить приоритет": "отсрочку" };
const MODALITY = { small_molecule: "малая молекула", antibody: "антитело", peptide: "пептид", cell_gene: "клеточная или генная терапия",
  biologic_other: "биопрепарат", other: "другой тип", unknown: "тип не определён" };
const modalityName = (m) => MODALITY[m] || m;
function actionBadge(a) {
  const cls = a && a.startsWith("снизить") ? "b-снизить" : "b-" + a;
  return `<span class="badge ${esc(cls)}" data-tip="${esc(ROUTE_TIP[a] || "")}">${esc(routeName(a))}</span>`;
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
  const version = Number(String(s.version || "r1").replace(/\D/g, "")) || 1;
  return `${humanPeriod(s.period.from, s.period.to)}, версия ${version}`;
}
// Имя среза для людей: период и номер версии вместо имени файла.
function snapName(id) {
  const s = state.snapshots.find((x) => x.id === id);
  if (s) return snapshotOptionLabel(s);
  const m = /(\d{4}-\d\d-\d\d)_(\d{4}-\d\d-\d\d)(?:_r(\d+))?/.exec(id || "");
  return m ? `${humanPeriod(m[1], m[2])}, версия ${m[3] || 1}` : "срез";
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
// Флаги рисуются SVG: эмодзи-флаги Windows не показывает.
function starPts(cx, cy, r, rot = 0) {
  return Array.from({ length: 10 }, (_, i) => {
    const a = (Math.PI / 5) * i - Math.PI / 2 + rot, rr = i % 2 ? r * 0.38 : r;
    return `${(cx + rr * Math.cos(a)).toFixed(2)},${(cy + rr * Math.sin(a)).toFixed(2)}`;
  }).join(" ");
}
const FLAG_SVG = {
  US: `<rect width="20" height="14" fill="#fff"/>${[0, 2, 4, 6, 8, 10, 12].map((i) => `<rect y="${(i * 14 / 13).toFixed(2)}" width="20" height="${(14 / 13).toFixed(2)}" fill="#b22234"/>`).join("")}<rect width="9" height="7.54" fill="#3c3b6e"/>`,
  JP: `<rect width="20" height="14" fill="#fff"/><circle cx="10" cy="7" r="4.2" fill="#bc002d"/>`,
  CN: `<rect width="20" height="14" fill="#de2910"/><polygon points="${starPts(4, 3.6, 2.4)}" fill="#ffde00"/>${[[7.4, 1.4], [8.6, 2.8], [8.6, 4.6], [7.4, 6]].map(([x, y]) => `<polygon points="${starPts(x, y, 0.8, 0.6)}" fill="#ffde00"/>`).join("")}`,
};
const flag = (c) => FLAG_SVG[c] ? `<svg class="flag" viewBox="0 0 20 14" role="img" aria-label="${esc(COVERAGE_COUNTRY[c] || c)}"><title>${esc(COVERAGE_COUNTRY[c] || c)}</title>${FLAG_SVG[c]}</svg>` : esc(c);
const COVERAGE_SCOPE = { trial: "Исследования", decision: "Регистрация" };

function coverageLabel(row) {
  if (row.status === "checked" && row.events === 0) return "После проверки — 0 событий";
  return COVERAGE_STATUS[row.status] || "Статус неизвестен";
}

// Реестры без открытого API или с запретом выгрузки: их проверяют вручную по прямым ссылкам.
const MANUAL_REGISTRIES = {
  "jRCT / JPRN": { why: "Условия сайтов запрещают автоматическую выгрузку", links: [["jRCT", "https://jrct.mhlw.go.jp/"], ["JPRN (UMIN-CTR)", "https://center6.umin.ac.jp/cgi-open-bin/ctr_e/index.cgi"]] },
  "PMDA / MHLW": { why: "Открытого API нет, решения публикуются списками", links: [["Одобренные препараты PMDA", "https://www.pmda.go.jp/english/review-services/reviews/approved-information/drugs/0002.html"], ["Отчёты экспертизы PMDA", "https://www.pmda.go.jp/english/review-services/reviews/approved-information/drugs/0001.html"]] },
  "CDE / ChiCTR": { why: "Открытого API нет, поиск закрыт проверкой на робота", links: [["ChiCTR", "https://www.chictr.org.cn/"], ["Поиск ВОЗ по реестрам", "https://trialsearch.who.int/"], ["CDE", "https://www.cde.org.cn/"]] },
  "NMPA": { why: "Открытого API нет", links: [["NMPA", "https://english.nmpa.gov.cn/"]] },
};
const RF_MANUAL = [["ГРЛС", "https://grls.minzdrav.gov.ru/GRLS.aspx", "регистрация в России, поиск закрыт капчей"],
  ["Реестр разрешённых КИ", "https://grls.minzdrav.gov.ru/CIPermitionReg.aspx", "исследования в России"],
  ["Предельные цены ЖНВЛП", "https://grls.minzdrav.gov.ru/PriceLims.aspx", "цены в России"],
  ["Рубрикатор клинических рекомендаций", "https://cr.minzdrav.gov.ru/", "стандарт лечения в России"]];
function eulerSets(sets) {
  const max = sets[0][0] || 1, H = 230, R = 112, cx = 116;
  const radius = sets.map(([v], i) => Math.max(i === sets.length - 1 ? 20 : 30, R * Math.sqrt((v || 0) / max)));
  // круги касаются друг друга снизу, подписи стоят в верхней полосе каждого кольца
  const circles = sets.map(([v, label, why], i) => {
    const r0 = radius[i], cy = H - 4 - r0, inner = radius[i + 1];
    const ty = i === sets.length - 1 ? cy + 6 : cy - r0 + Math.min(24, ((2 * r0 - 2 * (inner || 0)) / 2) + 6);
    return `<g class="eu eu${i}" data-tip="${esc(`${nf(v)} ${label}. ${why}.`)}" tabindex="0">
      <circle cx="${cx}" cy="${cy}" r="${r0}"/><text x="${cx}" y="${ty}" text-anchor="middle">${nf(v)}</text></g>`;
  }).join("");
  return `<div class="euler"><svg viewBox="0 0 232 ${H}" role="img" aria-label="Вложенные множества веществ">${circles}</svg>
    <ul class="eu-legend">${sets.map(([v, label, why], i) => `<li class="eu${i}"><span class="sw"></span><b>${nf(v)}</b> ${esc(label)}<p class="small muted">${esc(why)}</p></li>`).join("")}</ul></div>`;
}
function dataFlow(r) {
  const src = r.sources || {}, n = r.counts || {}, enr = src.enrichment || {};
  const inputs = [
    ["ClinicalTrials.gov", src.ctgov?.records, "записей исследований в США, Японии и Китае", "https://clinicaltrials.gov/"],
    ["FDA", src.openfda?.events, "решений о регистрации", "https://open.fda.gov/apis/drug/drugsfda/"],
    ...(src.manual?.events ? [["Ручная проверка", src.manual.events, "событий из реестров Японии и Китая", null]] : []),
  ];
  // Два разных счёта: события (что произошло) и вещества (кого это касается). Вещества вложены
  // друг в друга, как круги Эйлера: всё распознанное ⊃ с признаками новизны ⊃ прошли правила ⊃ выпуск.
  const sets = [
    [n.candidates, "веществ упомянуто в событиях", "одно событие может касаться нескольких веществ, например в комбинации"],
    [n.novel_signal, "похожи на новые лекарства", "есть код разработки или международное название лекарства, а не описание процедуры"],
    [n.novel_candidates, "новых кандидатов", "не были одобрены в США до этого периода"],
    [(r.release || []).length, "в выпуске", "лучшие по приоритету разбора, с известным показанием и фазой"],
  ];
  const extra = [
    ["ChEMBL", enr.chembl_found], ["Europe PMC", enr.with_publications], ["Orange Book", enr.with_us_patents],
    ["Роспатент", typeof enr.rospatent === "object" && enr.rospatent ? enr.rospatent.with_ru_ea ?? enr.rospatent.checked : null],
    ["Open Targets", enr.extra?.opentargets], ["PubChem", enr.extra?.pubchem], ["EMA", enr.extra?.ema], ["инструкции FDA", enr.extra?.fda_label],
  ].filter(([, v]) => typeof v === "number");
  return `<div class="flow">
    <div class="flow-in">${inputs.map(([name, v, what, url]) => `<div class="flow-src">${url ? `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(name)} ↗</a>` : `<b>${esc(name)}</b>`}<span class="flow-n" data-count="${v ?? ""}">${nf(v)}</span><span class="small muted">${esc(what)}</span></div>`).join("")}</div>
    <span class="flow-arrow" aria-hidden="true"></span>
    <div class="flow-step"><span class="flow-n" data-count="${n.events ?? ""}">${nf(n.events)}</span><b>${plural(n.events, ["событие", "события", "событий"])}</b><span class="small muted">регистрации, старты набора, результаты, остановки и одобрения за период, без повторов</span></div>
    <span class="flow-arrow" aria-hidden="true"></span>
    ${eulerSets(sets)}
  </div>
  <p class="flow-sum small">Из ${nf(n.candidates)} веществ, о которых в периоде были события, ${nf(n.novel_candidates)} оказались новыми кандидатами. В выпуск попали ${nf((r.release || []).length)} с самым высоким приоритетом разбора.</p>
  ${extra.length ? `<p class="flow-extra small"><b>Досье дополнены</b> ${extra.map(([k, v]) => `${esc(k)} <span class="muted">${nf(v)}</span>`).join(", ")}</p>` : ""}`;
}
function renderCoverage(r, open) {
  const all = r.coverage || [];
  const manual = all.filter((x) => x.status === "not_checked");
  const failed = all.some((x) => ["error", "partial"].includes(x.status));
  return `<details id="release-coverage" class="fold" ${open ? "open" : ""}>
    <summary><span>Как собраны данные</span><span class="coverage-status">${failed ? "есть сбои загрузки" : `${nf(r.counts?.events)} событий за период`}</span></summary>
    <div class="fold-body">
      ${dataFlow(r)}
      ${r.derived_from ? `<p class="small muted">Пересчёт версии <a href="${withSnap("#/release", r.derived_from)}">${esc(snapName(r.derived_from))}</a></p>` : ""}
      ${manual.length ? `<h3 class="sub">Проверить вручную</h3>
      <p class="small muted">Эти реестры радар не читает сам. Исследования Японии и Китая он всё равно видит через ClinicalTrials.gov, если спонсор их там зарегистрировал.</p>
      <ul class="manual-src">${manual.map((row) => { const m = MANUAL_REGISTRIES[row.source] || { why: "", links: [] }; return `<li><b>${flag(row.country)} ${esc(COVERAGE_COUNTRY[row.country])}, ${esc(COVERAGE_SCOPE[row.scope].toLowerCase())}</b><span class="small muted">${esc(m.why)}</span><span>${m.links.map(([t, u]) => `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(t)} ↗</a>`).join(" ")}</span></li>`; }).join("")}
        <li><b>Россия</b><span class="small muted">Сверяется по каждому кандидату в досье</span><span>${RF_MANUAL.map(([t, u, why]) => `<a href="${esc(u)}" target="_blank" rel="noopener" title="${esc(why)}">${esc(t)} ↗</a>`).join(" ")}</span></li></ul>` : ""}
    </div>
  </details>`;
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

- Период: ${humanPeriod(r.period.from, r.period.to)}
- Версия: ${snapName(r.id)}

${items || "Нет кандидатов, прошедших правила.\n"}
## Как собраны данные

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
  bindSheets(view);
  clickRows(view);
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

// Рейтинг в строке выпуска: приоритет разбора, диапазон возможной оценки и точность.
function releaseScore(c) {
  const q = c.queue;
  if (!q || q.s_min === null || q.s_min === undefined) return `<div class="rc-score"><span class="small muted">Оценки пока нет</span></div>`;
  const tip = "Точность показывает, насколько данные сузили диапазон возможной оценки. Чем больше проверенных данных, тем она выше.";
  return `<div class="rc-score">${scoreBadge(q, c.priority, "m-score rc-num")}
    <div class="rc-score-side"><span class="small muted">приоритет из 100</span>${intervalBar(q)}
      <span class="small muted">возможно ${nf(q.s_min, 0)}–${nf(q.s_max, 0)}, <span data-tip="${esc(tip)}">точность ${nf(q.informative_pct, 0)}%</span></span></div></div>`;
}
function candidateCard(c, snap) {
  const ev = c.event;
  const limit = c.route_limits?.[0];
  const query = new URLSearchParams({ back: releaseHref({ item: c.id }, snap) });
  const href = dossierHref(c.id, snap) + "&" + query;
  return `<article class="candidate-release-row" data-candidate="${esc(c.id)}" data-href="${esc(href)}" aria-label="${esc(c.name)}">
    <div class="rc-name"><h3>${starBtn(c.id, c.name)}${esc(c.name)}<span class="flags-inline">${(c.countries || []).map(flag).join("")}</span></h3>
      <p class="small muted">${esc(c.conditions?.[0] || "")}${c.max_phase ? ", " + esc(phaseShort(c.max_phase)) : ""}</p>
      <a class="rc-open" href="${esc(href)}">Открыть досье<span class="sr-only"> ${esc(c.name)}</span> →</a></div>
    ${releaseScore(c)}
    <div><b>${ev ? esc(eventLabel(ev)) : "Решающее событие не выделено"}</b>
      ${ev ? `<p class="small muted">${esc(eventDateLabel(ev))}</p>${sourceDisclosure(ev)}` : ""}</div>
    <div>${actionBadge(c.action)}<p class="small muted">${esc(decisionLabel(c))}</p></div>
    <div><span class="small muted">Следующий шаг</span><p>${esc(c.next_action || "Не указан")}</p>
      ${limit ? `<p class="small release-risk">Маршрут «${esc(limit.route)}» закрыт, ${esc(limit.reason)}</p>` : ""}</div>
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
// Молекулы с высоким потолком и большим пробелом в данных: подтверждено мало, может быть много.
function potentialBlock(pot) {
  const back = withSnap("#/candidates");
  return `<section class="potential card" aria-label="Высокий потенциал, мало данных">
    <div class="section-title"><h2>Высокий потенциал, мало данных</h2>${hint("Эти молекулы могут оказаться в начале списка, когда пробелы закроются. Нижнее число уже подтверждено, верхнее показывает потолок. Открыть досье, чтобы увидеть, каких данных не хватает.")}</div>
    <p class="small muted">Всего ${nf(pot.total)}. Потолок 80 и выше, в выпуск они пока не попали. Их стоит дособрать первыми.</p>
    <div class="pot-list">${pot.items.map((c) => `<a class="pot" href="${esc(dossierHref(c.id) + "&" + new URLSearchParams({ back }))}">
      <b>${esc(c.name)}</b><span class="flags-inline">${c.countries.map(flag).join("")}</span>
      <span class="pot-range"><span class="pot-lo">${nf(c.queue.s_min, 0)}</span><span class="pot-bar"><i style="left:${c.queue.s_min}%;width:${c.queue.s_max - c.queue.s_min}%"></i></span><span class="pot-hi">до ${nf(c.queue.s_max, 0)}</span></span></a>`).join("")}</div>
  </section>`;
}
function statStrip(r, shown) {
  const n = r.counts || {}, src = r.sources || {};
  const items = [[src.ctgov?.records, "записей реестров"], [n.events, "событий"], [n.candidates, "молекул разобрано"], [n.novel_candidates, "новых кандидатов"]];
  return `<div class="stat-strip" aria-label="Что просмотрел радар">${items.map(([v, t], i) => `${i ? '<span class="ss-arrow" aria-hidden="true">→</span>' : ""}<div><b data-count="${v ?? ""}">${nf(v)}</b><span>${t}</span></div>`).join("")}
    <p class="small muted">${humanPeriod(r.period.from, r.period.to)}. По фильтрам ниже найдено ${nf(shown)}.</p></div>`;
}
function mobileList(items, back) {
  if (!items.length) return "";
  return `<ul class="m-list m-only">${items.map((c) => `<li class="m-li">${starBtn(c.id, c.name)}<a class="m-row" href="${esc(dossierHref(c.id) + "&" + new URLSearchParams({ back }))}" data-sheet="${esc(c.id)}" data-back="${esc(back)}">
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
    <td><span class="name-star">${starBtn(c.id, c.name)}<a href="${esc(href)}"><b>${esc(c.name)}</b></a></span><span class="flags-inline">${c.countries.map(flag).join("")}</span></td>
    <td class="prio-cell">${scoreBadge(c.queue, c.priority, "prio")}<span class="prio-hi">до ${nf(c.queue?.s_max, 0)}</span></td><td>${esc(phaseShort(c.max_phase))}</td>
    <td class="catalog-event">${c.event ? `<b>${esc(eventLabel(c.event))}</b><p class="small muted">${esc(eventDateLabel(c.event))}</p>${sourceDisclosure(c.event)}` : "—"}</td>
    <td><div class="badges">${actionBadge(c.action)}${decisionBadge(c)}</div></td><td class="range-cell">${intervalBar(c.queue, true)}</td></tr>`;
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
    ${beforeMethod !== afterMethod ? `<p class="note small"><b>Версии посчитаны разными редакциями расчёта.</b> Часть изменений может объясняться этим.</p>` : ""}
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
  const [data, rel, pot] = await Promise.all([api(`/snapshots/${state.snap}/candidates?limit=${limit}&${qs.toString()}`), release().catch(() => null),
    api(`/snapshots/${state.snap}/candidates?sort=potential&limit=8`).catch(() => null)]);
  const link = (k, v) => { const p = new URLSearchParams(q); p.delete("pages"); if (p.get(k) === v || !v) p.delete(k); else p.set(k, v); return withSnap("#/candidates?" + p.toString()); };
  const seg = (k, vals, labels) => `<div class="seg">${vals.map((v, i) => `<a href="${link(k, v)}" class="${q.get(k) === v ? "on" : ""}" data-tip="${esc(ROUTE_TIP[v] || "")}">${esc(labels ? labels[i] : v)}</a>`).join("")}</div>`;
  view.innerHTML = `
    <div class="page-head"><h1>Кандидаты</h1></div>
    ${rel ? statStrip(rel, data.total) : ""}
    ${pot?.items?.length ? potentialBlock(pot) : ""}
    <div class="toolbar">
      <form id="cf" class="search"><input name="q" type="search" value="${esc(q.get("q") || "")}" placeholder="Поиск: код, МНН, спонсор" aria-label="Поиск"></form>
      ${seg("action", ROUTES, ROUTES.map(routeName))}
      <div class="seg flags">${["US", "JP", "CN"].map((c) => `<a href="${link("country", c)}" class="${q.get("country") === c ? "on" : ""}" data-tip="${esc(COVERAGE_COUNTRY[c])}">${flag(c)}</a>`).join("")}</div>
      ${q.get("country") ? `<a class="btn-link reset" href="${link("country", "")}">Сбросить страну</a>` : ""}
    </div>
    ${mobileList(data.items, withSnap("#/candidates?" + q.toString()))}
    <div class="table-wrap d-only"><table class="cand-table"><thead><tr><th>Молекула</th><th>Приоритет разбора</th><th>Фаза</th><th>Событие</th><th>Совет</th><th style="width:24%">Диапазон оценки от 0 до 100</th></tr></thead><tbody>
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
const STOP_RU = { safety: "вред назван прямо", safety_unclear: "безопасность без названного вреда", efficacy: "недостаточная эффективность", positive: "цель достигнута", business: "деловая причина", enrollment: "набор", interim: "анализ без итога", sponsor_decision: "решение спонсора без мотива", completed: "этап завершён по плану", regulatory: "решение регулятора", supply: "нет препарата", organizational: "организационная причина", temporary: "временная приостановка", other: "другая", unknown: "не указана" };
async function viewEvents(params) {
  const q = new URLSearchParams(params); q.delete("snap");
  const limit = PAGE * (Number(q.get("pages")) || 1);
  const qs = new URLSearchParams(q); qs.delete("pages"); qs.delete("back");
  const [data, rel] = await Promise.all([api(`/snapshots/${state.snap}/events?limit=${limit}&${qs.toString()}`), release().catch(() => null)]);
  const link = (k, v) => { const p = new URLSearchParams(q); p.delete("pages"); if (p.get(k) === v || !v) p.delete(k); else p.set(k, v); return withSnap("#/events?" + p.toString()); };
  const filtered = ["q", "type", "country"].some((k) => q.get(k));
  view.innerHTML = `
    <div class="page-head"><h1>События</h1></div>
    <p class="lead-stat"><b data-count="${rel?.counts?.events ?? data.total}">${nf(rel?.counts?.events ?? data.total)}</b> ${plural(rel?.counts?.events ?? data.total, ["событие", "события", "событий"])} из реестров просмотрено за ${rel ? humanPeriod(rel.period.from, rel.period.to) : "период"}${filtered ? `. По фильтрам найдено ${nf(data.total)}` : ""}</p>
    ${params.back?.startsWith("#/release?") ? `<p class="small"><a href="${esc(params.back)}">← К охвату выпуска</a></p>` : ""}
    ${params.scope ? `<p class="small muted">${esc(COVERAGE_SCOPE[params.scope])}${params.source ? `, ${esc(params.source.replaceAll("manual:", ""))}` : ""}</p>` : ""}
    <div class="toolbar one-row">
      <form id="ef" class="search"><input name="q" type="search" value="${esc(q.get("q") || "")}" placeholder="Препарат или название" aria-label="Поиск"></form>
      <div class="seg">${Object.keys(TYPE_SHORT).filter((k) => k in data.types).map((k) => `<a href="${link("type", k)}" class="${q.get("type") === k ? "on" : ""}">${esc(TYPE_SHORT[k])}</a>`).join("")}</div>
      <div class="seg flags">${["US", "JP", "CN"].map((c) => `<a href="${link("country", c)}" class="${q.get("country") === c ? "on" : ""}" data-tip="${esc(COVERAGE_COUNTRY[c])}">${flag(c)}</a>`).join("")}</div>
      ${q.get("country") ? `<a class="btn-link reset" href="${link("country", "")}">Сбросить страну</a>` : ""}
    </div>
    <div class="table-wrap"><table class="events-table stack"><thead><tr><th>Дата</th><th>Событие и вещества</th><th>Тип</th><th>Страна</th></tr></thead><tbody>
    ${data.items.map((e) => `<tr>
      <td class="dates small" data-tip="${esc(`Сообщение в реестре ${shortDate(e.source.published_at) || "без даты"}, загрузка ${shortDate(e.source.fetched_at) || "без даты"}`)}">${shortDate(e.event_date) || "без даты"}</td>
      <td><a href="${esc(e.source.url)}" target="_blank" rel="noopener" title="${esc(e.source.record_id)}">${esc(e.title)}</a>
        <div class="pill-row mt-s">${(e.candidate_ids || []).map((id) => `<a class="chip" href="${dossierHref(id)}">${esc(id)}</a>`).join("")}</div>
        ${e.details && e.details.why_stopped ? `<p class="small muted">Причина дословно: «${esc(e.details.why_stopped)}»</p>` : ""}</td>
      <td data-label="Тип"><span class="chip">${esc(TYPE_SHORT[e.type] || e.type)}</span>${e.stop_reason ? `<br><span class="small">${esc(STOP_RU[e.stop_reason] || e.stop_reason)}</span>` : ""}</td>
      <td class="flags-cell" data-label="Страна">${e.countries.map(flag).join("")}</td></tr>`).join("") || '<tr><td colspan="4">По этим фильтрам событий нет.</td></tr>'}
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
function russianAlternatives(comp, controls, ctx = {}) {
  const scope = controls.concat((comp?.trials || []).map((t) => `${t.experimental} ${t.control}`)).join(" ").toLowerCase();
  const rows = (comp?.registration_rf || []).filter((r) => scope.includes(r.inn.toLowerCase()));
  const rf = ctx.comparator_rf ? `<div class="protocol-ctrl"><b>Лечение в России сейчас</b><br><span class="small">${esc(ctx.comparator_rf)}</span>${ctx.comparator_source ? `<br><span class="small muted">${esc(ctx.comparator_source)}</span>` : ""}</div>` : "";
  if (!rows.length) return rf || `<p class="small">Какие препараты этой линии зарегистрированы и реально доступны пациентам в России? Проверьте ГРЛС, рекомендации и закупки.</p>`;
  return rf + fold("Российская практика", `<p class="small">${esc(comp.rf_standard)}</p>${rows.map((r) => `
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
    + russianAlternatives(comp, controlNames, ctx));
}
function stageSummary(mol, program) {
  const registry = program ? `<p class="small"><b>Стадия в протоколе</b> ${esc(phaseShort(program.phase))}, ${dossierSource(program.url, "ClinicalTrials.gov ↗")}, запись ${esc(shortDate(program.published_at) || "без даты")}</p>` : "";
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
// Готовность к сделке: семь пунктов, по каждому статус и источник.
const READY = { ok: ["готово", "r-ok"], risk: ["проверить", "r-risk"], stop: ["закрыто", "r-stop"], unknown: ["нет данных", "r-unk"] };
function dealReadiness(r) {
  if (!r) return "";
  const head = r.verdict === "stop" ? "Есть закрывающий фактор" : r.verdict === "ok" ? "Препятствий не видно" : "Нужны проверки";
  return fold("Готовность к сделке", `<div class="ready-head"><b>${r.ready} из ${r.total}</b><span class="muted">${esc(head)}</span>
      <div class="ready-bar" role="img" aria-label="${esc(`Готово ${r.ready} из ${r.total}`)}">${r.items.map((i) => `<i class="${READY[i.status][1]}" data-tip="${esc(i.label + ": " + READY[i.status][0])}"></i>`).join("")}</div></div>
    <ul class="ready-list">${r.items.map((i) => `<li class="${READY[i.status][1]}"><span class="ready-st">${READY[i.status][0]}</span><b>${esc(i.label)}</b>
      <p class="small">${esc(i.text)}${i.url ? ` ${dossierSource(i.url, "Источник")}` : ""}</p></li>`).join("")}</ul>`, true, count(`${r.ready}/${r.total}`));
}
// Активность конкурентов: те же мишень или заболевание, важные события в срезе, аналоги в мире.
function competitorBlock(k) {
  if (!k) return "";
  const back = "&" + new URLSearchParams({ back: location.hash });
  const ev = k.items.map((x) => `<li><span class="al-date">${esc(shortDate(x.date))}</span><div><a href="${esc(dossierHref(x.id) + back)}"><b>${esc(x.name)}</b></a>
    <span class="small">${esc(x.event)}${x.phase ? ", " + esc(phaseShort(x.phase)) : ""}</span>
    <p class="small muted">${esc(x.why)}. ${dossierSource(x.url, "Запись")}</p></div></li>`).join("");
  const w = k.world;
  const world = w ? `<p class="small"><b>В мире с той же мишенью</b> ${nf(w.n_total)}, из них на поздней стадии ${nf(w.n_late)}, одобрено ${nf(w.n_approved)}${(w.top || []).length ? `: ${esc(w.top.map((x) => x.name.toLowerCase()).join(", "))}` : ""}. ${dossierSource(w.url, "ChEMBL")}</p>` : "";
  const names = k.names.length ? `<p class="small"><b>Конкуренты в радаре</b> ${k.names.map((x) => `<a href="${esc(dossierHref(x.id) + back)}" data-tip="${esc(x.why)}">${esc(x.name)}</a>`).join(", ")}${k.peers > k.names.length ? ` и ещё ${k.peers - k.names.length}` : ""}</p>` : `<p class="small muted">В срезе нет молекул с той же мишенью или тем же заболеванием.</p>`;
  return fold("Активность конкурентов", `${names}${world}
    ${ev ? `<h3>Важные события конкурентов</h3><ul class="alerts">${ev}</ul>` : `<p class="small muted">Важных событий у конкурентов в этом срезе нет.</p>`}
    <p class="small muted">Подпишитесь на молекулу, и новые события конкурентов будут приходить оповещениями.</p>`, !!k.items.length, count(k.total));
}
// Проверка по России: записи с источниками по каждому вопросу, ГРЛС и вывод проверки.
const RU_FIELD = [["cohort", "Когорта"], ["alternative", "Лечение в России"], ["registration", "Регистрация"], ["price", "Цена"], ["demand", "Число пациентов"], ["access", "Доступ и финансирование"], ["patent", "Патенты"]];
const RU_KIND = { estimate: "оценка", assumption: "допущение" };
function ruCheckBlock(r) {
  if (!r) return "";
  const item = (x) => `<li><p class="small">${x.kind && RU_KIND[x.kind] ? `<span class="ru-kind">${RU_KIND[x.kind]}</span> ` : ""}${esc(x.text)}</p>
    <p class="small muted">${dossierSource(x.url, x.id || "Источник")}${x.locator ? `, ${esc(x.locator)}` : ""}${x.date ? `, документ от ${esc(shortDate(x.date))}` : ""}${x.checked_at ? `, проверено ${esc(shortDate(x.checked_at))}` : ""}</p></li>`;
  const known = new Set(RU_FIELD.map(([k]) => k));
  const groups = RU_FIELD.concat([...new Set(r.evidence.map((x) => x.field).filter((f) => !known.has(f)))].map((f) => [f, f]))
    .map(([k, label]) => [label, r.evidence.filter((x) => x.field === k)]).filter(([, xs]) => xs.length);
  const review = r.review ? `<p class="protocol-ctrl"><b>Вывод проверки</b><br>${esc(r.review.text)} <span class="small muted">${dossierSource(r.review.url, r.review.id || "Источник")}${r.review.date ? `, ${esc(shortDate(r.review.date))}` : ""}</span></p>` : "";
  const g = r.grls;
  const grls = g ? `<div class="story-row"><span>ГРЛС</span><p class="small">${esc(g.summary || (g.registered ? "Зарегистрирован" : "Записей не найдено"))} ${dossierSource(g.url, "Открыть поиск в ГРЛС")}, проверено ${esc(shortDate(g.checked))}</p></div>` : "";
  return fold("Проверка по России", `${review}${grls}
    ${groups.map(([label, xs]) => `<h3>${esc(label)}</h3><ul class="ev ru-ev">${xs.map(item).join("")}</ul>`).join("")}
    <p class="small muted">Проверено ${esc(shortDate(r.verified_on) || "без даты")}. Эти сведения закреплены за молекулой и сохраняются при ежедневном обновлении.</p>`, true, count(r.evidence.length));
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
    <div class="dossier-head"><div><h1>${starBtn(c.id, c.name)}${esc(c.name)}</h1>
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
        ${dec.rf_review ? `<div class="story-row"><span>Проверка по России</span><p>${esc(dec.rf_review.text)} ${dossierSource(dec.rf_review.url, dec.rf_review.id || "Источник")}</p></div>` : ""}
        ${dec.team_route_blocked ? `<div class="story-row stop"><span>Решение аналитика не применено</span><p>Маршрут «${esc(dec.team_route_blocked.route)}» закрыт: ${esc(dec.team_route_blocked.reason)}.</p></div>` : ""}
    </div>
    <nav class="onpage small" aria-label="Разделы досье"><a data-dossier-jump href="#d-card">Карточка</a>${d.ru_check ? `<a data-dossier-jump href="#d-ru">Россия</a>` : ""}<a data-dossier-jump href="#d-evidence">Доказательства</a><a data-dossier-jump href="#d-comp">С кем сравниваем</a><a data-dossier-jump href="#d-deal">Готовность к сделке</a><a data-dossier-jump href="#d-rivals">Конкуренты</a><a data-dossier-jump href="#d-rights">Права и путь реализации</a><a data-dossier-jump href="#d-calc">Расчёт РФ</a><a data-dossier-jump href="#d-gaps">Что уточнить</a></nav>
    <div class="dossier-stages">${stageSummary(d.molecule, s.drug_and_regimen.program_stage)}</div>
    ${drugCard(d.card, c.id)}
    <div class="folds">
      <div id="d-ru">${ruCheckBlock(d.ru_check)}</div>
      <div id="d-evidence">${fold("Доказательства", `
    ${cf ? `<div class="card conflict"><div class="story-head">Источники расходятся <span class="badge st st-check">Требует проверки</span></div>
      <div class="grid g2">${cf.registry.map((r) => `<div><b>Реестр ${esc(r.nct)}</b><p class="small">«${esc(r.quote || "причина не указана")}»</p><a class="small" href="${esc(r.url)}" target="_blank" rel="noopener">Открыть запись ↗</a></div>`).join("")}
        ${cf.external.map((x) => `<div><b>${esc(x.source)}, ${esc(shortDate(x.date))}</b><p class="small">${esc(x.summary)}</p><a class="small" href="${esc(x.url)}" target="_blank" rel="noopener">Открыть сообщение ↗</a></div>`).join("")}</div>
      <p class="small"><b>Действие</b> ${esc(cf.action)} Остановка исследования доступность прав не подтверждает.</p></div>` : ""}
    <p class="small"><a href="#/reference?guide=1">Как читать выживаемость, ответ опухоли и ПСА →</a></p>
    ${readoutCard(s.clinical_readout)}${evidence ? `<ul class="ev">${evidence}</ul>` : `<p class="small">В срезе нет подтверждённых записей. Где опубликованы результаты для целевой когорты?</p>`}`, !!cf, count(s.clinical_evidence.length))}</div>
      <div id="d-comp">${comparatorBlock(s, c, ctx)}</div>
      <div id="d-deal">${dealReadiness(d.deal_readiness)}</div>
      <div id="d-rivals">${competitorBlock(d.competitors)}</div>
      <div id="d-rights">${rightsBlock(s, ctx, d.deal_profile, calcHref, limits.find((x) => x.route === "лицензирование"), d.technology)}</div>
      <div id="d-calc">${fold("Потребность и расчёт РФ", demandHtml)}</div>
      <div id="d-gaps">${fold("Что нужно уточнить", gapRows ? `<div class="table-wrap"><table class="stack"><thead><tr><th>Вид пропуска</th><th>Что и какой вопрос</th><th>Кому</th><th>От ответа зависит</th></tr></thead><tbody>${gapRows}</tbody></table></div>` : `<p class="small">В срезе не отмечены открытые вопросы.</p>`, false, count((d.gap_items || []).length))}</div>
      ${fold("Когорта", `<p>${esc(s.cohort || "Не описана: это пробел, см. «Что нужно уточнить».")}</p>${ctx.cohort_source ? `<p class="muted small">${esc(ctx.cohort_source)}</p>` : ""}`)}
      ${fold("Препарат и схема", `<div class="table-wrap"><table><thead><tr><th>Исследование</th><th>Фаза</th><th>Статус</th><th class="num">N</th><th>Роль вещества</th><th>Название</th></tr></thead><tbody>${trials || "<tr><td class='muted'>Нет</td></tr>"}</tbody></table></div>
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
    </div><details class="tech small"><summary>Как собраны данные</summary><p class="muted">Реестры прочитаны за ${humanPeriod(d.snapshot.period.from, d.snapshot.period.to)}. Сведения о России добавлены вручную по документам, ссылки на них стоят в разделах досье.</p></details>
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
    const btn = e.currentTarget, label = btn.textContent;
    try {
      await navigator.clipboard.writeText(url.href);
      btn.classList.add("copied");
      btn.innerHTML = '<svg class="ico-check" viewBox="0 0 16 16" aria-hidden="true"><path d="M3 8.5l3 3 7-7"/></svg>Скопировано';
      if (canAnimate()) btn.animate([{ transform: "scale(.96)" }, { transform: "none" }], { duration: 220, easing: EASE });
      setTimeout(() => { btn.classList.remove("copied"); btn.textContent = label; }, 2000);
    } catch { btn.textContent = url.href; }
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
    <p class="small muted">${esc(ctx.name)}, ${esc(snapName(ctx.snapshot))}</p>
    <label>Раздел<select name="section"><option>Решение</option><option>Доказательства</option><option>Препарат и схема</option><option>С кем сравниваем</option><option>Расчёт РФ</option><option>Другое</option></select></label>
    <label>Тип<select name="kind"><option value="interpretation">Интерпретация</option><option value="role">Роль вещества</option><option value="merge">Объединение записей</option><option value="other">Другое</option></select></label>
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
// Карточка препарата в формате заказчика: 17 пунктов, у каждого основание и источник.
const BASIS_CLS = { "факт": "b-fact", "допущение": "b-assume", "нет данных": "b-missing" };
function drugCard(card, cid) {
  if (!card) return "";
  const row = (r, numbered) => `<tr><th scope="row">${numbered && r.n ? `<span class="cn">${esc(r.n)}</span>` : ""}${esc(r.label)}</th>
    <td class="${r.basis === "нет данных" ? "muted" : ""}">${esc(r.value)}</td>
    <td><span class="basis ${BASIS_CLS[r.basis] || ""}" data-tip="${esc(r.source || "")}">${esc(r.basis)}</span></td></tr>`;
  const missing = card.blocks.flatMap((b) => b.rows).filter((r) => r.basis === "нет данных").length;
  return `<section class="card drug-card" id="d-card" aria-label="Карточка препарата">
    <div class="section-title"><h2>Карточка препарата</h2>
      <a class="btn-link" href="${API}/snapshots/${encodeURIComponent(state.snap)}/candidates/${encodeURIComponent(cid)}/dossier?format=card" download>Скачать карточку (Excel)</a></div>
    <p class="dc-title">${esc(card.title)}</p>
    <table class="dc-table"><tbody>${card.header.map((r) => row(r, false)).join("")}</tbody></table>
    ${card.blocks.map((b) => `<h3>${esc(b.title)}</h3><table class="dc-table"><tbody>${b.rows.map((r) => row(r, true)).join("")}</tbody></table>`).join("")}
    <h3>17. Итоговое заключение</h3><p class="dc-conclusion">${esc(card.conclusion)}</p>
    <p class="small muted">Пунктов без данных: ${missing}. Наведите на метку основания, чтобы увидеть источник.</p>
  </section>`;
}
const CARRIED_RU = { ru: "российские реестры", "ru.price": "реестр цен", "ru.guidelines": "клинические рекомендации", "ru.icd": "коды МКБ",
  rospatent: "Роспатент", publications: "публикации", competitors: "конкуренты по мишени", mechanisms: "механизм", chembl: "ChEMBL", extra: "открытые базы", orange_book: "патенты США", indications: "показания" };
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
  // Российские открытые источники: реестр предельных цен ЖНВЛП и клинические рекомендации
  const ru = m.ru || {};
  if (ru.price) {
    const pr = ru.price;
    const link = `<a href="${esc(pr.url)}" target="_blank" rel="noopener">Реестр цен ↗</a>`;
    rows.push(["Регистрация в России", pr.registered
      ? `Зарегистрирован: ${nf(pr.n_records)} ${plural(pr.n_records, ["запись", "записи", "записей"])} в реестре предельных цен ЖНВЛП, удостоверение ${esc(pr.reg_numbers.slice(0, 2).join(", "))}. Цена упаковки ${pr.price_min_rub === pr.price_max_rub ? rub(pr.price_min_rub) : `от ${rub(pr.price_min_rub)} до ${rub(pr.price_max_rub)}`} без НДС. ${link}`
      : `В реестре предельных цен ЖНВЛП записей по «${esc(pr.query)}» нет: препарат не зарегистрирован в России или не входит в перечень ЖНВЛП. ${link}`]);
  }
  if (ru.icd) {
    rows.push(["Клинические рекомендации России", ru.guidelines?.length
      ? `<ul class="pubs">${ru.guidelines.map((g) => `<li><a href="${esc(g.url)}" target="_blank" rel="noopener">${esc(g.name)}</a> <span class="dates">${esc(shortDate(g.published))}</span></li>`).join("")}</ul><span class="muted small">Найдены по коду МКБ ${esc(ru.icd.join(", "))}.</span>`
      : `По коду МКБ ${esc(ru.icd.join(", "))} действующих рекомендаций Минздрава мы не нашли. Стандарта лечения в России, вероятно, нет.`]);
  }
  if (x.russia) rows.push(["Проверить в России", `<a href="${esc(x.russia.grls)}" target="_blank" rel="noopener">ГРЛС по названию «${esc(x.russia.query)}» ↗</a>, <a href="${esc(x.russia.trials)}" target="_blank" rel="noopener">реестр разрешённых КИ ↗</a>, <a href="${esc(x.russia.prices)}" target="_blank" rel="noopener">предельные цены ↗</a>, <a href="${esc(x.russia.guidelines)}" target="_blank" rel="noopener">клинические рекомендации ↗</a>. <span class="muted small">${esc(x.russia.note)}</span>`]);
  const carried = Object.entries(m.carried || {});
  if (carried.length) {
    const names = [...new Map(carried.map(([k, d]) => [CARRIED_RU[k] || CARRIED_RU[k.split(".")[0]] || k, d])).entries()];
    rows.push(["Из прошлых обновлений", `<span class="small">При последнем обновлении источник не ответил или ничего не нашёл. Показываем найденное раньше: ${names.map(([n, d]) => `${esc(n)} на ${esc(shortDate(d))}`).join(", ")}.</span>`]);
  }
  if (!rows.length) rows.push(["Итог", "В открытых базах мы пока ничего не нашли об этой молекуле."]);
  return fold("Молекула и мировой контекст", rows.map(([k, v]) => `<div class="story-row"><span>${k}</span><div>${v}</div></div>`).join(""));
}
function demandYears(dm) {
  const packs = dm.years.some((y) => y.packs != null);
  const revenue = dm.years.some((y) => y.revenue_rub != null);
  return `<div class="chart-table">${lineChart(dm.years.map((y) => ({ label: String(y.year), value: packs ? y.packs : y.patient_months, y })),
    { label: packs ? "Упаковки по годам" : "Месяцы лечения по годам", width: 620, height: 250, fmt: (v) => nf(v, 0),
      tip: (p) => `${p.label}: ${nf(p.y.new, 1)} начали лечение, ${nf(p.y.patient_months, 1)} пациенто-месяцев, ${nf(p.y.packs, 0)} упаковок` })}
    <div class="table-wrap compact"><table><thead><tr><th>Год</th><th class="num">Начали</th><th class="num">${packs ? "Упаковки" : "Пац.-мес."}</th>${revenue ? '<th class="num">Выручка, млн ₽</th>' : ""}</tr></thead><tbody>
    ${dm.years.map((y) => `<tr><th scope="row">${y.year}</th><td class="num">${nf(y.new, 0)}</td><td class="num">${nf(packs ? y.packs : y.patient_months, 0)}</td>${revenue ? `<td class="num">${nf(y.revenue_rub == null ? null : y.revenue_rub / 1e6, 1)}</td>` : ""}</tr>`).join("")}
  </tbody></table></div></div>${dm.missing.length ? `<p class="note">Не хватает данных: ${esc(dm.missing.join(", "))}</p>` : ""}`;
}

// Линейный график: точка показывает число при наведении, нажатие закрепляет подпись.
// Плавная линия через точки (Catmull-Rom в кривые Безье), без выбросов за точки.
function smoothPath(pts) {
  if (pts.length < 3) return "M" + pts.map((p) => p.join(",")).join(" L");
  let d = `M${pts[0][0]},${pts[0][1]}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[i - 1] || pts[i], p1 = pts[i], p2 = pts[i + 1], p3 = pts[i + 2] || p2;
    const c1 = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
    const c2 = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
    const lo = Math.min(p1[1], p2[1]), hi = Math.max(p1[1], p2[1]);
    c1[1] = Math.min(hi, Math.max(lo, c1[1])); c2[1] = Math.min(hi, Math.max(lo, c2[1]));
    d += ` C${c1[0].toFixed(1)},${c1[1].toFixed(1)} ${c2[0].toFixed(1)},${c2[1].toFixed(1)} ${p2[0].toFixed(1)},${p2[1].toFixed(1)}`;
  }
  return d;
}
function lineChart(points, { unit = "", fmt = (v) => nf(v, 0), label = "", height = 180, width = 640, tip } = {}) {
  const vals = points.map((p) => p.value).filter((v) => v != null);
  if (!vals.length) return `<p class="small muted">Для графика пока нет чисел.</p>`;
  const W = width, H = height, L = 46, Rt = 16, T = 22, B = 26;
  const max = Math.max(...vals) * 1.12 || 1;
  const P = 16;
  const x = (i) => L + P + (points.length === 1 ? (W - L - Rt - P) / 2 : i * (W - L - Rt - P) / (points.length - 1));
  const y = (v) => T + (H - T - B) * (1 - v / max);
  const path = points.map((p, i) => p.value == null ? null : `${x(i).toFixed(1)},${y(p.value).toFixed(1)}`).filter(Boolean);
  const ticks = [0, max / 2, max].map((v) => `<line x1="${L}" x2="${W - Rt}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" class="lc-grid"/><text x="${L - 6}" y="${(y(v) + 4).toFixed(1)}" text-anchor="end" class="lc-ax">${esc(fmt(v))}</text>`).join("");
  const draw = !chartDrawn && canAnimate();
  chartDrawn = true;
  return `<figure class="lchart${draw ? " draw" : ""}" style="--n:${points.length}">${label ? `<figcaption class="small muted">${esc(label)}${unit ? ", " + esc(unit) : ""}</figcaption>` : ""}
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(label)}">${ticks}
      ${(() => { const pts = points.map((p, i) => p.value == null ? null : [Number(x(i).toFixed(1)), Number(y(p.value).toFixed(1))]).filter(Boolean); const d = smoothPath(pts);
        return `<path d="${d} L${pts.at(-1)[0]},${y(0)} L${pts[0][0]},${y(0)} Z" class="lc-area"/><path d="${d}" class="lc-line" pathLength="1"/>`; })()}
      ${points.map((p, i) => `<text x="${x(i).toFixed(1)}" y="${H - 6}" text-anchor="middle" class="lc-ax">${esc(p.label)}</text>${p.value == null ? "" : `
      <g class="lc-pt" style="--i:${i}" tabindex="0" data-tip="${esc(tip ? tip(p) : `${p.label}: ${fmt(p.value)}${unit ? " " + unit : ""}`)}">
        <circle cx="${x(i).toFixed(1)}" cy="${y(p.value).toFixed(1)}" r="12" class="lc-hit"/>
        <circle cx="${x(i).toFixed(1)}" cy="${y(p.value).toFixed(1)}" r="5" class="lc-dot"/>
        <text x="${x(i).toFixed(1)}" y="${(y(p.value) - 12).toFixed(1)}" text-anchor="middle" class="lc-val">${esc(fmt(p.value))}</text></g>`}`).join("")}
    </svg></figure>`;
}
document.addEventListener("click", (e) => { const g = e.target.closest && e.target.closest(".lc-pt"); if (g) g.classList.toggle("pinned"); });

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
let tipTimer = null;
const showTip = (e) => {
  const el = e.target.closest && e.target.closest("[data-tip]");
  clearTimeout(tipTimer);
  if (!el || !el.dataset.tip) { hideTip(); return; }
  // Первая подсказка ждёт 300 мс, чтобы не всплывать при случайном движении мыши.
  // Если подсказка только что была открыта, следующая показывается сразу.
  if (e.type === "mouseover" && tipEl.hidden && performance.now() - tipHiddenAt > 400) {
    tipTimer = setTimeout(() => placeTip(el, true), 300);
    return;
  }
  placeTip(el, false);
};
const placeTip = (el, fresh) => {
  if (!el.isConnected) return;
  const wasHidden = tipEl.hidden && fresh;
  tipEl.textContent = el.dataset.tip; tipEl.hidden = false;
  if (wasHidden && canAnimate()) {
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

function scenarioNotice(model) {
  const trial = /^NCT\d{8}$/.test(model.anchor_trial) ? `<a href="https://clinicaltrials.gov/study/${model.anchor_trial}" target="_blank" rel="noopener">${model.anchor_trial}</a>` : esc(model.anchor_trial);
  const assessment = [esc(model.territory), esc(ruDate(model.assessed_at)), trial].filter(Boolean).join(", ");
  return `<div class="note training"><b>${esc(model.label)}</b>
    ${assessment ? `<p class="small">${assessment}</p>` : ""}
    ${model.summary ? `<p>${esc(model.summary)}</p>` : ""}
    <p class="small">Единица спроса — ${esc(model.unit_label)}.</p>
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
      ${snap ? `<small class="muted">${esc(snapName(snap))}</small>` : ""}
      ${model && cid ? `<a class="small" href="${dossierHref(cid, snap)}">К досье</a>` : ""}
      ${origin ? `<a class="small" href="${makeHref({ cid: origin })}">Вернуться к расчёту исходного кандидата</a>` : ""}
    </div>
    ${training && requestedTraining && probe?.label ? `<div class="note training"><b>${esc(probe.label)}</b>
      ${esc(probe.profile?.rights_note || "")}</div>` : ""}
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

// fx: подписи-формулы под числами {base, cur}; пока данных нет, формула показывает, чего не хватает.
function calcValueRow(label, before, after, digits = 0, fx = null) {
  const delta = before == null || after == null ? null : after - before;
  const f = (t) => t ? `<span class="fx">${esc(t)}</span>` : "";
  return `<tr><th scope="row">${esc(label)}</th><td class="num">${nf(before, digits)}${f(fx?.base)}</td>
    <td class="num"><b>${nf(after, digits)}</b>${f(fx?.cur)}</td><td class="num ${delta > 0 ? "delta-up" : delta < 0 ? "delta-down" : "muted"}">
    ${delta > 0 ? "+" : ""}${nf(delta, digits)}${fx ? f("сценарий минус база") : ""}</td></tr>`;
}

// Окупается ли сделка: вклад после аванса больше нуля. Разница словами вместо чисел.
function paybackRow(base, current) {
  const ok = (d) => d.contribution_after_upfront_mrub > 0;
  const chip = (d) => `<span class="pay ${ok(d) ? "yes" : "no"}">${ok(d) ? "да" : "нет"}</span>`;
  const change = ok(base) === ok(current) ? "не изменилось" : ok(current) ? "стала окупаться" : "перестала окупаться";
  return `<tr class="pay-row"><th scope="row">Сделка окупается</th><td class="num">${chip(base)}</td><td class="num">${chip(current)}</td><td class="num ${ok(base) === ok(current) ? "muted" : ok(current) ? "delta-up" : "delta-down"}">${change}</td></tr>`;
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

function dealDemandParams(demand, params, packPrice = null) {
  return {
    ...demand, ...(packPrice != null && { net_price_per_pack: packPrice }), annual_new_entries: params.annual_new_entries, access_share: params.access_share,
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
  let packPrice = demand?.net_price_per_pack ?? null;
  const changedMemo = new Map();
  const baseDemandFor = (price) => demand ? demandRequest(dealDemandParams(demand, base.params, price)) : Promise.resolve(null);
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
    <div id="lres-verdict" class="mt"></div>
    ${demand ? `<div class="price-bar"><label for="pack-price">Цена упаковки</label><span class="price-input"><input id="pack-price" type="number" min="0" step="100" inputmode="decimal" placeholder="не указана" value="${esc(packPrice ?? "")}"><span>₽</span></span></div>` : ""}
    <div id="lres" aria-busy="true"></div>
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
      const baseDemand = baseDemandFor(packPrice);
      const [bDemand, cDemand] = await Promise.all([
        baseDemand, demand && current !== base ? demandRequest(dealDemandParams(demand, current.params, packPrice)) : baseDemand,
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
      body.querySelector("#lres-verdict").innerHTML = `
        <div class="card verdict ${positive ? "ok" : "bad"}" id="verdict">
          <b class="next">${esc(current.next_step)}</b><span class="small muted">Следующий шаг по сделке в этом сценарии</span>
        </div>`;
      box.innerHTML = `
        <div class="card mt"><h3>Год запуска, база ${base.params.launch_year}, сценарий ${current.params.launch_year}</h3>
          ${calcComparison(rows.join(""))}
          ${demand && packPrice == null ? `<p class="small muted">Чтобы посчитать выручку по упаковкам, укажите цену упаковки над таблицей.</p>` : ""}
        </div>
        <div class="card mt"><h3>Экономика сделки за ${nf(current.params.horizon_years)} ${current.params.horizon_years % 10 === 1 && current.params.horizon_years % 100 !== 11 ? "год" : [2, 3, 4].includes(current.params.horizon_years % 10) && ![12, 13, 14].includes(current.params.horizon_years % 100) ? "года" : "лет"} (${range})</h3>
          ${calcComparison([
            calcValueRow("Дисконтированный вклад после аванса, млн ₽", base.contribution_after_upfront_mrub, current.contribution_after_upfront_mrub, 2),
            calcValueRow("Предельный аванс, млн ₽", base.max_upfront_mrub, current.max_upfront_mrub, 2),
            calcValueRow("Порог окупаемости, новых пациентов в год", base.threshold_flow_ceil, current.threshold_flow_ceil),
            calcValueRow("Безубыточная цена, ₽ за пациенто-месяц", base.breakeven_price_rub, current.breakeven_price_rub),
          ].join("") + `${paybackRow(base, current)}`)}
          ${current.threshold_reason ? `<p class="small muted">Порог не определён: ${current.threshold_reason === "no_volume" ? "нет назначений в горизонте" : "маржа на единицу не положительна"}.</p>` : ""}
        </div>
        <div class="folds">
          ${fold("Потребность по годам", `<div class="chart-table">${lineChart(current.rows.map((row) => ({ label: String(row.year), value: row.units, revenue: row.revenue_mrub })),
            { label: "Месяцы лечения по годам", width: 620, height: 250, fmt: (v) => nf(v, 0), tip: (p) => `${p.label}: ${nf(p.value, 1)} пациенто-месяцев, условная выручка ${nf(p.revenue, 2)} млн ₽` })}
            <div class="table-wrap compact"><table><thead><tr><th>Год</th><th class="num">Пац.-мес.</th><th class="num">Выручка, млн ₽</th></tr></thead><tbody>
            ${current.rows.map((row) => `<tr><th scope="row">${row.year}</th><td class="num">${nf(row.units, 0)}</td><td class="num">${nf(row.revenue_mrub, 1)}</td></tr>`).join("")}</tbody></table></div></div>`, true)}
        </div>`;
      flashChanged(box, changedMemo);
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
  body.querySelector("#pack-price")?.addEventListener("input", (e) => {
    packPrice = e.target.value === "" || Number(e.target.value) < 0 ? null : Number(e.target.value);
    runSoon(start());
  });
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
    <details class="mini-fold"><summary>Помесячно</summary>${monthlyDemand(result, model)}</details>`;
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
  // Цена упаковки, которой нет в базе, это недостающий факт, а не изменение сценария:
  // введённая цена применяется и к базе, чтобы обе колонки считались одинаково.
  const baseCache = new Map();
  const changedMemo = new Map();
  const baseFor = (price) => {
    const key = basis.net_price_per_pack == null && price != null ? String(price) : "";
    if (!baseCache.has(key)) baseCache.set(key, demandRequest(key ? { ...basis, net_price_per_pack: price } : basis));
    return baseCache.get(key);
  };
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
      const base = baseFor(currentInputs.net_price_per_pack ?? null);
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
          ${!model && current.inputs?.net_price_per_pack == null ? `<p class="small muted">Чтобы посчитать выручку по упаковкам, укажите цену физической упаковки в полях выше.</p>` : ""}
        </div>
        ${model?.decision ? `<div class="card mt"><h3>Проверка гипотезы</h3><p>${esc(model.decision)}</p></div>` : ""}
        <div class="folds">${fold("Как рассчитаны потребность и упаковки", demandDetail(current, model))}
          ${fold("Потребность по годам", conditional ? `<div class="chart-table">${lineChart(conditional.current.map((yr) => ({ label: String(yr.year), value: yr.packs, yr })), { label: "Условные упаковки по годам", width: 620, height: 250, fmt: (v) => nf(v, 0), tip: (p) => `${p.label}: ${nf(p.yr.starts, 1)} начали, ${nf(p.value, 1)} условных упаковок, выручка ${rub(p.yr.revenue_rub)}` })}
            <div class="compact">${conditionalDemandYears(conditional.current)}</div></div>` : demandYears(current), true)}
          ${model?.required_evidence?.length ? fold("Что нужно подтвердить", `<ul class="small">${model.required_evidence.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>`) : ""}
        </div>`;
      flashChanged(box, changedMemo);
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
// Каждое направление двигается ползунком от 0 до 4; «нет данных» снимает оценку. Можно загрузить
// оценки любой молекулы среза и посмотреть, что меняет итог. Решений по кандидатам вкладка не меняет.
function stackBar(contribs) {
  // Ширина блока равна весу направления. Внутри блока заливка показывает подтверждённую часть
  // вклада, светлый тон показывает разброс, пустое место показывает, чего не хватает до максимума.
  const segs = Object.values(contribs);
  const score = (v) => v.lo === null ? "нет данных" : `${nf(v.lo, 0)}${v.hi !== v.lo ? "–" + nf(v.hi, 0) : ""} из 4`;
  return `<div class="stack-wrap" role="img" aria-label="Вклад направлений в оценку">
    <div class="stack-score">${segs.map((v) => {
      const known = v.lo !== null;
      const fixed = known ? v.from / v.weight * 100 : 0, range = known ? (v.to - v.from) / v.weight * 100 : 0;
      const tone = known ? "g" + Math.round((v.lo + v.hi) / 2) : "gq";
      const tip = `${v.label}, вес ${nf(v.weight)}. ${known ? `Оценка ${score(v)}, вклад ${nf(v.from, 1)}${v.to !== v.from ? "–" + nf(v.to, 1) : ""} из ${nf(v.weight)}.` : `Данных нет, вклад может быть от 0 до ${nf(v.weight)}.`}${v.why ? " " + v.why : ""}`;
      return `<div class="ss-seg ${tone}" style="flex:${v.weight}" data-tip="${esc(tip)}" tabindex="0"><div class="ss-fix" style="width:${fixed}%"></div><div class="ss-unc" style="width:${range}%"></div></div>`;
    }).join("")}</div>
    <ul class="stack-legend">${segs.map((v) => `<li><span class="sw ${v.lo === null ? "gq" : "g" + Math.round((v.lo + v.hi) / 2)}"></span><b>${esc(v.label)}</b><span>${esc(score(v))}, вес ${nf(v.weight)}</span></li>`).join("")}</ul></div>`;
}
async function viewScale(params = {}) {
  const meth = state.method || (state.method = await api("/methodology"));
  const doms = Object.keys(meth.weights);
  const rel = state.snap ? await release().catch(() => null) : null;
  const top = state.snap ? await api(`/snapshots/${state.snap}/candidates?limit=40`).catch(() => ({ items: [] })) : { items: [] };
  const pickList = [...new Map([...(rel?.release || []), ...Object.values(rel?.watchlist || {}), ...top.items].map((c) => [c.id, c])).values()];
  const profiles = [
    ["Средний", [2, 2, 2, 2, 2, 2]], ["Сильная клиника", [4, 1, 2, 1, 2, 2]], ["Нет экономики", [2, 2, 2, null, 2, 2]],
    ["Нет прав", [4, 4, 4, 4, 0, 4]], ["Максимум", [4, 4, 4, 4, 4, 4]],
  ];
  const val = Object.fromEntries(doms.map((d) => [d, [2, 2]]));
  const why = {};
  view.innerHTML = `
    <div class="page-head"><h1>Шкала 0–100</h1>${hint("Каждое направление мы оцениваем от 0 до 4. Чем больше вес направления, тем сильнее оно влияет на итог. Ноль по клинике, правам или производству останавливает рекомендацию.")}</div>
    <div class="toolbar">
      <label class="mol-pick">Молекула <select id="mol"><option value="">свои значения</option>${pickList.map((c) => `<option value="${esc(c.id)}">${esc(c.name)}, приоритет ${nf(c.priority, 0)}</option>`).join("")}</select></label>
      <span class="small muted">или пример</span><div class="seg" id="prof">${profiles.map((p, i) => `<a data-p="${i}">${esc(p[0])}</a>`).join("")}</div></div>
    <div class="grid g2 scale-grid">
      <div class="card" id="domains-input">${doms.map((d) => `<div class="score-row" data-d="${d}">
        <div class="sr-head"><b>${esc(meth.labels[d])}</b><span class="w">вес ${meth.weights[d]}</span><output class="sr-val"></output>
          <label class="sr-unk"><input type="checkbox"> нет данных</label></div>
        <input type="range" min="0" max="4" step="1" value="2" aria-label="${esc(meth.labels[d])}" list="ticks04">
        <p class="sr-why small muted"></p></div>`).join("")}
        <datalist id="ticks04"><option value="0"></option><option value="1"></option><option value="2"></option><option value="3"></option><option value="4"></option></datalist></div>
      <div id="sres"></div>
    </div>
    <div id="msettings"></div>`;
  modelSettings(view.querySelector("#msettings")).catch(() => {});
  const rows = [...view.querySelectorAll(".score-row")];
  const paint = () => rows.forEach((row) => {
    const d = row.dataset.d, [lo, hi] = val[d];
    const range = row.querySelector("input[type=range]"), unk = row.querySelector(".sr-unk input");
    unk.checked = lo === null; range.disabled = lo === null;
    if (lo !== null) range.value = Math.round((lo + hi) / 2);
    row.querySelector(".sr-val").textContent = lo === null ? "?" : lo === hi ? nf(lo, 0) : `${nf(lo, 0)}–${nf(hi, 0)}`;
    row.querySelector(".sr-val").className = "sr-val score-pill " + (lo === null ? "g-q" : "g" + Math.round((lo + hi) / 2));
    range.style.setProperty("--p", lo === null ? "0%" : `${Math.round((lo + hi) / 2) * 25}%`);
    row.querySelector(".sr-why").textContent = why[d] || "";
  });
  const calc = async () => {
    paint();
    const scores = Object.fromEntries(doms.map((d) => [d, val[d][0] === null ? null : { lo: val[d][0], hi: val[d][1] }]));
    const box = document.getElementById("sres");
    try {
      const r = await api("/scale", { method: "POST", body: { scores, weights: meth.weights } });
      box.innerHTML = `<div class="card"><div class="score-head"><span class="huge">${nf(r.s_min, 0)}${Math.round(r.s_max) !== Math.round(r.s_min) ? "–" + nf(r.s_max, 0) : ""}</span><span class="small muted">из 100</span>${queueBadge(r)}</div>
        ${stackBar(r.contributions)}
        <p class="small muted">Ширина блока равна весу направления, заливка показывает набранную часть. Наведите на блок, чтобы прочитать объяснение.</p>
        ${intervalBar(r, true)}
        <p class="small muted">Заполнено ${nf(r.coverage_pct)}% веса. Это ручной подбор значений, он не меняет решение по кандидату и не означает вероятность успеха.</p>
        ${r.stops.length ? `<p class="err">Стоп маршрута: ${esc(r.stops.join(", "))}</p>` : ""}</div>`;
    } catch (err) { box.innerHTML = errorBox(err); }
  };
  const clearPicks = () => { view.querySelectorAll("#prof a").forEach((x) => x.classList.remove("on")); };
  rows.forEach((row) => {
    const d = row.dataset.d;
    const range = row.querySelector("input[type=range]");
    range.addEventListener("input", () => { const v = Number(range.value); val[d] = [v, v]; clearPicks(); paint(); calcSoon(); });
    row.querySelector(".sr-unk input").addEventListener("change", (e) => { val[d] = e.target.checked ? [null, null] : [2, 2]; clearPicks(); calc(); });
  });
  const calcSoon = debounce(calc, 80);
  view.querySelectorAll("#prof a").forEach((b) => b.addEventListener("click", () => {
    view.querySelectorAll("#prof a").forEach((x) => x.classList.toggle("on", x === b));
    view.querySelector("#mol").value = "";
    Object.keys(why).forEach((k) => delete why[k]);
    profiles[Number(b.dataset.p)][1].forEach((v, i) => { val[doms[i]] = v === null ? [null, null] : [v, v]; });
    calc();
  }));
  const loadMolecule = async (id) => {
    Object.keys(why).forEach((k) => delete why[k]);
    if (!id) { calc(); return; }
    clearPicks();
    const d = await api(`/snapshots/${state.snap}/candidates/${encodeURIComponent(id)}/dossier`);
    const contribs = d.scale?.contributions || {};
    doms.forEach((k) => { const c = contribs[k]; val[k] = c && c.lo !== null ? [c.lo, c.hi] : [null, null]; why[k] = c?.why || ""; });
    calc();
  };
  view.querySelector("#mol").addEventListener("change", (e) => loadMolecule(e.target.value));
  const first = params.cid || pickList[0]?.id;
  if (first) { view.querySelector("#mol").value = first; await loadMolecule(first); } else calc();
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
  const example = state.release?.release?.[0]?.id;
  return `<section class="guide" id="guide" aria-label="Как читать результаты исследований"><h2>Как читать результаты исследований</h2>
    <p class="small">Эти показатели встречаются в досье кандидата, в разделах «Доказательства» и «С кем сравниваем», и в таблице исследований выше. Читайте карточки по порядку: сначала выживаемость, потом ответ опухоли и ПСА, в конце безопасность.${example ? ` <a href="${dossierHref(example)}">Открыть досье для примера →</a>` : ""}</p>
    <div class="guide-grid">
      <article class="card"><h3><span class="gnum">1</span>Сколько времени до события</h3>
        <p class="small">Все показатели выживаемости считают время от начала лечения. Различается событие, на котором отсчёт останавливается. PFS останавливается на первом из двух событий: рост болезни или смерть.</p>
        ${endpointTimeline()}
        <p class="small muted">Медиана 33 месяца значит, что у половины пациентов событие наступило раньше. Это не средний срок жизни. ${link("OS", "Руководство FDA")}</p></article>
      <article class="card"><h3><span class="gnum">2</span>Насколько уменьшилась опухоль</h3>
        <p class="small">Врач измеряет до пяти главных очагов и складывает размеры. Уменьшение сравнивают с началом лечения, рост с самым маленьким размером за время лечения.</p>
        ${recistScale()}
        <p class="small">Доля ответивших (ORR) складывается из полного и частичного ответа. Для иммунотерапии рост подтверждают повторным снимком через 4–8 недель, потому что опухоль может сначала увеличиться. ${link("RECIST 1.1", "RECIST 1.1")} ${link("iRECIST", "iRECIST")}</p></article>
      <article class="card"><h3><span class="gnum">3</span>Как упал ПСА</h3>
        <p class="small">ПСА измеряют анализом крови. Его падение показывает, что лечение действует, но выживаемость оно не заменяет.</p>
        ${psaBars()}
        <p class="small muted">При раке простаты ПСА, кости и мягкие ткани оценивают раздельно. Рост одного ПСА ещё не повод отменять лечение. ${link("PCWG3", "Правила PCWG3")} ${link("PCWG4", "PCWG4, 2026")}</p></article>
      <article class="card"><h3><span class="gnum">4</span>Насколько тяжёлые побочные эффекты</h3>
        <div class="grade">${[1, 2, 3, 4, 5].map((g) => `<span class="gr gr${g}">${g}</span>`).join("")}</div>
        <div class="grade-cap small muted"><span>лёгкие</span><span>тяжёлые, 3 и выше</span><span>смерть</span></div>
        <p class="small">Шкала CTCAE. В сравнениях обычно смотрят долю пациентов со степенью 3 и выше. Актуальна версия 6.0, старые исследования используют версии 3–5. ${link("CTCAE", "CTCAE")}</p></article>
    </div>
    <article class="card mt"><h3>Что известно по ${nf(ref.trials.length)} исследованиям справочника</h3>
      <p class="small">По каждому исследованию мы ищем пять чисел: выживаемость без прогрессирования, общую выживаемость, долю ответивших, долю частичных ответов и безопасность.</p>
      ${dataStatusBar(ref.trials)}</article>
  </section>`;
}
// Онкостатистика: 2025 год с изменением к 2024, стадии при выявлении и контингент на учёте.
function oncoStats(ref) {
  const get = (rows, name) => (rows.find((x) => x.indicator.startsWith(name)) || {}).value;
  const y25 = ref.rf_2025 || [], y24 = ref.rf_2024 || [];
  const cur = y25.length ? y25 : y24, prev = y25.length ? y24 : [];
  const year = y25.length ? 2025 : 2024;
  const delta = (name, pp = false) => {
    const a = get(cur, name), b = get(prev, name);
    if (a == null || b == null) return "";
    const d = pp ? a - b : (a - b) / b * 100;
    const txt = pp ? `${d > 0 ? "+" : ""}${nf(d, 1)} п.п.` : `${d > 0 ? "+" : ""}${nf(d, 1)}%`;
    return `<span class="dlt ${d > 0 ? "up" : d < 0 ? "down" : ""}">${txt} к ${year - 1}</span>`;
  };
  const kpi = (name, label, pp, digits = 0, unit = "") => `<div class="kpi"><b${digits === 0 && !unit ? ` data-count="${get(cur, name)}"` : ""}>${nf(get(cur, name), digits)}${unit}</b><span>${label}</span>${delta(name, pp)}</div>`;
  const STAGES = [["Стадия I", "I"], ["Стадия II", "II"], ["Стадия III", "III"], ["Стадия IV", "IV"], ["Стадия не установлена", "?"]];
  const stageRow = (rows, y) => `<div class="stg-row"><span class="stg-y">${y}</span><div class="stg-bar">${STAGES.map(([k, l], i) => {
    const v = get(rows, k) || 0; return v ? `<div class="stg s${i}" style="flex:${v}" data-tip="${esc(`${k}: ${nf(v, 1)}% выявленных опухолей, ${y}`)}">${v >= 6 ? `<span>${l}<b class="stg-n"> ${nf(v, 1)}%</b></span>` : ""}</div>` : "";
  }).join("")}</div></div>`;
  const total = get(cur, "На учете на конец"), long = get(cur, "На учете 5 лет");
  const src = (rows, y, pages) => rows[0] ? `<a href="${esc(rows[0].source)}" target="_blank" rel="noopener">Отчёт за ${y} год ↗</a> <span class="muted">${pages}</span>` : "";
  return `<section class="onco card" aria-label="Рак предстательной железы в России">
    <div class="section-title"><h2>Рак предстательной железы в России, ${year}</h2>
      <a class="btn-link" href="/static/data/oncostat_c61_2024_2025.csv" download>Скачать таблицу CSV</a></div>
    <div class="kpis">
      ${kpi("Пациенты с впервые", "новых пациентов за год", false)}
      ${kpi("На учете на конец", "под наблюдением онкологов на конец года", false)}
      ${kpi("Стадия IV", "выявлены в IV стадии", true, 1, "%")}
      ${kpi("Летальность", "умерли в первый год после диагноза", true, 1, "%")}
    </div>
    <div class="grid g2 onco-grid">
      <div><h3>Стадия при выявлении</h3>${prev.length ? stageRow(prev, year - 1) : ""}${stageRow(cur, year)}
        <p class="small muted">Почти половину опухолей находят во II стадии.${prev.length ? ` Доля IV стадии ${nf(get(prev, "Стадия IV"), 1)}% в ${year - 1} году и ${nf(get(cur, "Стадия IV"), 1)}% в ${year}.` : ""}</p></div>
      <div><h3>Кто наблюдается у онколога</h3>
        <div class="cohort-bar" role="img" aria-label="${esc(`${nf(long)} из ${nf(total)} наблюдаются 5 лет и дольше`)}">
          <div class="cb-long" style="width:${long / total * 100}%" data-tip="${esc(`${nf(long)} пациентов наблюдаются 5 лет и дольше`)}"><span>${nf(get(cur, "Доля на учете"), 1)}% дольше 5 лет</span></div>
          <div class="cb-short" data-tip="${esc(`${nf(total - long)} пациентов наблюдаются меньше 5 лет`)}"></div></div>
        <p class="small muted">${nf(total)} человек на учёте, ${nf(get(cur, "Распространенность"), 1)} на 100 тысяч населения. Диагноз подтверждён анализом ткани в ${nf(get(cur, "Диагноз подтвержден"), 1)}% случаев.</p></div>
    </div>
    <p class="small onco-src">Источник: Каприн, Старинский, Шахзадова. Состояние онкологической помощи населению России. ${src(y25, 2025, "табл. 20 и 21, с. 32 и 34")}${y25.length ? ", " : ""}${src(y24, 2024, "табл. 51, с. 142 и 144")}</p>
  </section>`;
}
// Путь пациента при РПЖ по схеме заказчика (ESMO 2026, RUSSCO 2025): состояния и основные варианты лечения.
// Схема для навигации по исследованиям, это не алгоритм индивидуального назначения.
const PATHWAY = [
  { state: "рецидив", title: "Без метастазов (M0)", sub: "Локализованный или регионарный процесс, включая N1M0",
    steps: ["Активное наблюдение при низком риске", "Операция или лучевая терапия, АДТ по риску", "Биохимический рецидив: повторное стадирование, спасительное лечение", "Высокий риск рецидива: АДТ и энзалутамид"] },
  { state: "mHSPC", title: "Метастатический гормоночувствительный", sub: "M1, впервые выявленный или после рецидива",
    steps: ["АДТ и ингибитор андрогенного сигнала: абиратерон, апалутамид, энзалутамид, даролутамид", "АДТ, доцетаксел и даролутамид или абиратерон, если подходит химиотерапия", "Малый объём de novo: лучевая терапия простаты"] },
  { state: "mCRPC", title: "Кастрационно-резистентный", sub: "Прогрессия при подтверждённом кастрационном уровне тестостерона",
    steps: ["Без метастазов, время удвоения ПСА 10 мес. и меньше: апалутамид, даролутамид или энзалутамид", "С метастазами: доцетаксел или кабазитаксел, ингибитор андрогенного сигнала", "PARP-ингибитор при BRCA или HRR", "177Lu-PSMA при PSMA+, радий-223 при костных метастазах"] },
];
function pathwayBlock(ref) {
  const n = (st) => ref.trials.filter((t) => t.disease_state.toLowerCase().includes(st.toLowerCase())).length;
  return `<section class="card mt pathway" aria-label="Путь пациента">
    <div class="section-title"><h2>Путь пациента</h2>${hint("Упрощённая схема по рекомендациям ESMO 2026 и RUSSCO 2025. Она помогает найти исследования для нужного состояния и не заменяет рекомендации при назначении лечения.")}</div>
    <div class="pw-row">${PATHWAY.map((p, i) => `${i ? '<span class="pw-arrow" aria-hidden="true"></span>' : ""}
      <a class="pw-state" href="#/reference?state=${encodeURIComponent(p.state)}">
        <b>${esc(p.title)}</b><span class="small muted">${esc(p.sub)}</span>
        <ul>${p.steps.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
        <span class="pw-n">${nf(n(p.state))} ${plural(n(p.state), ["исследование", "исследования", "исследований"])} в справочнике</span></a>`).join("")}</div>
    <p class="small muted">При любом состоянии: контроль боли и осложнений, здоровье костей, клинические исследования. Регистрацию и показания в России проверяйте по инструкции.</p>
  </section>`;
}
const STATE_TIP = { mHSPC: "гормоночувствительный, с метастазами", mCRPC: "кастрационно-резистентный, с метастазами", "нмКРРПЖ": "резистентный, без метастазов", "рецидив": "биохимический рецидив" };
async function viewReference(params) {
  const ref = await api("/case/reference");
  const q = new URLSearchParams(params);
  const st = q.get("state") || "";
  const trials = ref.trials.filter((t) => !st || t.disease_state.toLowerCase().includes(st.toLowerCase()));
  const srcLinks = (urls) => urls.map((u, i) => `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(registryName(u))}${urls.length > 1 ? " " + (i + 1) : ""} ↗</a>`).join(" ");
  const regSources = (x) => (x.sources || "").split(/\s+/).filter((u) => /^https?:\/\//.test(u));
  view.innerHTML = `
    <div class="page-head"><h1>Справочник: рак предстательной железы</h1>${hint("Ключевые исследования, статистика и препараты сравнения по раку простаты. С ними радар сравнивает кандидатов в этой области.")}</div>
    ${oncoStats(ref)}
    ${pathwayBlock(ref)}
    <section class="card mt ref-block"><div class="section-title"><h2>Ключевые исследования</h2>${hint("Нажмите на строку, чтобы раскрыть общую выживаемость, безопасность, ограничения и источники. Переключатель над таблицей оставляет одно состояние болезни.")}</div>
      <div class="seg">${Object.entries(STATE_TIP).map(([x, tip]) => `<a href="#/reference${x === st ? "" : "?state=" + encodeURIComponent(x)}" class="${x === st ? "on" : ""}" data-tip="${esc(tip)}">${x} <span class="count">${ref.trials.filter((t) => t.disease_state.toLowerCase().includes(x.toLowerCase())).length}</span></a>`).join("")}</div>
      <div class="table-wrap mt"><table class="ref-table"><thead><tr><th>Исследование</th><th>Состояние</th><th class="num">Пациентов</th><th>Схема и контроль</th><th>Прогрессирование</th></tr></thead><tbody>
      ${trials.map((t, i) => `<tr class="click ref-row" data-i="${i}" tabindex="0" aria-expanded="false"><td><b>${esc(t.name)}</b> <span class="muted small">фаза ${esc(t.phase)}</span></td>
        <td class="small">${esc(t.disease_state)}</td><td class="num">${nf(t.n)}</td><td class="small">${esc(t.experimental)}<br><span class="muted">против ${esc(t.control)}</span></td>
        <td class="small">${esc(t.progression_result)}</td></tr>
        <tr class="ref-detail" hidden><td colspan="5"><dl class="dossier-data small">
          <dt>Общая выживаемость</dt><dd>${esc(t.os)}</dd><dt>Безопасность</dt><dd>${esc(t.safety)}</dd>
          <dt>Пациенты</dt><dd>${esc(t.population)}</dd><dt>Ограничения</dt><dd>${esc(t.context)}</dd>
          <dt>Источники</dt><dd>${srcLinks(t.sources)}</dd></dl></td></tr>`).join("")}
      </tbody></table></div></section>
    <div class="folds mt">
      ${fold("Препараты сравнения, зарегистрированные в России", `<p class="small muted">Регистрацию подтверждаем по государственному реестру предельных цен ЖНВЛП: запись о цене есть только у препарата, зарегистрированного в России. Если записи нет, название вещества открывает поиск в ГРЛС.</p>
        <div class="table-wrap"><table class="ref-table stack"><thead><tr><th>Вещество</th><th>Регистрация в России</th><th>Препарат</th><th>Показание</th><th>Источник</th></tr></thead><tbody>${ref.rf_registration.map((x) => `<tr>
          <td><a href="${esc(grlsHref(x.inn))}" target="_blank" rel="noopener"><b>${esc(x.inn)}</b> ↗</a></td>
          <td class="small" data-label="Регистрация в России">${x.price_register?.n_records
            ? `<span class="reg-ok">Зарегистрирован</span><br>${esc(x.price_register.reg_numbers.slice(0, 2).join(", "))}<br><span class="muted">упаковка ${x.price_register.price_min_rub === x.price_register.price_max_rub ? rub(x.price_register.price_min_rub) : `${rub(x.price_register.price_min_rub)} до ${rub(x.price_register.price_max_rub)}`} без НДС</span>`
            : x.price_register ? `<span class="reg-no">Нет в реестре цен ЖНВЛП</span>` : `<span class="muted">не проверено</span>`}</td>
          <td class="small" data-label="Препарат">${esc((x.product || "").split(/[;:]/)[0])}</td>
          <td class="small" data-label="Показание">${esc((x.indication || "").split(/[;.]/)[0])}</td>
          <td class="small" data-label="Источник">${x.price_register ? `<a href="${esc(x.price_register.url)}" target="_blank" rel="noopener">реестр цен ↗</a> ` : ""}${regSources(x).length ? regSources(x).map((u, i) => `<a href="${esc(u)}" target="_blank" rel="noopener">производитель${regSources(x).length > 1 ? " " + (i + 1) : ""} ↗</a>`).join(" ") : `<a href="${esc(grlsHref(x.inn))}" target="_blank" rel="noopener">ГРЛС ↗</a>`}</td></tr>`).join("")}</tbody></table></div>`, false, count(ref.rf_registration.length))}
    </div>
    ${readingGuide(ref)}`;
  view.querySelectorAll(".ref-row").forEach((row) => {
    const toggle = () => { const d = row.nextElementSibling; d.hidden = !d.hidden; row.setAttribute("aria-expanded", String(!d.hidden)); row.classList.toggle("open", !d.hidden); };
    row.addEventListener("click", (e) => { if (!e.target.closest("a")) toggle(); });
    row.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } });
  });
  if (params.guide) document.getElementById("guide")?.scrollIntoView({ block: "start" });
}

// ---------- Новый срез ----------
const JOB_STATUS = { running: "Выполняется", done: "Завершено", partial: "Частичный результат", error: "Не удалось", interrupted: "Прерван перезапуском", unknown: "Статус недоступен" };
async function viewRun() {
  const today = new Date().toLocaleDateString("sv");
  const runs = await api("/runs");
  const presets = [["7 дней", 7], ["30 дней", 30], ["90 дней", 90]];
  view.innerHTML = `
    <div class="page-head"><h1>Новый срез</h1>${hint("Каждый запуск создаёт новую версию среза. Прежние версии не перезаписываются.")}</div>
    <form class="card" id="rf">
      <div class="seg" id="pre">${presets.map(([l, d]) => `<button class="ghost sm" type="button" data-d="${d}" aria-pressed="false">${l}</button>`).join("")}</div>
      <div class="form mt">
        <label>С<input type="text" name="from_ru" inputmode="numeric" placeholder="дд.мм.гггг" autocomplete="off" required></label>
        <label>По<input type="text" name="to_ru" inputmode="numeric" placeholder="дд.мм.гггг" autocomplete="off" required></label>
        <input type="hidden" name="date_from" value="${new Date(Date.now() - 27 * 864e5).toISOString().slice(0, 10)}"><input type="hidden" name="date_to" value="${today}">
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
  // Даты вводятся по-русски: день, месяц, год. Внутри хранится ISO для запроса.
  const toRu = (iso) => iso ? iso.split("-").reverse().join(".") : "";
  // Дата существует, только если календарь её не переносит: 31.02 превратился бы в 03.03.
  const toIso = (ru) => {
    const m = /^(\d{1,2})\.(\d{1,2})\.(\d{4})$/.exec((ru || "").trim());
    if (!m) return "";
    const [d, mo, y] = [Number(m[1]), Number(m[2]), Number(m[3])];
    const dt = new Date(Date.UTC(y, mo - 1, d));
    if (dt.getUTCFullYear() !== y || dt.getUTCMonth() !== mo - 1 || dt.getUTCDate() !== d) return "";
    return `${y}-${String(mo).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
  };
  const syncRu = () => { f.elements.from_ru.value = toRu(f.elements.date_from.value); f.elements.to_ru.value = toRu(f.elements.date_to.value); };
  syncRu();
  const summary = () => {
    f.elements.date_from.value = toIso(f.elements.from_ru.value);
    f.elements.date_to.value = toIso(f.elements.to_ru.value);
    const a = f.elements.date_from.value, b = f.elements.date_to.value;
    const days = a && b ? Math.round((new Date(b) - new Date(a)) / 864e5) + 1 : 0;
    const text = f.querySelector("#rsum");
    text.classList.remove("err-text");
    if (!a || !b) text.textContent = "Введите даты в виде 01.11.2026.";
    else if (b > today) { text.textContent = "Конец периода не может быть позже сегодняшнего дня."; text.classList.add("err-text"); }
    else if (days <= 0) { text.textContent = "Начало периода должно быть раньше конца."; text.classList.add("err-text"); }
    else text.textContent = `Период с ${ruDate(a)} по ${ruDate(b)}, ${days} ${plural(days, ["календарный день", "календарных дня", "календарных дней"])}, включая обе даты.`;
    submit.disabled = !a || !b || b > today || days <= 0;
  };
  const submit = document.getElementById("rbtn");
  f.addEventListener("input", summary); f.addEventListener("change", summary); summary();
  const periodButtons = f.querySelectorAll("#pre button");
  periodButtons.forEach((a) => a.addEventListener("click", () => {
    // «7 дней» = выбранная дата и шесть календарных дней до неё (обе границы включаются)
    const end = f.elements.date_to.value || today;
    const d = new Date(end + "T00:00:00Z"); d.setUTCDate(d.getUTCDate() - (Number(a.dataset.d) - 1));
    f.elements.date_from.value = d.toISOString().slice(0, 10);
    f.elements.date_to.value = end;
    syncRu();
    periodButtons.forEach((x) => x.setAttribute("aria-pressed", String(x === a)));
    summary();
  }));
  const box = document.getElementById("rlog");
  const readJob = (id) => api("/runs/" + encodeURIComponent(id));
  const follow = async (job) => {
    while (job.status === "running" && box.isConnected) {
      box.innerHTML = `<div class="progress"><div></div></div><p class="small">${JOB_STATUS.running}. Сборка займёт несколько минут.</p><div class="log">${esc(job.log.slice(-6).join("\n") || "запуск…")}</div>`;
      await new Promise((r) => setTimeout(r, 2000));
      try { job = await readJob(job.id); }
      catch {
        box.innerHTML = `<div class="err">${JOB_STATUS.unknown}. Сборка выполнялась, когда связь прервалась.</div><button type="button" class="ghost sm" id="recheck">Проверить статус</button>`;
        box.querySelector("#recheck").addEventListener("click", () => track(() => Promise.resolve(job)));
        return;
      }
    }
    if (!box.isConnected) return;
    if (job.status === "done" || job.status === "partial") {
      await loadSnapshots(job.snapshot);
      if (!box.isConnected) return;
      sessionStorage.setItem("snap", job.snapshot);
      box.innerHTML = `<div class="${job.status === "done" ? "ok-note" : "note"}">${JOB_STATUS[job.status]}${job.partial_sources && job.partial_sources.length ? ": неполные источники " + esc(job.partial_sources.join(", ")) : ""}, ${esc(snapName(job.snapshot))}, <a href="${withSnap("#/release", job.snapshot)}">открыть выпуск →</a></div>`;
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
const runRow = (j) => `<div class="li small"><b>${shortDate(j.request.date_from)}–${shortDate(j.request.date_to)}</b><span class="chip ${j.status === "done" ? "chip-new" : ["error", "interrupted"].includes(j.status) ? "chip-out" : ""}">${esc(JOB_STATUS[j.status] || j.status)}</span><span class="muted">${esc(j.request.mode === "replay" ? "повтор" : "обновление")}${j.request.as_known ? ", на дату" : ""}, ${esc(j.started_at.slice(11, 16))}</span>${j.snapshot ? `<a href="${withSnap("#/release", j.snapshot)}">${esc(snapName(j.snapshot))}</a>` : ""}</div>`;

// ---------- Методология и качество ----------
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
// ---------- Подписки: звезда у молекулы, оповещения, утренний дайджест, патентное право ----------
// Список подписок общий для команды и хранится на сервере, поэтому все видят одно и то же.
const watchState = { ids: new Set(), loaded: null };
const STAR_PATH = "M8 1.6l1.95 4.1 4.45.55-3.27 3.08.83 4.42L8 11.6l-3.96 2.15.83-4.42L1.6 6.25l4.45-.55z";
function loadWatch(force = false) {
  if (!watchState.loaded || force) {
    watchState.loaded = api("/watch").then((r) => { watchState.ids = new Set(r.items.map((x) => x.id)); return r; })
      .catch(() => { watchState.loaded = null; return { items: [] }; });
  }
  return watchState.loaded;
}
function starBtn(id, name) {
  const on = watchState.ids.has(id);
  const label = on ? `Отписаться от ${name}` : `Подписаться на ${name}`;
  return `<button type="button" class="star${on ? " on" : ""}" data-star="${esc(id)}" data-name="${esc(name)}" aria-pressed="${on}" aria-label="${esc(label)}" data-tip="${on ? "Вы подписаны. Оповещения о ключевых событиях приходят в раздел «Подписки»" : "Подписаться: оповещения о ключевых событиях и место в утреннем дайджесте"}"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="${STAR_PATH}"/></svg></button>`;
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-star]");
  if (!b) return;
  e.preventDefault(); e.stopPropagation();
  const id = b.dataset.star, name = b.dataset.name, on = !watchState.ids.has(id);
  const paint = (state) => document.querySelectorAll(`[data-star="${CSS.escape(id)}"]`).forEach((x) => {
    x.classList.toggle("on", state); x.setAttribute("aria-pressed", state);
    x.setAttribute("aria-label", `${state ? "Отписаться от" : "Подписаться на"} ${name}`);
  });
  paint(on);
  if (on && canAnimate()) b.animate([{ transform: "scale(.7)" }, { transform: "scale(1.15)" }, { transform: "none" }], { duration: 320, easing: EASE });
  try {
    if (on) await api(`/watch/${encodeURIComponent(id)}?` + new URLSearchParams({ name }), { method: "POST" });
    else await api(`/watch/${encodeURIComponent(id)}`, { method: "DELETE" });
    on ? watchState.ids.add(id) : watchState.ids.delete(id);
    watchState.loaded = null;
  } catch { paint(!on); }
}, true);

const ALERT_KIND = {
  results: "Результаты", stopped: "Остановка", finance: "Финансовый сигнал", regulatory: "Регулятор",
  new_trial: "Новое исследование", enrollment: "Набор", route: "Смена совета", priority: "Приоритет",
  publication: "Публикация", patent: "Патенты", analog: "Аналог", competitor: "Конкуренты",
  guideline: "Повод вернуться", indication: "Повод вернуться", change: "Изменение", registry: "Реестр",
};
// Группы фильтра журнала оповещений
const ALERT_GROUP = {
  high: (li) => li.classList.contains("sev-high"),
  revisit: (li) => ["guideline", "indication"].includes(li.dataset.kind),
  competitors: (li) => ["competitor", "analog"].includes(li.dataset.kind),
  finance: (li) => li.dataset.kind === "finance",
  knowledge: (li) => ["publication", "patent"].includes(li.dataset.kind),
};
const SEEN_KEY = "alerts:seen";
async function refreshAlertBadge() {
  const badge = document.getElementById("alert-badge");
  if (!badge) return;
  try {
    const r = await api("/alerts?limit=200");
    const seen = localStorage.getItem(SEEN_KEY) || "";
    const n = r.items.filter((a) => a.date > seen).length;
    badge.hidden = !n; badge.textContent = n > 99 ? "99+" : String(n);
    badge.setAttribute("aria-label", `${n} ${plural(n, ["новое оповещение", "новых оповещения", "новых оповещений"])}`);
  } catch { badge.hidden = true; }
}
function alertItem(a) {
  const href = dossierHref(a.molecule_id) + "&" + new URLSearchParams({ back: "#/watch" });
  return `<li class="alert sev-${esc(a.severity)}" data-kind="${esc(a.kind)}">
    <span class="al-date">${esc(shortDate(a.date))}</span>
    <div><div class="al-head"><a href="${esc(href)}"><b>${esc(a.name)}</b></a><span class="al-kind k-${esc(a.kind)}">${esc(ALERT_KIND[a.kind] || a.kind)}</span></div>
      <p class="al-title">${esc(a.title)}</p><p class="small muted">${esc(a.text || "")}${a.url ? ` <a href="${esc(a.url)}" target="_blank" rel="noopener">Источник ↗</a>` : ""}</p></div></li>`;
}
// Сдвиги приоритета за сутки: полосы расходятся от нуля, вверх зелёным, вниз красным.
function movesChart(moves) {
  if (!moves.length) return `<p class="small muted">Сильных сдвигов приоритета за сутки нет.</p>`;
  const max = Math.max(3, ...moves.map((m) => Math.abs(m.delta)));
  return `<div class="moves" role="list">${moves.map((m) => {
    const w = Math.abs(m.delta) / max * 50, up = m.delta > 0;
    const route = m.route_before !== m.route_after ? `<span class="small muted">${esc(routeName(m.route_before))} → ${esc(routeName(m.route_after))}</span>` : "";
    const tip = `Приоритет ${nf(m.before, 0)} → ${nf(m.after, 0)}`;
    return `<a class="mv" role="listitem" href="${esc(dossierHref(m.id) + "&" + new URLSearchParams({ back: "#/watch" }))}" data-tip="${esc(tip)}">
      <span class="mv-name"><b>${esc(m.name)}</b>${route}</span>
      <span class="mv-track"><i class="mv-axis"></i><i class="mv-bar ${up ? "up" : "down"}" style="${up ? "left:50%" : `left:${50 - w}%`};width:${w}%"></i></span>
      <span class="mv-val ${up ? "up" : "down"}">${up ? "+" : "−"}${nf(Math.abs(m.delta), 0)}</span></a>`;
  }).join("")}</div>`;
}
function lawItem(x, fresh) {
  const d = x.published || x.date || x.first_seen;
  return `<li><span class="al-date">${esc(d ? shortDate(d) : "")}</span><div><a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.title)}</a>
    <p class="small muted">${esc(x.source)}${fresh ? ' <span class="chip chip-new">новое</span>' : ""}</p></div></li>`;
}
async function viewWatch() {
  const [w, dg, al, law] = await Promise.all([loadWatch(true), api("/digest").catch(() => ({})), api("/alerts?limit=300"), api("/patent-law?limit=40")]);
  const latest = al.items[0]?.date;
  if (latest) localStorage.setItem(SEEN_KEY, latest);
  refreshAlertBadge();
  const digest = dg && dg.date ? dg : null;
  const keyAlerts = digest ? digest.alerts.filter((a) => a.severity === "high") : [];
  const subs = w.items;
  const subRows = subs.map((x) => {
    const c = x.current, href = dossierHref(x.id) + "&" + new URLSearchParams({ back: "#/watch" });
    return `<tr class="click" data-href="${esc(href)}"><td>${starBtn(x.id, x.name)}</td>
      <td><a href="${esc(href)}"><b>${esc(c?.name || x.name)}</b></a>${c ? `<span class="flags-inline">${c.countries.map(flag).join("")}</span>` : ""}</td>
      <td class="prio-cell">${c ? scoreBadge(c.queue, c.priority, "prio") : '<span class="muted small">нет в срезе</span>'}</td>
      <td>${c ? actionBadge(c.action) : ""}</td>
      <td class="small">${x.last_alert ? `<b>${esc(x.last_alert.title)}</b><br><span class="muted">${esc(shortDate(x.last_alert.date))}</span>` : '<span class="muted">Ключевых событий пока не было</span>'}</td>
      <td><select class="mode-sel" data-mode="${esc(x.id)}" aria-label="${esc("Какие оповещения присылать по " + x.name)}">
        <option value="all"${x.mode !== "key" ? " selected" : ""}>обо всех изменениях</option>
        <option value="key"${x.mode === "key" ? " selected" : ""}>только о ключевых</option></select></td>
      <td class="small muted">${esc(shortDate(x.added_at))}</td></tr>`;
  }).join("");
  view.innerHTML = `
    <div class="page-head"><h1>Подписки</h1>${hint("Радар обновляется сам каждое утро в 06:00 по Москве. Он сравнивает свежие данные реестров со вчерашними и пишет оповещение только о ключевом событии. Это результаты, остановка, решение регулятора, новое исследование II или III фазы, смена совета и сдвиг приоритета на 3 балла и больше. Ещё радар сообщает о новых публикациях, патентах в России и ЕАЭС, активности конкурентов и поводах вернуться к молекуле: новых клинических рекомендациях и новом показании. Записи исследований подписанных молекул проверяются каждые 2 часа.")}
      <div class="pill-row">${"Notification" in window ? (Notification.permission === "granted" ? '<span class="small muted">Уведомления в браузере включены</span>' : '<button class="ghost sm" id="notif-btn">Уведомлять в браузере</button>') : ""}</div></div>
    <section class="card digest" id="w-digest">
      <div class="section-title"><h2>Утренний дайджест${digest ? `, ${esc(ruDate(digest.date))}` : ""}</h2>${digest?.snapshot ? `<a class="small" href="${esc(withSnap("#/release", digest.snapshot))}">Открыть срез →</a>` : ""}</div>
      ${digest ? `<div class="grid g2 digest-grid">
        <div><h3>Сильнее всего изменился приоритет</h3>${movesChart(digest.moves)}</div>
        <div><h3>Ключевые события по подпискам</h3>${keyAlerts.length ? `<ul class="alerts">${keyAlerts.slice(0, 6).map(alertItem).join("")}</ul>` : `<p class="small muted">${subs.length ? "За сутки ключевых событий по подпискам не было." : "Подпишитесь на молекулы, и здесь появятся их ключевые события."}</p>`}
          ${digest.new_in_release.length ? `<h3>Новые в выпуске</h3><p>${digest.new_in_release.map((c) => `<a href="${esc(dossierHref(c.id))}">${esc(c.name)}</a>`).join(", ")}</p>` : ""}
          ${digest.patent_law.length ? `<h3>Патентное право</h3><ul class="alerts law">${digest.patent_law.slice(0, 3).map((x) => lawItem(x, true)).join("")}</ul>` : ""}</div></div>`
    : `<p class="small muted">Первый дайджест появится утром после ночного обновления. Затем он обновляется каждый день в 06:00 по Москве.</p>`}
    </section>
    <section class="card" id="w-subs"><div class="section-title"><h2>Мои молекулы ${count(subs.length)}</h2></div>
      ${subs.length ? `<div class="table-wrap"><table class="watch-table"><thead><tr><th></th><th>Молекула</th><th>Приоритет</th><th>Совет</th><th>Последнее событие</th><th>Оповещать</th><th>С какого дня</th></tr></thead><tbody>${subRows}</tbody></table></div>`
    : `<p class="small muted">Подписок пока нет. Нажмите звезду у молекулы в выпуске, в списке кандидатов или в досье.</p>`}
    </section>
    <section class="card" id="w-alerts"><div class="section-title"><h2>Журнал оповещений ${count(al.total)}</h2>
      <div class="seg" id="al-f"><a data-f="all" class="on" aria-pressed="true">Все</a><a data-f="high" aria-pressed="false">Важные</a><a data-f="revisit" aria-pressed="false">Поводы вернуться</a><a data-f="competitors" aria-pressed="false">Конкуренты</a><a data-f="finance" aria-pressed="false">Финансовые сигналы</a><a data-f="knowledge" aria-pressed="false">Публикации и патенты</a></div></div>
      ${al.items.length ? `<ul class="alerts" id="al-list">${al.items.map(alertItem).join("")}</ul>` : `<p class="small muted">Оповещений пока нет. Они появятся после ночного обновления, если по подпискам случится ключевое событие.</p>`}
    </section>
    <section class="card" id="w-law"><div class="section-title"><h2>Патентное право в России ${count(law.items.length)}</h2>${hint("Нормативные акты об изобретениях, патентных пошлинах и принудительных лицензиях мы берём с официального портала правовой информации. Новости о правилах и порядке патентования берём с сайта Евразийского патентного ведомства.")}</div>
      ${law.items.length ? `<ul class="alerts law">${law.items.map((x) => lawItem(x, digest && x.first_seen === digest.date)).join("")}</ul>` : `<p class="small muted">Лента заполнится после ночного обновления.</p>`}
    </section>`;
  clickRows(view);
  view.querySelectorAll(".mode-sel").forEach((sel) => {
    sel.addEventListener("click", (e) => e.stopPropagation());
    sel.addEventListener("change", async () => {
      try { await api(`/watch/${encodeURIComponent(sel.dataset.mode)}?` + new URLSearchParams({ mode: sel.value }), { method: "POST" }); }
      catch (err) { sel.value = sel.value === "all" ? "key" : "all"; }
    });
  });
  const nb = view.querySelector("#notif-btn");
  if (nb) nb.addEventListener("click", async () => {
    const r = await Notification.requestPermission();
    nb.outerHTML = r === "granted" ? '<span class="small muted">Уведомления в браузере включены</span>' : '<span class="small muted">Браузер запретил уведомления. Разрешение меняется в настройках сайта</span>';
    if (r === "granted") pollAlerts(true);
  });
  const seg = view.querySelector("#al-f");
  pillify(seg);
  seg.querySelectorAll("a").forEach((b) => b.addEventListener("click", () => {
    seg.querySelectorAll("a").forEach((x) => { x.setAttribute("aria-pressed", x === b); x.classList.toggle("on", x === b); });
    const f = b.dataset.f;
    view.querySelectorAll("#al-list .alert").forEach((li) => {
      li.hidden = f !== "all" && !ALERT_GROUP[f](li);
    });
  }));
  if (canAnimate()) view.querySelectorAll(".mv-bar").forEach((el, i) =>
    el.animate([{ transform: "scaleX(0)" }, { transform: "scaleX(1)" }], { duration: 500, delay: 150 + i * 40, easing: EASE, fill: "backwards" }));
}

// Настройки модели: надбавка поздним фазам, правится вручную и применяется пересчётом среза.
const PHASE_RU = { "Phase 2": "II фаза", "Phase 2/3": "II/III фаза", "Phase 3": "III фаза" };
async function modelSettings(box) {
  const st = await api("/settings");
  const keys = Object.keys(st.defaults);
  box.innerHTML = `<section class="card model-settings" id="model-settings">
    <div class="section-title"><h2>Надбавка поздним фазам</h2>${hint("Результаты II и III фазы сильнее всего меняют решение о сделке, поэтому клиническая оценка таких молекул получает небольшую надбавку. Клиническая оценка идёт от 0 до 1. Значение можно уменьшить до нуля или увеличить до 0,3, затем пересчитать срез.")}</div>
    <div class="boost-row">${keys.map((k) => `<label class="boost"><span>${esc(PHASE_RU[k] || k)}</span>
      <input type="number" min="0" max="0.3" step="0.01" data-k="${esc(k)}" value="${st.phase_boost[k] ?? 0}" inputmode="decimal">
      <span class="small muted">обычно ${nf(st.defaults[k], 2)}</span></label>`).join("")}</div>
    <div class="pill-row"><button class="sm" id="bs-save">Сохранить и пересчитать срез</button><button class="ghost sm" id="bs-reset">Вернуть обычные</button><span class="small muted" id="bs-msg" role="status"></span></div>
  </section>`;
  const msg = box.querySelector("#bs-msg");
  const inputs = [...box.querySelectorAll("input[data-k]")];
  box.querySelector("#bs-reset").onclick = () => inputs.forEach((i) => { i.value = st.defaults[i.dataset.k]; });
  box.querySelector("#bs-save").onclick = async (e) => {
    const btn = e.currentTarget;
    const body = { phase_boost: Object.fromEntries(inputs.map((i) => [i.dataset.k, Number(String(i.value).replace(",", "."))])) };
    if (Object.values(body.phase_boost).some((v) => !Number.isFinite(v) || v < 0 || v > 0.3)) { msg.textContent = "Надбавка от 0 до 0,3"; return; }
    btn.disabled = true;
    try {
      await api("/settings", { method: "PUT", body });
      const job = await api("/settings/apply", { method: "POST" });
      msg.textContent = "Пересчёт идёт, это около минуты";
      const poll = async () => {
        const j = await api(`/runs/${job.id}`);
        if (j.status === "running") { setTimeout(poll, 3000); return; }
        btn.disabled = false;
        if (j.status === "done") {
          await loadSnapshots(j.snapshot);
          msg.innerHTML = `Готово. <a href="${esc(withSnap("#/release", j.snapshot))}">Открыть пересчитанный срез →</a>`;
        } else msg.textContent = j.error || "Пересчёт не удался";
      };
      setTimeout(poll, 2000);
    } catch (err) { btn.disabled = false; msg.textContent = err.message; }
  };
}

const TOURS = {
  // Обзор сайта: что значит каждый раздел целиком. Запускается при первом заходе и кнопкой в шапке.
  sections: [
    { sel: '#tabs a[data-tab="release"]', title: "Выпуск", text: "Главная страница. Здесь от трёх до пяти новых молекул периода с самым высоким приоритетом разбора: что произошло, что мы советуем и что сделать дальше. С этой страницы начинается работа." },
    { sel: '#tabs a[data-tab="candidates"]', title: "Кандидаты", text: "Все новые молекулы за период из реестров США, Японии и Китая. Есть поиск, фильтры по совету и стране, у каждой молекулы приоритет и диапазон оценки." },
    { sel: '#tabs a[data-tab="events"]', title: "События", text: "Лента событий из реестров: новые протоколы, начало набора, результаты, остановки, одобрения. У каждого события ссылка на запись в реестре." },
    { sel: '#tabs a[data-tab="watch"]', title: "Подписки", text: "Молекулы, за которыми вы следите. Здесь утренний дайджест, журнал оповещений о ключевых событиях и изменения патентного права России." },
    { sel: '#tabs a[data-tab="calc"]', title: "Расчёт РФ", text: "Потребность и выручка в России для выбранной молекулы: пациенты, упаковки, цена и сценарии. Можно менять цену, долю назначений и год запуска и смотреть, как меняется вывод." },
    { sel: '#tabs a[data-tab="scale"]', title: "Шкала", text: "Как считается оценка: шесть направлений, их веса и пороги очереди. Выберите молекулу, и станет видно, из чего сложился её приоритет." },
    { sel: '#tabs a[data-tab="reference"]', title: "Справочник", text: "Онкостатистика России, путь пациента, препараты сравнения и их регистрация. Помогает сверить когорту и лечение, с которым сравниваем." },
    { sel: '#tabs a[data-tab="run"]', title: "Новый срез", text: "Сборка среза за любой период: радар заново читает реестры и пересчитывает оценки. Ниже журнал прошлых запусков." },
    { sel: "#sections-tour", title: "Обзор всегда под рукой", text: "Эта кнопка снова покажет обзор разделов. Внутри каждого раздела есть своя кнопка «Как пользоваться» с подробной инструкцией." },
  ],
  release: [
    { sel: "#snapshot", title: "Версия среза", text: "Здесь выбирается срез, то есть период и версия сборки. Версия записывается в адрес страницы, поэтому коллега по ссылке увидит ту же картину." },
    { sel: ".release-head", title: "Шапка выпуска", text: "В шапке период и версия среза. Справа кнопки сравнения двух версий и выгрузки выпуска в Markdown." },
    { pick: openFirst("#release-coverage"), title: "Как собраны данные", text: "Схема показывает путь данных: сколько записей реестров прочитано, сколько событий и молекул из них получилось и сколько дошло до выпуска. Ниже реестры, которые проверяют вручную." },
    { sel: ".release-list .candidate-release-row", title: "Кандидаты выпуска", text: "Строка отвечает на три вопроса: что произошло, что мы советуем и что сделать дальше. Флаги показывают страны, где идут исследования. Строки стоят по убыванию приоритета разбора.", only: "desktop" },
    { pick: openFirst(".release-list .source-disclosure"), title: "Источник события", text: "Ссылка ведёт прямо на запись в реестре. Под ней можно раскрыть отрывок записи и три даты. Ожидаемые даты подписаны отдельно.", only: "desktop" },
    { sel: ".release-list .candidate-release-row .badge", title: "Статус вывода", text: "Цветной ярлык показывает маршрут, текст под ним показывает, чьё это решение. Решение аналитика отличается от автоматической гипотезы.", only: "desktop" },
    { sel: ".release-list .rc-open", title: "Открыть досье", text: "Ссылка под названием ведёт в досье кандидата. Можно нажать и на любое место строки. Кнопка назад в досье вернёт к этой строке.", only: "desktop" },
    { sel: ".m-list", only: "mobile", title: "Кандидаты выпуска", text: "Молекулы стоят по убыванию приоритета разбора. Число справа показывает приоритет из 100, цвет показывает его уровень." },
    { sel: ".m-li .star", only: "mobile", title: "Подписка", text: "Звезда подписывает на молекулу. Новые события по ней придут в раздел «Подписки»." },
    { sel: ".m-row", only: "mobile", title: "Открыть досье", text: "Нажмите на строку, и снизу откроется досье: совет, события с источниками и проверка по России. Смахните его вниз, чтобы закрыть." },
    { pick: openFold("На контроле у аналитиков"), title: "На контроле у аналитиков", text: "Эти молекулы аналитики разбирают вручную, поэтому они стоят отдельно." },
  ],
  compare: [
    { sel: ".page-head", title: "Сравнение срезов", text: "Здесь сравниваются две версии выпуска. Мы показываем только то, что изменилось." },
    { sel: "#compare-form", title: "Выбор версий", text: "Выберите прежнюю и новую версию. Ссылка на страницу сохраняет выбранную пару." },
    { sel: "#compare-after-label", title: "Новая версия", text: "Подпись показывает период и версию, с которой мы сравниваем. Даты окна указаны рядом." },
    { sel: ".list", title: "Что изменилось", text: "Откройте строку кандидата. Внутри видны прежние и новые значения, изменившиеся основания и записи событий. Причину мы называем, только если она подтверждена пересчётом." },
  ],
  candidates: [
    { sel: ".stat-strip", title: "Что просмотрел радар", text: "Полоса показывает путь от записей реестров к новым кандидатам за выбранный период. Ниже список всех новых кандидатов." },
    { sel: "#cf", title: "Поиск", text: "Ищите по коду разработки, международному названию, спонсору или показанию. Нажмите Enter, и фильтр сохранится в адресе страницы." },
    { sel: ".toolbar .seg", title: "Фильтры", text: "Переключатели сужают список по нашему совету и по стране исследования. Наведите на совет, чтобы прочитать, что он значит. Кнопка «Сбросить страну» снимает выбор флага." },
    { sel: ".potential", title: "Высокий потенциал, мало данных", text: "Здесь молекулы с потолком 80 и выше, которые пока не попали в выпуск. Их стоит дособрать первыми. Иначе они теряются внизу списка." },
    { sel: "table thead", title: "Колонки таблицы", text: "Приоритет разбора стоит сразу после названия. Это та часть оценки, которую уже подтверждают данные. Под ним серым написан потолок, до которого оценка может вырасти.", only: "desktop" },
    { sel: "table .bar", title: "Диапазон оценки", text: "Полоса показывает, где может оказаться итог по шкале от 0 до 100. Чем меньше данных, тем шире полоса. Две отметки обозначают пороги 40 и 65. Точная оценка рисуется точкой.", only: "desktop" },
    { sel: "table .badge.st", title: "Статус вывода", text: "Автоматическая гипотеза ещё не проверена экспертом. Требует проверки значит, что у кандидата есть ограничение или спорный источник.", only: "desktop" },
    { sel: "tr.click", title: "Строка ведёт в досье", text: "Нажмите на строку или на название, чтобы открыть досье. Кнопка назад в браузере вернёт к тому же фильтру.", only: "desktop" },
    { sel: ".m-list", only: "mobile", title: "Список кандидатов", text: "Молекулы стоят по убыванию приоритета разбора. Число справа показывает приоритет из 100. Звезда слева подписывает на молекулу." },
    { sel: ".m-row", only: "mobile", title: "Строка ведёт в досье", text: "Нажмите на строку, и снизу откроется досье. Кнопка назад закроет его и вернёт к тому же фильтру." },
    { sel: ".pager", title: "Сколько показано", text: "Мы показываем по 100 строк. Кнопка «Показать ещё» добавляет следующую сотню, число страниц сохраняется в адресе." },
  ],
  events: [
    { sel: ".lead-stat", title: "События периода", text: "Здесь все события из реестров исследований и решения FDA за выбранный период. Число сверху показывает, сколько событий радар просмотрел." },
    { sel: "#ef", title: "Поиск", text: "Ищите по названию исследования или препарата. Фильтр сохраняется в адресе страницы." },
    { sel: ".toolbar .seg", title: "Тип события и страна", text: "Переключатели оставляют один тип события или одну страну исследования. Повторное нажатие или кнопка «Сбросить страну» снимает выбор." },
    { sel: "td.dates", title: "Дата события", text: "Здесь дата самого события. Наведите на неё, чтобы увидеть дату сообщения в реестре и дату нашей загрузки." },
    { sel: "tbody td a", title: "Первоисточник", text: "Название ведёт на запись в реестре." },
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
    { sel: ".note.training", title: "Чей это расчёт", text: "Плашка называет препарат и дату оценки. Сценарий BMS-986365 построен на наших допущениях и решением по сделке не является." },
    { sel: "#scen", title: "Сценарий", text: "Низкий, базовый и высокий сценарии меняют все допущения разом. Кнопка «Сбросить» возвращает значения выбранного сценария." },
    { sel: "#sliders", title: "Попробуйте изменить", text: "Цена указана за пациенто-месяц, это единица модели. Меняйте цену, долю назначений или год запуска, и расчёт обновится сам. Нажмите кнопку ниже, и мы снизим цену до 70 000 ₽.",
      action: ["Снизить цену до 70 000 ₽", () => { const s = document.querySelector("input[name=net_price_rub]"); if (s) { s.value = 70000; s.dispatchEvent(new Event("input", { bubbles: true })); } }] },
    { sel: "#verdict", wait: 700, title: "Главный итог", text: "Здесь дисконтированный вклад после аванса за весь горизонт. Зелёная карточка значит, что сделка окупается при этих допущениях. Действие по сделке на решение в досье не влияет." },
    { sel: ".cmp-table", title: "База, сценарий, разница", text: "Таблица сравнивает базовый сценарий с вашими изменениями. Подсвечены строки, которые изменились." },
    { sel: ".price-bar, input[name=net_price_per_pack]", title: "Цена упаковки", text: "Цена упаковки пока неизвестна, поэтому выручка по упаковкам пустая. Введите цену в это поле, и строка таблицы посчитается сразу." },
    { sel: ".chart-table", title: "Потребность по годам", text: "Слева график, справа те же числа таблицей. Наведите на точку или нажмите её, чтобы увидеть число за год." },
    { sel: ".funnel-steps", title: "От пациентов к обороту", text: "Во вкладке спроса шаги идут от новых входов в линию через доступ и назначения к пациенто-месяцам, упаковкам и обороту. Пустая цена, ноль и положительная цена считаются по-разному." },
  ],
  scale: [
    { sel: ".page-head", title: "Шкала оценки", text: "Здесь видно, из чего складывается оценка молекулы. Двигайте оценки и смотрите, как меняется итог. Решения по кандидатам эта вкладка не меняет." },
    { sel: "#mol", title: "Выбор молекулы", text: "Выберите молекулу из среза, и её оценки загрузятся в шкалу. Под каждым направлением появится объяснение, откуда взята оценка." },
    { sel: "#domains-input", title: "Шесть направлений", text: "Каждое направление оценивается от 0 до 4. Тяните ползунок, чтобы изменить оценку. Галочка «нет данных» снимает оценку, и направление даёт разброс." },
    { sel: "#prof", title: "Готовые примеры", text: "Примеры заполняют все направления разом. Нажмите кнопку ниже, и мы загрузим пример «Нет прав»: при высоком балле он показывает стоп маршрута.",
      action: ["Загрузить пример «Нет прав»", () => { const a = [...document.querySelectorAll("#prof a")].find((x) => x.textContent.includes("Нет прав")); if (a) a.click(); }] },
    { sel: "#sres .score-head", wait: 500, title: "Итог", text: "Крупное число показывает итог по шкале. Если есть пробелы, показываем диапазон от худшего до лучшего случая." },
    { sel: "#sres .stack-score", title: "Из чего сложилась оценка", text: "Ширина блока равна весу направления. Заливка показывает набранную часть, светлый тон показывает разброс оценки. Под полосой подписаны направления и их оценки." },
    { sel: "#sres .bar", title: "Полоса и пороги", text: "Отметки 40 и 65 делят очередь: ниже 40 отложить, выше 65 углубить разбор. Если диапазон пересекает порог, мы советуем уточнить решающий факт." },
    { sel: "#sres .err", title: "Стоп маршрута", text: "Ноль по клинике, правам или исполнению закрывает маршрут при любом итоге. Поэтому высокий балл не отменяет стоп." },
  ],
  watch: [
    { sel: "#w-digest", title: "Утренний дайджест", text: "Каждое утро здесь самые сильные изменения за прошедшие сутки: у каких молекул сильнее всего сдвинулся приоритет, ключевые события по подпискам и новые акты о патентах." },
    { sel: "#w-subs", title: "Мои молекулы", text: "Молекулы, на которые подписана команда. Список общий, поэтому все видят одно и то же. Звезда слева снимает подписку." },
    { sel: ".mode-sel", title: "Что присылать", text: "Для каждой молекулы можно выбрать: обо всех изменениях досье или только о ключевых событиях. Записи исследований подписанных молекул проверяются каждые 2 часа." },
    { sel: "#al-f", title: "Журнал оповещений", text: "Каждое оповещение говорит, что случилось и как это изменило приоритет. Фильтр оставляет важные события или финансовые сигналы, например остановку исследования по деловой причине." },
    { sel: "#w-law", title: "Патентное право", text: "Новые нормативные акты и новости ведомств о порядке патентования в России. Ссылка ведёт на первоисточник." },
  ],
  reference: [
    { sel: ".onco", title: "Статистика по России", text: "Данные государственного отчёта об онкологической помощи за 2025 год и изменение к 2024. Наведите на часть полосы, чтобы увидеть точное число. Таблицу можно скачать кнопкой справа." },
    { sel: ".ref-block .seg", title: "Состояние болезни", text: "Переключатель оставляет исследования одного состояния рака простаты. Число рядом показывает, сколько исследований в группе." },
    { sel: ".ref-table", title: "Ключевые исследования", text: "Нажмите на строку, чтобы раскрыть общую выживаемость, безопасность, ограничения и ссылки на источники." },
    { sel: ".folds", title: "Препараты сравнения", text: "Здесь препараты, с которыми сравнивают новых кандидатов в России. Название вещества открывает поиск в ГРЛС." },
    { sel: ".guide", title: "Как читать результаты", text: "Четыре карточки объясняют показатели из досье. Читайте их по порядку. Ссылка вверху откроет досье, где эти показатели встречаются." },
  ],
  run: [
    { sel: "#pre", title: "Быстрый выбор периода", text: "Кнопки ставят начало периода от даты окончания. Обе даты включаются, поэтому семь дней означают семь календарных дат. Даты вводятся как день, месяц и год через точку." },
    { sel: "#rf .form", title: "Период и база", text: "Выберите даты и срез для сравнения. С базой сравнения выпуск покажет, что изменилось и почему." },
    { sel: "fieldset.modes", title: "Источник данных", text: "Обновление заново запрашивает реестры. Повтор читает только сохранённые ответы и даёт тот же результат. Отметка «на дату» отбрасывает всё, что опубликовано позже даты окончания." },
    { sel: "#rsum", title: "Проверка перед запуском", text: "Мы показываем число календарных дней и базу сравнения, чтобы ошибку периода было видно до запуска." },
    { sel: "#rbtn", title: "Построить", text: "Сборка идёт на сервере несколько минут. Каждый запуск создаёт новую версию среза, прежняя не перезаписывается." },
    { sel: ".list", title: "Журнал запусков", text: "Здесь видно, чем закончилась каждая прошлая сборка. Ссылка открывает собранную версию." },
  ],
};
const tour = { i: -1, spot: null, pop: null, steps: [], name: null, pending: null };
function tourStart(name, i = 0) {
  // шаги с пометкой only показываются только на телефоне или только на компьютере
  const steps = TOURS[name]?.filter((st) => !st.only || (st.only === "mobile") === MOBILE.matches);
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
  tour.i = -1; tour.name = null; tour.after = null;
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
  if (i >= steps.length) { const next = tour.after; tourEnd(); if (next) setTimeout(next, 300); return; }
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
    <div class="tour-top"><span class="tour-n">${i + 1} из ${steps.length}</span><button class="tour-x" aria-label="Закрыть">×</button></div>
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
  // ширину задаём до замера высоты: от ширины зависит перенос строк и высота окна
  const pw = Math.min(360, vw - 24);
  tour.pop.style.width = pw + "px";
  const ph = tour.pop.offsetHeight || 220;
  let px = Math.min(vw - pw - 12, Math.max(12, r.left));
  let py = top + h + 12;
  if (py + ph > vh - 8) py = top - ph - 12;
  if (py < 8) { py = Math.max(8, vh - ph - 16); px = vw - pw - 16; }
  tour.pop.style.width = pw + "px";
  tour.pop.style.transform = `translate(${px}px, ${py}px)`;
}
window.addEventListener("resize", tourPlace);
// capture ловит и прокрутку вложенных блоков, например ленты разделов на телефоне
document.addEventListener("scroll", () => { if (tour.i >= 0) tourPlace(); }, { passive: true, capture: true });
document.addEventListener("keydown", (e) => {
  if (tour.i < 0) return;
  if (e.key === "Escape") tourEnd();
  else if (e.key === "ArrowRight") tourShow(tour.i + 1, 1);
  else if (e.key === "ArrowLeft") tourShow(tour.i - 1, -1);
});
// Кнопка «Как пользоваться» справа от заголовка раздела; первый заход с устройства
// запускает инструкцию раздела сам (отметка howto:<версия сайта>:<раздел> в localStorage).
const ASSET_V = (() => { try { return new URL(document.currentScript.src).searchParams.get("v") || "dev"; } catch { return "dev"; } })();
const howtoKey = (name) => `howto:${ASSET_V}:${name}`;
Object.keys(localStorage).filter((k) => k.startsWith("howto:") && !k.startsWith(`howto:${ASSET_V}:`)).forEach((k) => localStorage.removeItem(k));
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
  // Первый заход на сайт: сначала обзор разделов, после него инструкция текущего раздела.
  if (!localStorage.getItem(SECTIONS_SEEN) && tour.i < 0 && !tour.pending) {
    tour.pending = setTimeout(() => {
      tour.pending = null;
      if (tour.i >= 0) return;
      localStorage.setItem(SECTIONS_SEEN, "1");
      localStorage.setItem(howtoKey(name), "1");
      tourStart("sections");
      tour.after = () => { if (currentSection() === name) tourStart(name); };
    }, 700);
    return;
  }
  // Отметка ставится в момент показа: ушёл раньше, инструкция покажется при следующем заходе.
  if (localStorage.getItem(howtoKey(name)) || tour.i >= 0 || tour.pending) return;
  tour.pending = setTimeout(() => {
    tour.pending = null;
    if (currentSection() !== name || tour.i >= 0 || localStorage.getItem(howtoKey(name))) return;
    localStorage.setItem(howtoKey(name), "1");
    tourStart(name);
  }, 700);
}
const SECTIONS_SEEN = "tour:sections";
document.getElementById("sections-tour")?.addEventListener("click", () => { tourEnd(); tourStart("sections"); });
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
    await loadWatch();
    const urlSnap = new URLSearchParams(query || "").get("snap");
    if (urlSnap && !useSnap(urlSnap)) {
      view.innerHTML = `<div class="err">Этот срез недоступен. Выберите другой в списке сверху.</div>`;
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
    else if (name === "scale") await viewScale(p);
    else if (name === "reference") await viewReference(p);
    else if (name === "run") await viewRun();
    else if (name === "watch") await viewWatch();
    else view.innerHTML = `<p><a href="#/release">На главную</a></p>`;
    view.focus({ preventScroll: true });
    mountHowto(name || "release");
    // Полная хореография — при первом показе экрана для данного среза; повторные заходы,
    // фильтры и вкладки — только короткое проявление, без каскадов.
    const key = `${name}|${state.snap}|${arg || ""}`;
    const first = !state.seen.has(key) && !query;
    state.seen.add(key);
    chartDrawn = false;
    if (first) {
      // Блоки страницы появляются по очереди, строки списков следом, числа досчитываются.
      stagger(view.querySelectorAll(":scope > .page-head, :scope > .stat-strip, :scope > .potential, :scope > .onco, :scope > .lead-stat, :scope > .toolbar, :scope > section, :scope > .card, :scope > .grid, :scope > .folds"), 45, 8);
      stagger(view.querySelectorAll(".m-list li, .candidate-release-row, tbody tr.click, .pot"), 30, 12);
      growBars(view);
      countUp(view);
    } else enter(view, 0, 4);
    view.querySelectorAll("#scen, #pre, #prof, .tabs-calc").forEach(pillify);

  } catch (e) { view.innerHTML = errorBox(e); }
}
window.addEventListener("hashchange", route);
route();
refreshAlertBadge();
// Уведомления браузера: пока сайт открыт, раз в 5 минут проверяем новые оповещения по подпискам.
const NOTIFIED_KEY = "alerts:notified";
async function pollAlerts(silentFirst = false) {
  if (!("Notification" in window) || Notification.permission !== "granted") return;
  let r;
  try { r = await api("/alerts?limit=50"); } catch { return; }
  const known = new Set(JSON.parse(localStorage.getItem(NOTIFIED_KEY) || "[]"));
  const first = !localStorage.getItem(NOTIFIED_KEY);
  const fresh = r.items.filter((a) => !known.has(a.id));
  localStorage.setItem(NOTIFIED_KEY, JSON.stringify(r.items.map((a) => a.id)));
  if (first || silentFirst === true && !known.size) return;
  fresh.slice(0, 3).forEach((a) => {
    const n = new Notification(`${a.name}: ${a.title}`, { body: a.text || "", tag: a.id });
    n.onclick = () => { window.focus(); go("#/watch"); n.close(); };
  });
  if (fresh.length) refreshAlertBadge();
}
pollAlerts();
setInterval(pollAlerts, 5 * 60 * 1000);
