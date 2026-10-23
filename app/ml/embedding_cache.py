"""Cache complete-text embeddings independently of changing news snapshots."""

import os
import tempfile
from pathlib import Path

from app.ml.backend import fingerprint
from app.ml.errors import CacheNotReadyError


class CachedEncoder:
    def __init__(self, encoder, directory, allow_inference=True):
        self.encoder = encoder
        self.configuration = encoder.configuration
        self.fingerprint = encoder.fingerprint
        self.directory = Path(directory) / self.fingerprint
        self.directory.mkdir(parents=True, exist_ok=True)
        self.stats = {"cache_hits": 0, "cache_misses": 0, "backfilled_from_index": 0}
        self.allow_inference = allow_inference

    def path(self, text, query):
        key = fingerprint({"text": text, "query": query})
        return self.directory / f"{key}.npz", key

    def validate(self, vector, chunks):
        import numpy as np

        dimension = self.configuration["dimension"]
        if vector.shape != (dimension,) or not np.isfinite(vector).all():
            raise ValueError("Invalid cached embedding shape or values")
        if isinstance(chunks, bool) or not isinstance(chunks, int) or chunks < 1:
            raise ValueError("Invalid cached window count")
        if not np.isclose(np.linalg.norm(vector), 1, atol=1e-4):
            raise ValueError("Invalid cached embedding norm or window count")

    def store(self, path, key, vector, chunks):
        import numpy as np

        self.validate(vector, chunks)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=path.parent, prefix="embedding-", suffix=".tmp", delete=False
            ) as stream:
                temporary = Path(stream.name)
                np.savez_compressed(
                    stream,
                    vector=vector,
                    chunks=np.array([chunks]),
                    model=np.array(self.fingerprint),
                    input=np.array(key),
                )
            os.replace(temporary, path)
        finally:
            if temporary is not None and temporary.exists():
                temporary.unlink()

    def remember(self, texts, vectors, counts, query=False):
        if len(texts) != len(vectors) or len(texts) != len(counts):
            raise ValueError("Index cache has inconsistent row counts")
        for text, vector, count in zip(texts, vectors, counts, strict=True):
            path, key = self.path(text, query)
            if not path.exists():
                self.store(path, key, vector, count)
                self.stats["backfilled_from_index"] += 1

    def encode(self, texts, query=False):
        import numpy as np

        if not texts:
            return np.empty((0, self.configuration["dimension"]), dtype=np.float32), []
        unique = {self.path(text, query)[1]: text for text in texts}
        loaded, missing = {}, {}
        for key, text in unique.items():
            path, _ = self.path(text, query)
            if not path.exists():
                missing[key] = text
                continue
            with np.load(path, allow_pickle=False) as entry:
                if entry["model"].item() != self.fingerprint or entry["input"].item() != key:
                    raise ValueError("Embedding cache provenance mismatch")
                vector, count = entry["vector"], entry["chunks"].item()
            self.validate(vector, count)
            loaded[key] = (vector, count)
        self.stats["cache_hits"] += len(loaded)
        self.stats["cache_misses"] += len(missing)
        if missing:
            if not self.allow_inference:
                raise CacheNotReadyError(f"{len(missing)} embeddings need ML worker preparation")
            vectors, counts = self.encoder.encode(list(missing.values()), query=query)
            if len(vectors) != len(missing) or len(counts) != len(missing):
                raise ValueError("Encoder returned an incomplete batch")
            for key, vector, count in zip(missing, vectors, counts, strict=True):
                path, _ = self.path(missing[key], query)
                self.store(path, key, vector, count)
                loaded[key] = (vector, count)
        values = [loaded[self.path(text, query)[1]] for text in texts]
        return np.stack([value[0] for value in values]), [value[1] for value in values]
