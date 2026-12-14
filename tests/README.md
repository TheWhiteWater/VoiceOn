# Running the VoiceOn tests

Run these commands from the repository root. The release regressions cover defects reproduced on 0.29.1 and the successful paths readers rely on.

## Server and extension

Use a Python environment with the VoiceOn server dependencies and pytest. The audio tests also need FFmpeg on PATH. The JavaScript suite uses Node's built-in test runner.

```sh
python -m pytest -q tests/
node --test tests/*.test.mjs
```

To run the three worker-specific tests in the GPU worker's Python environment, run `.venv-tts/bin/python tests/test_worker.py`. The tests use a tiny model.

After installing the GPU models, run `.venv-tts/bin/python tests/e2e_gpu_offline.py` to synthesize a phrase on CUDA or ROCm. This uses the installed OmniVoice weights, a temporary voice and an empty offline Hugging Face cache.

## The popup and the audio player in Chromium

Install Playwright for Node and Python. A working VoiceOn service, a YouTube login and API keys are unnecessary for these two commands.

```sh
npm install --prefix tests --no-save --no-package-lock playwright@1.58.2
python -m pip install playwright
python -m playwright install chromium
```

Use the full Chromium executable that the Python installation downloaded for both suites, or set `CHROMIUM_EXECUTABLE` to a compatible local Chromium with support for unpacked extensions.

```sh
export CHROMIUM_EXECUTABLE="$(python -c 'from playwright.sync_api import sync_playwright
with sync_playwright() as p: print(p.chromium.executable_path)')"
node --test tests/*.browser.mjs
python tests/e2e_player.py
```

The browser suites build the two store packages and start the appropriate unpacked extension with a fresh profile and a loopback test API. They cover the article and selection controls, the offline start action, per-language preferences, explicit cloud selection and reopening settings from the player. The player menu tests also check keyboard navigation, copying captions and fitting the controls into a small video player.

The player test generates local audio fragments with FFmpeg. It checks buffering before the full dub is available, seeks in both directions and actual playback in Chromium. To check a finished dub on your local server, pass a job ID and its piece count to the same script.

## User journeys

The [Russian scenario catalog](user-journeys.ru.md) maps browser actions, expected results and named tests. To run the four journey suites on their own:

```sh
node --test tests/session-journeys.test.mjs
node --test --test-concurrency=2 tests/*-journeys.browser.mjs
```

Use a case ID to reproduce one failure, for example `node --test --test-name-pattern=V11 tests/video-journeys.browser.mjs`. The tests assert the expected user experience and fail if the extension behaves differently. Their watch pages and audio responses run locally.

For an additional check of V07 and V11 on public YouTube pages, run `node --test tests/live-youtube-journeys.mjs`. It needs internet access. A fresh profile loads the real player while the test supplies the VoiceOn API and audio. This run is separate from the offline suites.

To check caption retrieval, synthesis and playback together, start the installed GPU server and run `python tests/e2e_youtube.py jNQXAC9IVRw --lang en --jump 0`. This opens a short English video in a fresh Chromium profile and voices its English captions. It also exercises YouTube's play and volume controls, reloading the tab and switching the dub off. Pass `--chrome /path/to/chromium` to select a browser.

## Diagnosing a failure

| Scenario | Tests |
| --- | --- |
| Silence marked ready, partial audio, a bad cached dub, recovery after restart | `tests/test_dubstop.py` |
| Successful reading and pause while the first paragraph is loading | `tests/background.test.mjs` |
| Default translator, explicit local translation, saved credentials when a provider or model changes | `tests/test_provider_settings.py` |
| Whether paragraphs appear in normal service logs | `tests/test_reading_logs.py` |
| First native-helper installation, browser profiles, extension IDs and failed writes | `tests/test_install_native.py` |
| Dictionary warm-up and words that exercise the accent model | `tests/test_accent_compatibility.py` |
| English reading with and without the English Silero voice | `tests/test_voice_availability.py` |

The separate-products browser tests exercise both products installed together, independent Chrome storage, and a standalone reader with no YouTube integration.

The regular RUAccent tests use a small stand-in for the library interface. To check an installed version with real, already downloaded weights, point to the RUAccent data directory (containing `dictionary/` and `nn/`) and run the additional offline test:

```sh
VOICEON_TEST_RUACCENT_WEIGHTS=/path/to/weights python -m pytest -q tests/test_accent_compatibility.py -k installed
```

The new popup tests find controls by ID, role, focus and visibility. Provider names identify the receiving service. Speech samples exercise particular languages. Service-worker tests check the messages for preparation, buffering, timing and failures.

The Chromium suite also checks first-run English, switching to Russian while a YouTube menu is open, stored interface preferences, unsaved translator settings, the companion check page and access to the language selector while the local server is offline.
