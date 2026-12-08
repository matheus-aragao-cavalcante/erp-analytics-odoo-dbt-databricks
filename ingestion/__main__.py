"""Command line entry point for synthetic data, Odoo extraction, and Volume upload."""

import argparse
import sys
from pathlib import Path

from .config import OdooSettings, landing_dir


def positive(value: str) -> int:
    count = int(value)
    if count < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return count


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)
    synth = subcommands.add_parser("synth", help="Write three deterministic synthetic batches")
    synth.add_argument("--seed", type=int, default=42)
    synth.add_argument(
        "--orders-per-month",
        type=positive,
        default=150,
        help="Base monthly sales order volume before growth and seasonality",
    )
    source = subcommands.add_parser("extract", help="Extract Odoo to local Parquet")
    source.add_argument("--source", choices=("odoo", "odoo-demo"), default="odoo")
    source.add_argument(
        "--limit", type=positive, help="Maximum rows per model for odoo-demo (default: 50)"
    )
    upload = subcommands.add_parser("upload", help="Upload local batches to a Databricks Volume")
    upload.add_argument("--batch-id", help="Upload only this batch ID")
    for subcommand in (synth, source, upload):
        subcommand.add_argument(
            "--landing-dir", type=Path, help="Override the command's default landing directory"
        )
    return parser


def _print_counts(counts: dict[str, int]) -> None:
    for name, count in counts.items():
        print(f"{name}: {count:,}")
    print(f"Total: {sum(counts.values()):,}")


def _extract(args, root: Path) -> None:
    if args.source == "odoo-demo":
        from .odoo_demo import smoke_test

        batch, counts = smoke_test(
            args.landing_dir or Path("data/demo/landing"),
            args.limit or 50,
            Path("docs/live_smoke_test.md"),
        )
    else:
        import requests

        from .extract import extract
        from .landing import LocalLanding
        from .odoo_client import OdooClient
        from .state import Watermarks

        landing = LocalLanding(root)
        if any(path.stem.startswith("synthetic-") for path in landing.files()):
            raise ValueError("Use a separate landing directory for synthetic and live Odoo data")
        settings = OdooSettings.from_env()
        with requests.Session() as session:
            batch, counts = extract(
                OdooClient(settings, session),
                landing,
                Watermarks(settings.state_path),
                version=settings.version,
            )
    print(f"Batch {batch}")
    _print_counts(counts)


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command == "extract" and args.limit is not None and args.source != "odoo-demo":
        parser.error("--limit is only available for --source odoo-demo")
    root = args.landing_dir or landing_dir()
    try:
        if args.command == "synth":
            from .landing import LocalLanding
            from .synthetic import generate

            _print_counts(
                generate(LocalLanding(root), seed=args.seed, orders_per_month=args.orders_per_month)
            )
        elif args.command == "extract":
            _extract(args, root)
        else:
            from .landing import LocalLanding, VolumeLanding

            paths = LocalLanding(root).files(args.batch_id)
            if not paths:
                raise ValueError(f"No local landing Parquet files found under {root}")
            volume = VolumeLanding.from_env()
            for path in paths:
                print(volume.upload(path))
            print(f"Confirmed {len(paths)} Volume files")
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"ingestion: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
