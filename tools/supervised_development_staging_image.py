"""Read-only QCOW2 preparation inspection, without mounting or booting an image.

Only the authenticated, standalone, unencrypted v3 image subset is accepted.
This is not an installer or a general image converter. Unsupported features fail.
The final installation must also validate the image with packaged qemu-img.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

from tools.supervised_development_staging_io import sha_file


def export_partition(image: Path, output: Path, expected_sha256: str):
    if sha_file(image) != expected_sha256:
        raise ValueError("unverified_image")
    with image.open("rb") as source:
        h = source.read(112)
        magic, version, backing, backing_size, bits, size, crypt, l1size, l1offset = struct.unpack(
            ">IIQIIQIIQ", h[:48]
        )
        if (
            magic != 0x514649FB
            or version != 3
            or backing
            or backing_size
            or crypt
            or bits != 16
            or not 0 < size <= 16 * 1024**3
            or any(struct.unpack(">QQQ", h[72:96]))
            or h[104] != 0
        ):
            raise ValueError("unsupported_image_features")
        cluster = 1 << bits
        if l1size != (size + (cluster**2 // 8) - 1) // (cluster**2 // 8):
            raise ValueError("image_l1_size")
        source.seek(l1offset)
        l1 = struct.unpack(">" + "Q" * l1size, source.read(8 * l1size))
        tables = {}

        def block(index):
            a, b = divmod(index, cluster // 8)
            if a not in tables:
                offset = l1[a] & ((1 << 56) - 1)
                if not offset:
                    return bytes(cluster)
                source.seek(offset)
                tables[a] = struct.unpack(">" + "Q" * (cluster // 8), source.read(cluster))
            entry = tables[a][b]
            if not entry or (entry & 1 and not entry & (1 << 62)):
                return bytes(cluster)
            if entry & (1 << 62):
                shift = 62 - (bits - 8)
                offset = entry & ((1 << shift) - 1)
                sectors = ((entry >> shift) & ((1 << (bits - 8)) - 1)) + 1
                source.seek(offset)
                decoder = zlib.decompressobj(-12)
                raw = decoder.decompress(source.read(sectors * 512 - offset % 512), cluster + 1)
                if len(raw) != cluster or not decoder.eof:
                    raise ValueError("image_compressed_cluster")
                return raw
            source.seek(entry & ((1 << 56) - 1))
            raw = source.read(cluster)
            if len(raw) != cluster:
                raise ValueError("image_short_cluster")
            return raw

        first = block(0)
        if first[512:520] != b"EFI PART":
            raise ValueError("image_gpt_required")
        table_lba, count, entry_size = struct.unpack_from("<QII", first, 512 + 72)
        if count > 128 or entry_size != 128 or table_lba * 512 + count * 128 > cluster:
            raise ValueError("image_partition_table_bound")
        linux = {
            bytes.fromhex("af3dc60f838472478e793d69d8477de4"),
            bytes.fromhex("e3bc684fcde8b14d96e7fbcaf984b709"),
        }
        ranges = []
        for index in range(count):
            p = first[table_lba * 512 + index * 128 : table_lba * 512 + (index + 1) * 128]
            if p[:16] in linux:
                start, end = struct.unpack_from("<QQ", p, 32)
                ranges.append((start * 512, (end + 1) * 512))
        if len(ranges) != 1 or not 0 <= ranges[0][0] < ranges[0][1] <= size:
            raise ValueError("image_root_partition_ambiguous")
        start, end = ranges[0]
        with output.open("xb") as target:
            for offset in range(start // cluster * cluster, end, cluster):
                raw = block(offset // cluster)[max(0, start - offset) : min(cluster, end - offset)]
                if raw.strip(b"\0"):
                    target.write(raw)
                else:
                    target.seek(len(raw), 1)
            target.truncate(end - start)
        return {
            "image_sha256": expected_sha256,
            "partition_start": start,
            "partition_bytes": end - start,
            "partition_sha256": sha_file(output),
        }
