# VoiceOn data use

VoiceOn runs a browser extension and a service on your computer. VoiceOn has no developer-operated account service or analytics endpoint.

**Reading a page.** When you ask VoiceOn to read, the extension extracts the article or your selection and sends its text to the speech service on your computer. The browser keeps the current reading position and text in session storage. The service holds synthesized paragraphs in memory. The normal synthesis log records job identifiers, timings and errors.

**Dubbing a video.** VoiceOn requests captions from YouTube. When it needs to recognize speech, it can download the video's audio and transcribe it locally. The selected translator can receive captions or recognized speech, timing information and translation instructions, including for language detection. The default translator address is on your computer and requires a running local model. Choosing a network address, a cloud API or Claude Code can send that material to the selected service. An MCP client can request the original and translated transcript for use with its own model.

**Storage.** Browser settings and recent error records stay in extension storage. VoiceOn keeps the translator configuration and any saved API key in an owner-readable file, normally `~/.config/voiceon/config.json`. Video audio, captions, transcripts, translations and generated voices can be cached under `cache/` in the installation directory. The dub size limit applies to `cache/dubs/`. TubeBridge can also keep a video in its local VoiceOn corpus.

**Removing data.** Removing the extension clears its browser storage. To remove the service's retained data as well, stop it and remove the relevant cache files, logs and configuration from your installation. If you use TubeBridge or an MCP client, manage its stored corpus or conversation history separately. Each external provider you choose applies its own retention settings.
