import io
import struct

import pytest

from bm25comp import BM25Builder, BM25Reader
from bm25comp._encoding import UINT32_MAX, append_varint, read_varint


@pytest.mark.parametrize(
    "value,expected",
    [
        (0, b"\x00"),
        (127, b"\x7f"),
        (128, b"\x80\x01"),
        (16383, b"\xff\x7f"),
        (16384, b"\x80\x80\x01"),
        (UINT32_MAX, b"\xff\xff\xff\xff\x0f"),
    ],
)
def test_varint_bytes(value, expected):
    buffer = bytearray()
    append_varint(buffer, value)
    assert bytes(buffer) == expected
    assert read_varint(io.BytesIO(expected)) == value


@pytest.mark.parametrize("value", [-1, UINT32_MAX + 1])
def test_varint_rejects_out_of_range(value):
    with pytest.raises(ValueError):
        append_varint(bytearray(), value)


@pytest.mark.parametrize(
    "encoded",
    [b"", b"\x80", b"\x80\x00", b"\xff\xff\xff\xff\x10", b"\x80" * 6],
)
def test_varint_rejects_malformed_bytes(encoded):
    with pytest.raises(ValueError):
        read_varint(io.BytesIO(encoded))


def test_encodings_preserve_postings_and_search(tmp_path):
    readers = []
    for encoding in ("fixed32", "delta_varint"):
        builder = BM25Builder(k1=1.2, b=0.6, postings_encoding=encoding)
        for doc_id in range(16515):
            tokens = []
            if doc_id in (0, 129, 16514):
                tokens = ["common", "other"]
            if doc_id == 129:
                tokens += ["frequent"] * 16384
            builder.add_tokenized(f"表_{doc_id}", tokens)
        builder.build()
        path = tmp_path / f"{encoding}.bm25"
        builder.save(str(path))
        assert struct.unpack("!I", path.read_bytes()[4:8])[0] == (
            1 if encoding == "fixed32" else 2
        )
        reader = BM25Reader()
        reader.load(str(path))
        assert reader.postings_encoding == encoding
        readers.append(reader)
    fixed, compressed = readers
    assert compressed.postings == fixed.postings
    assert compressed.id_to_key == fixed.id_to_key
    assert compressed.doc_lengths == fixed.doc_lengths
    assert compressed.get_stats() == fixed.get_stats()
    for query in ("common other", "frequent", "missing"):
        assert compressed.search(query) == fixed.search(query)
        assert compressed.search_tokenized(query.split()) == fixed.search_tokenized(
            query.split()
        )


def test_default_format_remains_version_one(tmp_path):
    builder = BM25Builder()
    builder.add("doc", "term term")
    builder.build()
    path = tmp_path / "index.bm25"
    builder.save(str(path))
    expected = struct.pack("!IIfffII", 0x424D3235, 1, 1.5, 0.75, 2.0, 1, 1)
    expected += struct.pack("!III", 1, 0, 3) + b"doc"
    expected += struct.pack("!III", 1, 0, 2)
    expected += struct.pack("!I", 4) + b"term" + struct.pack("!III", 1, 0, 2)
    assert path.read_bytes() == expected


def test_delta_postings_have_expected_bytes(tmp_path):
    builder = BM25Builder(postings_encoding="delta_varint")
    for key, text in [("0", "a"), ("1", ""), ("2", "a a"), ("3", "b")]:
        builder.add(key, text)
    builder.build()
    path = tmp_path / "compressed.bm25"
    builder.save(str(path))
    expected = struct.pack("!IIfffII", 0x424D3235, 2, 1.5, 0.75, 1.0, 4, 2)
    expected += struct.pack("!I", 4)
    for doc_id in range(4):
        expected += struct.pack("!II", doc_id, 1) + str(doc_id).encode("utf-8")
    expected += struct.pack("!I", 4)
    for doc_id, length in enumerate([1, 0, 2, 1]):
        expected += struct.pack("!II", doc_id, length)
    expected += struct.pack("!I", 1) + b"a" + struct.pack("!I", 2)
    expected += b"\x00\x01\x02\x02"
    expected += struct.pack("!I", 1) + b"b" + struct.pack("!I", 1)
    expected += b"\x03\x01"
    assert path.read_bytes() == expected


def test_unknown_encoding_rejected():
    with pytest.raises(ValueError, match="postings_encoding"):
        BM25Builder(postings_encoding="unknown")


@pytest.mark.parametrize(
    "postings,count",
    [
        (b"\x00", 1),
        (b"\x00\x00", 1),
        (b"\x01\x01", 1),
        (b"\x00\x01\x00\x01", 2),
        (b"\x00\x80\x00", 1),
    ],
)
def test_reader_rejects_corrupt_compressed_postings(tmp_path, postings, count):
    header = struct.pack("!IIfffII", 0x424D3235, 2, 1.5, 0.75, 1.0, 1, 1)
    mapping = struct.pack("!III", 1, 0, 3) + b"doc"
    lengths = struct.pack("!III", 1, 0, 1)
    term = struct.pack("!I", 4) + b"term" + struct.pack("!I", count)
    path = tmp_path / "corrupt.bm25"
    path.write_bytes(header + mapping + lengths + term + postings)
    reader = BM25Reader()
    with pytest.raises(ValueError):
        reader.load(str(path))
    assert not reader.loaded


def test_reader_can_switch_formats_without_stale_postings(tmp_path):
    reader = BM25Reader()
    for encoding, key in [("fixed32", "old"), ("delta_varint", "new")]:
        builder = BM25Builder(postings_encoding=encoding)
        builder.add(key, key)
        builder.build()
        path = tmp_path / f"{encoding}.bm25"
        builder.save(str(path))
        reader.load(str(path))
    assert reader.id_to_key == {0: "new"}
    assert set(reader.postings) == {"new"}
