# Page Reader and VoiceOn

Two independent Chrome extensions use one local speech companion on Linux. Install either extension on its own or use both in the same browser.

**ChatGPT (Linux).** Open Settings → Translation mode → ChatGPT → Set up ChatGPT. Sign in through OpenAI, pick an available model and try the fixed Ukrainian sample. Only the confirmation below the sample enables video translation. Disable YouTube auto-translation and use a new video with foreign captions to test it. Disconnect restores the previous translator if ChatGPT is active. No Codex installation or API key is needed for this option. Plan access and limits depend on the account.

| Extension | What you hear | Hardware |
| --- | --- | --- |
| **Page Reader** | An English or Russian article, story or selected passage read aloud. The current paragraph is highlighted as you listen. | CPU |
| **VoiceOn** | A YouTube video with a synchronized English or Ukrainian voice-over (also Russian in the personal build). You control the original audio and the translated voice separately. | Supported NVIDIA CUDA or AMD ROCm GPU |

**Both are free for personal and other noncommercial use.** Their interfaces open in English. Public VoiceOn supports English and Ukrainian. Personal VoiceOn also supports Russian. [Licence](LICENSE) · [Page Reader privacy](products/page-reader/PRIVACY.md) · [VoiceOn privacy](extension/PRIVACY.md) · [Русская документация](README.ru.md)

## From YouTube captions to spoken English or Ukrainian

Choose the language you want to hear. VoiceOn can translate captions from any source language your selected translator supports. German and Japanese captions can both become English narration. Choose English for an English tutorial to hear the original wording in a different voice while you watch the instructor’s cursor.

### Engineering and benchmarks

A subtitle gives us a start time and an end time. The translated sentence may take longer to say. VoiceOn estimates that cost before spending GPU time, then checks the audio it actually received.

| What we measured | Previous approach | VoiceOn | Test conditions |
| --- | ---: | ---: | --- |
| Mean absolute error when predicting speech duration | 0.574 s | **0.269 s** | 1,220 English and Russian phrases from 30 videos. Five folds held out entire videos. For the 318 English phrases measured before time stretching, the error went from 0.422 to 0.321 s. |
| English OmniVoice synthesis and audio checks | 4.900 s at 32 steps, 2.499 s at 16 | **1.860 s in Auto** | Eight lines, one voice, median of three warmed-up GPU runs. Five lines used 8 steps and three used 16. |
| Wait for a playable audio buffer at 1× | Fixed 180 s of audio or the remaining track | **7.84 s earlier** | Replay of 33 track-generation logs. This is the median paired saving among the 19 tracks that started earlier, measured at buffer readiness. |

**Where the gains come from**

* **Plan before synthesis.** We trained CatBoost on our own dub timings and exported its numerical trees. The companion evaluates them directly. Auto budgets 8 steps for straightforward lines, 16 for short replies or difficult text, and 32 for dense numbers or recovery. [Duration estimator](voiceon/duration.py) · [Synthesis scheduler](voiceon/phrases_audio.py)
* **Recover a missing reply without regenerating its neighbours.** In listening tests a short reply could come back as a click surrounded by silence. VoiceOn trims the clip, measures its duration and counts active 10 ms frames. Failed clips get another pass with adjusted sampling. In the 0.44 short-line trial, all 32 English and 100 Russian clips passed the signal checks, including seven Russian retries. Those checks measure presence of audio. We evaluate pronunciation separately by listening. [Audio checks](voiceon/phrases_audio.py)
* **Keep dialogue turns through translation.** VoiceOn sends the full timed transcript in one request. It can accept several replies inside one caption, distribute its time between them, and reject a translation that crosses an explicitly marked speaker change before synthesis. OmniVoice reuses a saved voice reference across batches. [Caption processing](phrases.py)
* **Start from the viewer’s playhead.** The player measures generation throughput and playback rate, then checks how much consecutive speech is ready at the current position. It can start playing while the GPU is still producing later segments. [Playback logic](extension/sync.js) · [Log replay](bench/lab_gate.mjs)
* **Find the speech before running Whisper.** In the unpacked build, Silero VAD locates speech on the CPU. VoiceOn groups it into windows up to 30 seconds, skips gaps between windows, runs Whisper large-v3 in batches and maps the timestamps back onto the video. The store build starts from YouTube captions. A local language identifier checks the caption text before VoiceOn selects the translation route. [Speech recognition](asr.py) · [Language identification](caption_language.py)

