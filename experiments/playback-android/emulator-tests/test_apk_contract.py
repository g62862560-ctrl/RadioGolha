"""Exercise the local test APK gate without requiring an Android SDK."""

import importlib.util
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path


EXPERIMENT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('apk', EXPERIMENT / 'inspect-android-artifact.py')
APK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(APK)


class ApkContractTests(unittest.TestCase):
    def test_requires_matching_elf_machine_and_exact_packaged_station_seed(self):
        with tempfile.TemporaryDirectory() as temp:
            archive_path = Path(temp) / 'test.apk'
            seed = b'[{"url":"mms://www.radiogolha.net/RadioGolha"}]'
            for machine, packaged_seed, expected_error in (
                (183, seed, None), (62, seed, 'ELF'), (183, b'[]', 'station'),
            ):
                with self.subTest(machine=machine, seed_matches=seed == packaged_seed):
                    elf = bytearray(120)
                    elf[:6] = b'\x7fELF\x02\x01'
                    struct.pack_into('<H', elf, 18, machine)
                    struct.pack_into('<Q', elf, 32, 64)
                    struct.pack_into('<HH', elf, 54, 56, 1)
                    struct.pack_into('<I', elf, 64, 1)
                    struct.pack_into('<Q', elf, 112, 16384)
                    item = zipfile.ZipInfo('lib/arm64-v8a/libnative_decoder.so')
                    item.extra = bytes(16384 - 30 - len(item.filename))
                    with zipfile.ZipFile(archive_path, 'w') as archive:
                        archive.writestr(item, elf)
                        archive.writestr('assets/radios.json', packaged_seed)
                    if expected_error:
                        with self.assertRaisesRegex(ValueError, expected_error):
                            APK.verify_test_apk(archive_path, 'arm64-v8a', seed)
                    else:
                        APK.verify_test_apk(archive_path, 'arm64-v8a', seed)
