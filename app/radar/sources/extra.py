"""Дополнительные открытые источники о молекуле, без ключей и без LLM.

- ClinicalTrials.gov: все исследования вещества в мире, фазы, страны и площадки в России.
- Open Targets Platform (GraphQL): стадия, показания, механизм и предупреждения регуляторов.
- PubChem: формула, молекулярная масса, CAS.
- EMA, выгрузка «Medicines output» (xlsx): статус в Европейском союзе.
- openFDA, инструкции: показание и наличие предупреждения в рамке.
- Российские реестры (ГРЛС, реестр разрешённых КИ, рубрикатор клинических рекомендаций)
  с наших серверов недоступны или закрыты капчей. Для них мы строим ссылки на поиск по
  названию, проверку делает эксперт.

Все ответы кэшируются на диск, повторный прогон идёт без сети.
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
import urllib.request
import zipfile
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

from app.radar.sources.http import fetch, get_json, utc_now_iso


def _once(url: str) -> bytes:
    """Одна попытка: 404 у openFDA и PubChem означает «нет записи», повторять незачем."""
    return fetch(url, attempts=1)


CTGOV = "https://clinicaltrials.gov/api/v2/studies"
OT = "https://api.platform.opentargets.org/api/v4/graphql"
PUBCHEM = "https://pubchem.ncbi.nlm.nih.gov/rest/pug"
EMA_XLSX = "https://www.ema.europa.eu/en/documents/report/medicines-output-medicines-report_en.xlsx"
FDA_LABEL = "https://api.fda.gov/drug/label.json"
UA = {"User-Agent": "BiosborkaRadar/1.0 (+research prototype)"}


# ---------- ClinicalTrials.gov: мировой ландшафт и площадки в России ----------


def ctgov_landscape(name: str, cache: Path | None) -> dict | None:
    q = urllib.parse.urlencode(
        {
            "query.intr": f'"{name}"',
            "pageSize": 200,
            "countTotal": "true",
            "fields": "protocolSection.identificationModule.nctId,"
            "protocolSection.identificationModule.briefTitle,"
            "protocolSection.statusModule.overallStatus,"
            "protocolSection.designModule.phases,"
            "protocolSection.contactsLocationsModule.locations.country",
        }
    )
    body, fetched = get_json(f"{CTGOV}?{q}", cache)
    studies = body.get("studies") or []
    if not studies:
        return {"total": 0, "fetched_at": fetched}
    phases, countries, russia = Counter(), Counter(), []
    for s in studies:
        p = s.get("protocolSection", {})
        for ph in (p.get("designModule") or {}).get("phases") or ["NA"]:
            phases[ph] += 1
        cs = {
            loc.get("country")
            for loc in (p.get("contactsLocationsModule") or {}).get("locations") or []
            if loc.get("country")
        }
        countries.update(cs)
        if "Russian Federation" in cs or "Russia" in cs:
            ident = p.get("identificationModule", {})
            russia.append(
                {
                    "nct": ident.get("nctId"),
                    "title": ident.get("briefTitle"),
                    "status": (p.get("statusModule") or {}).get("overallStatus"),
                    "url": f"https://clinicaltrials.gov/study/{ident.get('nctId')}",
                }
            )
    return {
        "total": body.get("totalCount", len(studies)),
        "read": len(studies),
        "phases": dict(phases.most_common()),
        "countries": dict(countries.most_common(12)),
        "n_countries": len(countries),
        "russia": russia[:10],
        "n_russia": len(russia),
        "search_url": "https://clinicaltrials.gov/search?" + urllib.parse.urlencode({"intr": name}),
        "fetched_at": fetched,
    }


# ---------- Open Targets ----------


def _post_cached(url: str, payload: dict, cache: Path | None) -> dict:
    path = None
    if cache is not None:
        cache.mkdir(parents=True, exist_ok=True)
        h = hashlib.sha256((url + json.dumps(payload, sort_keys=True)).encode()).hexdigest()[:32]
        path = cache / f"post_{h}.json"
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        method="POST",
        headers={**UA, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=40) as r:  # noqa: S310 — фиксированный https
        body = json.loads(r.read(5 * 1024 * 1024).decode("utf-8"))
    body["_fetched_at"] = utc_now_iso()
    if path is not None:
        path.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    return body


STAGE_RU = {
    "APPROVAL": "одобрен",
    "PHASE_4": "IV фаза",
    "PHASE_3": "III фаза",
    "PHASE_2_3": "II–III фаза",
    "PHASE_2": "II фаза",
    "PHASE_1_2": "I–II фаза",
    "PHASE_1": "I фаза",
    "EARLY_PHASE_1": "ранняя I фаза",
    "UNKNOWN": "стадия не указана",
}


def opentargets(name: str, cache: Path | None, chembl_id: str | None = None) -> dict | None:
    if not chembl_id:
        hit = _post_cached(
            OT,
            {
                "query": "query($q:String!){search(queryString:$q,"
                'entityNames:["drug"],page:{index:0,size:1})'
                "{hits{id name}}}",
                "variables": {"q": name},
            },
            cache,
        )
        hits = ((hit.get("data") or {}).get("search") or {}).get("hits") or []
        if not hits or hits[0]["name"].lower() != name.lower():
            return None
        chembl_id = hits[0]["id"]
    body = _post_cached(
        OT,
        {
            "query": "query($id:String!){drug(chemblId:$id){name "
            "maximumClinicalStage drugType drugWarnings{warningType "
            "description country year} indications{count rows{disease"
            "{name} maxClinicalStage}} mechanismsOfAction{rows"
            "{mechanismOfAction targets{approvedSymbol}}}}}",
            "variables": {"id": chembl_id},
        },
        cache,
    )
    d = (body.get("data") or {}).get("drug")
    if not d:
        return None
    rows = sorted(
        (d.get("indications") or {}).get("rows") or [],
        key=lambda r: list(STAGE_RU).index(r.get("maxClinicalStage") or "UNKNOWN"),
    )
    return {
        "chembl_id": chembl_id,
        "stage": d.get("maximumClinicalStage"),
        "stage_ru": STAGE_RU.get(d.get("maximumClinicalStage") or "UNKNOWN"),
        "type": d.get("drugType"),
        "indications": [
            {
                "name": r["disease"]["name"],
                "stage": STAGE_RU.get(r.get("maxClinicalStage") or "UNKNOWN"),
            }
            for r in rows[:8]
        ],
        "n_indications": (d.get("indications") or {}).get("count", 0),
        "mechanisms": [
            {
                "moa": m.get("mechanismOfAction"),
                "targets": [t["approvedSymbol"] for t in m.get("targets") or []],
            }
            for m in (d.get("mechanismsOfAction") or {}).get("rows") or []
        ],
        "warnings": [
            {
                "type": w.get("warningType"),
                "text": w.get("description"),
                "country": w.get("country"),
                "year": w.get("year"),
            }
            for w in d.get("drugWarnings") or []
        ][:5],
        "url": f"https://platform.opentargets.org/drug/{chembl_id}",
        "fetched_at": body.get("_fetched_at"),
    }


# ---------- PubChem ----------


def pubchem(name: str, cache: Path | None) -> dict | None:
    n = urllib.parse.quote(name)
    try:
        props, fetched = get_json(
            f"{PUBCHEM}/compound/name/{n}/property/MolecularFormula,MolecularWeight/JSON",
            cache,
            fetcher=_once,
        )
    except Exception:  # вещества нет в PubChem (биопрепараты) — это не ошибка
        return None
    p = ((props.get("PropertyTable") or {}).get("Properties") or [{}])[0]
    cid = p.get("CID")
    if not cid:
        return None
    cas = None
    try:
        syn, _ = get_json(f"{PUBCHEM}/compound/cid/{cid}/synonyms/JSON", cache)
        names = ((syn.get("InformationList") or {}).get("Information") or [{}])[0].get(
            "Synonym"
        ) or []
        cas = next((x for x in names if re.fullmatch(r"\d{2,7}-\d\d-\d", x)), None)
    except Exception:
        pass
    return {
        "cid": cid,
        "formula": p.get("MolecularFormula"),
        "weight": p.get("MolecularWeight"),
        "cas": cas,
        "url": f"https://pubchem.ncbi.nlm.nih.gov/compound/{cid}",
        "fetched_at": fetched,
    }


# ---------- EMA ----------


def _xlsx_rows(path: Path) -> list[list[str]]:
    """Минимальное чтение первого листа xlsx без внешних библиотек."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            shared = [
                "".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t"))
                for si in root.findall("m:si", ns)
            ]
        root = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
    rows = []
    for r in root.iter(f"{{{ns['m']}}}row"):
        row = {}
        for c in r.findall("m:c", ns):
            ref = re.match(r"[A-Z]+", c.get("r")).group(0)
            col = 0
            for ch in ref:
                col = col * 26 + ord(ch) - 64
            v = c.find("m:v", ns)
            is_ = c.find("m:is", ns)
            val = (
                "".join(t.text or "" for t in is_.iter(f"{{{ns['m']}}}t"))
                if is_ is not None
                else (v.text if v is not None else "")
            )
            if c.get("t") == "s" and val:
                val = shared[int(val)]
            row[col - 1] = val
        rows.append([row.get(i, "") for i in range(max(row) + 1)] if row else [])
    return rows


