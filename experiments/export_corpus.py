"""Export a fixed news snapshot for reproducible offline experiments."""

import argparse
import hashlib
import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import News
from app.db.session import get_engine


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("data/rag-experiments/corpus.json"))
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError("Snapshot already exists; select a new output path to refresh it")
    if make_url(get_settings().database_url).database != "alpha_hack_rag":
        raise ValueError("Only the local sandbox is allowed")
    with Session(get_engine()) as session:
        news = session.scalars(select(News).order_by(News.published_at.desc(), News.id)).all()
        rows = [
            {
                "id": str(n.id),
                "title": n.title,
                "text": n.text,
                "source": n.source,
                "url": n.url,
                "published_at": str(n.published_at),
            }
            for n in news
        ]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(len(rows), hashlib.sha256(args.output.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
