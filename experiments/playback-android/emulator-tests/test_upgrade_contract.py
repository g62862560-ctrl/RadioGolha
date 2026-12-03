"""Offline source guards for the shared Android storage and package contract."""

import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path


EXPERIMENT = Path(__file__).resolve().parents[1]
PRODUCTION = EXPERIMENT.parents[1] / 'android/app'
JAVA = 'src/main/java/com/radiogolha'
ANDROID = '{http://schemas.android.com/apk/res/android}'


class UpgradeContractTests(unittest.TestCase):
    def test_experiment_compiles_original_preference_and_station_code(self):
        gradle = (EXPERIMENT / 'app/build.gradle.kts').read_text(encoding='utf-8')
        for name in ('MainActivity.kt', 'StationStore.kt'):
            with self.subTest(source=name):
                self.assertIn(f'"com/radiogolha/{name}"', gradle)
                self.assertFalse((EXPERIMENT / 'app' / JAVA / name).exists())
        self.assertIn('rootProject.file("../../android/app/src/main")', gradle)
        self.assertIn('kotlin.srcDir(syncSharedSources)', gradle)

    def test_legacy_preferences_keep_original_names_and_android_types(self):
        activity = (PRODUCTION / JAVA / 'MainActivity.kt').read_text(encoding='utf-8')
        self.assertRegex(activity, r'getSharedPreferences\(\s*"radio_golha"\s*,\s*MODE_PRIVATE\s*\)')
        keys = re.findall(r'const val (KEY_\w+)\s*=\s*"([^"]+)"', activity)
        for name, key, kind in (
            ('KEY_URL', 'url', 'String'),
            ('KEY_VOLUME', 'volume', 'Int'),
            ('KEY_AUTO_SELECT', 'autoplay_select', 'Boolean'),
            ('KEY_AUTO_STARTUP', 'autoplay_startup', 'Boolean'),
        ):
            with self.subTest(key=key):
                self.assertIn((name, key), keys)
                self.assertRegex(activity, rf'prefs\.get{kind}\(\s*{name}\b')
                self.assertRegex(activity, rf'prefs\.edit\(\)\.put{kind}\(\s*{name}\b')

    def test_legacy_station_file_is_app_private(self):
        store = (PRODUCTION / JAVA / 'StationStore.kt').read_text(encoding='utf-8')
        self.assertRegex(store, r'const val FILE_NAME\s*=\s*"stations\.json"')
        self.assertIn('File(context.filesDir, FILE_NAME)', store)

    def test_experiment_keeps_distinct_application_id_and_no_shared_uid(self):
        for app, package in ((PRODUCTION, 'com.radiogolha'),
                             (EXPERIMENT / 'app', 'com.radiogolha.ffmpeg')):
            with self.subTest(package=package):
                gradle = (app / 'build.gradle.kts').read_text(encoding='utf-8')
                self.assertEqual(re.findall(r'applicationId\s*=\s*"([^"]+)"', gradle), [package])
                manifest = ET.parse(app / 'src/main/AndroidManifest.xml').getroot()
                self.assertNotIn(f'{ANDROID}sharedUserId', manifest.attrib)
                if package == 'com.radiogolha.ffmpeg':
                    self.assertEqual(manifest.find('application').get(f'{ANDROID}allowBackup'), 'false')