def ema_index(cache: Path | None) -> dict[str, list[dict]]:
    """{МНН в нижнем регистре: [записи EMA]} из выгрузки Medicines output."""
    path = (cache or Path(".")) / "ema_medicines.xlsx"
    if not path.exists():
        req = urllib.request.Request(EMA_XLSX, headers=UA)
        with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(r.read(50 * 1024 * 1024))
    rows = _xlsx_rows(path)
    head_i = next(i for i, r in enumerate(rows) if r and r[0] == "Category")
    head = rows[head_i]
    col = {h.split("\n")[0].strip(): i for i, h in enumerate(head)}
    idx: dict[str, list[dict]] = {}
    for r in rows[head_i + 1 :]:
        if not r or r[0] != "Human":
            continue
        get = lambda k: r[col[k]] if col.get(k) is not None and col[k] < len(r) else ""  # noqa: E731
        rec = {
            "name": get("Name of medicine"),
            "status": get("Medicine status"),
            "number": get("EMA product number"),
            "area": get("Therapeutic area (MeSH)"),
            "inn": get("International non-proprietary name (INN) / common name")
            or get("International non-proprietary "),
            "substance": get("Active substance"),
        }
        for key in {rec["inn"].lower(), rec["substance"].lower()}:
            if key:
                idx.setdefault(key, []).append(rec)
    return idx


