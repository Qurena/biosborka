"""Download pinned non-generative models once, then verify weights without Torch."""

import argparse
import hashlib
import json
from pathlib import Path

from app.ml.reranker import RERANKER_KEYS, make_scorer
from app.ml.retriever import REPOSITORY, REVISION, Encoder
from app.ml.settings import PipelineSettings


def verify(directory, expected):
    for name, digest in expected.items():
        with (directory / name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"Pinned weight checksum mismatch: {name}")
    for name in ("config.json", "tokenizer.json", "tokenizer_config.json"):
        if not (directory / name).is_file():
            raise ValueError(f"Missing local model configuration: {name}")


def prepare(directory, repository, revision, expected, download):
    if download:
        from huggingface_hub import snapshot_download

        snapshot_download(
            repo_id=repository,
            revision=revision,
            local_dir=directory,
            allow_patterns=[
                "*.json",
                "*.safetensors",
                "*.model",
                "*.jinja",
                "vocab.txt",
                "merges.txt",
            ],
        )
    verify(directory, expected)


def main():
    defaults = PipelineSettings()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models-dir", type=Path, default=defaults.models_dir)
    parser.add_argument("--reranker", choices=["none", *RERANKER_KEYS], default=defaults.reranker)
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    encoder = Encoder(args.models_dir / "rosberta")
    prepare(
        encoder.directory,
        REPOSITORY,
        REVISION,
        {"model.safetensors": encoder.configuration["weights_sha256"]},
        args.download,
    )
    if args.reranker != "none":
        scorer = make_scorer(args.models_dir, args.reranker)
        prepare(
            scorer.directory,
            scorer.configuration["repository"],
            scorer.configuration["revision"],
            scorer.configuration["weights_sha256"],
            args.download,
        )
    print(json.dumps({"status": "verified", "reranker": args.reranker, "weights_loaded": False}))


if __name__ == "__main__":
    main()
