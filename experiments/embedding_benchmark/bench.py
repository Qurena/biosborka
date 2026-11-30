"""Cross-lingual (en/zh/ja/ru) embedding benchmark for the BIO radar case.

Usage:  python bench.py <model_key>      -> results/<model_key>.json
Tasks:
  T1 event matching   : same clinical/regulatory event written in another language must rank #1
                        among all 24 events of that language
                        (hard negatives: same drug, other event).
  T2 lens retrieval   : Russian / English "lens" query -> all 96 docs;
                        MAP overall and per doc language.
  T3 alias matching   : zh/ja/ru drug name or development code -> English INN among 16 real INNs.
  Speed               : docs/sec on CPU for the 96 event docs, load time.
"""

import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).parent
LANGS = ["en", "zh", "ja", "ru"]
RET_TASK = "Given a search query, retrieve relevant clinical trial and drug regulatory news"
STS_TASK = "Retrieve semantically similar text"
BITEXT_TASK = "Retrieve parallel sentences"


def inst(task):
    return f"Instruct: {task}\nQuery: "


# q = retrieval query, d = retrieval document, s = symmetric (applied to both sides)
MODELS = {
    "rosberta": dict(
        id="ai-forever/ru-en-RoSBERTa", q="search_query: ", d="search_document: ", s="paraphrase: "
    ),
    "bge-m3": dict(id="BAAI/bge-m3", q="", d="", s=""),
    "me5-large-instruct": dict(
        id="intfloat/multilingual-e5-large-instruct", q=inst(RET_TASK), d="", s=inst(STS_TASK)
    ),
    "gte-multilingual-base": dict(
        id="Alibaba-NLP/gte-multilingual-base", q="", d="", s="", remote=True
    ),
    "arctic-l-v2": dict(id="Snowflake/snowflake-arctic-embed-l-v2.0", q="query: ", d="", s=""),
    "qwen3-emb-0.6b": dict(
        id="Qwen/Qwen3-Embedding-0.6B", q=inst(RET_TASK), d="", s=inst(STS_TASK)
    ),
    "harrier-270m": dict(
        id="microsoft/harrier-oss-v1-270m", q=inst(RET_TASK), d="", s=inst(STS_TASK)
    ),
    "harrier-0.6b": dict(
        id="microsoft/harrier-oss-v1-0.6b", q=inst(RET_TASK), d="", s=inst(STS_TASK)
    ),
    "granite-311m-r2": dict(
        id="ibm-granite/granite-embedding-311m-multilingual-r2", q="", d="", s=""
    ),
    "granite-97m-r2": dict(
        id="ibm-granite/granite-embedding-97m-multilingual-r2", q="", d="", s=""
    ),
    "embeddinggemma-2": dict(
        id="google/embeddinggemma-2",
        q="task: search result | query: ",
        d="title: none | text: ",
        s="task: sentence similarity | query: ",
    ),
}


def ap(scores, relevant):
    order = np.argsort(-scores, kind="stable")
    hits, total = 0, 0.0
    for rank, idx in enumerate(order, 1):
        if idx in relevant:
            hits += 1
            total += hits / rank
    return total / max(1, len(relevant))


