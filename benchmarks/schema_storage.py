#!/usr/bin/env python3
"""Measure storage for synthetic table schemas and column descriptions."""

import argparse
import json
import os
import random
import sys
import tempfile
import time
from typing import Iterator, Tuple

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from bm25comp import BM25Builder, BM25Reader


ENTITIES = (
    "customer order product payment shipment account invoice inventory "
    "supplier employee session event transaction subscription address campaign"
).split()
ATTRIBUTES = (
    "identifier status amount date category region currency quantity "
    "reference source timestamp balance"
).split()
DESCRIPTION_VOCABULARY = [
    f"{entity}_{attribute}" for entity in ENTITIES for attribute in ATTRIBUTES
]
DATA_TYPES = ["INTEGER", "VARCHAR", "TIMESTAMP", "DECIMAL", "BOOLEAN"]


def generate_schemas(
    tables: int, columns: int, description_words: int, key_bytes: int, seed: int
) -> Iterator[Tuple[str, dict]]:
    """Yield one schema at a time without retaining the source corpus."""
    rng = random.Random(seed)
    for table_id in range(tables):
        suffix = f".table_{table_id:08d}"
        key = "catalog.analytics.".ljust(key_bytes - len(suffix), "x") + suffix
        schema = {"table": key, "columns": []}
        for column_id in range(columns):
            schema["columns"].append(
                {
                    "name": f"column_{column_id:04d}",
                    "type": rng.choice(DATA_TYPES),
                    "description": " ".join(
                        rng.choices(DESCRIPTION_VOCABULARY, k=description_words)
                    ),
                }
            )
        yield key, schema


