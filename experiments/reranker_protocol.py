"""Shared pinned model metadata and the Qwen yes/no input protocol."""

RERANKERS = {
    "reranker06": (
        "Qwen/Qwen3-Reranker-0.6B",
        "e61197ed45024b0ed8a2d74b80b4d909f1255473",
        "qwen3-reranker-06b",
        4,
    ),
    "reranker4b": (
        "Qwen/Qwen3-Reranker-4B",
        "22e683669bc0f0bd69640a1354a6d0aebcfeede5",
        "qwen3-reranker-4b",
        2,
    ),
}
PREFIX = (
    "<|im_start|>system\nJudge whether the Document meets the requirements based on the Query "
    'and the Instruct provided. Note that the answer can only be "yes" or "no".'
    "<|im_end|>\n<|im_start|>user\n"
)
SUFFIX = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
TASKS = {
    "industry": (
        "Given a factual company activity description, retrieve business news relevant to "
        "that activity. The Query is a company profile, not a question from a user."
    ),
    "facts": (
        "Given a factual company profile, identify news with a specific, supported channel "
        "of relevance to its documented activity or exposures. Conditional relevance is "
        "acceptable only when grounded in a documented profile fact. Do not assume trade "
        "direction, settlement currencies, a specific product assortment, foreign operations, "
        "group ownership, or supplier/customer roles of payment counterparties. Mere shared "
        "broad sector vocabulary is insufficient. The Query is a profile, not a user question."
    ),
}
