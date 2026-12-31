import json
import struct

import pytest

from benchmarks.schema_storage import benchmark, generate_schemas, main, storage_sizes
from bm25comp import BM25Builder, BM25Reader


def test_schema_benchmark_measures_source_and_index(tmp_path):
    schemas = list(generate_schemas(3, 2, 5, 60, 42))
    assert schemas == list(generate_schemas(3, 2, 5, 60, 42))
    assert len({key for key, _ in schemas}) == 3
    assert all(len(key.encode("utf-8")) == 60 for key, _ in schemas)
    assert all(len(schema["columns"]) == 2 for _, schema in schemas)
    assert all(
        len(column["description"].split()) == 5
        for _, schema in schemas
        for column in schema["columns"]
    )
    index = tmp_path / "index.bm25"
    result = benchmark(str(index), 3, 2, 5, 60, 42)
    assert result["source_jsonl_bytes"] == sum(
        len(json.dumps(schema, separators=(",", ":")).encode("utf-8")) + 1
        for _, schema in schemas
    )
    assert result["index_bytes"] == index.stat().st_size
    reader = BM25Reader()
    reader.load(str(index))
    assert {key for key, _ in reader.search("column_0000")} == {
        key for key, _ in schemas
    }


@pytest.mark.parametrize("key", ["catalog.analytics.table_00000000", "表", "x"])
def test_full_key_baseline_accounts_for_framing_and_repeated_terms(tmp_path, key):
    builder = BM25Builder()
    builder.add(key, "status status amount")
    builder.build()
    index = tmp_path / "index.bm25"
    builder.save(str(index))
    result = storage_sizes(builder, index.stat().st_size)

    # Independently serialize the defined full-key format to verify its estimate.
    baseline = struct.pack("!IIfffII", 0x424D3235, 1, 1.5, 0.75, 3.0, 1, 2)
    key_bytes = key.encode("utf-8")
    baseline += struct.pack("!I", 1)
    baseline += struct.pack("!I", len(key_bytes)) + key_bytes + struct.pack("!I", 3)
    for term, frequency in [("amount", 1), ("status", 2)]:
        encoded = term.encode("utf-8")
        baseline += struct.pack("!I", len(encoded)) + encoded + struct.pack("!I", 1)
        baseline += (
            struct.pack("!I", len(key_bytes))
            + key_bytes
            + struct.pack("!I", frequency)
        )
    assert result["estimated_full_key_index_bytes"] == len(baseline)
    assert result["postings_bytes"] == 16
    assert result["saved_bytes"] == len(baseline) - index.stat().st_size
    assert result["savings_percent"] == pytest.approx(
        100 * result["saved_bytes"] / len(baseline)
    )
    if key == "x":
        assert result["saved_bytes"] < 0


def test_cli_writes_report(tmp_path, monkeypatch, capsys):
    report = tmp_path / "report.json"
    monkeypatch.setattr(
        "sys.argv",
        ["schema_storage.py", "--tables", "2", "--report", str(report)],
    )
    main()
    assert json.loads(report.read_text())["tables"] == 2
    assert "does not replace the original metadata" in capsys.readouterr().out


def test_benchmark_compares_encodings_on_same_data(tmp_path):
    result = benchmark(str(tmp_path / "index.bm25"), 20, 5, 20, 60, 42,
                       postings_encoding="delta_varint", compare_encodings=True)
    fixed = result["encodings"]["fixed32"]
    compressed = result["encodings"]["delta_varint"]
    assert compressed["index_bytes"] < fixed["index_bytes"]
    assert compressed["fixed32_index_bytes"] == fixed["index_bytes"]
    assert compressed["estimated_full_key_index_bytes"] == fixed["estimated_full_key_index_bytes"]
    assert compressed["postings_bytes"] == result["total_postings"] * 2
    assert compressed["savings_vs_fixed32_percent"] > 0
    assert fixed["savings_vs_fixed32_percent"] == 0
    assert set(fixed["query_seconds"]) == set(compressed["query_seconds"])


@pytest.mark.parametrize(
    "arguments", [["--tables", "0"], ["--columns", "-1"], ["--key-bytes", "10"]]
)
def test_cli_rejects_invalid_configuration(monkeypatch, arguments):
    monkeypatch.setattr("sys.argv", ["schema_storage.py", *arguments])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