## Chrome Web Store

On **Ubuntu or Debian (x86-64)** with a supported NVIDIA CUDA or AMD ROCm GPU:

1. [Download VoiceOn Setup for Linux (.deb)](https://github.com/TheWhiteWater/VoiceOn/raw/refs/heads/master/packaging/linux/dist/voiceon-setup_0.45.2-1_amd64.deb) and open it with your software installer.
2. Open **VoiceOn Setup** from the applications menu and click **Set up VoiceOn**. It downloads the GPU libraries and OmniVoice (about 3.3 GB for the model). Keep the window open until it says **Ready**.
3. Open VoiceOn in Chrome, start the server, then enable **Voice-over** on a captioned video. Try English narration on a video with English captions first.

The package installs a setup window. The speech runtime and model downloads belong to your user account. Setup uses the store extension ID automatically. For other Linux distributions or an existing source installation, use the [Linux source installer](#install-on-linux) and the command shown in the extension popup.

The store build requires captions. The unpacked version also supports local transcription. Review [data use](extension/PRIVACY.md) before selecting a translation provider.

To reproduce the store ZIP, run `python3 scripts/package_extensions.py --store`. The file is under `build/extensions/store/public/`.

## Install on Linux

You need Git (or a source archive), Python 3, FFmpeg, Chrome or Chromium, and [uv](https://docs.astral.sh/uv/getting-started/installation/). Download the source archive for your release and open a terminal inside the extracted directory. To use the current source from GitHub, run:

```sh
git clone https://github.com/TheWhiteWater/VoiceOn.git
cd VoiceOn
```

Choose one installation command.

| To install | In the terminal | In Chrome, load this folder |
| --- | --- | --- |
| Page Reader | `sh install.sh --product page-reader` | `build/extensions/page-reader` |
| VoiceOn | `sh install.sh --product voiceon` | `build/extensions/public/voiceon` |
| Both | `sh install.sh --product both` | Load `build/extensions/page-reader` and `build/extensions/voiceon` |

Open `chrome://extensions`, enable **Developer mode**, click **Load unpacked**, and select the folder in the last column. Click **Start server** in either toolbar popup, or run `.venv/bin/python server.py` in the same checkout. Once ready, the service listens on `127.0.0.1:3610`.

If you install a store build or unpack a release ZIP in another directory, copy its 32-letter ID from `chrome://extensions`. For a first installation run `sh install.sh --product page-reader --extension-id ID` or `sh install.sh --product voiceon --extension-id ID`. With a companion already installed for that product, run `sh native/install.sh ID`. Registering the second extension preserves the first. To add GPU dubbing to an existing reader installation, run the VoiceOn install command in the same checkout.

VoiceOn alone starts with OmniVoice (about 3.3 GB) plus the GPU and server libraries. Page Reader installs its own Silero voices and Russian stress dictionaries. Installing both keeps the personal VoiceOn build.

**Settings → Models** shows sizes, download progress and retry controls. Selecting Ukrainian downloads Qwen3 Ukrainian (2.5 GB) unless you chose OmniVoice. If captions and a saved transcript are unavailable, VoiceOn downloads Whisper large-v3 (3.1 GB). The CPU fallback uses its own faster-whisper cache. For offline use, download the models in advance.

To translate locally on Linux x86-64, choose **Use built-in Gemma 4 12B** and save. VoiceOn fetches the Q4 weights (7 GB) and a checked llama.cpp Vulkan runtime (37 MB). A matching local file at ~/Models/gemma-4-12b-it-qat-q4_0.gguf is reused. Uncheck the box to supply a running OpenAI-compatible server. A cloud API receives the captions or recognized speech.

VoiceOn verifies downloads before activating them. Removing an optional model deletes its VoiceOn copy only. Shared files and the required OmniVoice installation are protected. Using a removed model will download it again.

## Read a page

Open an article and click **Page Reader → Read page**. To hear a single passage, select it and choose **Read selection**. If you already translated a page into English or Russian with Chrome, start reading after the translation appears. Try the same button on a bedtime story. The voice continues when you close the popup. Use **Pause**, **Previous paragraph** or **Next paragraph** to listen at your pace.

On Linux, **Alt+Shift+U** opens Page Reader, **Alt+Shift+L** starts or pauses reading and **Alt+Shift+S** reads a selection. **Alt+Shift+V** opens VoiceOn. You can customize the keys at `chrome://extensions/shortcuts`.

![Page Reader highlighting a translated library notice in Chrome](docs/voiceon-reading.png)

## Dub a YouTube video

On a YouTube watch page, open VoiceOn next to the captions button. Choose **Translate to**, pick the language and turn on **Voice-over**. The local service prepares the track. Pause, seek or change speed with the video controls. Lower **Original audio** to hear the translated voice more clearly.

**Speech server ready** reports the state of the VoiceOn speech service. **Use YouTube captions** and **Use YouTube auto-translation** start enabled. Turn off auto-translation to use original captions with your translator. In the unpacked build, turn off captions to transcribe the audio with Whisper. Save the choices before starting the next voice-over. If you use an external model server, start it separately. Check **Voice-over text** in the player for the actual source of the current track. Changing settings does not change an existing recording.

Ukrainian speech uses Qwen3 Ukrainian by default, with OmniVoice available in Settings.

Loading the unpacked source directory `extension/` previews the public UI. Selecting English or Ukrainian in the player also sets the interface language. **Local model or API** accepts an OpenAI-compatible address, model name and optional key. Claude Code runs the signed-in CLI. **ChatGPT** uses the linked account. YouTube captions and auto-translation are independent preferences. A previously configured private provider stays active until you save a replacement.

Build the public extension with `python3 scripts/package_extensions.py --product voiceon --public`. Its unpacked directory and ZIP are in `build/extensions/public/`. The personal build omits the flag and stays in `build/extensions/`. In the personal build, interface and voice-over choices are independent. Both builds accept other source caption languages. The companion server is shared.

Ukrainian video dubbing defaults to [Qwen3 Ukrainian by aloudreader](https://huggingface.co/aloudreader/qwen3-tts-0.6b-uk-styles). Choose **Voice** in the YouTube player to select an OmniVoice alternative or a different preset. Qwen uses local OmniVoice reference recordings and runs in a separate process that exits after five idle minutes. If the Ukrainian weights are absent, VoiceOn selects OmniVoice. Switching engines keeps separate audio tracks. English and Russian use OmniVoice.

Under **OmniVoice**, **Auto** estimates each English or Russian phrase with a bundled duration model trained using CatBoost. It uses 8 steps for simpler lines, 16 for short or harder lines and 32 for dense numbers and retries. It requires no additional downloads. Short lines get extra room. Review pronunciation before relying on a fast mode.

Choose **Fast** to generate English and Russian dubs in 16 steps. **Trial** (8 steps) is faster but can skip or mispronounce words. **Standard** (32 steps) is the default. OmniVoice uses 32 steps for Ukrainian and for retries. These step settings do not apply to Qwen. The setting applies to the next dub and each mode has a separate audio cache. The voice and playback speed stay the same.

![VoiceOn controls in the live YouTube player](docs/voiceon-youtube.png)

Film frame from *Spring*, directed by Andy Goralczyk. © Blender Foundation | cloud.blender.org/spring. Shown with the VoiceOn controls. [Blender Studio](https://studio.blender.org/projects/spring/pages/about/) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

## How it works

1. **Captions.** The extension first reads captions from the YouTube player. In the unpacked build, if the player supplies none, the server can fetch them through TubeBridge, our free tool for working with YouTube transcripts. This build can also recognise the speech with Whisper large-v3. On our test machine it transcribed a 13-minute video in about 1.5 minutes on GPU. It can also run on CPU. [TubeBridge on GitHub](https://github.com/TheWhiteWater/tube-bridge)
2. **Translation.** VoiceOn checks the caption language locally with py3langid before selecting the route. It also checks translated scripts and cached tracks. Matching captions go straight to speech. When translation is needed, VoiceOn sends the full timed transcript to the selected translator in one request. It checks the entire script before generating audio in pieces. If the model cannot handle the length or leaves out a line, translation stops without an automatic retry.
3. **Voice.** OmniVoice speaks each phrase at its own pace. VoiceOn can speed up a recording to help it fit its caption window. [OmniVoice](https://huggingface.co/k2-fsa/OmniVoice)
4. **One track** as long as the video, played in sync with it (pause, seek and speed follow the video); the original
   sound is lowered (20% by default), translated subtitles appear over the player.

Playback can start once enough audio is available ahead of the viewer. If a voice fails partway, the player shows how many phrases were voiced and offers a retry. On our test machine (Radeon RX 7900 XTX, local
Gemma translator) a 13.5-minute Chinese video without captions is recognised, translated into English and voiced in
under 3 minutes; an 18-minute video with captions in your language is voiced in under 1.5 minutes. The finished dub is cached.

## Watch together with your agent (MCP)

The GPU installation includes an MCP server for Claude Code, Codex and other agents. The agent translates the captions with
its own model, VoiceOn voices them, and the agent keeps the video's content (original and translation with
times) to discuss it with you afterwards. After a completed dub, VoiceOn also asks TubeBridge to add the video to your local `voiceon` collection so you can find it again.

```bash
claude mcp add --scope user voiceon -- "$PWD/.venv-tts/bin/python" "$PWD/mcp_server/voiceon_mcp.py"
```

Tools: `dub_prepare`, `dub_lines`, `dub_translate`, `dub_status`, `dub_transcript`.

## Voices

Measured by us, not quoted from model cards (`engines/catalog.json`, `bench/voices.py`):

| Voice | Languages | Licence | Speed* | GPU memory |
| --- | --- | --- | --- | --- |
| **OmniVoice** (recommended) | 600+ incl. ru, en, zh | CC BY-NC weights (noncommercial), Apache-2.0 code, Boson-licensed audio tokenizer | 0.07–0.14 s per second of speech on a full video, in batches of 8 | 2.5–3 GB |
| VoxCPM2 | 30 incl. ru, en, zh | Apache-2.0 | 3.1 s | 6.4 GB |
| ChatterBox Multilingual | 23 incl. ru, en | MIT | 1.1 s | 3.6 GB |
| Silero | ru, en and a few more | CC BY-NC (non-commercial) | 0.04 s on CPU | — |
| Fish Audio S2 Pro | 80+ | research and non-commercial only | 14 s | ~10 GB |

\* generation time per second of speech on a Radeon RX 7900 XTX; lower is faster.

## Tests

To compare 32, 16 and 8 synthesis steps on the same voices, run `.venv-tts/bin/python bench/omni_steps.py logs/omni-trial --asr` on a GPU installation. Use a new output directory each time. The benchmark writes WAVs, timings and local Whisper transcripts. Speech recognition checks the words only. Listen to the examples to compare delivery.

[Run the server, extension and Chromium regression tests](tests/README.md).

## Licence

You can use, change and share VoiceOn for noncommercial purposes, including personal study and hobby projects. Using it in a commercial product, for paid client work or to run a business is prohibited. [PolyForm Noncommercial License 1.0.0](LICENSE)

TubeBridge is a separate project. Its published 1.1.7 release is available under MIT. [TubeBridge 1.1.7 on PyPI](https://pypi.org/project/tube-bridge/1.1.7/)

The GPU installer downloads the pretrained OmniVoice weights directly from their authors. These weights are for noncommercial use under CC BY-NC. The Boson and Meta terms apply to the audio tokenizer. [OmniVoice model card](https://huggingface.co/k2-fsa/OmniVoice#license) · [Tokenizer notices and agreements](engines/licenses/omnivoice/NOTICE)

Built with Meta Llama 3. Built with Higgs Materials licensed from Boson AI USA, Inc., Copyright Boson AI USA, Inc., All Rights Reserved and Meta Llama 3 licensed under the Meta Llama 3 Community License, Copyright Meta Platforms, Inc., All Right Reserved.
