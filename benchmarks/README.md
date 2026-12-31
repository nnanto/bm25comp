# BM25Comp Benchmarks

Benchmarking tools for measuring BM25Comp performance.

## Overview

This directory contains scripts for:
- **Generating** synthetic test data
- **Benchmarking** build, load, and query performance
- **Analyzing** index size and throughput

## Quick Start

### 1. Generate Sample Data

Create a test dataset:

```bash
# Small dataset (100 documents)
python benchmarks/generate_sample_data.py -o benchmarks/data/small.json -n 100

# Medium dataset (10,000 documents)
python benchmarks/generate_sample_data.py -o benchmarks/data/medium.json -n 10000

# Large dataset (100,000 documents)
python benchmarks/generate_sample_data.py -o benchmarks/data/large.json -n 100000
```

### 2. Run Benchmark

Benchmark with your data:

```bash
# Basic benchmark
python benchmarks/run_benchmark.py benchmarks/data/small.json

# With custom parameters
python benchmarks/run_benchmark.py benchmarks/data/medium.json \
  --queries 20 \
  --top-k 20 \
  --output my_index.bm25 \
  --keep-index
```

## Table Schema Storage Benchmark

Measure the index for 100,000 synthetic tables with 20 columns per table,
including each column's name, data type, and 20-word description:

```bash
python benchmarks/schema_storage.py --report schema_storage_report.json

# Compare both encodings from a single build of identical data
python benchmarks/schema_storage.py --compare-encodings --report encodings.json

# Measure just the compressed format
python benchmarks/schema_storage.py --postings-encoding delta_varint

# Smaller smoke run, or vary the workload
python benchmarks/schema_storage.py --tables 1000 --columns 10 \
  --description-words 30 --key-bytes 80 --seed 42
```

One table is one searchable document. Schemas are generated incrementally using
a seeded random generator, a shared 192-term synthetic description vocabulary,
five data types, and fixed-width column names. Defaults use 60-byte fully
qualified table identifiers. This is a reproducible synthetic workload, not
a claim about real-world description distributions. Increasing description
length eventually saturates the vocabulary; inspect the reported distinct
terms per table rather than assuming one posting per word.

The output includes measured index bytes, section sizes, total postings,
average distinct terms per table, generation/build time, save/load time, and
query timings. Each of three fixed queries is warmed up and then timed over
three repetitions. Every loaded index is checked against the original
postings, keys, and document lengths. Optional JSON results include both
formats under `encodings` with `--compare-encodings`; top-level measurements
describe `--postings-encoding` (default `fixed32`). Both saves use the same build.
Temporary index files are removed automatically. The default
100k-table run can require several GB of RAM for Python postings; start with
`--tables 1000` on memory-constrained machines.

Savings are calculated against a hypothetical **full-key binary index**, not
against another library, JSON indexes, or an already integer-ID-based index:

- Both formats have the same 28-byte header and term dictionary
  (4-byte term length, UTF-8 term, 4-byte posting count).
- BM25Comp uses its actual key mapping and document-length sections, plus
  8 bytes per posting with `fixed32`, or unsigned LEB128 document-ID deltas
  and term frequencies with `delta_varint`.
- The baseline has no key mapping. Its document-length entries and postings
  each contain a 4-byte key length, UTF-8 key, and 4-byte length/frequency.

The baseline includes key-length framing and all sections, so its estimate
differs from a postings-only calculation. Savings can be negative for short
keys and very few distinct terms; no positive savings are assumed.

For the default workload (100,000 tables, seed 42), a measured run produced:

| Metric | Value |
| --- | ---: |
| Average distinct terms per table | 193.18 |
| Actual BM25Comp index | 162,151,357 bytes |
| Actual delta/varint index | 46,241,665 bytes |
| Delta/varint savings versus fixed32 | 115,909,692 bytes (71.48%) |
| Estimated full-key index | 1,320,448,273 bytes |
| Saved index storage | 1,158,296,916 bytes (87.72%) |
| Delta/varint savings versus full-key baseline | 1,274,206,608 bytes (96.50%) |
| Source metadata (compact JSONL) | 801,303,376 bytes |

The same-build comparison took 4.68 seconds to save and 6.59 seconds to load
fixed32, versus 2.73 seconds to save and 12.30 seconds to load delta/varint.
Mean query times were approximately 0.23-0.46 seconds for both formats.
These are single-run measurements, not performance guarantees. Decoding is
slower here, but search uses identical decoded postings.

`source_jsonl_bytes` counts compact UTF-8 JSON plus one newline per schema,
without writing or retaining the source corpus. This is reported separately:
the index does **not** preserve column descriptions or replace source metadata.
`savings_vs_fixed32_percent` isolates the encoding improvement from key mapping
savings. Query/load timings are machine-dependent, run fixed32 first by default,
and include filesystem caching effects; they are indicative, not a controlled
performance comparison. Both readers decode to the same Python objects, so
this benchmark does not claim reduced runtime memory or measure peak memory.

## Data Format

JSON input must be a dictionary mapping document IDs to token lists:

```json
{
  "doc1": ["token1", "token2", "token3"],
  "doc2": ["token4", "token5"],
  "doc3": ["token1", "token6", "token7"]
}
```

## Scripts

### generate_sample_data.py

Generate synthetic tokenized documents for testing.

**Usage:**
```bash
python benchmarks/generate_sample_data.py -o OUTPUT.json [OPTIONS]
```

