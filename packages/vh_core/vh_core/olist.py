"""Loads the Olist CSVs (real download or the synthetic fixtures) into Postgres."""

import csv
import logging
from collections.abc import Iterator
from importlib import resources
from pathlib import Path

import psycopg

logger = logging.getLogger(__name__)

BATCH_SIZE = 5000

# (csv file, table, columns kept). Order respects foreign keys.
TABLES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "olist_customers_dataset.csv",
        "customers",
        (
            "customer_id",
            "customer_unique_id",
            "customer_zip_code_prefix",
            "customer_city",
            "customer_state",
        ),
    ),
    (
        "olist_sellers_dataset.csv",
        "sellers",
        ("seller_id", "seller_zip_code_prefix", "seller_city", "seller_state"),
    ),
    ("olist_products_dataset.csv", "products", ("product_id", "product_category_name")),
    (
        "olist_orders_dataset.csv",
        "orders",
        (
            "order_id",
            "customer_id",
            "order_status",
            "order_purchase_timestamp",
            "order_approved_at",
            "order_delivered_carrier_date",
            "order_delivered_customer_date",
            "order_estimated_delivery_date",
        ),
    ),
    (
        "olist_order_items_dataset.csv",
        "order_items",
        (
            "order_id",
            "order_item_id",
            "product_id",
            "seller_id",
            "shipping_limit_date",
            "price",
            "freight_value",
        ),
    ),
    (
        "olist_order_payments_dataset.csv",
        "order_payments",
        (
            "order_id",
            "payment_sequential",
            "payment_type",
            "payment_installments",
            "payment_value",
        ),
    ),
    (
        "olist_order_reviews_dataset.csv",
        "order_reviews",
        (
            "review_id",
            "order_id",
            "review_score",
            "review_comment_title",
            "review_comment_message",
            "review_creation_date",
            "review_answer_timestamp",
        ),
    ),
)


def fixtures_dir() -> Path:
    """Synthetic sample in the Olist layout. For tests and demos only."""
    return Path(str(resources.files("vh_core") / "fixtures" / "olist"))


def _read_rows(path: Path, columns: tuple[str, ...]) -> Iterator[tuple[str | None, ...]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        missing = set(columns) - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f"{path.name} is missing columns: {', '.join(sorted(missing))}")
        for row in reader:
            # The dataset encodes NULL as an empty string.
            yield tuple(row[column] or None for column in columns)


def _batches(rows: Iterator[tuple], size: int) -> Iterator[list[tuple]]:
    batch: list[tuple] = []
    for row in rows:
        batch.append(row)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def load_olist(connection: psycopg.Connection, data_dir: Path) -> dict[str, int]:
    """Insert every CSV into its table. Idempotent: existing rows are left untouched.

    Returns the number of CSV rows read per table.
    """
    missing = [name for name, _, _ in TABLES if not (data_dir / name).exists()]
    if missing:
        raise FileNotFoundError(
            f"Olist files not found in {data_dir}: {', '.join(missing)}. "
            "Download the 'Brazilian E-Commerce Public Dataset by Olist' and unzip it there."
        )
    counts: dict[str, int] = {}
    for file_name, table, columns in TABLES:
        placeholders = ", ".join(["%s"] * len(columns))
        # Table and column names come from the constant above, never from input.
        statement = (
            f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders}) "
            "ON CONFLICT DO NOTHING"
        )
        total = 0
        with connection.cursor() as cursor:
            for batch in _batches(_read_rows(data_dir / file_name, columns), BATCH_SIZE):
                cursor.executemany(statement, batch)
                total += len(batch)
        counts[table] = total
        logger.info("loaded %s rows=%d", table, total)
    return counts
