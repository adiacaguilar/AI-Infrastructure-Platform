"""Command-line entry point: ``ai-infra``."""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
from collections.abc import Sequence

from pydantic import ValidationError

from ai_infra import __version__
from ai_infra.controller import Controller
from ai_infra.executors import DryRunExecutor, Executor, LocalProcessExecutor
from ai_infra.model import PlacementStatus
from ai_infra.scheduler import Scheduler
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
    placements, scheduler = plan.run(preemption=args.preemption)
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


def _serve(args: argparse.Namespace) -> int:
    try:
        import uvicorn  # noqa: PLC0415 - optional 'api' extra

        from ai_infra.api import ApiConfig, create_app  # noqa: PLC0415
    except ImportError:
        print(
            "error: the control plane needs the 'api' extra: uv sync --extra api", file=sys.stderr
        )
        return 2
    try:
        plan = ClusterPlan.load(args.spec)
        api_config = ApiConfig.model_validate_json(args.tenants.read_bytes())
    except (OSError, ValidationError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    scheduler = Scheduler(plan.nodes, plan.quotas, preemption=args.preemption)
    executor: Executor = LocalProcessExecutor() if args.execute else DryRunExecutor()
    app = create_app(Controller(scheduler, executor), api_config)
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def _hash_token(_: argparse.Namespace) -> int:
    raw = sys.stdin.readline().strip()
    if not raw:
        print("error: provide the token on stdin", file=sys.stderr)
        return 2
    print("sha256:" + hashlib.sha256(raw.encode()).hexdigest())
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ai-infra", description="AI workload placement")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan", help="compute placements for a cluster plan (JSON)")
    plan.add_argument("spec", type=pathlib.Path)
    plan.add_argument("--strict", action="store_true", help="exit 1 if any workload is rejected")
    plan.add_argument("--preemption", action="store_true", help="allow priority preemption")
    plan.set_defaults(func=_plan)
    serve = sub.add_parser("serve", help="run the authenticated HTTP control plane")
    serve.add_argument("spec", type=pathlib.Path, help="cluster plan (nodes, quotas)")
    serve.add_argument("--tenants", type=pathlib.Path, required=True, help="tenant→token-hash JSON")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8090)
    serve.add_argument("--preemption", action="store_true")
    serve.add_argument("--execute", action="store_true", help="run commands as local processes")
    serve.set_defaults(func=_serve)
    ht = sub.add_parser("hash-token", help="read a token on stdin, print its config hash")
    ht.set_defaults(func=_hash_token)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    code: int = args.func(args)
    return code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
