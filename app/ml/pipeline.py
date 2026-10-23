"""One execution path, called by CLI and backend workers on any deployment host."""

import gc
import sys
from datetime import UTC, datetime

from app.ml.embedding_cache import CachedEncoder
from app.ml.retriever import Encoder, retrieve
from app.ml.settings import PipelineSettings


def release_memory(device):
    gc.collect()
    torch = sys.modules.get("torch")
    if device == "cuda" and torch is not None:
        torch.cuda.empty_cache()


def run_pipeline(profile, news, options: PipelineSettings, on_progress=None, context_tokens=None):
    """Use already authorized inputs; caller owns DB, output storage and HTTP DTOs."""
    encoder = CachedEncoder(
        Encoder(options.models_dir / "rosberta", options.device),
        options.cache_dir / "embeddings",
        allow_inference=not options.cache_only,
    )
    retrieval = retrieve(
        profile, news, encoder, options.cache_dir, candidate_count=options.candidate_count
    )
    encoding_runtime = {**encoder.stats, "weights_loaded": encoder.encoder.model is not None}
    del encoder
    release_memory(options.device)
    result = {
        "profile": profile,
        "retrieval": retrieval,
        "news": news,
        "generated_at": datetime.now(UTC).isoformat(),
        "encoding_runtime": encoding_runtime,
    }

    def publish_progress():
        if on_progress is not None:
            on_progress(result)

    publish_progress()
    if options.reranker != "none":
        from app.ml.reranker import QwenScorer, rerank
        from app.ml.score_cache import CachedScorer

        scorer = CachedScorer(
            QwenScorer(
                options.models_dir,
                options.reranker,
                options.device,
                options.reranker_query_mode,
            ),
            options.cache_dir / "reranker-scores",
            allow_inference=not options.cache_only,
        )
        result["retrieval"] = rerank(profile, retrieval, news, scorer)
        del scorer
        release_memory(options.device)
        publish_progress()
    if options.generate:
        from app.ml.generation import generate

        result["digest"] = generate(
            profile, result["retrieval"], news, review=options.review, context_tokens=context_tokens
        )
        publish_progress()
    return result
