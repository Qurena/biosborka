"""Детерминированный скоринг кандидатов: стоп-факторы → взвешенные оси → рекомендация.

Пять осей по критериям кейса: клиника, конкуренты, потребность РФ, права/патенты,
реализуемость на мощностях «Изварино». «Нет данных» ≠ 0: ось без данных исключается из
среднего, а покрытие (coverage) снижает приоритет и показывается в досье.
Каждый балл несёт basis: fact (из источника), proxy (косвенный признак), manual (внесено
вручную с источником) — чтобы жюри видело, на чём держится оценка.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path

from app.radar import scale as scale_mod
from app.radar.entities import PHASE_ORDER
from app.radar.events import STOP_LABELS_RU, interpret_stop
from app.radar.models import Candidate, Event

# Версия метода: меняется при любом изменении правил, весов или порогов. Хранится в срезе,
# чтобы различать ревизии одного периода (R05, R07).
METHOD_VERSION = "2026-12-01.r2"

PROFILE_PATH = Path(__file__).parent / "reference" / "izvarino_profile.json"

PHASE_SCORE = {
    "Phase 1 (early)": 0.15,
    "Phase 1": 0.25,
    "Phase 1/2": 0.35,
    "Phase 2": 0.5,
    "Phase 2/3": 0.65,
    "Phase 3": 0.75,
    "Phase 4": 0.8,
    "Registration": 0.9,
}

ACTIONS = ("разработка", "лицензирование", "производство", "наблюдать", "снизить приоритет")


SETTINGS_PATH = Path(__file__).resolve().parents[2] / "data" / "settings.json"
DEFAULT_PHASE_BOOST = {"Phase 2": 0.05, "Phase 2/3": 0.08, "Phase 3": 0.1}


def load_settings() -> dict:
    """Ручные настройки модели на сервере (правка надбавки поздним фазам)."""
    if SETTINGS_PATH.exists():
        return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    return {}


def load_profile(path: Path | None = None) -> dict:
    profile = json.loads((path or PROFILE_PATH).read_text(encoding="utf-8"))
    if path is None:
        boost = {**profile.get("phase_boost", DEFAULT_PHASE_BOOST)}
        boost.update(load_settings().get("phase_boost") or {})
        profile["phase_boost"] = boost
    return profile


def _axis(value, basis, why):
    return {
        "value": None if value is None else round(max(0.0, min(1.0, value)), 3),
        "basis": basis,
        "why": why,
    }


def _alias_keys(c: Candidate) -> set[str]:
    return {re.sub(r"[\W_]+", "", a.casefold()) for a in [c.id, c.name, *c.aliases] if a}


def stop_info(e: Event) -> dict:
    """Разбор остановки события (из среза или заново по дословной причине)."""
    st = e.details.get("stop")
    if st is None:
        st = interpret_stop(e.details.get("why_stopped"))
    return st


def stop_applies(e: Event, c: Candidate) -> bool:
    """Относится ли причина остановки к этому веществу. Если в причине названы вещества,
    мера действует только на них («halt of NIS793» не переносится на tislelizumab)."""
    st = stop_info(e)
    named = st.get("named") or []
    if named:
        keys = _alias_keys(c)
        return any(re.sub(r"[\W_]+", "", n.casefold()) in keys for n in named)
    return st.get("level") != "related_trial"


def relevant_publications(c: Candidate, pubs: dict | None) -> int:
    """Число статей засчитываем, только если название молекулы есть в заголовке хотя бы
    одной свежей статьи: поиск по коду вроде «QA102» находит посторонние работы."""
    if not pubs or not pubs.get("count"):
        return 0
    names = {n.casefold() for n in [c.name, *c.aliases] if len(n) >= 4}
    titles = " ".join((p.get("title") or "") for p in pubs.get("items") or []).casefold()
    return pubs["count"] if any(n in titles for n in names) else 0


def clinical_axis(
    c: Candidate,
    evs: list[Event],
    enr: dict | None = None,
    ctx: dict | None = None,
    phase_boost: dict | None = None,
) -> dict:
    enr = enr or {}
    ctx = ctx or {}
    base = PHASE_SCORE.get(c.max_phase, 0.1)
    # Надбавка II и III фазам: их результаты сильнее всего меняют решение о сделке.
    # Значения задаются в профиле и правятся вручную в настройках модели.
    boost = (phase_boost or {}).get(c.max_phase, 0.0)
    base += boost
    phase_ru = {
        "Phase 1 (early)": "ранняя I",
        "Phase 1": "I",
        "Phase 1/2": "I–II",
        "Phase 2": "II",
        "Phase 2/3": "II–III",
        "Phase 3": "III",
        "Phase 4": "IV",
        "Registration": "регистрация",
    }.get(c.max_phase, c.max_phase)
    notes = [f"Самая поздняя стадия: {phase_ru}."]
    if boost:
        notes.append(f"Надбавка за позднюю фазу +{boost:.2f}.".replace(".", ",", 1))
    readout = ctx.get("clinical_readout")
    if readout and readout.get("primary_met") is False:
        base -= 0.1
        notes.append(
            "По первичной точке статистически значимой разницы не получено (сообщение спонсора)."
        )
    elif readout and readout.get("primary_met") is True:
        base += 0.1
        notes.append("Первичная точка достигнута (сообщение спонсора).")
    elif any(e.type == "results_posted" for e in evs):
        # Само размещение результатов не говорит об их направлении (R02): балл не растёт,
        # появляется повод прочитать первичную точку.
        notes.append(
            "В реестре размещены результаты. Направление эффекта по первичной точке "
            "мы ещё не оценили."
        )
    if any(e.details.get("allocation") == "RANDOMIZED" for e in evs):
        base += 0.05
        notes.append("Есть исследование со случайным распределением пациентов.")
    enrol = max((e.details.get("enrollment") or 0 for e in evs), default=0)
    if enrol >= 100:
        base += 0.05
        notes.append(f"В исследовании до {enrol} участников.")
    if any(
        e.type == "trial_stopped" and stop_info(e)["primary"] == "efficacy" and stop_applies(e, c)
        for e in evs
    ):
        base -= 0.3
        notes.append("Одно исследование остановили из-за недостаточной эффективности.")
    world = (enr.get("chembl") or {}).get("max_phase") or 0
    if world >= 4 or (enr.get("chembl") or {}).get("first_approval"):
        notes.append("По данным ChEMBL молекула уже одобрена в мире.")
    elif world > PHASE_ORDER.get(c.max_phase, 0) / 2 and world >= 3:
        notes.append("По данным ChEMBL в мире молекула уже дошла до III фазы.")
    pubs = relevant_publications(c, enr.get("publications"))
    if pubs >= 10:
        base += 0.05
        notes.append(f"О молекуле есть {pubs} публикаций.")
    elif pubs:
        notes.append(f"О молекуле есть {pubs} публикаций, данных пока мало.")
    return _axis(base, "fact", " ".join(notes))


def _top_names(items: list[dict], k: int = 3) -> str:
    return ", ".join((x["name"] or x["id"]).lower() for x in items[:k])


def competition_axis(c: Candidate, area_modality_counts: Counter, enr: dict | None = None) -> dict:
    comp = (enr or {}).get("competitors")
    if comp:
        n = comp["n_late"]
        moa = (comp.get("moa") or "").lower()
        if n:
            why = (
                f"У молекулы механизм «{moa}». С той же мишенью мы нашли {n} препаратов "
                f"на поздних стадиях или уже одобренных, например {_top_names(comp['top'])}."
            )
        else:
            why = (
                f"У молекулы механизм «{moa}». Других препаратов поздних стадий с той же "
                "мишенью мы не нашли, кандидат может стать первым в своём классе."
            )
        return _axis(1 / (1 + n / 3), "fact", why)
    n = max(0, area_modality_counts[(c.areas[0], c.modality)] - 1)
    value = 1 / (1 + n / 5)
    return _axis(
        value,
        "proxy",
        f"В этом срезе ещё {n} молекул того же направления и типа. "
        "Российские аналоги мы смотрим в досье.",
    )


def rf_need_axis(ctx: dict) -> dict:
    if ctx.get("unmet_need") is not None:
        return _axis(ctx["unmet_need"], "manual", ctx.get("unmet_need_why", "внесено вручную"))
    # проверка по России: регистрация в ГРЛС и лечение по клиническим рекомендациям
    checked = {x.get("field") for x in ctx.get("rf_evidence") or []}
    if ctx.get("grls_registered"):
        return _axis(
            0.25,
            "fact",
            "Проверка по России: препарат уже зарегистрирован в ГРЛС. "
            "Новую потребность он почти не закрывает.",
        )
    if ctx.get("comparator_rf") and "alternative" in checked:
        return _axis(
            0.5,
            "fact",
            "Проверка по России: стандарт лечения этой группы есть в клинических "
            "рекомендациях Минздрава. Новой молекуле нужно его превзойти.",
        )
    # Российские открытые источники: реестр предельных цен ЖНВЛП и клинические рекомендации
    ru = (ctx.get("enrichment") or {}).get("ru") or {}
    price = ru.get("price") or {}
    if price.get("registered"):
        reg = ", ".join(price.get("reg_numbers", [])[:2])
        return _axis(
            0.25,
            "fact",
            f"Препарат уже зарегистрирован в России: в реестре предельных цен ЖНВЛП "
            f"{price['n_records']} записей, удостоверение {reg}. Новую потребность он почти "
            "не закрывает.",
        )
    if ru.get("icd") and ru.get("guidelines") is not None:
        gl = ru["guidelines"]
        if gl:
            return _axis(
                0.5,
                "proxy",
                f"По этому заболеванию в России действуют клинические рекомендации "
                f"«{gl[0]['name']}». Стандарт лечения есть, новой молекуле нужно его превзойти.",
            )
        return _axis(
            0.75,
            "proxy",
            f"Российских клинических рекомендаций с кодом МКБ {', '.join(ru['icd'][:2])} мы "
            "не нашли. Стандарта лечения, вероятно, нет, потребность может быть высокой.",
        )
    comp = (ctx.get("enrichment") or {}).get("competitors")
    if comp:
        approved = [x for x in comp["top"] if x["phase"] >= 4]
        if not comp["n_approved"]:
            return _axis(
                0.75,
                "proxy",
                "Одобренных препаратов с тем же механизмом в мире нет, "
                "поэтому в России такой терапии, скорее всего, тоже нет. "
                "Это оценка по мировым данным.",
            )
        return _axis(
            0.45,
            "proxy",
            f"В мире уже одобрено {comp['n_approved']} препаратов "
            f"с тем же механизмом, например {_top_names(approved)}. "
            "Часть потребности они, вероятно, закрывают. "
            "Регистрацию в России мы проверим вручную.",
        )
    return _axis(None, "missing", "Данных о потребности в России пока нет.")


def rights_axis(c: Candidate, evs: list[Event], ctx: dict) -> dict:
    if ctx.get("rights_score") is not None:
        return _axis(ctx["rights_score"], "manual", ctx.get("rights_why", "внесено вручную"))
    # Остановка исследования доступность прав не подтверждает (R02): права оцениваются
    # только по патентам, спонсору и ручному вводу.
    enr = ctx.get("enrichment") or {}
    # проверка по России: действующие патенты РФ и ЕАПВ с источником
    docs = [x.get("id") for x in ctx.get("patent_documents") or [] if x.get("id")]
    blocks = [
        b for b in ctx.get("route_blocks") or [] if b.get("status", "confirmed") == "confirmed"
    ]
    if docs and blocks:
        return _axis(
            0.3,
            "fact",
            f"Проверка по России: действует патент на вещество ({blocks[0].get('source')}). "
            "Своя разработка до его окончания закрыта, для работы в России нужна лицензия.",
        )
    if docs:
        return _axis(
            0.5,
            "fact",
            f"Проверка по России: действуют патенты {', '.join(docs[:3])} на форму или "
            "показание. Их нужно сверить с планируемым продуктом, права уточнить "
            "у правообладателя.",
        )
    rp = enr.get("rospatent")
    if rp is not None:
        if rp["n_granted"]:
            last = rp["latest"] or {}
            return _axis(
                0.3,
                "fact",
                f"В базе Роспатента мы нашли {rp['n_granted']} выданных "
                "патентов России или ЕАПВ, где упоминается молекула. "
                f"Самый свежий опубликован {last.get('published', '')}. "
                "Для работы в России понадобится лицензия.",
            )
        if rp["n_ru_ea"]:
            return _axis(
                0.5,
                "fact",
                f"В базе Роспатента мы нашли {rp['n_ru_ea']} заявок России "
                "или ЕАПВ без выданного патента. Права нужно уточнить "
                "у правообладателя.",
            )
        return _axis(
            0.75,
            "proxy",
            "В базе Роспатента патентов с этим названием мы не нашли. "
            "Молекула может быть защищена под химическим названием, "
            "окончательно это проверит патентный поверенный.",
        )
    if c.sponsor_classes and set(c.sponsor_classes) <= {
        "OTHER",
        "OTHER_GOV",
        "NETWORK",
        "NIH",
        "FED",
    }:
        return _axis(
            0.6, "proxy", "Спонсор академический или государственный, такие охотно дают лицензии."
        )
    ob = enr.get("orange_book")
    if ob and ob.get("last_expiry"):
        year = int(ob["last_expiry"][:4])
        kind = "на само вещество" if ob.get("substance_patent") else "на препарат"
        if year <= 2029:
            return _axis(
                0.8,
                "proxy",
                f"Патенты США {kind} истекают в {year} году. "
                "Окно для собственного производства скоро откроется.",
            )
        return _axis(
            0.3 if ob.get("substance_patent") else 0.45,
            "proxy",
            f"В США действуют патенты {kind} до {year} года. Скорее всего, у них есть "
            "евразийские аналоги, поэтому для России понадобится лицензия.",
        )
    if "INDUSTRY" in (c.sponsor_classes or []):
        return _axis(
            0.4,
            "proxy",
            "Молекулу развивает компания-спонсор, такие молекулы обычно "
            "защищены свежими патентами. Для России, скорее всего, "
            "понадобится лицензия.",
        )
    return _axis(None, "missing", "Патенты и права на Россию мы ещё не проверили.")


def feasibility_axis(c: Candidate, profile: dict) -> dict:
    fit = profile["technology_fit"].get(c.modality, profile["technology_fit"]["other"])
    basis = "manual" if fit["fit"] is not None else "missing"
    return _axis(fit["fit"], basis, fit["route"])


ALL_ROUTES = "все"
OWN_ROUTES = ("разработка", "производство")
NEGATIVE_SIGNALS = ("regulatory_risk", "efficacy_readout", "program_discontinued")


def _constraint(
    route,
    kind,
    reason,
    source=None,
    date=None,
    status="confirmed",
    scope="route",
    author=None,
    url=None,
) -> dict:
    return {
        "route": route,
        "kind": kind,
        "reason": reason,
        "source": source,
        "url": url,
        "date": date,
        "status": status,
        "scope": scope,
        "author": author,
    }


def constraints(c: Candidate, evs: list[Event], ctx: dict, axes: dict) -> list[dict]:
    """Единый реестр ограничений по маршрутам (R05). kind: stop — маршрут закрыт;
    check — до решения нужна проверка; lifted — ограничение снято (история). Каждое
    ограничение несёт причину, источник, дату и область действия."""
    out = []
    for e in evs:
        if e.type != "trial_stopped":
            continue
        st = stop_info(e)
        nct = e.details.get("nct_id") or e.source.record_id
        quote = st.get("quote") or "причина не указана"
        if not stop_applies(e, c):
            continue
        common = dict(
            source=f"CT.gov {nct}",
            url=e.source.url,
            date=e.event_date,
            scope=st.get("level", "trial"),
        )
        primary = st["primary"]
        if st.get("explicit_harm") and st.get("level") != "related_trial":
            out.append(
                _constraint(
                    ALL_ROUTES,
                    "stop",
                    f"исследование {nct} остановили, в "
                    f"причине прямо назван вред для пациентов, в реестре «{quote}»",
                    **common,
                )
            )
        elif primary == "efficacy":
            out.append(
                _constraint(
                    ALL_ROUTES,
                    "check",
                    f"исследование {nct} остановили из-за "
                    f"недостаточной эффективности, в реестре «{quote}». Проверим, "
                    "относится ли это к нужной группе пациентов",
                    status="requires_check",
                    **common,
                )
            )
        elif primary == "business":
            out.append(
                _constraint(
                    "лицензирование",
                    "check",
                    f"спонсор остановил {nct} и назвал "
                    f"деловую причину, в реестре «{quote}». Доступность прав это не "
                    "подтверждает, её подтверждает только правообладатель",
                    status="requires_check",
                    **common,
                )
            )
        elif primary in ("positive", "completed"):
            continue
        else:
            label = STOP_LABELS_RU.get(primary, "причина не раскрыта")
            out.append(
                _constraint(
                    ALL_ROUTES,
                    "check",
                    f"исследование {nct} остановили, "
                    f"{label}, в реестре «{quote}». Проверим клинический и регуляторный "
                    "риск",
                    status="requires_check",
                    **common,
                )
            )
    if c.known_approved_us and not any(e.type == "approval" for e in evs):
        out.append(
            _constraint(
                ALL_ROUTES,
                "stop",
                "препарат уже одобрен в США и новой молекулой не считается",
                source="openFDA, Drugs@FDA",
            )
        )
    if ctx.get("grls_registered"):
        out.append(
            _constraint(
                ALL_ROUTES,
                "stop",
                "препарат уже зарегистрирован в России (ГРЛС)",
                source=ctx.get("grls_source"),
                date=ctx.get("grls_checked"),
            )
        )
    if ctx.get("patent_blocking"):
        for r in OWN_ROUTES:
            out.append(
                _constraint(
                    r,
                    "stop",
                    "в России действует блокирующий патент",
                    source=ctx.get("patents_source"),
                )
            )
    if ctx.get("rights_score") == 0:
        for r in OWN_ROUTES:
            out.append(
                _constraint(
                    r,
                    "stop",
                    "права на собственный выпуск в России закрыты: "
                    + ctx.get("rights_why", "внесено вручную"),
                    source=ctx.get("rights_source", "ручной ввод"),
                    author=ctx.get("rights_author"),
                )
            )
        out.append(
            _constraint(
                "лицензирование",
                "check",
                "лицензию нужно запросить у правообладателя отдельно",
                status="requires_check",
            )
        )
    if (axes.get("feasibility") or {}).get("value") == 0:
        for r in OWN_ROUTES:
            out.append(
                _constraint(
                    r,
                    "stop",
                    "площадка компании не может выпускать такую технологию",
                    source="профиль «Изварино»",
                )
            )
    for b in ctx.get("route_blocks") or []:
        kind = "lifted" if b.get("status") == "lifted" else "stop"
        out.append(
            _constraint(
                b.get("route", ALL_ROUTES),
                kind,
                b.get("reason", ""),
                source=b.get("source"),
                date=b.get("date"),
                status=b.get("status", "confirmed"),
                author=b.get("author"),
                url=b.get("url"),
            )
        )
    for s in ctx.get("external_signals") or []:
        kind = "stop" if s.get("blocks") and s.get("status") == "confirmed" else "check"
        out.append(
            _constraint(
                s.get("route", ALL_ROUTES),
                kind,
                s["summary"],
                source=s.get("source"),
                date=s.get("date"),
                url=s.get("url"),
                status=s.get("status", "requires_check"),
                author=s.get("checked_by"),
                scope=s.get("scope", "program"),
            )
        )
    return out


def blocked(route: str, cons: list[dict]) -> dict | None:
    """Ограничение, которое закрывает маршрут (None — маршрут открыт)."""
    for x in cons:
        if x["kind"] == "stop" and x["route"] in (ALL_ROUTES, route):
            return x
    return None


def stop_factors(c: Candidate, evs: list[Event], ctx: dict, axes: dict | None = None) -> list[str]:
    """Ограничения, закрывающие все маршруты (обнуляют приоритет разбора)."""
    return [
        x["reason"]
        for x in constraints(c, evs, ctx, axes or {})
        if x["kind"] == "stop" and x["route"] == ALL_ROUTES
    ]


NEXT_ACTION = {
    "разработка": "Проверить патентную чистоту и перенос технологии на площадку.",
    "лицензирование": "Запросить у правообладателя права на Россию и условия.",
    "производство": "Проверить регистрацию в России и сроки патентов.",
    "наблюдать": "Следить за новыми данными по программе.",
    "снизить приоритет": "Вернуться, если ограничение снимут.",
}


def score_candidate(c, evs, profile, counts, ctx=None) -> dict:
    ctx = ctx or {}
    enr = ctx.get("enrichment") or {}
    axes = {
        "clinical": clinical_axis(c, evs, enr, ctx, profile.get("phase_boost")),
        "competition": competition_axis(c, counts, enr),
        "rf_need": rf_need_axis(ctx),
        "rights": rights_axis(c, evs, ctx),
        "feasibility": feasibility_axis(c, profile),
    }
    weights = profile["weights"]
    present = {k: v for k, v in axes.items() if v["value"] is not None}
    coverage = sum(weights[k] for k in present)
    score = (
        sum(weights[k] * v["value"] for k, v in present.items()) / coverage * 100
        if coverage
        else 0.0
    )
    cons = constraints(c, evs, ctx, axes)
    stops = [x["reason"] for x in cons if x["kind"] == "stop" and x["route"] == ALL_ROUTES]
    rec = recommend(c, evs, axes, score, stops, cons, ctx.get("as_of"))
    rec["action_source"] = "auto"
    # Ручной разбор аналитика главнее автоматической гипотезы, если его маршрут не закрыт.
    team_route = ctx.get("team_route")
    if team_route in ACTIONS and not stops:
        block = blocked(team_route, cons)
        if block:
            rec["team_route_blocked"] = {"route": team_route, "reason": block["reason"]}
        else:
            if team_route != rec["action"]:
                rec["auto_action"] = rec["action"]
                rec["auto_reason"] = rec["main_reason"]
                rec["action"] = team_route
                rec["next_action"] = NEXT_ACTION[team_route]
            rec["main_reason"] = ctx.get("team_reason") or rec["main_reason"]
            rec["action_source"] = "team"
            rec["decided_by"] = ctx.get("team_author", "аналитик радара")
            rec["decided_at"] = ctx.get("team_date")
    queue = scale_mod.evaluate(scale_inputs(axes, ctx)).to_dict()
    # Приоритет разбора равен нижней границе шкалы: столько баллов уже подтверждено данными.
    # Верхняя граница показывает, до чего может вырасти оценка, когда пробелы закроются.
    # Это не вероятность успеха.
    priority = 0.0 if stops else queue["s_min"]
    checks = [x for x in cons if x["kind"] == "check"]
    # Подтверждённый внешний негативный сигнал (риск регулятора, недостигнутая первичная
    # точка, прекращение программы): до проверки клинициста маршрут — наблюдение.
    negative = [
        s
        for s in ctx.get("external_signals") or []
        if s.get("kind") in NEGATIVE_SIGNALS and s.get("status") != "lifted"
    ]
    if (
        negative
        and rec["action_source"] != "team"
        and rec["action"] in ("разработка", "лицензирование", "производство")
    ):
        rec["auto_action"] = rec["action"]
        rec["auto_reason"] = rec["main_reason"]
        rec["action"] = "наблюдать"
        rec["main_reason"] = (
            f"{negative[0]['summary']}. Мы советуем следить за программой, "
            "пока клиницист не проверит этот риск."
        )
    rec["status"] = (
        "Решение команды"
        if rec["action_source"] == "team"
        else "Требует проверки"
        if checks
        else "Автоматическая гипотеза"
    )
    if checks and rec["action_source"] != "team":
        first = next((x for x in checks if x["route"] == ALL_ROUTES), checks[0])
        rec["next_action"] = (
            "Проверить клинический и регуляторный риск."
            if first["route"] == ALL_ROUTES
            else NEXT_ACTION.get(first["route"], "Проверить ограничение.")
        )
    return {
        "scale": queue,
        "score": round(score, 1),
        "coverage": round(coverage, 2),
        "priority": round(priority, 1),
        "axes": axes,
        "stop_factors": stops,
        "constraints": cons,
        "method_version": METHOD_VERSION,
        **rec,
    }


def cap_first(t: str) -> str:
    return t[:1].upper() + t[1:] if t else t


AXIS_TO_DOMAIN = {
    "clinical": "clinical",
    "rf_need": "access",
    "competition": "competition",
    "rights": "rights",
    "feasibility": "execution",
}


def scale_inputs(axes: dict, ctx: dict) -> dict:
    """Оси радара (0–1) → домены шкалы 0–4. Факт, посчитанный по правилу из данных реестра,
    даёт точку. Прокси (косвенный признак) даёт коридор в один шаг, ±0,5. Ручная оценка
    даёт точку. Экономика — только из денежного вклада маршрута (ctx.economics_mrub) или
    ручной оценки. Ручная оценка домена
    (ctx.scale) всегда главнее автоматической."""
    out = {}
    for axis, domain in AXIS_TO_DOMAIN.items():
        ax = axes.get(axis)
        if not ax or ax["value"] is None:
            continue
        v = 4 * ax["value"]
        spread = {"proxy": 0.5}.get(ax["basis"], 0.0)
        out[domain] = scale_mod.DomainScore(
            round(max(0.0, v - spread), 3), round(min(4.0, v + spread), 3), ax["basis"], ax["why"]
        )
    if ctx.get("economics_mrub") is not None:
        out["economics"] = scale_mod.DomainScore(
            scale_mod.money_to_score(ctx["economics_mrub"]),
            None,
            "manual",
            f"вклад маршрута {ctx['economics_mrub']} млн ₽ (пороги 0 и 50 млн ₽)",
        )
    for domain, v in (ctx.get("scale") or {}).items():
        if domain in scale_mod.DOMAINS and v is not None:
            out[domain] = scale_mod._as_domain(v)
    return out


# Тексты рекомендаций пишутся от лица команды полными фразами, без внутренних ключей,
# противительных союзов и тире: их читает эксперт заказчика, а не разработчик.
AXIS_LABELS = {
    "clinical": "клинических данных",
    "competition": "конкурентах",
    "rf_need": "потребности в России",
    "rights": "правах на препарат",
    "feasibility": "возможностях площадки",
}
AXIS_STRONG = {
    "clinical": "поздняя стадия и крупное исследование",
    "competition": "мало конкурентов с той же мишенью",
    "rf_need": "в России, вероятно, нет такой терапии",
    "rights": "права, вероятно, доступны",
}
AXIS_WEAK = {
    "clinical": "Клинические данные пока слабые.",
    "competition": "У молекулы много конкурентов с тем же механизмом.",
    "rf_need": "Потребность в России невысокая.",
    "rights": "Права на Россию могут быть недоступны.",
    "feasibility": "Площадка компании плохо подходит для такой технологии.",
}


def _ru_date(iso: str) -> str:
    parts = iso.split("-")
    return ".".join(reversed(parts)) if len(parts) == 3 else iso


def _join_ru(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " и " + items[-1]


def _next_trigger(c: Candidate, evs: list[Event], as_of: str | None = None) -> str:
    """Окончание сбора данных по первичной точке — не дата публикации. Прошедший срок
    означает «проверить обновление», а не ожидание."""
    planned = sorted(
        e.details.get("primary_completion")
        for e in evs
        if e.details.get("primary_completion_type") == "ESTIMATED"
        and e.details.get("primary_completion")
    )
    as_of = as_of or max((e.event_date or "" for e in evs), default="")
    future = [d for d in planned if d[:10] > as_of[:10]]
    if future:
        return (
            f"Вернёмся к решению после данных основного исследования. Спонсор планирует "
            f"завершить сбор данных по первичной точке к {_ru_date(future[0])}, "
            "публикация может прийти позже."
        )
    if planned:
        return (
            f"Плановый срок сбора данных ({_ru_date(planned[-1])}) уже прошёл. "
            "Проверим, появились ли результаты или новый срок."
        )
    if PHASE_ORDER.get(c.max_phase, 0) < PHASE_ORDER["Phase 2"]:
        return "Вернёмся к решению после первых данных на людях или старта II фазы."
    return "Вернёмся к решению после публикации результатов или регистрации препарата."


def recommend(
    c: Candidate, evs, axes, score, stops, cons: list[dict] | None = None, as_of: str | None = None
) -> dict:
    cons = cons or []
    trigger = _next_trigger(c, evs, as_of)
    missing = [k for k, v in axes.items() if v["value"] is None]
    weakest = min(
        (k for k in axes if axes[k]["value"] is not None),
        key=lambda k: axes[k]["value"],
        default=None,
    )
    if missing:
        risk = f"Нам пока не хватает данных о {_join_ru([AXIS_LABELS[k] for k in missing])}."
    else:
        risk = AXIS_WEAK.get(weakest, "Явных слабых мест мы не нашли.")
    business_stop = any(
        e.type == "trial_stopped" and stop_info(e)["primary"] == "business" and stop_applies(e, c)
        for e in evs
    )
    phase = PHASE_ORDER.get(c.max_phase, 0)
    clin = axes["clinical"]["value"] or 0
    feas = axes["feasibility"]["value"] or 0
    if stops:
        action = "снизить приоритет"
        reason = f"Мы снижаем приоритет, потому что {stops[0]}."
        trigger = "Вернёмся к решению, если новые данные снимут это ограничение."
    elif business_stop and clin >= 0.3:
        action = "лицензирование"
        reason = (
            "Спонсор остановил исследование и назвал деловую причину. Клинические данные "
            "уже получены. Мы советуем узнать у правообладателя, доступны ли права "
            "на Россию."
        )
        trigger = "Вернёмся к решению, когда правообладатель ответит про права на Россию."
    elif c.modality == "antibody" and score < 70:
        action = "наблюдать"
        reason = (
            "Это антитело. Мощностей для выпуска антител у компании нет, поэтому мы "
            "советуем следить за ним как за возможным конкурентом портфеля."
        )
    elif any(e.type in ("approval", "new_indication") for e in evs):
        # Одобрение подтверждено решением регулятора (не подачей и не отказом, R08).
        action = "производство" if c.modality == "small_molecule" else "лицензирование"
        reason = "Препарат одобрен FDA. Регистрацию в России (ГРЛС) мы ещё не проверяли, " + (
            "поэтому советуем оценить собственное производство после этой проверки."
            if action == "производство"
            else "поэтому советуем обсудить лицензию после этой проверки."
        )
    elif any(e.type in ("submission", "rejection") for e in evs):
        action = "наблюдать"
        reason = (
            "Заявка на регистрацию подана или отклонена, одобрения пока нет. "
            "Мы советуем следить за решением регулятора."
        )
    elif phase <= PHASE_ORDER["Phase 1"] and not any(e.type == "results_posted" for e in evs):
        action = "наблюдать"
        reason = (
            "Исследование на ранней стадии, клинических результатов ещё нет. "
            "Мы советуем следить за программой."
        )
    elif score >= 65 and feas >= 0.6:
        action = "разработка"
        strong = [
            AXIS_STRONG[k]
            for k in ("clinical", "competition", "rf_need", "rights")
            if (axes[k]["value"] or 0) >= 0.75
        ]
        lead = (
            ("У кандидата " + _join_ru(strong) + ". ")
            if strong
            else "Совокупная оценка выше порога 65. "
        )
        reason = (
            lead + "Площадка компании подходит для такой молекулы, поэтому мы советуем "
            "собственную разработку после проверки патентов."
        )
    elif score >= 50:
        action = "лицензирование"
        reason = (
            "Актив перспективный. Технология выходит за рамки нынешних мощностей, "
            "поэтому мы советуем лицензирование."
            if feas < 0.6
            else "Актив перспективный. Мы советуем лицензирование после проверки прав."
        )
    else:
        action = "наблюдать"
        reason = "Совокупная оценка пока ниже порога. Мы советуем следить за программой."
    # Закрытый маршрут не советуем ни на одном экране (R05): берём следующий открытый.
    block = blocked(action, cons)
    if block and action != "снизить приоритет":
        closed = action
        if closed in OWN_ROUTES and not blocked("лицензирование", cons):
            action = "лицензирование"
            reason = (
                f"Собственный выпуск закрыт, потому что {block['reason']}. Мы советуем проверить, "
                "можно ли получить лицензию."
            )
        elif not blocked("наблюдать", cons):
            action = "наблюдать"
            reason = (
                f"Маршрут «{closed}» закрыт, потому что {block['reason']}. "
                "Мы советуем следить за программой."
            )
        else:
            action = "снизить приоритет"
            reason = f"Мы снижаем приоритет, потому что {block['reason']}."
    return {
        "action": action,
        "main_reason": reason,
        "main_risk": risk,
        "revision_trigger": trigger,
        "next_action": NEXT_ACTION[action],
    }


def score_all(
    candidates, events_by_id, profile=None, rf_context=None, as_of: str | None = None
) -> dict[str, dict]:
    profile = profile or load_profile()
    rf_context = rf_context or {}
    counts = Counter((c.areas[0], c.modality) for c in candidates)
    out = {}
    for c in candidates:
        evs = [events_by_id[i] for i in c.event_ids if i in events_by_id]
        ctx = dict(rf_context.get(c.id) or {})
        if as_of:
            ctx.setdefault("as_of", as_of)
        out[c.id] = score_candidate(c, evs, profile, counts, ctx)
    return out


def sigmoid(x: float) -> float:  # используется в сценарном PoS (market.py)
    return 1 / (1 + math.exp(-x))
