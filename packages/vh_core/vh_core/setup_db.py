"""CLI: apply migrations and load the Olist data.

    python -m vh_core.setup_db --data-dir data/olist        # real download
    python -m vh_core.setup_db --fixtures                    # synthetic sample
    python -m vh_core.setup_db --fixtures --migrations p2-knowledge-base/migrations
"""

import argparse
import logging
import sys
from pathlib import Path

from vh_core.db import apply_migrations, connect
from vh_core.olist import fixtures_dir, load_olist

logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Apply migrations and load Olist data.")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--data-dir", type=Path, help="Folder with the unzipped Olist CSVs.")
    source.add_argument("--fixtures", action="store_true", help="Load the synthetic sample.")
    parser.add_argument(
        "--migrations",
        type=Path,
        action="append",
        default=[],
        help="Extra project migration folder (repeatable).",
    )
    parser.add_argument("--database-url", help="Overrides VH_DATABASE_URL.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    data_dir = fixtures_dir() if args.fixtures else args.data_dir
    try:
        with connect(args.database_url) as connection:
            applied = apply_migrations(connection, extra_dirs=args.migrations)
            logger.info("migrations applied: %s", ", ".join(applied) or "none pending")
            if data_dir is not None:
                counts = load_olist(connection, data_dir)
                logger.info("rows read: %s", counts)
    except FileNotFoundError as exc:
        logger.error("%s", exc)
        return 1
    if args.fixtures:
        logger.warning("Loaded SYNTHETIC fixtures. Do not report numbers computed on them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
