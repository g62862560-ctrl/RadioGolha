# Android storage compatibility and upgrade gates

## Today's side-by-side experiment

`com.radiogolha.ffmpeg` is **not** an update to `com.radiogolha`. Its Java/Kotlin namespace is shared, but Android gives the two application IDs separate private data. The experiment opens only its own `MODE_PRIVATE` preferences and `filesDir`; it does not search for or copy production data. The experiment starts with its own defaults and bundled station seed. Installing, launching, or removing it should not change production settings or stations.

For data you already have as a shareable station JSON file, use **Import stations** and select that file in Android's document picker. This is the existing opt-in merge: it appends new URLs, keeps an existing station's name for a case-insensitive URL match, and can mark a matched station as a favorite if the imported item is favorited. It does not import settings. The stock Android app does not export its private station list or preferences; neither app needs cross-package access. Re-enter settings manually if you want to mirror them in the experiment.

## Future in-place production update: reuse, do not migrate

A qualifying in-place Android package update retains the installed app's private data. This experiment builds the production `MainActivity.kt` and `StationStore.kt` unchanged, so there is no migration to run, no schema marker to update, and no existing data to copy or reset on first launch. Keep these storage contracts when integrating the engine into production:

| Storage | Production format read by the experiment |
| --- | --- |
| `radio_golha` private `SharedPreferences` | `url` (String), `volume` (Int), `autoplay_select` (Boolean), `autoplay_startup` (Boolean) |
| `filesDir/stations.json` | UTF-8 array with `name` and `url` strings and a `favorite` Boolean, including `[]` for a deliberately empty list. The parser also accepts the existing import format: a case-insensitive `stations` wrapper and case-insensitive fields. |

Valid existing station files are read without reseeding or rewriting. An absent station file seeds from bundled `radios.json`. For unreadable station data, the shared production code retains its existing recovery behavior: it attempts to copy the file to `stations.json.bak`, then reseeds. This is not a guaranteed backup; do not treat corrupted data as covered by the compatibility result.

## Release checklist (not exercised by side-by-side builds)

1. Use production application ID `com.radiogolha` and a `versionCode` **higher than the maximum actually shipped** to the intended channel/ABIs. The measured stock LibVLC APKs use code `1`; verify against real deployed artifacts rather than relying on that local baseline. Keep the experiment's package ID unchanged.
2. Verify the app-signing certificate of the installed artifact and candidate with `apksigner verify --print-certs` (or the Play app-signing certificate for Play-delivered APKs, not the upload certificate). Match the installed signer or use a platform-supported signing lineage. The stock repo's local release is debug-signed; another machine's debug key, a test key, or a new release key is not automatically compatible. If signing continuity is unavailable, stop: uninstall/reinstall is not an update and erases private data. See [Android app updates](https://developer.android.com/google/play/app-updates).
3. Check supported devices before rollout. Stock also builds `armeabi-v7a`; the experiment ships only `arm64-v8a` and `x86_64`. Do not offer a candidate to unsupported devices. Review backup policy separately: stock opts into Android backup, the side-by-side experiment disables cloud backup, and the production integration should not inherit the experiment's policy accidentally.
4. On disposable devices/profiles for supported ABIs, install the actual legacy build; save a non-default URL, volume, both autoplay preferences, and custom/favorited stations. Install the correctly signed candidate as an update **without uninstalling or clearing data**. Verify the URL, volume, autoplay toggles, station names/URLs/favorites, and their retention after relaunch. Check that the retained URL is the one used if startup autoplay is on. Repeat with a deliberately empty station list and with a side-by-side install to verify production data is untouched. Test a clean install separately for expected seed/default behavior.

## Offline regression checks

From the repository root, no device or native decoder is required:

```powershell
python -B -m unittest discover -v -s experiments/playback-android/emulator-tests -p test_upgrade_contract.py
.\android\gradlew.bat -p experiments/playback-android :app:testDebugUnitTest --tests com.radiogolha.LegacyStationCompatibilityTest
```

The Python tests guard shared-source wiring, package separation, and the original file and preference contract. JVM tests exercise the production station parser/writer against the original persisted JSON; neither suite substitutes for a signed in-place upgrade test.