def main(key):
    cfg = MODELS[key]
    import torch
    from sentence_transformers import SentenceTransformer

    torch.set_num_threads(max(1, torch.get_num_threads()))
    data = json.loads((HERE / "data" / "events.json").read_text(encoding="utf-8"))
    events, drugs = data["events"], data["drugs"]

    t0 = time.perf_counter()
    model = SentenceTransformer(
        cfg["id"],
        device="cpu",
        trust_remote_code=cfg.get("remote", False),
        model_kwargs={"dtype": torch.float32},
    )
    model.max_seq_length = 512
    load_s = time.perf_counter() - t0

    def enc(texts, prompt):
        return model.encode(
            [prompt + t for t in texts],
            normalize_embeddings=True,
            batch_size=8,
            convert_to_numpy=True,
        )

    # ---- speed + doc vectors (retrieval documents) ----
    docs = [(e, lang) for lang in LANGS for e in events]
    doc_texts = [e[lang] for e, lang in docs]
    enc(doc_texts[:4], cfg["d"])  # warm-up
    t0 = time.perf_counter()
    D = enc(doc_texts, cfg["d"])
    speed = len(doc_texts) / (time.perf_counter() - t0)

    # ---- T1 cross-lingual event matching (symmetric prompt both sides) ----
    S = {lang: enc([e[lang] for e in events], cfg["s"]) for lang in LANGS}
    t1 = {}
    confusion_same_drug = confusion_other_drug = 0
    for a in LANGS:
        for b in LANGS:
            if a == b:
                continue
            sim = S[a] @ S[b].T
            top1 = sim.argmax(axis=1)
            ranks = [
                (np.argsort(-sim[i], kind="stable").tolist().index(i) + 1)
                for i in range(len(events))
            ]
            for i, j in enumerate(top1):
                if j != i:
                    if events[j]["drug"] == events[i]["drug"]:
                        confusion_same_drug += 1
                    else:
                        confusion_other_drug += 1
            t1[f"{a}->{b}"] = dict(
                acc1=float(np.mean(top1 == np.arange(len(events)))),
                mrr=float(np.mean([1 / r for r in ranks])),
            )
    t1_summary = dict(
        acc1=float(np.mean([v["acc1"] for v in t1.values()])),
        mrr=float(np.mean([v["mrr"] for v in t1.values()])),
        acc1_with_zh_ja=float(
            np.mean([v["acc1"] for k, v in t1.items() if "zh" in k or "ja" in k])
        ),
        errors_same_drug_other_event=confusion_same_drug,
        errors_other_drug=confusion_other_drug,
    )

    # ---- T2 lens retrieval ----
    def is_rel(lens, e):
        lab = lens["label"]
        if "type" in lab:
            return e["type"] in lab["type"]
        if "modality" in lab:
            return drugs[e["drug"]]["modality"] in lab["modality"]
        return drugs[e["drug"]]["area"] in lab["area"]

    t2 = {}
    for qlang in ["ru", "en"]:
        Q = enc([lens[qlang] for lens in data["lenses"]], cfg["q"])
        maps, per_lang = [], {lang: [] for lang in LANGS}
        for qi, lens in enumerate(data["lenses"]):
            scores = D @ Q[qi]
            rel = {i for i, (e, _) in enumerate(docs) if is_rel(lens, e)}
            maps.append(ap(scores, rel))
            for lang in LANGS:
                idx = [i for i, (_, lg) in enumerate(docs) if lg == lang]
                sub = scores[idx]
                rel_sub = {k for k, i in enumerate(idx) if i in rel}
                per_lang[lang].append(ap(sub, rel_sub))
        pl = {lang: float(np.mean(v)) for lang, v in per_lang.items()}
        t2[qlang] = dict(
            map=float(np.mean(maps)),
            map_by_doc_lang=pl,
            lang_gap=float(max(pl.values()) - min(pl.values())),
        )

    # ---- T3 alias matching ----
    items = data["aliases"]["items"]
    T = enc([it["inn"] for it in items], cfg["s"])
    t3 = {}
    for field in ["zh", "ja", "ru", "code"]:
        Qa = enc([it[field] for it in items], cfg["s"])
        t3[field] = float(np.mean((Qa @ T.T).argmax(axis=1) == np.arange(len(items))))

    out = dict(
        model=key,
        hf_id=cfg["id"],
        dim=int(D.shape[1]),
        params_m=round(sum(p.numel() for p in model.parameters()) / 1e6),
        load_s=round(load_s, 1),
        docs_per_s=round(speed, 2),
        t1=t1_summary,
        t1_pairs=t1,
        t2=t2,
        t3=t3,
    )
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / f"{key}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {k: out[k] for k in ["model", "params_m", "docs_per_s", "t1", "t3"]}, ensure_ascii=False
        )
    )
    print("T2", json.dumps(t2, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1])
