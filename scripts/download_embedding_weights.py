"""Resumable HTTPS Range fallback when HF CLI stalls on large pinned model files.

HF CLI downloads the small config/tokenizer files first. No VPN/system changes.
Each completed weight file is SHA-256 checked before the final filename appears.
"""

import argparse
import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import httpx

FILES = (
    (
        "rosberta",
        "ai-forever/ru-en-RoSBERTa",
        "89fb1651989adbb1cfcfdedafd7d102951ad0555",
        "model.safetensors",
        1614876488,
        "afcb28012e36e06c978c3724728dd4b307be21df273eb42453ea69a65d29148e",
    ),
    (
        "qwen3-embedding-06b",
        "Qwen/Qwen3-Embedding-0.6B",
        "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
        "model.safetensors",
        1191586416,
        "0437e45c94563b09e13cb7a64478fc406947a93cb34a7e05870fc8dcd48e23fd",
    ),
    (
        "qwen3-embedding-4b",
        "Qwen/Qwen3-Embedding-4B",
        "5cf2132abc99cad020ac570b19d031efec650f2b",
        "model-00001-of-00002.safetensors",
        4965826464,
        "e70bfe3c970523fb7ef4eddffed2254ce3f1e7150c3de2af4342de129dd756f8",
    ),
    (
        "qwen3-embedding-4b",
        "Qwen/Qwen3-Embedding-4B",
        "5cf2132abc99cad020ac570b19d031efec650f2b",
        "model-00002-of-00002.safetensors",
        3077765624,
        "ed1b87c8e9eb7e535a1a155e4fd00d9f4dba80e58a6db48a4c9f82cede7079c1",
    ),
)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fetch(task):
    entry, start, end, partial, marker = task
    _, repo, revision, name, size, _ = entry
    if marker.exists():
        return end - start + 1
    for attempt in range(5):
        try:
            with httpx.Client(follow_redirects=True, timeout=45) as client:
                with client.stream(
                    "GET",
                    f"https://huggingface.co/{repo}/resolve/{revision}/{name}",
                    headers={"Range": f"bytes={start}-{end}"},
                ) as response:
                    expected = f"bytes {start}-{end}/{size}"
                    if (
                        response.status_code != 206
                        or response.headers.get("content-range") != expected
                    ):
                        raise ValueError("Unexpected HTTP range")
                    received = 0
                    with partial.open("r+b") as stream:
                        stream.seek(start)
                        for block in response.iter_bytes():
                            stream.write(block)
                            received += len(block)
                    if received != end - start + 1:
                        raise ValueError("Short HTTP range")
            marker.write_text("ok", encoding="ascii")
            return received
        except (httpx.HTTPError, ValueError):
            if attempt == 4:
                # Never print signed redirect URLs, headers or credentials.
                raise RuntimeError(f"Failed pinned file {name}, range {start}-{end}") from None
            time.sleep(attempt + 1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    if not 1 <= args.workers <= 32:
        parser.error("workers must be 1..32")
    root = Path(__file__).resolve().parents[1] / "data/models"
    entries = FILES
    if args.manifest:
        entries = [
            (r["folder"], r["repository"], r["revision"], r["filename"], r["size"], r["sha256"])
            for r in json.loads(args.manifest.read_text(encoding="utf-8"))
        ]
    tasks, remaining, targets = [], {}, {}
    for entry in entries:
        folder, _, _, name, size, digest = entry
        target = root / folder / name
        if not target.resolve().is_relative_to(root.resolve()):
            raise ValueError("Model path escapes data/models")
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if sha256(target) != digest:
                raise ValueError(f"Existing weight checksum mismatch: {target.name}")
            print("already verified", folder, name, flush=True)
            continue
        partial = target.with_suffix(target.suffix + ".partial")
        markers = target.parent / (name + "." + digest[:12] + ".parts")
        markers.mkdir(exist_ok=True)
        if not partial.exists():
            with partial.open("wb") as stream:
                stream.truncate(size)
        if partial.stat().st_size != size:
            raise ValueError("Unexpected partial size; preserve and inspect it")
        ranges = list(range(0, size, 32 * 1024 * 1024))
        remaining[target] = len(ranges)
        targets[target] = (partial, digest)
        for index, start in enumerate(ranges):
            tasks.append(
                (
                    target,
                    (
                        entry,
                        start,
                        min(start + 32 * 1024 * 1024, size) - 1,
                        partial,
                        markers / str(index),
                    ),
                )
            )
    completed = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(fetch, task): target for target, task in tasks}
        for future in as_completed(futures):
            future.result()
            target = futures[future]
            remaining[target] -= 1
            completed += 1
            if completed % 16 == 0:
                print("completed ranges", completed, "/", len(tasks), flush=True)
            if remaining[target] == 0:
                partial, digest = targets[target]
                if sha256(partial) != digest:
                    raise ValueError(f"SHA-256 mismatch: {target.name}")
                partial.rename(target)
                print("verified", target.parent.name, target.name, flush=True)


if __name__ == "__main__":
    main()
