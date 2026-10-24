"""Adapt the user-supplied synthetic reference, never production data."""

import json
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

root = Path(__file__).resolve().parents[2]
source = root / "data/frontend-reference/codex-frontend-package"
target = root / "frontend/src/api/mock/fixtures"
target.mkdir(parents=True, exist_ok=True)


def uid(value):
    return str(uuid5(NAMESPACE_URL, "alfa-synthetic:" + value))


def adapt(value):
    if isinstance(value, list):
        return [adapt(item) for item in value]
    if not isinstance(value, dict):
        return value
    result = {}
    for key, item in value.items():
        if key in {"issue_id", "chat_id", "message_id", "user_id", "job_id"} and item:
            item = uid(item)
        result[key] = adapt(item)
    if "issue_id" in result and "job" in result:
        result["job"]["job_id"] = uid("job:" + result["issue_id"])
    if "issue" in result:
        issue = result["issue"]
        issue["job"]["job_id"] = uid("job:" + issue["issue_id"])
        delivery = result.get("delivery")
        if delivery:
            delivery["ai_generated"] = any(
                item["analysis"] is not None for item in delivery["items"]
            )
    if "chat" in result and "messages" in result:
        result["jobs"] = []
    return result


for file in (source / "fixtures").glob("*.json"):
    value = adapt(json.loads(file.read_text(encoding="utf-8")))
    if file.name.startswith("chat.post.question.") and file.name.endswith(".response.json"):
        kind = "insufficient" if "insufficient" in file.name else "answered"
        job_id = uid("followup:" + kind)
        result = {
            "job_id": job_id,
            "status": "succeeded",
            "error": None,
            "messages": [m for m in value["messages"] if m["role"] == "assistant"],
        }
        (target / f"job.{kind}.response.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        value = {
            "messages": [m for m in value["messages"] if m["role"] == "user"],
            "job": {"job_id": job_id, "status": "queued", "error": None},
        }
    elif file.name == "chat.post.card.response.json":
        value["job"] = None
    (target / file.name).write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

# Reuse visual tokens only on initial preparation; do not overwrite reviewed CSS.
html = (source / "reference/alfa-digest-prototype.html").read_text(encoding="utf-8")
css = html.split("/* ---------- app tokens (light brand UI) ---------- */", 1)[1].split(
    "</style>", 1
)[0]
styles = root / "frontend/src/styles"
styles.mkdir(parents=True, exist_ok=True)
if not (styles / "reference.css").exists():
    (styles / "reference.css").write_text(
        "/* Adapted from the supplied reference prototype. */\n" + css, encoding="utf-8"
    )
