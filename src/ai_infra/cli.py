"""Command-line entry point: ``ai-infra``."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
from collections.abc import Sequence

from pydantic import ValidationError

from ai_infra import __version__
from ai_infra.model import PlacementStatus
from ai_infra.spec import ClusterPlan


def _plan(args: argparse.Namespace) -> int:
    try:
        plan = ClusterPlan.load(args.spec)
    except FileNotFoundError:
        print(f"error: {args.spec} not found", file=sys.stderr)
        return 2
    except (ValidationError, ValueError) as exc:
        print(f"error: invalid cluster plan: {exc}", file=sys.stderr)
        return 2
    placements, scheduler = plan.run()
    print(
        json.dumps(
            {
                "placements": [p.model_dump(mode="json") for p in placements],
                "utilisation": {k: round(v, 4) for k, v in scheduler.utilisation().items()},
            },
            indent=2,
        )
    )
    rejected = any(p.status is PlacementStatus.REJECTED for p in placements)
    return 1 if rejected and args.strict else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ai-infra", description="AI workload placement")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan", help="compute placements for a cluster plan (JSON)")
    plan.add_argument("spec", type=pathlib.Path)
    plan.add_argument("--strict", action="store_true", help="exit 1 if any workload is rejected")
    plan.set_defaults(func=_plan)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    code: int = args.func(args)
    return code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
