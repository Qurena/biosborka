"""Run the ML bridge against an existing backend DB or its six-field news export."""

import argparse
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text

from app.config import Settings
from app.ml.backend import load_news, load_profile, read_news_jsonl
from app.ml.pipeline import run_pipeline
from app.ml.reranker import RERANKER_KEYS
from app.ml.settings import PipelineSettings


def main():
    bootstrap = argparse.ArgumentParser(add_help=False)
    bootstrap.add_argument("--env-file", type=Path, default=Path(".env"))
    bootstrap_args, _ = bootstrap.parse_known_args()
    # Container/process variables take precedence over an optional local env file.
    load_dotenv(bootstrap_args.env_file, override=False)
    defaults = PipelineSettings()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--company-id", required=True)
    parser.add_argument("--role", choices=["CEO", "CFO", "OWNER"], required=True)
    parser.add_argument("--models-dir", type=Path, default=defaults.models_dir)
    parser.add_argument("--cache-dir", type=Path, default=defaults.cache_dir)
    parser.add_argument("--news-jsonl", type=Path)
    parser.add_argument("--device", choices=["cpu", "cuda"], default=defaults.device)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--generate", action=argparse.BooleanOptionalAction, default=defaults.generate
    )
    parser.add_argument(
        "--review",
        action=argparse.BooleanOptionalAction,
        default=defaults.review,
        help="Optional experimental second LLM call",
    )
    parser.add_argument("--reranker", choices=["none", *RERANKER_KEYS], default=defaults.reranker)
    parser.add_argument(
        "--reranker-query-mode",
        choices=["facts", "activity", "business"],
        default=defaults.reranker_query_mode,
    )
    parser.add_argument(
        "--candidate-count",
        type=int,
        default=defaults.candidate_count,
        help="Optional cosine shortlist; default all news",
    )
    parser.add_argument("--local-context-tokens", type=int)
    parser.add_argument(
        "--generation-candidate-count", type=int, default=defaults.generation_candidate_count
    )
    parser.add_argument(
        "--generation-candidate-order",
        choices=["cosine", "reranker"],
        default=defaults.generation_candidate_order,
    )
    parser.add_argument(
        "--cache-only",
        action=argparse.BooleanOptionalAction,
        default=defaults.cache_only,
        help="Never load retrieval model weights",
    )
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError("Output exists; use a fresh path to preserve the earlier result")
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
    options = PipelineSettings(
        **{name: getattr(args, name) for name in PipelineSettings.model_fields}
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)

    def persist(result):
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    result = run_pipeline(
        profile, news, options, on_progress=persist, context_tokens=args.local_context_tokens
    )
    retrieval = result["retrieval"]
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
