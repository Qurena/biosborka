"""Render a public DTO or answer a follow-up using a private pipeline snapshot."""

import argparse
import json
from pathlib import Path

from dotenv import load_dotenv

from app.ml.delivery import digest_response
from app.ml.followup import answer_followup


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--question")
    parser.add_argument("--history", type=Path, help="Same-chat user/assistant turns, JSON array")
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError("Use a fresh output path")
    if args.history and not args.question:
        parser.error("--history requires --question")
    load_dotenv(args.env_file, override=False)
    snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"))
    if args.question:
        history = json.loads(args.history.read_text(encoding="utf-8")) if args.history else []
        response = answer_followup(snapshot, args.question, history)
    else:
        response = digest_response(snapshot)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(response.model_dump_json(indent=2), encoding="utf-8")
    print(json.dumps({"status": response.status, "output": str(args.output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
