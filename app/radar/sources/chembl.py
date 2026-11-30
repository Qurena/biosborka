"""ChEMBL (EMBL-EBI, лицензия CC BY-SA 3.0): тип молекулы, мировая стадия, первое одобрение,
механизм и мишень, показания и молекулы с той же мишенью (конкуренты по механизму).

Только открытый REST API без ключа. Ответы кэшируются на диск, как и реестры.
Замечание: релизы ChEMBL выходят с задержкой, поэтому свежие одобрения FDA радар берёт
из openFDA, а ChEMBL дополняет механизм и историю.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import quote, urlencode

from app.radar.sources.http import get_json

API = "https://www.ebi.ac.uk/chembl/api/data"
PAGE = "https://www.ebi.ac.uk/chembl/explore/compound/"
MOLECULE_TYPES = {
    "Small molecule": "small_molecule",
    "Antibody": "antibody",
    "Protein": "biologic_other",
    "Enzyme": "biologic_other",
    "Oligonucleotide": "biologic_other",
    "Oligosaccharide": "biologic_other",
    "Cell": "cell_gene",
    "Gene": "cell_gene",
}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _names(m: dict) -> set[str]:
    out = {_norm(m.get("pref_name") or "")}
    out |= {_norm(s.get("molecule_synonym") or "") for s in m.get("molecule_synonyms") or []}
    out |= {_norm(x.get("xref_name") or "") for x in m.get("cross_references") or []}
    return out - {""}


def find_molecule(aliases: list[str], cache: Path | None, fetch=get_json) -> dict | None:
    """Первое точное совпадение имени или кода среди синонимов ChEMBL."""
    for alias in aliases[:5]:
        if len(_norm(alias)) < 4:
            continue
        body, fetched = fetch(
            f"{API}/molecule/search.json?{urlencode({'q': alias, 'limit': 5})}", cache
        )
        for m in body.get("molecules", []):
            if _norm(alias) in _names(m):
                return {**m, "_fetched_at": fetched, "_matched": alias}
    return None


def phase(m: dict) -> float:
    try:
        return float(m.get("max_phase") or 0)
    except (TypeError, ValueError):
        return 0.0


def mechanisms(chembl_id: str, cache: Path | None, fetch=get_json) -> list[dict]:
    body, _ = fetch(f"{API}/mechanism.json?molecule_chembl_id={quote(chembl_id)}&limit=20", cache)
    return [
        {
            "moa": x.get("mechanism_of_action"),
            "action": x.get("action_type"),
            "target": x.get("target_chembl_id"),
        }
        for x in body.get("mechanisms", [])
    ]


def indications(chembl_id: str, cache: Path | None, fetch=get_json, limit: int = 8) -> list[dict]:
    body, _ = fetch(
        f"{API}/drug_indication.json?molecule_chembl_id={quote(chembl_id)}&limit=100", cache
    )
    rows = sorted(
        body.get("drug_indications", []), key=lambda x: -(float(x.get("max_phase_for_ind") or 0))
    )
    seen, out = set(), []
    for x in rows:
        name = x.get("mesh_heading") or x.get("efo_term")
        if name and name not in seen:
            seen.add(name)
            out.append({"name": name, "phase": float(x.get("max_phase_for_ind") or 0)})
    return out[:limit]


def same_target(target_id: str, own_id: str, cache: Path | None, fetch=get_json) -> list[dict]:
    """Молекулы с той же мишенью: имя, стадия, год одобрения. Своя молекула исключается."""
    body, _ = fetch(f"{API}/mechanism.json?target_chembl_id={quote(target_id)}&limit=200", cache)
    ids = sorted(
        {
            x["molecule_chembl_id"]
            for x in body.get("mechanisms", [])
            if x.get("molecule_chembl_id") and x["molecule_chembl_id"] != own_id
        }
    )
    out = []
    for i in range(0, len(ids), 50):
        chunk = ",".join(ids[i : i + 50])
        mb, _ = fetch(
            f"{API}/molecule.json?molecule_chembl_id__in={chunk}&limit=50"
            "&only=molecule_chembl_id,pref_name,max_phase,first_approval",
            cache,
        )
        for m in mb.get("molecules", []):
            out.append(
                {
                    "id": m["molecule_chembl_id"],
                    "name": m.get("pref_name") or m["molecule_chembl_id"],
                    "phase": phase(m),
                    "approved": m.get("first_approval"),
                }
            )
    out.sort(key=lambda x: (-x["phase"], x["name"]))
    return out


MECH_RE = re.compile(
    r"\b([A-Z][A-Za-z0-9]*[A-Z0-9][A-Za-z0-9/\-]{0,10})(?:\s+[A-Z]\d{2,4}[A-Z]?)?[\s-]+"
    r"(?:(?:selective|small[- ]molecule|oral|allosteric|covalent|potent|reversible|"
    r"irreversible|dual|pan|novel)[\s-]+)*"
    r"(inhibitor|agonist|antagonist|degrader|modulator|blocker|activator)s?\b"
)
ANTI_RE = re.compile(r"\banti-([A-Z][A-Za-z0-9]{1,10})\b")
GENERIC = {
    "DNA",
    "RNA",
    "ADC",
    "FDA",
    "PET",
    "CT",
    "MRI",
    "HIV",
    "COVID",
    "IV",
    "SC",
    "PO",
    "AE",
    "CAR",
    "TKI",
    "PD",
    "PK",
    "BID",
    "QD",
    "API",
    "RP2D",
    "MTD",
    "PROTAC",
    "IgG",
    "HER",
}


def mine_mechanism(texts: list[str]) -> tuple[str, str] | None:
    """Мишень и тип действия из описания исследования: «a selective PLK1 inhibitor»."""
    for t in texts:
        for m in MECH_RE.finditer(t or ""):
            token = m.group(1).strip("-/")
            if token.upper() in GENERIC or len(token) < 2 or token.isdigit():
                continue
            if not re.search(r"\d|[A-Z]{2,}", token):
                continue
            return token, m.group(2).lower()
        m = ANTI_RE.search(t or "")
        if m and m.group(1).upper() not in GENERIC:
            return m.group(1), "antibody"
    return None


def same_mechanism_text(
    token: str, own_id: str | None, cache: Path | None, fetch=get_json
) -> list[dict]:
    """Препараты, в описании механизма которых упоминается та же мишень."""
    body, _ = fetch(
        f"{API}/mechanism.json?{urlencode({'mechanism_of_action__icontains': token})}&limit=200",
        cache,
    )
    ids = sorted(
        {
            x["molecule_chembl_id"]
            for x in body.get("mechanisms", [])
            if x.get("molecule_chembl_id") and x["molecule_chembl_id"] != own_id
        }
    )
    out = []
    for i in range(0, len(ids), 50):
        chunk = ",".join(ids[i : i + 50])
        mb, _ = fetch(
            f"{API}/molecule.json?molecule_chembl_id__in={chunk}&limit=50"
            "&only=molecule_chembl_id,pref_name,max_phase,first_approval",
            cache,
        )
        for m in mb.get("molecules", []):
            out.append(
                {
                    "id": m["molecule_chembl_id"],
                    "name": m.get("pref_name") or m["molecule_chembl_id"],
                    "phase": phase(m),
                    "approved": m.get("first_approval"),
                }
            )
    out.sort(key=lambda x: (-x["phase"], x["name"]))
    return out


# Основы международных названий (стемы ВОЗ, INN) → класс механизма и фраза для поиска в ChEMBL.
# Используются, когда ни ChEMBL, ни описание исследования не называют механизм прямо.
INN_STEMS = [
    ("brutinib", "BTK", "ингибитор BTK"),
    ("citinib", "JAK", "ингибитор JAK"),
    ("ciclib", "Cyclin-dependent kinase", "ингибитор CDK"),
    ("lisib", "Phosphatidylinositol", "ингибитор PI3K"),
    ("rafenib", "B-raf", "ингибитор BRAF"),
    ("metinib", "mitogen-activated protein kinase kinase", "ингибитор MEK"),
    ("rasib", "KRas", "ингибитор KRAS"),
    ("parib", "ADP-ribose", "ингибитор PARP"),
    ("degib", "Smoothened", "ингибитор пути Hedgehog"),
    ("zomib", "Proteasome", "ингибитор протеасомы"),
    ("toclax", "Bcl-2", "ингибитор BCL-2"),
    ("fexor", "Bile acid receptor", "агонист FXR"),
    ("denafil", "phosphodiesterase 5", "ингибитор PDE5"),
    ("gliflozin", "Sodium/glucose cotransporter 2", "ингибитор SGLT2"),
    ("gliptin", "Dipeptidyl peptidase", "ингибитор DPP-4"),
    ("glutide", "Glucagon-like peptide 1", "агонист GLP-1"),
    ("lutamide", "Androgen receptor", "антагонист андрогенового рецептора"),
    ("xaban", "Coagulation factor X", "ингибитор фактора Xa"),
    ("gatran", "Thrombin", "ингибитор тромбина"),
    ("sartan", "Angiotensin II type 1", "блокатор рецептора ангиотензина"),
    ("orexant", "Orexin receptor", "антагонист орексиновых рецепторов"),
    ("gepant", "Calcitonin gene-related peptide", "антагонист рецептора CGRP"),
    ("dustat", "prolyl hydroxylase", "ингибитор HIF-пролилгидроксилазы"),
    ("vaptan", "Vasopressin V2", "антагонист рецептора вазопрессина"),
    ("setron", "Serotonin 3a", "антагонист 5-HT3"),
    ("coxib", "Cyclooxygenase-2", "ингибитор ЦОГ-2"),
    ("lukast", "Cysteinyl leukotriene", "антагонист лейкотриеновых рецепторов"),
    ("tegravir", "Integrase", "ингибитор интегразы"),
    ("asvir", "NS5A", "ингибитор NS5A"),
    ("previr", "NS3", "ингибитор протеазы NS3"),
]


def stem_mechanism(name: str) -> tuple[str, str] | None:
    n = (name or "").lower().split(" ")[0]
    for stem, keyword, label in INN_STEMS:
        if n.endswith(stem) and len(n) > len(stem) + 2:
            return keyword, label
    return None