STATUS_RU = {
    "Authorised": "одобрен",
    "Refused": "отказ",
    "Withdrawn": "отозван",
    "Suspended": "приостановлен",
    "Not authorised": "не одобрен",
}


def ema_lookup(index: dict, names: list[str]) -> dict | None:
    for n in names:
        recs = index.get(n.lower())
        if recs:
            return {
                "records": [
                    {**r, "status_ru": STATUS_RU.get(r["status"], r["status"])} for r in recs[:4]
                ],
                "url": "https://www.ema.europa.eu/en/medicines?search_api_fulltext="
                + urllib.parse.quote(n),
            }
    return None


# ---------- openFDA, инструкция ----------


def fda_label(name: str, cache: Path | None) -> dict | None:
    q = urllib.parse.urlencode({"search": f'openfda.generic_name:"{name}"', "limit": 1})
    try:
        body, fetched = get_json(f"{FDA_LABEL}?{q}", cache, fetcher=_once)
    except Exception:  # 404 у openFDA означает «инструкции нет»
        return None
    res = (body.get("results") or [None])[0]
    if not res:
        return None
    ind = " ".join(res.get("indications_and_usage") or [])
    ind = re.sub(r"\s+", " ", ind).strip()
    return {
        "indication": ind[:600],
        "boxed_warning": bool(res.get("boxed_warning")),
        "brand": ((res.get("openfda") or {}).get("brand_name") or [None])[0],
        "effective": res.get("effective_time"),
        "url": "https://dailymed.nlm.nih.gov/dailymed/search.cfm?query=" + urllib.parse.quote(name),
        "fetched_at": fetched,
    }


# ---------- Российские реестры: ссылки на проверку ----------


def russia_links(name: str, name_ru: str | None) -> dict:
    """Ссылки на поиск в российских реестрах. Реестры закрыты капчей или недоступны
    с сервера, поэтому проверку делает эксперт по готовой ссылке."""
    q = name_ru or name
    grls = "https://grls.minzdrav.gov.ru/GRLS.aspx?" + urllib.parse.urlencode(
        {
            "RegNumber": "",
            "MnnR": q,
            "lf": "",
            "TradeNmR": "",
            "OwnerName": "",
            "MnfOrg": "",
            "MnfOrgCountry": "",
            "isfs": "0",
            "regtype": "1,6",
            "pageSize": "10",
            "order": "RegDate",
            "orderType": "desc",
            "pageNum": "1",
        }
    )
    return {
        "query": q,
        "grls": grls,
        "trials": "https://grls.minzdrav.gov.ru/CIPermitionReg.aspx",
        "prices": "https://grls.minzdrav.gov.ru/PriceLims.aspx",
        "guidelines": "https://cr.minzdrav.gov.ru/",
        "note": "Реестры Минздрава закрыты капчей и недоступны с сервера, поэтому "
        "проверка ручная по ссылке.",
    }
