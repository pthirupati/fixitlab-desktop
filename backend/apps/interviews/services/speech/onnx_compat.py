"""Make the int8 recognition models load on every ONNX Runtime the app ships.

Their convolutions use ``ConvInteger`` with int8 weights, which the CPU provider of the
releases that still run on macOS 13 (before 1.24) does not implement. Adding 128 to both
the weights and their zero point gives the uint8 form, which it does implement and which
computes exactly the same numbers. Done on the bytes in memory; the file on disk stays
as downloaded, so its checksum still holds.
"""
from __future__ import annotations

_INT8, _UINT8 = 3, 2


def _varint(data, i):
    value = shift = 0
    while True:
        byte = data[i]
        i += 1
        value |= (byte & 127) << shift
        shift += 7
        if byte < 128:
            return value, i


def _encode(value: int) -> bytes:
    out = bytearray()
    while value > 127:
        out.append(value & 127 | 128)
        value >>= 7
    out.append(value)
    return bytes(out)


def _fields(data, start: int, end: int):
    """(number, wire type, field start, value start, field end) for one protobuf message."""
    i = start
    while i < end:
        first = i
        key, i = _varint(data, i)
        wire = key & 7
        value = i
        if wire == 0:
            _unused, i = _varint(data, i)
        elif wire == 2:
            length, value = _varint(data, i)
            i = value + length
        elif wire in (1, 5):
            i += 8 if wire == 1 else 4
        else:
            raise ValueError("not an ONNX model")
        yield key >> 3, wire, first, value, i


def _message(number: int, body) -> bytes:
    return _encode(number << 3 | 2) + _encode(len(body)) + body


def _to_uint8(data, start: int, end: int):
    """The TensorProto at data[start:end] re-encoded as uint8, or None if it is not int8."""
    kept, raw, dtype = [], None, None
    for number, _wire, first, value, last in _fields(data, start, end):
        if number == 2:
            dtype = _varint(data, value)[0]
        elif number == 9:
            raw = data[value:last]
        elif number == 5:  # int32_data, packed; negative values are 64-bit two's complement
            ints, i = bytearray(), value
            while i < last:
                v, i = _varint(data, i)
                ints.append(v & 255)
            raw = bytes(ints)
        else:
            kept.append(data[first:last])
    if dtype != _INT8 or raw is None:
        return None
    shifted = bytes(raw).translate(bytes((b + 128) & 255 for b in range(256)))
    return b"".join(kept) + _encode(2 << 3) + _encode(_UINT8) + _message(9, shifted)


def unsigned_conv_weights(model: bytes) -> bytes:
    """``model`` with every int8 ``ConvInteger`` weight and zero point turned into uint8."""
    top = list(_fields(model, 0, len(model)))
    graph = next(f for f in top if f[0] == 7)
    parts = list(_fields(model, graph[3], graph[4]))
    wanted = set()
    for number, _wire, _first, value, last in parts:
        if number != 1:  # node
            continue
        node = list(_fields(model, value, last))
        op = next((model[v:e] for n, _w, _f, v, e in node if n == 4), b"")
        if op == b"ConvInteger":
            inputs = [model[v:e] for n, _w, _f, v, e in node if n == 1]
            wanted.update(inputs[1:2] + inputs[3:4])  # weight, weight zero point
    if not wanted:
        return model
    out = []
    for number, _wire, first, value, last in parts:
        replacement = None
        if number == 5:  # initializer
            name = next((model[v:e] for n, _w, _f, v, e in _fields(model, value, last) if n == 8), b"")
            if name in wanted:
                replacement = _to_uint8(model, value, last)
        out.append(model[first:last] if replacement is None else _message(5, replacement))
    return b"".join(model[f[2]:f[4]] if f is not graph else _message(7, b"".join(out)) for f in top)
