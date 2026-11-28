"""Build and verify a precision-only GGUF variant with the pinned ggml CPU converters."""

import ctypes as c
import hashlib
import math
import mmap
import os
import struct
from pathlib import Path

TARGETS = {"blk.25.attn_output.weight": 12, "blk.25.ffn_down.weight": 14}
SCALAR = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}


def layout(data, ggml):
    if data[:8] != b"GGUF\x03\x00\x00\x00":
        raise ValueError("Expected GGUF v3")
    count, fields = struct.unpack_from("<QQ", data, 8)
    data.seek(24)

    def integer(fmt):
        return struct.unpack("<" + fmt, data.read(struct.calcsize("<" + fmt)))[0]

    def string(read=True):
        size = integer("Q")
        if read:
            return data.read(size).decode("utf-8")
        data.seek(size, 1)

    alignment = 32
    for _ in range(fields):
        key, kind = string(), integer("I")
        if key == "general.alignment":
            if kind != 4:
                raise ValueError("Invalid alignment field")
            alignment = integer("I")
        elif kind == 8:
            string(False)
        elif kind == 9:
            subtype, length = integer("I"), integer("Q")
            if subtype == 8:
                for _ in range(length):
                    string(False)
            else:
                data.seek(length * SCALAR[subtype], 1)
        else:
            data.seek(SCALAR[kind], 1)

    metadata_end = data.tell()
    entries = {}
    for _ in range(count):
        name = string()
        shape = tuple(integer("Q") for _ in range(integer("I")))
        position = data.tell()
        dtype, offset = integer("I"), integer("Q")
        block = ggml.ggml_blck_size(dtype)
        if name in entries or not shape or block <= 0 or shape[0] % block:
            raise ValueError(f"Invalid tensor descriptor: {name}")
        size = math.prod(shape) // block * ggml.ggml_type_size(dtype)
        entries[name] = (shape, dtype, offset, size, position)
    header_end = data.tell()
    start = aligned(header_end, alignment)
    for name, (_, _, offset, size, _) in entries.items():
        if offset % alignment or offset + size + start > len(data):
            raise ValueError(f"Invalid tensor bounds: {name}")
    return metadata_end, start, alignment, entries


def aligned(size, alignment):
    return (size + alignment - 1) // alignment * alignment


def dll(runtime):
    with os.add_dll_directory(str(runtime)):
        lib = c.CDLL(str(runtime / "ggml-base.dll"))
    for name, result in (("ggml_blck_size", c.c_int64), ("ggml_type_size", c.c_size_t)):
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [c.c_int], result
    for name in ("dequantize_row_q4_K", "dequantize_row_q6_K", "ggml_fp32_to_fp16_row"):
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [c.c_void_p, c.c_void_p, c.c_int64], None
    return lib


def to_f16(lib, data, dtype, elements):
    source = c.create_string_buffer(data)
    float32 = (c.c_float * elements)()
    float16 = (c.c_uint16 * elements)()
    decode = lib.dequantize_row_q4_K if dtype == 12 else lib.dequantize_row_q6_K
    decode(source, float32, elements)
    lib.ggml_fp32_to_fp16_row(float32, float16, elements)
    return bytes(float16)


def build(source: Path, output: Path, lib, convert: bool):
    temporary = output.with_suffix(".partial")
    if output.exists():
        raise FileExistsError(output)
    with source.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as original:
        metadata_end, start, alignment, entries = layout(original, lib)
        if len(entries) != 720 or any(entries[name][1] != dtype for name, dtype in TARGETS.items()):
            raise ValueError("Unexpected pinned model layout")
        order = sorted(entries, key=lambda key: entries[key][2])
        replacements = {}
        header = bytearray(original[:start])
        next_offset = 0
        if convert:
            for name in order:
                shape, dtype, offset, size, header_position = entries[name]
                if name in TARGETS:
                    replacements[name] = to_f16(lib, original[start+offset:start+offset+size], dtype, math.prod(shape))
                    dtype, size = 1, len(replacements[name])
                struct.pack_into("<IQ", header, header_position, dtype, next_offset)
                next_offset += aligned(size, alignment)
        with temporary.open("xb") as destination:
            destination.write(header)
            view = memoryview(original)
            try:
                if not convert:
                    destination.write(view[start:])
                else:
                    for name in order:
                        _, _, offset, length, _ = entries[name]
                        if name in replacements:
                            raw = replacements[name]
                        else:
                            raw = view[start+offset:start+offset+length]
                        destination.write(raw)
                        destination.write(bytes(aligned(len(raw), alignment) - len(raw)))
                        del raw
            finally:
                view.release()
        with temporary.open("rb") as stream2, mmap.mmap(stream2.fileno(), 0, access=mmap.ACCESS_READ) as result:
            new_end, new_start, _, other = layout(result, lib)
            if result[:new_end] != original[:metadata_end] or entries.keys() != other.keys():
                raise ValueError("Metadata or tensor inventory differs")
            view_a, view_b = memoryview(original), memoryview(result)
            unchanged, changed = 0, {}
            try:
                for name, (shape, dtype, offset, size, _) in entries.items():
                    new_shape, new_dtype, new_offset, new_size, _ = other[name]
                    old_hash = hashlib.sha256(view_a[start+offset:start+offset+size]).hexdigest()
                    new_hash = hashlib.sha256(view_b[new_start+new_offset:new_start+new_offset+new_size]).hexdigest()
                    if shape != new_shape:
                        raise ValueError(f"Changed shape: {name}")
                    if name in replacements:
                        if new_dtype != 1 or new_hash != hashlib.sha256(replacements[name]).hexdigest():
                            raise ValueError(f"Incorrect F16 payload: {name}")
                        changed[name] = {"shape":shape, "before_type":dtype, "after_type":new_dtype,
                                         "before_sha256":old_hash,"after_sha256":new_hash}
                    elif (dtype, size, old_hash) == (new_dtype, new_size, new_hash):
                        unchanged += 1
                    else:
                        raise ValueError(f"Unexpected change: {name}")
            finally:
                view_a.release()
                view_b.release()
    temporary.rename(output)
    return {"file":output.name,"bytes":output.stat().st_size,"unchanged_tensors":unchanged,"changed":changed}
