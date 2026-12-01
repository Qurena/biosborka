"""Обогащение кандидатов открытыми данными: чтобы у досье и оценки было как можно меньше пробелов.

Источники (все бесплатные, без ключей, ответы кэшируются на диск):
- ChEMBL: тип молекулы, мировая стадия, первое одобрение, механизм и мишень, показания,
  молекулы с той же мишенью (конкуренты по механизму);
- Europe PMC: число публикаций и самые свежие статьи;
- FDA Orange Book: патенты США на одобренные препараты и сроки их окончания.

Российские реестры (ГРЛС, ЕСКЛП, клинические рекомендации) из наших сетей недоступны,
поэтому потребность в России оценивается косвенно и помечается как оценка (basis="proxy").

Обогащаются не все сотни кандидатов среза, а те, что важны для решения: выпуск, список
отслеживания и верх рейтинга (top_n). Повторный запуск берёт ответы из кэша.
"""

from __future__ import annotations

import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.radar.models import Candidate
from app.radar.sources import chembl, europepmc, http, orangebook, rospatent
from app.radar.sources.http import get_json

LATE_PHASE = 3.0


def _names(c: Candidate) -> list[str]:
    # МНН первым, затем коды разработки и прочие алиасы
    seen, out = set(), []
    for n in [c.name, *c.aliases]:
        k = n.lower()
        if k not in seen:
            seen.add(k)
            out.append(n)
    return out


def enrich_candidate(
    c: Candidate,
    cache: Path | None,
    fetch=get_json,
    ob_index: dict | None = None,
    texts: list[str] | None = None,
) -> dict:
    names = _names(c)
    res: dict = {
        "chembl": None,
        "mechanisms": [],
        "indications": [],
        "competitors": None,
        "publications": None,
        "orange_book": None,
        "rospatent": None,
        "sources": [],
        "errors": [],
    }
    try:
        m = chembl.find_molecule(names, cache, fetch)
        if m:
            cid = m["molecule_chembl_id"]
            res["chembl"] = {
                "id": cid,
                "url": chembl.PAGE + cid,
                "name": m.get("pref_name"),
                "type": m.get("molecule_type"),
                "modality": chembl.MOLECULE_TYPES.get(m.get("molecule_type") or ""),
                "max_phase": chembl.phase(m),
                "first_approval": m.get("first_approval"),
                "matched": m.get("_matched"),
                "synonyms": sorted(
                    {
                        s["molecule_synonym"]
                        for s in m.get("molecule_synonyms") or []
                        if s.get("molecule_synonym")
                    }
                )[:10],
            }
            res["sources"].append(
                {"name": "ChEMBL", "url": chembl.PAGE + cid, "fetched_at": m.get("_fetched_at")}
            )
            res["mechanisms"] = chembl.mechanisms(cid, cache, fetch)
            res["indications"] = chembl.indications(cid, cache, fetch)
            target = next((x["target"] for x in res["mechanisms"] if x.get("target")), None)
            if target:
                others = chembl.same_target(target, cid, cache, fetch)
                late = [o for o in others if o["phase"] >= LATE_PHASE]
                res["competitors"] = {
                    "target": target,
                    "moa": res["mechanisms"][0]["moa"],
                    "n_total": len(others),
                    "n_late": len(late),
                    "n_approved": sum(1 for o in others if o["phase"] >= 4),
                    "top": late[:8] or others[:5],
                    "url": f"https://www.ebi.ac.uk/chembl/explore/target/{target}",
                }
    except Exception as exc:  # источник временно недоступен — видно в отчёте среза
        res["errors"].append(f"ChEMBL: {type(exc).__name__}: {exc}")
    if res["competitors"] is None:
        # Механизм не описан в ChEMBL: берём класс по основе названия (стем ВОЗ) или мишень
        # из описания исследования в реестре
        stem = chembl.stem_mechanism(c.name)
        mined = None
        if stem:
            mined = (stem[0], stem[1])
        elif texts:
            mined = chembl.mine_mechanism(texts)
        if mined:
            token, action = mined
            try:
                own = (res["chembl"] or {}).get("id")
                others = chembl.same_mechanism_text(token, own, cache, fetch)
                label = action if stem else f"{token} {action}"
                res["mechanisms"].append(
                    {
                        "moa": label,
                        "action": None,
                        "target": None,
                        "from_text": True,
                        "basis": "основа названия (стем ВОЗ)" if stem else "описание исследования",
                    }
                )
                if others:
                    late = [o for o in others if o["phase"] >= LATE_PHASE]
                    res["competitors"] = {
                        "target": None,
                        "moa": label,
                        "from_text": True,
                        "n_total": len(others),
                        "n_late": len(late),
                        "n_approved": sum(1 for o in others if o["phase"] >= 4),
                        "top": late[:8] or others[:5],
                        "url": "https://www.ebi.ac.uk/chembl/g/#search_results/all/query="
                        + urllib.parse.quote(label),
                    }
            except Exception as exc:
                res["errors"].append(f"ChEMBL mechanism: {type(exc).__name__}: {exc}")
    try:
        pubs = europepmc.publications(names, cache, fetch)
        if pubs.get("query"):
            res["publications"] = pubs
            res["sources"].append(
                {
                    "name": "Europe PMC",
                    "url": pubs.get("search_url"),
                    "fetched_at": pubs.get("fetched_at"),
                }
            )
    except Exception as exc:
        res["errors"].append(f"Europe PMC: {type(exc).__name__}: {exc}")
    if rospatent.api_key() or http.is_cache_only():
        try:
            rp = rospatent.search(names, cache)
            if rp:
                res["rospatent"] = rp
                res["sources"].append(
                    {
                        "name": "Роспатент",
                        "url": rp["search_url"],
                        "fetched_at": rp.get("fetched_at"),
                    }
                )
        except Exception as exc:  # ключ просрочен или сервис недоступен — видно в отчёте
            res["errors"].append(f"Роспатент: {type(exc).__name__}: {exc}")
    if ob_index:
        ob = orangebook.lookup(ob_index, names)
        if ob:
            res["orange_book"] = ob
            res["sources"].append(
                {"name": "FDA Orange Book", "url": orangebook.URL, "fetched_at": None}
            )
    return res


