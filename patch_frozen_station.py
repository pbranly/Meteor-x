"""Replace METEOR-X's station-dot modules in its PyInstaller one-file archive."""
from __future__ import annotations

import marshal
import shutil
import struct
import sys
import types
import zlib
from pathlib import Path

from PyInstaller.archive.readers import CArchiveReader
from PyInstaller.archive.writers import CArchiveWriter


def copy_n(src, dst, n: int) -> None:
    while n:
        chunk = src.read(min(n, 4 * 1024 * 1024))
        if not chunk:
            raise EOFError(f"Expected {n} more bytes")
        dst.write(chunk)
        n -= len(chunk)


def make_pyz(original: Path, reader: CArchiveReader, source: Path, out: Path) -> None:
    pyz = reader.open_embedded_archive("PYZ.pyz")
    build_code = compile((source / "meteorrx" / "__init__.py").read_text(encoding="utf-8"),
                         "meteorrx/__init__.py", "exec")
    replacements = {"meteorrx": build_code}
    for name in ("config", "i18n", "overlay", "imaging", "engine", "gui", "mosaic", "weather", "view_products", "outputs"):
        path = source / "meteorrx" / f"{name}.py"
        replacements[f"meteorrx.{name}"] = compile(
            path.read_text(encoding="utf-8"), f"meteorrx/{name}.py", "exec")
    assert set(replacements).issubset(pyz.toc)
    toc = []
    with original.open("rb") as src, out.open("wb") as dst:
        src.seek(pyz._start_offset)
        header = bytearray(src.read(16))
        assert header[:4] == b"PYZ\0"
        dst.write(header)
        for name, (typecode, offset, length) in pyz.toc.items():
            new_offset = dst.tell()
            if name in replacements:
                blob = zlib.compress(marshal.dumps(replacements[name]), 6)
                dst.write(blob)
                new_length = len(blob)
            else:
                src.seek(pyz._start_offset + offset)
                copy_n(src, dst, length)
                new_length = length
            toc.append((name, (typecode, new_offset, new_length)))
        toc_offset = dst.tell()
        dst.write(marshal.dumps(toc))
        header[8:12] = struct.pack("!i", toc_offset)
        dst.seek(0)
        dst.write(header)


def parse_toc(reader: CArchiveReader, original: Path):
    with original.open("rb") as src:
        src.seek(reader._end_offset - reader._COOKIE_LENGTH)
        _, _, toc_offset, toc_length, _, _ = struct.unpack(
            reader._COOKIE_FORMAT, src.read(reader._COOKIE_LENGTH))
        src.seek(reader._start_offset + toc_offset)
        original_toc = src.read(toc_length)
    entries = []
    pos = 0
    size = reader._TOC_ENTRY_LENGTH
    while pos < len(original_toc):
        row_len, offset, length, raw_length, compressed, typecode = struct.unpack(
            reader._TOC_ENTRY_FORMAT, original_toc[pos:pos + size])
        name = original_toc[pos + size:pos + row_len].split(b"\0", 1)[0].decode("utf-8")
        entries.append((offset, length, raw_length, compressed, typecode.decode("ascii"), name))
        pos += row_len
    assert pos == len(original_toc)
    assert CArchiveWriter._serialize_toc(entries) == original_toc
    return entries


def make_exe(original: Path, reader: CArchiveReader, pyz: Path, out: Path) -> None:
    entries = parse_toc(reader, original)
    assert entries[-1][-1] == "PYZ.pyz", "Expected PYZ as final payload"
    pyz_offset = entries[-1][0]
    assert entries[-1][3] == 0, "Expected uncompressed embedded PYZ"
    pyz_length = pyz.stat().st_size
    entries[-1] = (pyz_offset, pyz_length, pyz_length, 0, "z", "PYZ.pyz")
    toc = CArchiveWriter._serialize_toc(entries)
    with original.open("rb") as src, out.open("wb") as dst, pyz.open("rb") as middle:
        copy_n(src, dst, reader._start_offset + pyz_offset)
        copy_n(middle, dst, pyz_length)
        dst.write(toc)
        with original.open("rb") as src_cookie:
            src_cookie.seek(reader._end_offset - reader._COOKIE_LENGTH)
            magic, _, _, _, pyvers, pylib = struct.unpack(reader._COOKIE_FORMAT,
                                                           src_cookie.read(reader._COOKIE_LENGTH))
        assert pyvers == 312
        new_toc_offset = pyz_offset + pyz_length
        archive_length = new_toc_offset + len(toc) + reader._COOKIE_LENGTH
        dst.write(struct.pack(reader._COOKIE_FORMAT, magic, archive_length,
                              new_toc_offset, len(toc), pyvers, pylib))
    shutil.copystat(original, out)


def main() -> None:
    original, source, out = map(Path, sys.argv[1:4])
    assert original.is_file() and source.is_dir() and not out.exists()
    reader = CArchiveReader(str(original))
    pyz = out.with_suffix(".pyz")
    make_pyz(original, reader, source, pyz)
    make_exe(original, reader, pyz, out)
    patched = CArchiveReader(str(out))
    old_modules = reader.open_embedded_archive("PYZ.pyz")
    new_modules = patched.open_embedded_archive("PYZ.pyz")
    assert patched.toc.keys() == reader.toc.keys()
    assert new_modules.toc.keys() == old_modules.toc.keys()
    assert new_modules.extract("meteorrx").co_consts[2] == "2026.12.11.11"
    for name in ("config", "i18n", "overlay", "imaging", "engine", "gui", "mosaic", "weather", "view_products", "outputs"):
        assert isinstance(new_modules.extract(f"meteorrx.{name}"), types.CodeType)
    for name in ("meteorrx.receiver", "meteorrx.sdr", "meteorrx.lrpt"):
        assert marshal.dumps(new_modules.extract(name)) == marshal.dumps(old_modules.extract(name))
    print(f"Patched {out} ({out.stat().st_size:,} bytes); receiver and decoder modules preserved")


if __name__ == "__main__":
    main()
