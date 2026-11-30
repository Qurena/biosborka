"""Aggregate results/*.json into results/summary.md (sorted by composite score)."""

import json
from pathlib import Path

HERE = Path(__file__).parent
rows = [
    json.loads(p.read_text(encoding="utf-8")) for p in sorted((HERE / "results").glob("*.json"))
]


def composite(r):
    # Weights reflect the radar: dedup/merge across languages (T1) and lens retrieval with a
    # Russian query (T2 ru) matter most; parity across doc languages; aliases are a minor signal.
    return (
        0.35 * r["t1"]["acc1"]
        + 0.35 * r["t2"]["ru"]["map"]
        + 0.15 * (1 - r["t2"]["ru"]["lang_gap"])
        + 0.15 * (r["t3"]["zh"] + r["t3"]["ja"] + r["t3"]["ru"]) / 3
    )


rows.sort(key=composite, reverse=True)
lines = [
    "| # | Модель | Парам., M | Dim | T1 acc@1 (все пары) | T1 acc@1 (пары с zh/ja) | T1 MRR | "
    "Ошибки T1: тот же препарат / другой | T2 MAP (RU-запрос) | T2 MAP (EN-запрос) | "
    "T2 MAP по языку док. en/zh/ja/ru (RU-запрос) | Разрыв языков | T3 zh/ja/ru/код → INN | "
    "Док/с CPU | Итог |",
    "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
]
for i, r in enumerate(rows, 1):
    pl = r["t2"]["ru"]["map_by_doc_lang"]
    lines.append(
        f"| {i} | `{r['hf_id']}` | {r['params_m']} | {r['dim']} | {r['t1']['acc1']:.3f} | "
        f"{r['t1']['acc1_with_zh_ja']:.3f} | {r['t1']['mrr']:.3f} | "
        f"{r['t1']['errors_same_drug_other_event']} / {r['t1']['errors_other_drug']} | "
        f"{r['t2']['ru']['map']:.3f} | {r['t2']['en']['map']:.3f} | "
        f"{pl['en']:.2f}/{pl['zh']:.2f}/{pl['ja']:.2f}/{pl['ru']:.2f} | "
        f"{r['t2']['ru']['lang_gap']:.3f} | "
        f"{r['t3']['zh']:.2f}/{r['t3']['ja']:.2f}/{r['t3']['ru']:.2f}/{r['t3']['code']:.2f} | "
        f"{r['docs_per_s']} | **{composite(r):.3f}** |"
    )
(HERE / "results" / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
print("\n".join(lines))
