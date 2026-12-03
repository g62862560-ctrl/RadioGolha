"""Report exact native payload and all LOAD alignments for an APK/AAR or Android ELF."""
import argparse
import hashlib
import struct
import zipfile
from collections import defaultdict
from pathlib import Path


def load_alignments(data):
    if data[:4] != b"\x7fELF" or data[4] not in (1, 2) or data[5] != 1:
        raise ValueError("Expected little-endian ELF32 or ELF64")
    if data[4] == 2:
        offset = struct.unpack_from("<Q", data, 32)[0]
        stride, count = struct.unpack_from("<HH", data, 54)
        align_offset, align_type = 48, "<Q"
    else:
        offset = struct.unpack_from("<I", data, 28)[0]
        stride, count = struct.unpack_from("<HH", data, 42)
        align_offset, align_type = 28, "<I"
    values = {struct.unpack_from(align_type, data, p + align_offset)[0]
              for p in range(offset, offset + stride * count, stride)
              if struct.unpack_from("<I", data, p)[0] == 1}
    if not values:
        raise ValueError("No ELF PT_LOAD entries")
    return "/".join(map(str, sorted(values)))


def inspect(path):
    data = path.read_bytes()
    print(f"{path.name}: {len(data):,} bytes SHA-256 {hashlib.sha256(data).hexdigest()}")
    if not zipfile.is_zipfile(path):
        print(f"  ELF PT_LOAD align: {load_alignments(data)}")
        return
    totals = defaultdict(lambda: [0, 0])
    with zipfile.ZipFile(path) as archive:
        for item in archive.infolist():
            parts = item.filename.split("/")
            if len(parts) != 3 or parts[0] not in ("lib", "jni") or not parts[2].endswith(".so"):
                continue
            raw, compressed = item.file_size, item.compress_size
            totals[parts[1]][0] += raw
            totals[parts[1]][1] += compressed
            name_len, extra_len = struct.unpack_from("<HH", data, item.header_offset + 26)
            offset = item.header_offset + 30 + name_len + extra_len
            stored_align = f" offset mod 16K={offset % 16384}" if item.compress_type == zipfile.ZIP_STORED else ""
            print(f"  {item.filename}: raw={raw:,} ZIP={compressed:,} LOAD={load_alignments(archive.read(item))}{stored_align}")
    for abi, (raw, compressed) in sorted(totals.items()):
        print(f"  {abi}: total raw={raw:,} ZIP={compressed:,}")


def verify_test_apk(path, abi, seed):
    name = f'lib/{abi}/libnative_decoder.so'
    with zipfile.ZipFile(path) as archive:
        libraries = [item for item in archive.infolist()
                     if item.filename.startswith(('lib/', 'jni/')) and item.filename.endswith('.so')]
        if [item.filename for item in libraries] != [name]:
            raise ValueError(f'Expected exactly one native library: {name}')
        item = libraries[0]
        elf = archive.read(item)
        machine = {'arm64-v8a': 183, 'x86_64': 62}[abi]
        if elf[4] != 2 or struct.unpack_from('<H', elf, 18)[0] != machine or load_alignments(elf) != '16384':
            raise ValueError(f'Unexpected ELF architecture or LOAD alignment for {abi}')
        if item.compress_type != zipfile.ZIP_STORED:
            raise ValueError('Expected an uncompressed decoder library')
        if archive.read('assets/radios.json') != seed:
            raise ValueError('APK station seed does not match the canonical asset')


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path, nargs="+")
    parser.add_argument('--verify-abi', choices=['arm64-v8a', 'x86_64'])
    parser.add_argument('--station-seed', type=Path)
    args = parser.parse_args()
    if bool(args.verify_abi) != bool(args.station_seed):
        parser.error('--verify-abi and --station-seed must be supplied together')
    for artifact in args.artifact:
        if args.verify_abi:
            verify_test_apk(artifact, args.verify_abi, args.station_seed.read_bytes())
        inspect(artifact)
