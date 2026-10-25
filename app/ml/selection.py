"""A wider private generation pool and a saved five-news delivery selection."""

import copy


def generation_pool(retrieval, count=30, order="reranker"):
    """Prefilter by cosine, optionally retain the reranker's order within that pool."""
    candidates = retrieval.get("candidates", retrieval["items"])
    if count < 5 or order not in {"cosine", "reranker"}:
        raise ValueError("Generation pool needs at least five candidates and a known order")
    identifiers = [row["news_id"] for row in candidates]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("Duplicate generation candidate")
    # Original cosine values remain available after cross-encoder reranking.
    cosine = sorted(candidates, key=lambda row: (-row.get("cosine_score", 0), row["news_id"]))
    chosen = cosine[:count]
    if order == "reranker":
        allowed = {row["news_id"] for row in chosen}
        chosen = [row for row in candidates if row["news_id"] in allowed]
    return {
        **copy.deepcopy(retrieval),
        "items": copy.deepcopy(chosen),
        "generation_pool": {"prefilter": "cosine", "order": order, "count": len(chosen)},
    }


def finalize_selection(profile, retrieval, pool, news, digest):
    """Only model-picked news and deterministic fillers enter delivery and chat."""
    from app.ml.generation import validate_draft

    checked = validate_draft({"cards": digest["cards"]}, profile, pool, news)
    by_id = {row["news_id"]: row for row in pool["items"]}
    model_ids = [card["news_id"] for card in checked["cards"]]
    final_ids = list(dict.fromkeys([*model_ids, *by_id]))[:5]
    return {
        **copy.deepcopy(retrieval),
        "items": [
            {**by_id[identifier], "candidate_rank": by_id[identifier].get("rank"), "rank": rank}
            for rank, identifier in enumerate(final_ids, 1)
        ],
        "generation_selection": {
            **pool["generation_pool"],
            "input_news_ids": list(by_id),
            "model_selected_news_ids": model_ids,
            "unanalysed_filler_news_ids": [i for i in final_ids if i not in model_ids],
        },
    }
