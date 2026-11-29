"""Склейка сущностей (entity resolution): одна молекула под разными кодами и названиями.

Шаги (детерминированно, с журналом доказательств):
1. нормализация названий (регистр, соли, лекарственные формы, «Drug:»), разбиение комбинаций;
2. ключи: код разработки (AMG 510 → AMG510) или нормализованное МНН;
3. связи: otherNames одного вмешательства в CT.gov, словарь алиасов (МНН/код/zh/ja/ru),
   совпадение ключа в разных записях → union-find;
4. похожие, но не доказанные пары (эмбеддинги) идут в очередь ручной проверки, а не склеиваются.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

from app.radar.models import Candidate, Event

REFERENCE = Path(__file__).parent / "reference"

_CODE = re.compile(r"^(?=.*\d)[A-Za-z]{1,8}[- ]?[A-Za-z]?\d{2,8}[A-Za-z0-9]*(?:[- ]\d+)?$")
_SALTS = (
    r"hydrochloride|hcl|mesylate|mesilate|maleate|tosylate|besylate|sodium|potassium|sulfate|"
    r"phosphate|citrate|tartrate|fumarate|succinate|acetate|bromide|chloride|monohydrate|"
    r"dihydrochloride|hemihydrate|free base"
)
_FORMS = (
    r"tablets?|capsules?|injection|injectable|infusion|oral solution|oral suspension|"
    r"ophthalmic suspension|ophthalmic solution|ophthalmic|cream|ointment|gel|patch|spray|"
    r"topical|nanoliposomal|liposomal|inhaled|intranasal|for injection|for oral use|"
    r"subcutaneous|intravenous|iv|sc|film[- ]coated|"
    r"extended[- ]release|lyophili[sz]ed powder"
)
_DOSE = re.compile(r"\d+(?:[.,]\d+)?\s*(?:mg/kg|mg/m2|mg|mcg|µg|ug|g|ml|iu|units?|%)(?![a-z])",
                   re.IGNORECASE)
# Описательные «вмешательства» — не молекулы (кейс: единица отбора — новая молекула).
DESCRIPTIVE = re.compile(
    r"\b(therapy|therapies|treatment|medication|medicine|regimen|standard|intervention|"
    r"controller|chemotherapy|corticosteroids?|antibiotics?|supplement|diet|vitamins?|"
    r"procedure|surgery|radiation|radiotherapy|care|protocol|arm|group|cohort|dose|"
    r"investigational product|study drug|comparator|physician'?s choice|androgen deprivation|"
    r"adt|anesthesia|analgesi[ac]s?|vaccination schedule)\b",
    re.IGNORECASE,
)
NON_DRUG = re.compile(
    r"^(placebo|saline|normal saline|vehicle|sham|standard of care|soc|best supportive care|"
    r"bsc|observation|no intervention|usual care|dummy|matching placebo|control)\b"
)
_SPLIT = re.compile(r"\s*(?:\+| plus | and | with |/|;|,)\s*", re.IGNORECASE)


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text).strip()


def normalize(name: str) -> str:
    text = _fold(name).lower()
    text = re.sub(r"^(drug|biological|genetic)\s*:\s*", "", text)
    text = re.sub(r"\[.*?\]", " ", text)
    text = _DOSE.sub(" ", text)
    text = re.sub(r"\b(" + _SALTS + r")\b", " ", text)
    text = re.sub(r"\b(" + _FORMS + r")\b", " ", text)
    text = re.sub(r"[®™©]", "", text)
    text = re.sub(r"\b(er|xr|sr|ir|la|cr|odt|dr)\b\.?$", " ", text.strip())  # формы выпуска
    text = re.sub(r"\s+", " ", text).strip(" -.,;:")
    return text


def is_code(name: str) -> bool:
    return bool(_CODE.match(_fold(name)))


def key(name: str) -> str:
    """Ключ сравнения: коды без пробелов/дефисов в верхнем регистре, имена — нормализованные."""
    text = _fold(name)
    if is_code(text):
        return "code:" + re.sub(r"[\s\-]", "", text).upper()
    return "name:" + normalize(text)


_CODE_TOKEN = re.compile(r"\b([A-Za-z]{1,8}[- ]?[A-Za-z]?\d{2,8}[A-Za-z0-9]*)\b")
_NOT_CODE_WORDS = re.compile(r"^(dose|arm|cohort|group|part|day|week|covid|il|cd|pd|her|egfr|"
                             r"kras|brca|hla|ifn|tnf|vegf|ctla|lag|tigit|glp|gip)\d*$", re.I)


def extract_code(text: str) -> str | None:
    """Код разработки внутри «грязного» названия: «investigational drug: HLX37 dose1» → HLX37,
    «NKTR-255 at 3.0 mcg/kg» → NKTR-255, «CT-868 pen injector» → CT-868."""
    for m in _CODE_TOKEN.finditer(_fold(text)):
        token = m.group(1)
        letters = re.match(r"[A-Za-z]+", token).group(0)
        if _NOT_CODE_WORDS.match(token) or _NOT_CODE_WORDS.match(letters):
            continue
        return token.upper()
    return None


def clean_component(chunk: str) -> str:
    chunk = re.sub(r"^(and|or|with|plus)\s+", "", chunk.strip(), flags=re.I)
    chunk = re.sub(r"^(investigational (drug|product)|study drug|drug|biological)\s*:\s*", "",
                   chunk, flags=re.I)
    chunk = re.split(r"\s+-\s+|\s+at\s+\d|\s+dose\s*\d|\s+dose\b", chunk, flags=re.I)[0]
    if not is_code(chunk):
        code = extract_code(chunk)
        if code:
            return code
    return chunk.strip()


def split_components(name: str) -> list[str]:
    """Комбинации («A + B», «A plus B», «A/B», «A, and B») → очищенные компоненты."""
    text = _fold(name)
    parts = []
    text = _DOSE.sub(" ", re.sub(r"\(.*?\)", "", text))  # «3.0 mcg/kg» не делим по «/»
    for chunk in _SPLIT.split(text):
        chunk = clean_component(chunk)
        if chunk and (is_code(chunk) or len(normalize(chunk)) >= 3):
            parts.append(chunk)
    return parts or [text]


# Основы МНН (WHO INN / USAN stems): признак новой молекулы, если нет кода разработки.
INN_STEM = re.compile(
    r"(mab|tug|bart|mig|cept|kinra|tinib|nib|ciclib|parib|lisib|rafenib|degib|tide|glipron|"
    r"gliflozin|gliptin|sartan|buvir|previr|asvir|tegravir|vir|stat|dustat|orexant|leucel|"
    r"gene|vec|siran|rsen|xaban|gatran|zomib|tecan|taxel|vedotin|tansine|mafodotin|deruxtecan|"
    r"agon|melagon|cogene|bep|plase|ase|alfa|beta|pegol|fusp|kibart|ciguat|liflozin|dacog|"
    r"tamab|tamig|lutamide|terone|setron|ctide|fenib|metinib|sertib|tirsen|lirsen|dirsen|"
    r"redir|copan|filcel|lecel|mogene|dotin|tecan)$"
)


def looks_novel(name: str, aliases: list[str]) -> bool:
    if any(is_code(a) for a in aliases):
        return True
    return any(INN_STEM.search(normalize(a).replace(" ", "")) for a in aliases
               if not is_non_drug(a) and len(normalize(a).split()) <= 3)


def parenthetical(name: str) -> list[str]:
    return [m.strip() for m in re.findall(r"\(([^)]{2,60})\)", _fold(name)) if m.strip()]


def is_non_drug(name: str) -> bool:
    norm = normalize(name)
    if NON_DRUG.match(norm) or norm in {"", "drug", "a", "b"}:
        return True
    if re.search(r"placebo|\bcontrol\s*\d*\b|\bsham\b|\bvehicle\b|matching", norm):
        return True
    if is_code(name):
        return False
    if len(norm) < 4:  # аббревиатуры вроде «ics», «adt» — не МНН
        return True
    # Длинные описания, классы («PD-1 inhibitor») и общие слова — не названия молекул.
    if re.search(r"\b(inhibitors?|agonists?|antagonists?|blockers?|modulators?|"
                 r"active ingredients?|softgel|combination)\b", norm):
        return True
    return bool(DESCRIPTIVE.search(norm)) or len(norm.split()) > 4


def pretty(name: str) -> str:
    """Отображаемое имя: коды как есть, названия — нормализованные (без солей и дозировок)."""
    return _fold(name) if is_code(name) else normalize(name)


class UnionFind:
    def __init__(self):
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        if ra > rb:
            ra, rb = rb, ra
        self.parent[rb] = ra
        return True


def load_alias_dictionary(path: Path | None = None) -> list[list[str]]:
    path = path or REFERENCE / "aliases.json"
    if not path.exists():
        return []
    return [group["names"] for group in json.loads(path.read_text(encoding="utf-8"))["groups"]]


def load_known_drugs(path: Path | None = None) -> set[str]:
    """Ключи препаратов, уже одобренных в США до периода (из openFDA, scripts/build_known)."""
    path = path or REFERENCE / "known_approved_us.json"
    if not path.exists():
        return set()
    return {key(n) for n in json.loads(path.read_text(encoding="utf-8"))["names"]}


_known_names_cache: dict[int, list[str]] = {}


def known_match(keys: set[str], known: set[str]) -> str | None:
    """Точное совпадение ключа или близкое написание (опечатки в CT.gov: «paclitaxell»)."""
    import difflib

    for k in keys:
        if k in known:
            return k
        # «acyclovir-penciclovir»: комбинация уже одобренных веществ — не новая молекула.
        if k.startswith("name:") and re.search(r"[-/]", k[5:]):
            parts = [x for x in re.split(r"[-/ ]+", k[5:]) if x]
            if len(parts) > 1 and all("name:" + x in known for x in parts):
                return k
    names = _known_names_cache.setdefault(
        id(known), sorted(n for n in known if n.startswith("name:"))
    )
    for k in keys:
        if k.startswith("name:") and len(k) >= 12:
            close = difflib.get_close_matches(k, names, n=1, cutoff=0.93)
            if close:
                return close[0]
    return None


MODALITY_RULES = [
    ("cell_gene", r"car[- ]?t|autoleucel|-cel\b|\bcel\b|cell therapy|t[- ]cell|nk cell|"
                  r"stem cell|aav|gene therapy|lentivir|crispr|vector|mrna|sirna|antisense|"
                  r"oligonucleotide|-gene |vec\b|\w+(rsen|siran)\b"),
    ("antibody", r"mab\b|mab |(tug|bart|mig|tamab|cept)\b|antibod|bispecific|adc\b|vedotin|"
                 r"deruxtecan|govitecan|mafodotin|tansine"),
    ("peptide", r"(tide|relin|pressin|tocin)\b|peptide|glp-1"),
]


TEXT_MODALITY = [
    ("cell_gene", r"car-?t\b|chimeric antigen|cell therapy|gene therapy|aav|sirna|antisense|mrna"),
    ("antibody", r"antibod|bispecific|\badc\b|fc[- ]fusion|fusion protein|nanobod"),
    ("peptide", r"\bpeptide\b|glp-1 receptor agonist"),
    ("small_molecule", r"small[- ]molecule|oral(ly)? (administered|tablet|capsule)|\btablets?\b|"
                       r"\bcapsules?\b"),
]


def guess_modality(names: list[str], intervention_types: set[str], context: str = "") -> str:
    """Сначала по названию (основы МНН), затем по тексту исследования (название, резюме),
    затем по типу вмешательства. Код без признаков → unknown (fit не выдумываем)."""
    text = " ".join(n.lower() for n in names)
    for modality, pattern in MODALITY_RULES:
        if re.search(pattern, text):
            return modality
    ctx = context.lower()
    if any(not is_code(n) for n in names) and not ctx:
        pass
    for modality, pattern in TEXT_MODALITY:
        if ctx and re.search(pattern, ctx):
            return modality
    if "GENETIC" in intervention_types:
        return "cell_gene"
    if "BIOLOGICAL" in intervention_types:
        return "biologic_other"
    if all(is_code(n) for n in names):
        return "unknown"
    return "small_molecule"


AREA_RULES = [
    ("oncology", r"cancer|carcinom|tumou?r|neoplas|lymphom|leuk|myelom|sarcom|melanom|glioma|"
                 r"blastoma|malignan|metasta|nsclc|myelodysplas"),
    ("metabolic", r"diabet|obes|overweight|nash|mash|steatohep|dyslipid|hypercholest|metabolic"),
    ("neuro", r"alzheim|parkinson|dementia|amyotroph|als\b|multiple sclerosis|epilep|migraine|"
              r"huntington|neuropath|schizo|depress|psychi"),
    ("immunology", r"arthritis|psoria|dermatitis|eczema|colitis|crohn|lupus|asthma|urticaria|"
                   r"sjogren|vasculitis|myasthenia|alopecia|hidradenitis"),
    ("cardio", r"heart|cardi|hypertens|atrial|thrombo|stroke|coronary|lipoprotein"),
    ("infectious", r"infect|hiv|hepatitis b|hepatitis c|covid|influenza|viral|bacter|fung|"
                   r"tubercul|rsv|malaria"),
    ("hematology_rare", r"hemophil|sickle|thalass|anemi|amyloidosis|fabry|gaucher|pompe|"
                        r"duchenne|spinal muscular|rare"),
    ("ophthalmology", r"macular|retin|glaucom|uveitis|eye"),
    ("respiratory", r"copd|pulmonary|cystic fibrosis|idiopathic pulmonary"),
    ("nephrology", r"kidney|renal|nephr|iga"),
]


def guess_areas(conditions: list[str]) -> list[str]:
    text = " ".join(c.lower() for c in conditions)
    areas = [area for area, pattern in AREA_RULES if re.search(pattern, text)]
    return areas or ["other"]


PHASE_ORDER = {
    None: 0,
    "Phase 1 (early)": 1,
    "Phase 1": 2,
    "Phase 1/2": 3,
    "Phase 2": 4,
    "Phase 2/3": 5,
    "Phase 3": 6,
    "Phase 4": 7,
    "Registration": 8,
}


def resolve(
    events: list[Event],
    alias_groups: list[list[str]] | None = None,
    known: set[str] | None = None,
) -> tuple[list[Candidate], list[dict]]:
    """Сгруппировать события в кандидатов. Возвращает (кандидаты, очередь ручной проверки)."""
    alias_groups = alias_groups if alias_groups is not None else load_alias_dictionary()
    known = known if known is not None else load_known_drugs()
    uf = UnionFind()
    evidence: dict[tuple[str, str], str] = {}
    display: dict[str, set[str]] = defaultdict(set)

    def link(a: str, b: str, why: str):
        ka, kb = key(a), key(b)
        display[ka].add(pretty(a))
        display[kb].add(pretty(b))
        if uf.union(ka, kb):
            evidence[(ka, kb)] = why

    for group in alias_groups:
        for other in group[1:]:
            link(group[0], other, "словарь алиасов (reference/aliases.json)")

    components_by_event: dict[str, list[str]] = {}
    primary_display: set[str] = set()
    combo_flags: dict[str, list[bool]] = defaultdict(list)
    for ev in events:
        comps: list[str] = []
        other_names = ev.details.get("intervention_other_names", {})
        for name in ev.interventions:
            parts = [p for p in split_components(name) if not is_non_drug(p)]
            aliases_in_parens = [a for a in parenthetical(name) if not is_non_drug(a)]
            for part in parts:
                k = key(part)
                display[k].add(pretty(part))
                primary_display.add(pretty(part))
                uf.find(k)
                comps.append(k)
                combo_flags[k].append(len(parts) > 1)
            if len(parts) == 1:
                for alias in aliases_in_parens + list(other_names.get(name, [])):
                    if not is_non_drug(alias) and len(split_components(alias)) == 1:
                        link(parts[0], alias, f"otherNames/скобки в {ev.source.record_id}")
        components_by_event[ev.id] = comps

    groups: dict[str, list[Event]] = defaultdict(list)
    for ev in events:
        roots = sorted({uf.find(k) for k in components_by_event[ev.id]})
        ev.candidate_ids = roots
        for root in roots:
            groups[root].append(ev)

    members: dict[str, set[str]] = defaultdict(set)
    for k in list(uf.parent):
        members[uf.find(k)].add(k)

    candidates = []
    root_to_id: dict[str, str] = {}
    used_ids: set[str] = set()
    for root, evs in groups.items():
        keys = members[root]
        names = sorted({n for k in keys for n in display[k]})
        inn_like = sorted(
            (n for n in names if not is_code(n) and re.fullmatch(r"[A-Za-z][A-Za-z \-]{3,}", n)),
            # МНН (по стеме ВОЗ) важнее торгового названия одобрения FDA
            key=lambda n: (not INN_STEM.search(n.lower()), n not in primary_display,
                           len(n.split()), len(n)),
        )
        codes = sorted(n for n in names if is_code(n))
        name = (inn_like[0].lower() if inn_like else (codes[0] if codes else names[0]))
        conditions = sorted({c for e in evs for c in e.conditions})
        itypes = {
            t
            for e in evs
            for n, t in e.details.get("intervention_types", {}).items()
            if any(uf.find(key(p)) == root for p in split_components(n))
        }
        max_phase = max((e.phase for e in evs), key=lambda ph: PHASE_ORDER.get(ph, 0))
        ev_ids = sorted(e.id for e in evs)
        merge = [
            {"a": a, "b": b, "why": why}
            for (a, b), why in sorted(evidence.items())
            if uf.find(a) == root
        ]
        slug = name.replace(" ", "-") if inn_like else root.split(":", 1)[1].replace(" ", "-")
        if slug in used_ids:
            slug = root.split(":", 1)[1].replace(" ", "-")
        used_ids.add(slug)
        root_to_id[root] = slug
        cand = Candidate(
            id=slug,
            name=name,
            aliases=names,
            modality=guess_modality(names, itypes, " ".join(
                (e.title + " " + e.details.get("brief_summary", ""))[:2000] for e in evs[:3])),
            novel=looks_novel(name, names),
            areas=guess_areas(conditions),
            conditions=conditions[:30],
            sponsors=sorted({e.sponsor for e in evs if e.sponsor}),
            sponsor_classes=sorted({e.sponsor_class for e in evs if e.sponsor_class}),
            countries=sorted({c for e in evs for c in e.countries}),
            max_phase=max_phase,
            trial_ids=sorted({e.source.record_id for e in evs if e.source.name == "ctgov"}),
            event_ids=ev_ids,
            merge_evidence=merge,
            combination_only=all(combo_flags.get(k, [False])[0] for k in keys if k in combo_flags)
            and any(k in combo_flags for k in keys),
            known_approved_us=known_match(keys, known) is not None,
        )
        match = known_match(keys, known)
        if match and match not in keys:
            cand.flags.append(f"похоже на одобренный в США препарат: {match.split(':', 1)[1]}")
        candidates.append(cand)
    for ev in events:
        ev.candidate_ids = sorted({root_to_id.get(r, r) for r in ev.candidate_ids})
    candidates.sort(key=lambda c: c.id)
    review_queue = near_duplicate_pairs(candidates)
    return candidates, review_queue


def near_duplicate_pairs(candidates: list[Candidate], limit: int = 50) -> list[dict]:
    """Подозрительные пары без доказательства склейки: общий спонсор и похожий код/имя.
    Не склеиваются автоматически — уходят на ручную проверку (видно в отчёте среза)."""
    out = []
    by_sponsor: dict[str, list[Candidate]] = defaultdict(list)
    for c in candidates:
        for s in c.sponsors:
            by_sponsor[s].append(c)
    seen = set()
    for sponsor, cands in by_sponsor.items():
        for i, a in enumerate(cands):
            for b in cands[i + 1 :]:
                pair = tuple(sorted((a.id, b.id)))
                if pair in seen:
                    continue
                pa = re.sub(r"\d", "", a.id)[:4]
                pb = re.sub(r"\d", "", b.id)[:4]
                if pa and pa == pb and set(a.areas) & set(b.areas):
                    seen.add(pair)
                    out.append(
                        {"a": a.id, "b": b.id, "why": f"общий спонсор {sponsor}, похожий префикс"}
                    )
    return out[:limit]