def storage_sizes(builder: BM25Builder, index_bytes: int) -> dict:
    """Account for all sections of the current binary format and baseline."""
    key_lengths = {
        doc_id: len(str(key).encode("utf-8"))
        for doc_id, key in builder.id_to_key.items()
    }
    mapping_bytes = 4 + sum(8 + length for length in key_lengths.values())
    lengths_bytes = 4 + 8 * len(builder.doc_lengths)
    dictionary_bytes = sum(
        8 + len(term.encode("utf-8")) for term in builder.postings
    )
    fixed_postings_bytes = 8 * builder.get_stats()["total_postings"]
    postings_bytes = fixed_postings_bytes
    if builder.postings_encoding == "delta_varint":
        postings_bytes = 0
        for postings in builder.postings.values():
            previous_id = 0
            for doc_id, frequency in postings:
                postings_bytes += max(1, ((doc_id - previous_id).bit_length() + 6) // 7)
                postings_bytes += max(1, (frequency.bit_length() + 6) // 7)
                previous_id = doc_id
    accounted_bytes = 28 + mapping_bytes + lengths_bytes + dictionary_bytes + postings_bytes
    if accounted_bytes != index_bytes:
        raise ValueError("Index format changed: storage accounting needs updating")

    # Baseline has no mapping. Both lengths and postings use length-prefixed keys.
    baseline_lengths = 4 + sum(8 + length for length in key_lengths.values())
    baseline_postings = sum(
        8 + key_lengths[doc_id]
        for postings in builder.postings.values()
        for doc_id, _ in postings
    )
    baseline_bytes = 28 + dictionary_bytes + baseline_lengths + baseline_postings
    saved_bytes = baseline_bytes - index_bytes
    fixed_index_bytes = accounted_bytes - postings_bytes + fixed_postings_bytes
    return {
        "postings_encoding": builder.postings_encoding,
        "index_bytes": index_bytes,
        "header_bytes": 28,
        "key_mapping_bytes": mapping_bytes,
        "document_lengths_bytes": lengths_bytes,
        "term_dictionary_bytes": dictionary_bytes,
        "postings_bytes": postings_bytes,
        "estimated_full_key_index_bytes": baseline_bytes,
        "saved_bytes": saved_bytes,
        "savings_percent": 100 * saved_bytes / baseline_bytes,
        "fixed32_index_bytes": fixed_index_bytes,
        "savings_vs_fixed32_percent": 100 * (fixed_index_bytes - index_bytes) / fixed_index_bytes,
    }


def measure_encoding(builder: BM25Builder, index_path: str) -> dict:
    start = time.perf_counter()
    builder.save(index_path)
    save_seconds = time.perf_counter() - start
    sizes = storage_sizes(builder, os.path.getsize(index_path))
    reader = BM25Reader()
    start = time.perf_counter()
    reader.load(index_path)
    load_seconds = time.perf_counter() - start
    if (
        reader.postings != builder.postings
        or reader.doc_lengths != builder.doc_lengths
        or reader.id_to_key != builder.id_to_key
    ):
        raise ValueError("Loaded index differs from the benchmark's original data")
    query_seconds = {}
    for query in ("column_0000", "customer_identifier", "column_0000 account_status"):
        reader.search(query)  # Warm up before timing three repetitions.
        start = time.perf_counter()
        for _ in range(3):
            reader.search(query)
        query_seconds[query] = (time.perf_counter() - start) / 3
    return {
        **sizes,
        "save_seconds": save_seconds,
        "load_seconds": load_seconds,
        "query_seconds": query_seconds,
    }


def benchmark(
    index_path: str,
    tables: int,
    columns: int,
    description_words: int,
    key_bytes: int,
    seed: int,
    postings_encoding: str = "fixed32",
    compare_encodings: bool = False,
) -> dict:
    builder = BM25Builder(postings_encoding=postings_encoding)
    source_bytes = 0
    start = time.perf_counter()
    for key, schema in generate_schemas(
        tables, columns, description_words, key_bytes, seed
    ):
        source_bytes += len(
            json.dumps(schema, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ) + 1
        text = " ".join(
            f"{column['name']} {column['type']} {column['description']}"
            for column in schema["columns"]
        )
        builder.add(key, text)
    builder.build()
    build_seconds = time.perf_counter() - start
    measurements = measure_encoding(builder, index_path)
    comparisons = {}
    if compare_encodings:
        comparisons[postings_encoding] = measurements
        other_encoding = (
            "delta_varint" if postings_encoding == "fixed32" else "fixed32"
        )
        builder.postings_encoding = other_encoding
        comparisons[other_encoding] = measure_encoding(
            builder, index_path + "." + other_encoding
        )
    stats = builder.get_stats()
    return {
        "tables": tables,
        "columns_per_table": columns,
        "description_words_per_column": description_words,
        "key_bytes": key_bytes,
        "seed": seed,
        "source_jsonl_bytes": source_bytes,
        "total_postings": stats["total_postings"],
        "distinct_terms_per_table": stats["total_postings"] / tables,
        "unique_terms": stats["num_unique_terms"],
        "build_seconds": build_seconds,
        **measurements,
        **({"encodings": comparisons} if compare_encodings else {}),
    }


def positive_int(value: str) -> int:
    result = int(value)
    if result <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tables", type=positive_int, default=100_000)
    parser.add_argument("--columns", type=positive_int, default=20)
    parser.add_argument("--description-words", type=positive_int, default=20)
    parser.add_argument("--key-bytes", type=positive_int, default=60)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--postings-encoding", choices=("fixed32", "delta_varint"), default="fixed32"
    )
    parser.add_argument(
        "--compare-encodings", action="store_true",
        help="Save and load both formats from one build, then time identical queries",
    )
    parser.add_argument("--report", help="Optional path for a JSON result report")
    args = parser.parse_args()
    minimum_key_bytes = len("catalog.analytics.") + len(
        f".table_{args.tables - 1:08d}"
    )
    if args.key_bytes < minimum_key_bytes:
        parser.error(f"--key-bytes must be at least {minimum_key_bytes}")

    with tempfile.TemporaryDirectory(prefix="bm25-schema-") as directory:
        result = benchmark(
            os.path.join(directory, "index.bm25"),
            args.tables,
            args.columns,
            args.description_words,
            args.key_bytes,
            args.seed,
            args.postings_encoding,
            args.compare_encodings,
        )
    print(json.dumps(result, indent=2))
    print(
        "\nIndex bytes are measured; the full-key baseline is calculated, not "
        "a benchmark against another library. Source JSONL bytes are counted "
        "separately; the index does not replace the original metadata."
    )
    if args.report:
        with open(args.report, "w", encoding="utf-8") as report:
            json.dump(result, report, indent=2)
            report.write("\n")


if __name__ == "__main__":
    main()
