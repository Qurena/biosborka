"""Use model-supported context; split overlong inputs instead of silently losing tails."""


def token_windows(tokenizer, text, prefix, limit, overflow="chunk"):
    full = tokenizer.encode(prefix + text, add_special_tokens=True, verbose=False)
    if len(full) <= limit:
        return [full], [1], len(full)
    if overflow == "truncate":
        return [tokenizer.encode(prefix + text, truncation=True, max_length=limit)], [1], len(full)
    if overflow != "chunk":
        raise ValueError("Unknown overflow policy")
    # Discover the tokenizer's real wrapper (Qwen uses a different end token
    # from tokenizer.eos_token_id); preserve it for every complete window.
    probe = "token wrapper probe"
    plain = tokenizer.encode(probe, add_special_tokens=False, verbose=False)
    wrapped = tokenizer.encode(probe, add_special_tokens=True, verbose=False)
    offset = next(i for i in range(len(wrapped)) if wrapped[i : i + len(plain)] == plain)
    before, after = wrapped[:offset], wrapped[offset + len(plain) :]
    prefix_ids = tokenizer.encode(prefix, add_special_tokens=False, verbose=False)
    payload = tokenizer.encode(text, add_special_tokens=False, verbose=False)
    capacity = limit - len(before) - len(after) - len(prefix_ids)
    if capacity <= 0:
        raise ValueError("Task prefix leaves no capacity for input text")
    pieces = [payload[i : i + capacity] for i in range(0, len(payload), capacity)]
    return (
        [before + prefix_ids + piece + after for piece in pieces],
        [len(piece) for piece in pieces],
        len(full),
    )
