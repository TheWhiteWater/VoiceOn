# VoiceOn

**Read web pages aloud and hear YouTube videos in your language.** VoiceOn takes a video's captions
(or recognises the speech when there are none), translates them, synthesises a voice track locally and
plays the voice over the video, in sync. It also reads web pages aloud.

**VoiceOn is free for personal and other noncommercial use.** Commercial use, including use in a company's business operations, is prohibited. [VoiceOn licence](LICENSE)

Speech synthesis runs on your computer. Translation starts with a local OpenAI-compatible endpoint that you supply.
If you choose a cloud provider, it receives the captions or recognized speech used for translation.
VoiceOn requires no account of its own. The interface opens in English. To use Russian, open **Settings → Interface language** and select **Русский**. This choice is independent of the reading voice and the YouTube dubbing language. [How VoiceOn uses and stores data](extension/PRIVACY.md)

> Русская документация: [README.ru.md](README.ru.md)
>
> [Reading and dubbing scenarios (in Russian)](docs/spec/user-behavior.ru.md)

The YouTube player lets you choose Russian, English or Chinese for the voice track. For example, you can listen to a Chinese video in English or a Russian video in Chinese. The page reader supports Russian and English.

## How it works

1. **Captions.** The extension first reads captions from the YouTube player. If the player supplies none, the server can fetch them through TubeBridge, our free tool for working with YouTube transcripts. When captions are unavailable, Whisper large-v3 recognises the speech. On our test machine it transcribed a 13-minute video in about 1.5 minutes on GPU. It can also run on CPU. [TubeBridge on GitHub](https://github.com/TheWhiteWater/tube-bridge)
2. **Translation** keeps each line short enough to be spoken in its time on screen.
3. **Voice.** OmniVoice speaks each phrase at its own pace. VoiceOn can speed up a recording to help it fit its caption window. [OmniVoice](https://huggingface.co/k2-fsa/OmniVoice)
4. **One track** as long as the video, played in sync with it (pause, seek and speed follow the video); the original
   sound is lowered (20% by default), translated subtitles appear over the player.

Playback can start once enough audio is available ahead of the viewer. If a voice fails partway, the player shows how many phrases were voiced and offers a retry. On our test machine (Radeon RX 7900 XTX, local
Gemma translator) a 13.5-minute Chinese video without captions is recognised, translated into English and voiced in
under 3 minutes; an 18-minute video with captions in your language is voiced in under 1.5 minutes. The finished dub is cached.

## Install (Linux)

On Linux, install Git, Python 3, FFmpeg, Chrome or Chromium, and [uv](https://docs.astral.sh/uv/getting-started/installation/). In a terminal, run:

```sh
git clone https://github.com/TheWhiteWater/VoiceOn.git
cd VoiceOn
sh install.sh
```

The installer prepares a CPU environment, the Russian and English Silero voices, and RUAccent dictionaries and models. Page reading works offline after setup. On a supported NVIDIA (CUDA) or AMD (ROCm) machine, the installer also prepares a GPU environment and downloads OmniVoice (about 3.3 GB) and Whisper large-v3 (about 3.1 GB), on top of the libraries. For page reading alone, run `sh install.sh --cpu`. A machine without a supported GPU gets the page reader. Creating a new video dub with the extension requires the GPU voice.

Allow space for the libraries as well as the models. On our ROCm 7.2 system, the Python environments and speech data take about 25 GB. An additional copy of the packages in a separate `uv` cache takes about 18 GB.

1. Open `chrome://extensions`, enable **Developer mode**, choose **Load unpacked** and select the checkout's `extension` folder.
2. Click **Start server** in the VoiceOn popup or run `.venv/bin/python server.py` from the checkout. The server listens at `http://127.0.0.1:3610/`.
3. On an article, choose **Read page** to read the page or **Read selection** to read your selection. Open **Settings → Reading** to set your preferred voice and speed for each language.
4. On YouTube, open VoiceOn next to the player’s captions button. Choose the dubbing language and voice there. For videos that need translation, open **Translator and storage**, then enter the URL and model name of your running local translator or configure your chosen cloud provider. The installer supplies the speech models. You supply the translator.

![VoiceOn reading an article in Chromium with the current paragraph highlighted and the playback controls open](docs/voiceon-reading.png)

The installer registers a native helper for Chrome and Chromium, including before the first launch of either browser. If you load the release ZIP from another folder or install a store build, copy its 32-letter ID from `chrome://extensions`. Run `sh native/install.sh ID` in the VoiceOn checkout and reload the extension. For an initial installation with that ID, run `sh install.sh --extension-id ID`. To register the helper again after moving the checkout, run `sh native/install.sh` (or `sh native/install.sh ID` for a store installation) and reload the extension.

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

[Run the server, extension and Chromium regression tests](tests/README.md).

## Licence

You can use, change and share VoiceOn for noncommercial purposes, including personal study and hobby projects. Using it in a commercial product, for paid client work or to run a business is prohibited. [PolyForm Noncommercial License 1.0.0](LICENSE)

TubeBridge is a separate project. Its published 1.1.7 release is available under MIT. [TubeBridge 1.1.7 on PyPI](https://pypi.org/project/tube-bridge/1.1.7/)

The GPU installer downloads the pretrained OmniVoice weights directly from their authors. These weights are for noncommercial use under CC BY-NC. The Boson and Meta terms apply to the audio tokenizer. [OmniVoice model card](https://huggingface.co/k2-fsa/OmniVoice#license) · [Tokenizer notices and agreements](engines/licenses/omnivoice/NOTICE)

Built with Meta Llama 3. Built with Higgs Materials licensed from Boson AI USA, Inc., Copyright Boson AI USA, Inc., All Rights Reserved and Meta Llama 3 licensed under the Meta Llama 3 Community License, Copyright Meta Platforms, Inc., All Right Reserved.
