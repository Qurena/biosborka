"""CLI радара.

python -m app.radar run --from 2026-11-01 --to 2026-11-28 [--max-pages 5] [--previous snap.json]
python -m app.radar dossier snapshots/radar_....json <candidate_id> [--md out.md]
python -m app.radar market radar_inputs/rf_context.json <candidate_id>
    [--price 35000 --uptake 0.25 --launch 2029]
"""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from app.radar import dossier, market, snapshot


def _load_dotenv() -> None:
    """ROSPATENT_API_KEY из .env в корне репозитория (файл в .gitignore)."""
    import os

    env = Path(__file__).resolve().parents[2] / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            if k.strip() == "ROSPATENT_API_KEY" and v.strip():
                os.environ.setdefault("ROSPATENT_API_KEY", v.strip().strip('"'))


def main(argv=None) -> int:
    _load_dotenv()
    ap = argparse.ArgumentParser(prog="python -m app.radar")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="построить датированный срез")
    r.add_argument("--from", dest="start", required=True, type=date.fromisoformat)
    r.add_argument("--to", dest="end", required=True, type=date.fromisoformat)
    r.add_argument("--max-pages", type=int, default=None)
    r.add_argument("--previous", type=Path, default=None)
    r.add_argument("--out", type=Path, default=snapshot.DEFAULT_OUT)
    r.add_argument("--label", default=None)
    r.add_argument("--no-cache", action="store_true")
    r.add_argument(
        "--enrich-top",
        type=int,
        default=snapshot.ENRICH_TOP,
        help="сколько кандидатов обогащать (ChEMBL, Europe PMC, Orange Book); 0 — выкл.",
    )
    d = sub.add_parser("dossier", help="досье кандидата из среза")
    d.add_argument("snapshot", type=Path)
    d.add_argument("candidate")
    d.add_argument("--md", type=Path, default=None)
    m = sub.add_parser("market", help="пересчёт модели рынка РФ")
    m.add_argument("context", type=Path)
    m.add_argument("candidate")
    m.add_argument("--price", type=float)
    m.add_argument("--uptake", type=float)
    m.add_argument("--launch", type=int)
    args = ap.parse_args(argv)

    if args.cmd == "run":
        snapshot.run(
            args.start,
            args.end,
            out_dir=args.out,
            cache=None if args.no_cache else snapshot.DEFAULT_CACHE,
            max_pages=args.max_pages,
            label=args.label,
            previous=args.previous,
            enrich_top=args.enrich_top,
        )
    elif args.cmd == "dossier":
        snap = json.loads(args.snapshot.read_text(encoding="utf-8"))
        from app.radar import case_reference

        cid = (
            args.candidate
            if args.candidate in snap["candidates"]
            else case_reference.find_candidate(snap["candidates"], [args.candidate])
        )
        if cid is None:
            import difflib

            near = difflib.get_close_matches(args.candidate, list(snap["candidates"]), n=5)
            print(
                f"Кандидат «{args.candidate}» в срезе не найден."
                + (f" Похожие ID: {', '.join(near)}" if near else "")
            )
            return 2
        doc = dossier.build(snap, cid, snapshot.load_rf_context())
        text = dossier.to_markdown(doc)
        if args.md:
            args.md.write_text(text, encoding="utf-8")
        print(text)
    elif args.cmd == "market":
        ctx = json.loads(args.context.read_text(encoding="utf-8"))[args.candidate]["market"]
        if args.price is not None:
            ctx["net_price_rub"] = args.price
        if args.uptake is not None:
            ctx["uptake_share"] = args.uptake
        if args.launch is not None:
            ctx["launch_year"] = args.launch
        print(json.dumps(market.scenarios(market.from_dict(ctx)), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
