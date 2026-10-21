"""Run pinned Qwen 8B Q8 through the local llama.cpp embedding-only server."""

import json
import math
import socket
import subprocess
import time

import httpx
import numpy as np


def dense_gguf(documents, query_texts, model_root, output, max_length, overflow):
    from transformers import AutoTokenizer

    from experiments.retrieval import CONTEXT_LIMITS, MODELS, QWEN_TASK

    name = "qwen3-8b-q8"
    native = CONTEXT_LIMITS[name]
    if max_length not in (None, native):
        raise ValueError("This GGUF experiment uses the complete supported context only")
    folder = model_root / "qwen3-embedding-8b-q8"
    tokenizer = AutoTokenizer.from_pretrained(folder, local_files_only=True)
    prefix = f"Instruct: {QWEN_TASK}\nQuery:"
    texts = list(documents) + [prefix + t for t in query_texts]
    token_ids = [tokenizer.encode(t, add_special_tokens=True) for t in texts]
    lengths = [len(t) for t in token_ids]
    if max(lengths) > native:
        raise ValueError("Input exceeds Qwen's native context; no silent GGUF truncation")
    allocated = min(native, math.ceil(max(lengths) / 256) * 256)
    executable = model_root.parent / "tools/llama-b11669/llama-server.exe"
    weights = folder / "Qwen3-Embedding-8B-Q8_0.gguf"
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        port = reserved.getsockname()[1]
    args = [
        str(executable.resolve()),
        "-m",
        str(weights.resolve()),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--alias",
        name,
        "--embedding",
        "--pooling",
        "last",
        "--embd-normalize",
        "2",
        "-c",
        str(allocated),
        "-b",
        str(allocated),
        "-ub",
        str(allocated),
        "-np",
        "1",
        "-ngl",
        "99",
        "--fit",
        "off",
        "-t",
        "12",
    ]
    started = time.perf_counter()
    with (output / "llama-server.log").open("wb") as log:
        process = subprocess.Popen(
            args,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=180) as client:
                while True:
                    if process.poll() is not None:
                        raise RuntimeError("Embedding server exited; inspect its local log")
                    try:
                        if client.get("/health").status_code == 200:
                            break
                    except httpx.ConnectError:
                        pass
                    if time.perf_counter() - started > 180:
                        raise TimeoutError("Embedding server did not become ready")
                    time.sleep(0.5)
                load_seconds = time.perf_counter() - started
                # Tokenizer parity guards the meaning of last-token pooling, including EOS.
                for index in {0, int(np.argmax(lengths)), len(documents)}:
                    tokens = (
                        client.post(
                            "/tokenize", json={"content": texts[index], "add_special": True}
                        )
                        .raise_for_status()
                        .json()["tokens"]
                    )
                    if tokens != token_ids[index]:
                        raise ValueError(
                            "HF/GGUF tokenization differs; refuse an invalid comparison"
                        )
                vectors, times = [], []
                for group in (texts[: len(documents)], texts[len(documents) :]):
                    clock = time.perf_counter()
                    group_vectors = []
                    for value in group:
                        response = (
                            client.post("/v1/embeddings", json={"input": value, "model": name})
                            .raise_for_status()
                            .json()
                        )
                        group_vectors.append(response["data"][0]["embedding"])
                    vectors.append(np.asarray(group_vectors, dtype=np.float32))
                    times.append(time.perf_counter() - clock)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)
    docs, queries = vectors
    for matrix in vectors:
        if not np.isfinite(matrix).all() or not np.allclose(
            np.linalg.norm(matrix, axis=1), 1, atol=0.001
        ):
            raise ValueError("Invalid GGUF embedding norms")
    np.savez(output / f"{name}.npz", documents=docs, queries=queries)
    (output / f"{name}-vectors.json").write_text(
        json.dumps({"documents": docs.tolist(), "queries": queries.tolist()}), encoding="utf-8"
    )
    info = {
        "repository": MODELS[name][0],
        "revision": MODELS[name][1],
        "tokenizer_revision": "1d8ad4ca9b3dd8059ad90a75d4983776a23d44af",
        "dimension": docs.shape[1],
        "device": "Vulkan GPU",
        "dtype": "GGUF Q8_0",
        "engine": "llama.cpp b11669",
        "quantization": "Q8_0",
        "load_seconds": load_seconds,
        "document_encoding_seconds": times[0],
        "query_batch_seconds": times[1],
        "max_length": native,
        "model_context_limit": native,
        "allocated_context": allocated,
        "allocation_basis_max_input_tokens": max(lengths),
        "overflow_policy": "error (no input exceeds native context)",
        "document_token_lengths": lengths[: len(documents)],
        "profile_token_lengths": lengths[len(documents) :],
        "document_chunks": [1] * len(documents),
        "profile_chunks": [1] * len(query_texts),
        "pooling": "last",
        "document_prefix": "",
        "profile_prefix": prefix,
        "batch_size": 1,
        "tokenizer_parity_checked": True,
    }
    return queries @ docs.T, info