**Options:**
- `-n, --num-docs`: Number of documents (default: 1000)
- `-v, --vocab-size`: Vocabulary size (default: 1000)
- `--min-length`: Minimum document length (default: 10)
- `--max-length`: Maximum document length (default: 100)
- `--seed`: Random seed for reproducibility
- `--pretty`: Pretty-print JSON (larger file size)

**Examples:**
```bash
# Small test dataset
python benchmarks/generate_sample_data.py -o data/test.json -n 100 -v 50

# Large dataset with long documents
python benchmarks/generate_sample_data.py -o data/big.json -n 50000 --max-length 500

# Reproducible dataset
python benchmarks/generate_sample_data.py -o data/fixed.json -n 1000 --seed 42
```

### run_benchmark.py

Benchmark BM25 build, load, and query performance.

**Usage:**
```bash
python benchmarks/run_benchmark.py JSON_FILE [OPTIONS]
```

**Options:**
- `-o, --output`: Output path for index file (default: temp file)
- `-q, --queries`: Number of sample queries (default: 10)
- `-k, --top-k`: Results per query (default: 10)
- `--keep-index`: Keep index file after benchmarking

**Examples:**
```bash
# Quick benchmark
python benchmarks/run_benchmark.py data/small.json

# Extensive benchmark with saved index
python benchmarks/run_benchmark.py data/large.json \
  --queries 50 \
  --top-k 100 \
  --output large_index.bm25 \
  --keep-index

# Opt into compressed postings for existing tokenized JSON data
python benchmarks/run_benchmark.py data/large.json --postings-encoding delta_varint

# Benchmark your own data
python benchmarks/run_benchmark.py /path/to/your/data.json
```

## Measured Metrics

### Build Performance
- **Build time**: Time to process all documents and create postings
- **Save time**: Time to write index to disk
- **Throughput**: Documents processed per second
- **Output size**: Index file size in bytes/MB
- **Size per document**: Average bytes per document

### Load Performance
- **Load time**: Time to read index from disk
- **Throughput**: Documents loaded per second

### Query Performance
- **Average query time**: Mean time per query (milliseconds)
- **Min/Max query time**: Fastest and slowest queries
- **Throughput**: Queries per second

## Example Output

```
============================================================
BUILDING BM25 INDEX
============================================================
Documents: 10,000
Total tokens: 500,000
Average doc length: 50.00
Unique tokens: 5,000

Building index...
  Processed 2,000/10,000 documents...
  Processed 4,000/10,000 documents...
  ...

✓ Build complete!
  Build time: 2.345s
  Save time: 0.156s
  Total time: 2.501s
  Output size: 2,456,789 bytes (2.34 MB)
  Unique terms: 5,000
  Total postings: 250,000

============================================================
LOADING BM25 INDEX
============================================================
Loading index from: /tmp/tmpXXXXXX.bm25

✓ Load complete!
  Load time: 0.234s
  Documents: 10,000
  Unique terms: 5,000
  Average doc length: 50.00

============================================================
RUNNING QUERIES
============================================================

Query 1/10: 'test data'
  Time: 5.23ms
  Results: 156
  Top result: doc_00001234 (score: 8.2345)

...

✓ Queries complete!
  Total time: 0.052s
  Average time: 5.20ms per query
  Throughput: 192.31 queries/second

============================================================
BENCHMARK SUMMARY
============================================================

Dataset:
  Documents: 10,000

Build Performance:
  Time: 2.501s
  Throughput: 3,998.40 docs/second
  Output size: 2,456,789 bytes (2.34 MB)
  Size per doc: 245.68 bytes

Load Performance:
  Time: 0.234s
  Throughput: 42,735.04 docs/second

Query Performance:
  Queries run: 10
  Average time: 5.20ms
  Min time: 4.12ms
  Max time: 6.78ms
  Throughput: 192.31 queries/second
```

## Tips

### Performance Testing

1. **Warm-up runs**: Run benchmark twice, use second result
2. **Multiple trials**: Average results from multiple runs
3. **System load**: Close other applications during benchmarking
4. **Dataset size**: Test with realistic data sizes

### Data Generation

1. **Vocabulary size**: Affects unique terms and index size
2. **Document length**: Longer docs = more postings
3. **Zipfian distribution**: Simulates real word frequencies
4. **Reproducibility**: Use `--seed` for consistent results

### Custom Data

To benchmark your own data, convert it to the required JSON format:

```python
import json

# Your data
documents = {
    "id1": "your text here",
    "id2": "more text",
}

# Tokenize (use your own tokenizer)
tokenized = {
    doc_id: text.lower().split()
    for doc_id, text in documents.items()
}

# Save
with open('my_data.json', 'w') as f:
    json.dump(tokenized, f)
```

Then run the benchmark:
```bash
python benchmarks/run_benchmark.py my_data.json
```

## Interpreting Results

### Build Performance
- **< 1000 docs/sec**: Check if data is already loaded in memory
- **1000-10000 docs/sec**: Typical for average hardware
- **> 10000 docs/sec**: Excellent performance

### Query Performance
- **< 1ms**: Very fast, likely small dataset
- **1-10ms**: Good performance for medium datasets
- **> 100ms**: May need optimization or index is very large

### Index Size
- **100-500 bytes/doc**: Typical for average documents
- **< 100 bytes/doc**: Very compact (short docs or small vocab)
- **> 1000 bytes/doc**: Large documents or many unique terms

## Troubleshooting

### Out of Memory
- Reduce dataset size
- Process in batches
- Increase system RAM

### Slow Performance
- Check CPU usage
- Close background applications
- Use SSD instead of HDD
- Enable performance mode (laptops)

### Large Index Files
- Check vocabulary size
- Verify data format (shouldn't have duplicates)
- Expected for large datasets