def select(
    candidates: list[Candidate], scores: dict, top_n: int, always: set[str] = frozenset()
) -> list[Candidate]:
    pool = [c for c in candidates if c.novel and not c.known_approved_us]
    pool.sort(key=lambda c: (-scores[c.id]["priority"], c.id))
    picked = {c.id: c for c in pool[:top_n]}
    for c in candidates:
        if c.id in always:
            picked[c.id] = c
    return list(picked.values())


def enrich(
    candidates: list[Candidate],
    scores: dict,
    cache: Path | None,
    top_n: int = 80,
    always: set[str] = frozenset(),
    fetch=get_json,
    workers: int = 4,
    with_orange_book: bool = True,
    log=print,
    events_by_id: dict | None = None,
) -> tuple[dict, dict]:
    t0 = time.perf_counter()
    stats: dict = {"top_n": top_n}
    ob_index = None
    if with_orange_book:
        try:
            ob_index = orangebook.load(cache)
            stats["orange_book_ingredients"] = len(ob_index)
        except Exception as exc:
            stats["orange_book_error"] = f"{type(exc).__name__}: {exc}"
    chosen = select(candidates, scores, top_n, always)
    offline = http.is_cache_only()
    with ThreadPoolExecutor(max_workers=workers) as pool:

        def texts(c):
            evs = [events_by_id[i] for i in c.event_ids if events_by_id and i in events_by_id]
            return [t for e in evs for t in (e.title, e.details.get("brief_summary", ""))]

        def enrich_one(c):
            with http.cache_only(offline):
                return c.id, enrich_candidate(c, cache, fetch, ob_index, texts(c))

        results = list(pool.map(enrich_one, chosen))
    out = dict(results)
    errors = sum(len(r["errors"]) for r in out.values())
    stats.update(
        {
            "candidates": len(out),
            "chembl_found": sum(1 for r in out.values() if r["chembl"]),
            "with_mechanism": sum(1 for r in out.values() if r["competitors"]),
            "mechanism_from_text": sum(
                1 for r in out.values() if (r["competitors"] or {}).get("from_text")
            ),
            "with_publications": sum(
                1 for r in out.values() if (r["publications"] or {}).get("count")
            ),
            "with_us_patents": sum(1 for r in out.values() if r["orange_book"]),
            "rospatent": (
                sum(1 for r in out.values() if (r["rospatent"] or {}).get("n_ru_ea"))
                if rospatent.api_key() or offline
                else "ключ не задан"
            ),
            "errors": errors,
            "partial": bool(errors or stats.get("orange_book_error")),
            "seconds": round(time.perf_counter() - t0, 1),
        }
    )
    log(f"обогащение: {stats}")
    return out, stats
