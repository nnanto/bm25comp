from typing import BinaryIO


UINT32_MAX = (1 << 32) - 1


def append_varint(buffer: bytearray, value: int) -> None:
    """Append an unsigned 32-bit integer using canonical unsigned LEB128."""
    if not 0 <= value <= UINT32_MAX:
        raise ValueError("Varint value must be an unsigned 32-bit integer")
    while value >= 128:
        buffer.append((value & 0x7F) | 0x80)
        value >>= 7
    buffer.append(value)


def read_varint(stream: BinaryIO) -> int:
    """Read unsigned LEB128, rejecting truncated, overlong or overflowing data."""
    value = 0
    for shift in range(0, 35, 7):
        data = stream.read(1)
        if not data:
            raise ValueError("Truncated BM25 varint")
        byte = data[0]
        if shift == 28 and byte > 0x0F:
            raise ValueError("BM25 varint exceeds unsigned 32-bit range")
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            if shift and byte == 0:
                raise ValueError("Non-canonical BM25 varint")
            return value
    raise ValueError("BM25 varint exceeds five bytes")
