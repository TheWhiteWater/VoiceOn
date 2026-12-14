# VoiceOn data use

VoiceOn runs a browser extension and a service on your computer. VoiceOn has no developer-operated account service or analytics endpoint.

**Using the player.** VoiceOn reads the current YouTube video identifier, available caption tracks, caption text and playback position to prepare and synchronize speech. It can request automatic translations from YouTube when enabled. Copy captions writes text to your clipboard on request. Language identification runs locally. Speech synthesis runs on your computer.

**Chrome Web Store.** This build requires YouTube captions. The separate unpacked build can also download video audio for local transcription when captions are unavailable or speech recognition is selected.

**Translation.** A local model can translate on your computer. If you choose a network API or Claude Code, caption text, translation instructions and timing information can go to that endpoint or to the provider configured in Claude Code. An API key is sent to the endpoint you configure. Use HTTPS for remote endpoints. In installations with MCP enabled, a connected client can request original and translated text for its own model.

**ChatGPT.** The local companion handles OpenAI sign-in. It stores credentials in an owner-only file next to the configuration. Testing sends a fixed sample. After activation, OpenAI can receive transcript text, draft translations, timing constraints and prompts during voice-over, including in the background. This uses your ChatGPT plan or credits. VoiceOn sends no audio or video to OpenAI. Disconnect attempts revocation and clears local tokens. The registration ID, host ID and account identifier remain for reconnection.

**Chrome Translator (older configurations).** When selected, the browser translates captions on this device. Chrome may download language packs. VoiceOn skips YouTube’s translation draft and does not fall back to a cloud translator if Chrome cannot translate a language pair.

**Model downloads.** The local service contacts Hugging Face for optional model files and GitHub for the built-in Gemma runtime. These downloads do not include captions or video identifiers. Choosing Ukrainian with Qwen or requesting recognition in an unpacked build can start a download automatically. The Models section manages private copies under the installation directory. Shared weights remain in their original folders.

**Storage.** Browser settings and recent error records stay in extension storage. VoiceOn keeps the translator configuration and any saved API key in an owner-readable file, normally `~/.config/voiceon/config.json`. Video audio, captions, transcripts, translations and generated voices can be cached under `cache/` in the installation directory. The dub size limit applies to `cache/dubs/`. TubeBridge can also keep a video in its local VoiceOn corpus.

**Removing data.** Removing the extension clears its browser storage. To remove the service's retained data as well, stop it and remove the relevant cache files, logs and configuration from your installation. If you use TubeBridge or an MCP client, manage its stored corpus or conversation history separately. Each external provider you choose applies its own retention settings.
