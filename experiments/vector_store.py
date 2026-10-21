"""Persist experimental embeddings in rag_lab, never alter the shared news contract."""

import argparse
import hashlib
import json
import math
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.config import get_settings


def vector_literal(values):
    if not values or not all(math.isfinite(v) for v in values):
        raise ValueError("Invalid embedding")
    return "[" + ",".join(str(float(v)) for v in values) + "]"


def encoding_identity(name, metadata):
    keys = (
        "repository",
        "revision",
        "dimension",
        "dtype",
        "pooling",
        "document_prefix",
        "profile_prefix",
        "max_length",
        "model_context_limit",
        "overflow_policy",
        "chunk_pooling",
        "engine",
        "quantization",
        "tokenizer_revision",
    )
    configuration = {"model_key": name, **{key: metadata.get(key) for key in keys}}
    canonical = json.dumps(configuration, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest(), canonical


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path, default=Path("data/rag-experiments/profiles"))
    parser.add_argument("--corpus", type=Path, default=Path("data/rag-experiments/corpus.json"))
    args = parser.parse_args()
    url = get_settings().database_url
    if make_url(url).database != "alpha_hack_rag":
        raise ValueError("Only the local alpha_hack_rag sandbox is allowed")
    result = json.loads((args.run / "profile-results.json").read_text(encoding="utf-8"))
    if hashlib.sha256(args.corpus.read_bytes()).hexdigest() != result["corpus_sha256"]:
        raise ValueError(
            "Corpus changed since embedding; refuse to attach vectors to different rows"
        )
    corpus = json.loads(args.corpus.read_text(encoding="utf-8-sig"))
    engine = create_engine(url)
    checks = {}
    with engine.begin() as connection:
        connection.execute(text("CREATE SCHEMA IF NOT EXISTS rag_lab"))
        connection.execute(
            text("""
            CREATE TABLE IF NOT EXISTS rag_lab.encoding_configs (
              encoding_key TEXT PRIMARY KEY, configuration JSONB NOT NULL
            )
        """)
        )
        connection.execute(
            text("""
            CREATE TABLE IF NOT EXISTS rag_lab.news_vectors_v2 (
              news_id UUID REFERENCES public.news(id) ON DELETE CASCADE,
              encoding_key TEXT REFERENCES rag_lab.encoding_configs(encoding_key),
              embedding vector NOT NULL,
              PRIMARY KEY (news_id, encoding_key)
            )
        """)
        )
        for name, model_result in result["models"].items():
            if "dimension" not in model_result["metadata"]:
                continue
            payload = json.loads((args.run / name / f"{name}-vectors.json").read_text())
            metadata = model_result["metadata"]
            encoding_key, configuration = encoding_identity(name, metadata)
            connection.execute(
                text("""INSERT INTO rag_lab.encoding_configs VALUES (:key, CAST(:config AS JSONB))
                        ON CONFLICT (encoding_key) DO NOTHING"""),
                {"key": encoding_key, "config": configuration},
            )
            assert len(payload["documents"]) == len(corpus)
            parameters = []
            for news, vector in zip(corpus, payload["documents"], strict=True):
                assert len(vector) == metadata["dimension"]
                parameters.append(
                    {
                        "id": news["id"],
                        "encoding_key": encoding_key,
                        "embedding": vector_literal(vector),
                    }
                )
            connection.execute(
                text("""
                INSERT INTO rag_lab.news_vectors_v2 (news_id, encoding_key, embedding)
                VALUES (:id, :encoding_key, CAST(:embedding AS vector))
                ON CONFLICT (news_id, encoding_key)
                DO UPDATE SET embedding = EXCLUDED.embedding
            """),
                parameters,
            )
            for vector, run in zip(payload["queries"], model_result["runs"], strict=True):
                found = (
                    connection.execute(
                        text("""
                    SELECT news_id::text AS id,
                           1 - (embedding <=> CAST(:embedding AS vector)) AS score
                    FROM rag_lab.news_vectors_v2
                    WHERE encoding_key = :encoding_key
                    ORDER BY embedding <=> CAST(:embedding AS vector), news_id
                    LIMIT 5
                """),
                        {
                            "encoding_key": encoding_key,
                            "embedding": vector_literal(vector),
                        },
                    )
                    .mappings()
                    .all()
                )
                assert [r["id"] for r in found] == [r["id"] for r in run["top5"]]
                assert all(
                    abs(a["score"] - b["score"]) < 0.00001
                    for a, b in zip(found, run["top5"], strict=True)
                )
            checks[name] = {
                "encoding_key": encoding_key,
                "news_vectors": len(parameters),
                "dimension": metadata["dimension"],
                "top5_queries_agree_with_numpy": len(payload["queries"]),
            }
    (args.run / "database-validation.json").write_text(json.dumps(checks, indent=2))
    print(json.dumps(checks, indent=2))


if __name__ == "__main__":
    main()
