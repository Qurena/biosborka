"""Errors that let callers distinguish missing preparation from retrieval failure."""


class CacheNotReadyError(RuntimeError):
    """A cache-only caller needs the ML worker to prepare new inputs first."""
