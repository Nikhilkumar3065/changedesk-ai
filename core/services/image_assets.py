"""Approved repository raster replacements and binary review evidence."""
import hashlib
from pathlib import PurePosixPath

import struct
import zlib

IMAGE_FORMATS = {".png": "PNG"}
IMAGE_PLAN_PREFIX = "IMAGE_REPLACEMENT:"


def image_format(path):
    return IMAGE_FORMATS.get(PurePosixPath(path).suffix.lower())


def image_replacements(planned_changes, target_files, path_allowed):
    replacements = {}
    for instruction in planned_changes:
        if not instruction.strip().startswith(IMAGE_PLAN_PREFIX):
            continue
        pair = instruction.strip()[len(IMAGE_PLAN_PREFIX):].split("<-")
        if len(pair) != 2:
            raise ValueError("Each image replacement requires one approved target and one repository source.")
        target, source = (path.strip() for path in pair)
        if (
            not path_allowed(target) or not path_allowed(source)
            or not image_format(target) or image_format(target) != image_format(source)
            or target not in target_files or source in target_files or target in replacements
        ):
            raise ValueError("Image replacement source or target is outside the approved scope.")
        replacements[target] = source
    if set(replacements) != {path for path in target_files if image_format(path)}:
        raise ValueError("Every approved image target requires an explicit IMAGE_REPLACEMENT instruction.")
    return replacements


def inspect_image(path, content):
    if not isinstance(content, bytes) or not 0 < len(content) <= 100000:
        raise ValueError("Image exceeds the approved binary file size.")
    if image_format(path) != "PNG" or not content.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Image signature does not match the approved PNG format.")
    offset = 8
    chunks = []
    header = None
    while offset + 12 <= len(content):
        length, kind = struct.unpack_from(">I4s", content, offset)
        end = offset + 12 + length
        if end > len(content):
            break
        data = content[offset + 8:end - 4]
        crc = struct.unpack_from(">I", content, end - 4)[0]
        if zlib.crc32(kind + data) != crc:
            break
        if offset == 8 and kind == b"IHDR" and length == 13:
            header = struct.unpack(">IIBBBBB", data)
        elif header is None:
            break
        elif kind == b"IDAT":
            chunks.append(data)
        elif kind == b"IEND" and length == 0 and end == len(content) and chunks:
            width, height, bits, color, compression, filter_method, interlace = header
            channels = {0: 1, 2: 3, 4: 2, 6: 4}.get(color)
            if not (
                0 < width * height <= 4_000_000 and channels and bits == 8
                and compression == filter_method == interlace == 0
            ):
                raise ValueError("PNG must be an 8-bit, non-interlaced grayscale or RGB raster.")
            stride = width * channels + 1
            size = height * stride
            try:
                decoder = zlib.decompressobj()
                pixels = decoder.decompress(b"".join(chunks), size + 1)
            except zlib.error:
                break
            if (
                not decoder.eof or decoder.unused_data or len(pixels) != size
                or any(value > 4 for value in pixels[::stride])
            ):
                break
            return {
                "format": "PNG", "width": width, "height": height, "size": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
            }
        elif kind not in {b"gAMA", b"cHRM", b"sRGB", b"pHYs", b"tRNS"}:
            break
        offset = end
    raise ValueError("PNG contains invalid, unsupported, or trailing image data.")


def binary_diff(before, after):
    return (
        f"Binary image changed\n"
        f"Before SHA-256 {hashlib.sha256(before).hexdigest()} ({len(before)} bytes)\n"
        f"After SHA-256 {hashlib.sha256(after).hexdigest()} ({len(after)} bytes)"
    )
