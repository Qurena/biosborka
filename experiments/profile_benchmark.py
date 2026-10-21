"""Profile -> news Top-5; no user query or imagined business intent."""

import argparse
import csv
import hashlib
import json
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from experiments.payment_context import payment_context
from experiments.profiles import build_profile, field, profile_text
from experiments.retrieval import MODELS, dense, metrics, ranked, read_json


def load_inputs(args):
    if args.companies_csv:
        with args.companies_csv.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream, delimiter=";"))
        selected = []
        for row in rows:
            p = build_profile(row)
            if not p["company_id"] or p["company_id"] == "U_428697" or not p["industry"]:
                continue
            if p["client_status"] and p["client_status"].casefold() != "client":
                continue
            if args.company_ids and p["company_id"] not in args.company_ids:
                continue
            if not args.company_ids and (p["revenue_2025_rub"] or 0) <= 15_000_000_000:
                continue  # Entity-level sampling only, not an assertion about group segmentation.
            if not args.company_ids and p["industry"] in {
                r["profile"]["industry"] for r in selected
            }:
                continue
            selected.append({"id": p["company_id"], "company": row, "profile": p})
            if len(selected) == args.limit:
                break
        if not selected:
            raise ValueError("No eligible profiles; verify cleaned CSV headers and selection")
        if args.payments_csv:
            companies = {field(r, "SYNTHETIC_U"): r for r in rows}
            with args.payments_csv.open(encoding="utf-8-sig", newline="") as stream:
                flows = payment_context(
                    csv.DictReader(stream, delimiter=";"), [r["id"] for r in selected], companies
                )
            for row in selected:
                row["profile"]["financial_links"] = flows[row["id"]]
        if args.persons_csv:
            with args.persons_csv.open(encoding="utf-8-sig", newline="") as stream:
                links = list(csv.DictReader(stream, delimiter=";"))
            for row in selected:
                persons = sorted(
                    {
                        field(link, "SYNTHETIC_F")
                        for link in links
                        if field(link, "SYNTHETIC_U") == row["id"] and field(link, "SYNTHETIC_F")
                    }
                )
                row["profile"]["observed_linked_person_count"] = len(persons)
                if persons:
                    row["profile"]["recipient_id"] = persons[0]
                    row["profile"]["recipient_selection"] = "First observed anonymous link for demo"
                    row["profile"]["recipient_other_company_ids"] = sorted(
                        {
                            field(link, "SYNTHETIC_U")
                            for link in links
                            if field(link, "SYNTHETIC_F") == persons[0]
                            and field(link, "SYNTHETIC_U") != row["id"]
                        }
                    )
        return (
            selected,
            "REAL_CLEANED_CSV",
            hashlib.sha256(args.companies_csv.read_bytes()).hexdigest(),
        )
    fixture = read_json(args.fixtures)
    rows = fixture["profiles"]
    for row in rows:
        row["profile"] = build_profile(row["company"], row.get("recipient"))
    return rows, fixture["status"], hashlib.sha256(args.fixtures.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--companies-csv", type=Path)
    source.add_argument("--fixtures", type=Path)
    parser.add_argument("--payments-csv", type=Path)
    parser.add_argument("--persons-csv", type=Path)
    parser.add_argument("--company-ids", nargs="*")
    parser.add_argument("--limit", type=int, default=6)
    parser.add_argument("--models", nargs="+", choices=list(MODELS), default=["e5-small", "bge-m3"])
    parser.add_argument(
        "--max-length", type=int, help="Explicit ablation cap; default: model limit"
    )
    parser.add_argument("--overflow", choices=["chunk", "truncate"], default="chunk")
    parser.add_argument(
        "--variants",
        nargs="+",
        choices=[
            "industry",
            "business",
            "countries",
            "all-fields-control",
            "core",
            "financial-links",
            "facts",
            "full-context",
        ],
    )
    parser.add_argument("--corpus", type=Path, default=Path("data/rag-experiments/corpus.json"))
    parser.add_argument("--output", type=Path, default=Path("data/rag-experiments/profiles"))
    args = parser.parse_args()
    if (args.payments_csv or args.persons_csv) and not args.companies_csv:
        parser.error("Observed financial/person links require real cleaned company rows")
    rows, status, source_sha = load_inputs(args)
    corpus = read_json(args.corpus)
    args.output.mkdir(parents=True, exist_ok=True)
    documents = [r["title"] + "\n" + r["text"] for r in corpus]
    inputs = []
    variants = args.variants or ["industry", "business", "countries", "all-fields-control", "core"]
    if not args.variants and args.payments_csv:
        variants.append("financial-links")
    for variant in variants:
        for row in rows:
            text = (
                json.dumps(
                    {"company": row["company"], "recipient": row.get("recipient", {})},
                    ensure_ascii=False,
                    sort_keys=True,
                )
                if variant == "all-fields-control"
                else profile_text(row["profile"], variant)
            )
            inputs.append({"profile_id": row["id"], "variant": variant, "text": text})
    result = {
        "source_status": status,
        "source_sha256": source_sha,
        "corpus_sha256": hashlib.sha256(args.corpus.read_bytes()).hexdigest(),
        "profiles": rows,
        "inputs": inputs,
        "models": {},
    }
    for name in args.models:
        model_out = args.output / name
        model_out.mkdir(exist_ok=True)
        scores, metadata = dense(
            name,
            documents,
            [i["text"] for i in inputs],
            Path("data/models"),
            model_out,
            max_length=args.max_length,
            overflow=args.overflow,
        )
        order = ranked(scores)
        runs = []
        for row_index, (entry, indices) in enumerate(zip(inputs, order, strict=True)):
            runs.append(
                {
                    **entry,
                    "top5": [
                        {**corpus[int(index)], "score": float(scores[row_index, index])}
                        for index in indices[:5]
                    ],
                }
            )
        result["models"][name] = {"metadata": metadata, "runs": runs}
        if all("relevant" in row for row in rows):
            result["models"][name]["fixture_metrics_only"] = {
                variant: metrics(order[offset : offset + len(rows)], rows, corpus)["mean"]
                for offset, variant in zip(
                    range(0, len(inputs), len(rows)),
                    variants,
                    strict=True,
                )
            }
        print(
            name,
            json.dumps(
                {k: v for k, v in metadata.items() if not k.endswith(("_token_lengths", "_chunks"))}
            ),
            flush=True,
        )
    # A corpus-independent lexical control, without invented business questions.
    core_inputs = [i for i in inputs if i["variant"] == "core"]
    controls = []
    if core_inputs:
        lexical = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)
        matrix = lexical.fit_transform(documents)
        lexical_scores = (lexical.transform([i["text"] for i in core_inputs]) @ matrix.T).toarray()
        lexical_order = ranked(lexical_scores)
        controls.append(("tfidf-core", lexical_scores))
    if "bge-m3" in args.models and "core" in variants:
        vectors = np.load(args.output / "bge-m3/bge-m3.npz")
        offset = variants.index("core") * len(rows)
        core_scores = vectors["queries"][offset : offset + len(rows)] @ vectors["documents"].T
        hybrid_scores = np.zeros_like(lexical_scores)
        for order in (lexical_order, ranked(core_scores)):
            for row_index, indices in enumerate(order):
                for rank, index in enumerate(indices[:20], 1):
                    hybrid_scores[row_index, index] += 1 / (60 + rank)
        controls.append(("hybrid-rrf", hybrid_scores))
    for name, similarity in controls:
        runs = []
        for row_index, (entry, indices) in enumerate(
            zip(core_inputs, ranked(similarity), strict=True)
        ):
            runs.append(
                {
                    **entry,
                    "top5": [
                        {**corpus[int(index)], "score": float(similarity[row_index, index])}
                        for index in indices[:5]
                    ],
                }
            )
        result["models"][name] = {"metadata": {"method": name}, "runs": runs}
    (args.output / "profile-results.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for name, value in result["models"].items():
        print(name, json.dumps(value.get("fixture_metrics_only", {})), flush=True)


if __name__ == "__main__":
    main()
