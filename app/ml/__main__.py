"""Run the ML bridge against an existing backend DB or its six-field news export."""

import argparse
import gc
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text

from app.config import Settings
from app.ml.backend import load_news, load_profile, read_news_jsonl


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--company-id", required=True)
    parser.add_argument("--role", choices=["CEO", "CFO", "OWNER"], required=True)
    parser.add_argument("--models-dir", type=Path, default=Path("data/models"))
    parser.add_argument("--cache-dir", type=Path, default=Path("data/ml-index"))
    parser.add_argument("--news-jsonl", type=Path)
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--generate", action="store_true")
    parser.add_argument(
        "--review", action="store_true", help="Optional experimental second LLM call"
    )
    parser.add_argument("--reranker", choices=["none", "reranker06", "reranker4b"], default="none")
    parser.add_argument("--reranker-query-mode", choices=["facts", "activity"], default="activity")
    parser.add_argument(
        "--candidate-count", type=int, help="Optional cosine shortlist; default all news"
    )
    parser.add_argument("--local-context-tokens", type=int)
    parser.add_argument(
        "--cache-only", action="store_true", help="Never load retrieval model weights"
    )
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError("Output exists; use a fresh path to preserve the earlier result")
    load_dotenv(args.env_file, override=True)
    settings = Settings(_env_file=None)
    engine = create_engine(settings.database_url, isolation_level="REPEATABLE READ")
    now = datetime.now(UTC)
    with engine.connect() as connection, connection.begin():
        connection.execute(text("SET TRANSACTION READ ONLY"))
        profile = load_profile(connection, args.company_id, args.role)
        news = (
            read_news_jsonl(args.news_jsonl)
            if args.news_jsonl
            else load_news(connection, now - timedelta(hours=72), now)
        )
    engine.dispose()
    from app.ml.embedding_cache import CachedEncoder
    from app.ml.retriever import Encoder, retrieve

    encoder = CachedEncoder(
        Encoder(args.models_dir / "rosberta", args.device),
        args.cache_dir / "embeddings",
        allow_inference=not args.cache_only,
    )
    retrieval = retrieve(
        profile, news, encoder, args.cache_dir, candidate_count=args.candidate_count
    )
    encoding_runtime = {**encoder.stats, "weights_loaded": encoder.encoder.model is not None}
    del encoder
    gc.collect()
    torch = sys.modules.get("torch")
    if args.device == "cuda" and torch is not None:
        torch.cuda.empty_cache()
    result = {
        "profile": profile,
        "retrieval": retrieval,
        "news": news,
        "generated_at": now.isoformat(),
        "encoding_runtime": encoding_runtime,
    }
    # Persist the complete inputs and retrieval even if generation subsequently fails.
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.reranker != "none":
        from app.ml.reranker import QwenScorer, rerank
        from app.ml.score_cache import CachedScorer

        scorer = QwenScorer(args.models_dir, args.reranker, args.device, args.reranker_query_mode)
        scorer = CachedScorer(
            scorer, args.cache_dir / "reranker-scores", allow_inference=not args.cache_only
        )
        retrieval = rerank(profile, retrieval, news, scorer)
        result["retrieval"] = retrieval
        gc.collect()
        torch = sys.modules.get("torch")
        if args.device == "cuda" and torch is not None:
            torch.cuda.empty_cache()
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.generate:
        from app.ml.generation import generate

        result["digest"] = generate(
            profile, retrieval, news, context_tokens=args.local_context_tokens, review=args.review
        )
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "news_count": len(news),
                "company_id": profile["selected_company_id"],
                "relevance_scope": "selected_company",
                "candidate_count": len(retrieval["candidates"]),
                "selected": len(retrieval["items"]),
                "output": str(args.output),
                "torch_imported": "torch" in sys.modules,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
