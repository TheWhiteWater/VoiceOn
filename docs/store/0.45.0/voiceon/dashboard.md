# VoiceOn

Primary language English. Secondary language Ukrainian. Suggested category Entertainment. Free distribution.

Single purpose. Hear a synchronized English or Ukrainian voice track in a YouTube video.

| Permission | Why VoiceOn uses it |
| --- | --- |
| scripting | Read the active video's caption tracks from its YouTube player and control the translated playback. |
| clipboardWrite | Copy the caption transcript only when the user chooses Copy captions. |
| offscreen | Play the synchronized voice track independently of the toolbar popup. |
| storage | Store voice, language and volume preferences, dubbing session state and recent diagnostics. |
| nativeMessaging | Start the installed local companion when requested. |
| https://www.youtube.com/* | Put controls in the player and obtain the selected video's captions. |
| http://127.0.0.1:3610/* | Request translation jobs, audio and settings from the user's companion. |

Remote executable code. No. Browser-side code ships in the ZIP. The separately installed companion returns audio and data.

## Privacy

https://github.com/TheWhiteWater/VoiceOn/blob/master/extension/PRIVACY.md

Website content includes captions, translations and generated speech. Video identifiers, playback events and job state support synchronization and cache lookup. The companion stores optional authentication credentials locally. ChatGPT sign-in uses OpenAI account identifiers and tokens. The selected translation service can receive text and timing data. YouTube can receive automatic translation requests. No developer analytics, advertising or data sales.

## Reviewer instructions

Install the Linux companion following https://github.com/TheWhiteWater/VoiceOn#chrome-web-store with the extension ID shown in the popup. Use a supported CUDA or ROCm GPU. Start the companion and open a YouTube video with English captions. Select English and enable Voice-over in the player. Wait for speech, seek, adjust the two volume sliders, then disable Voice-over. No third-party translation account is needed for this test. Videos without captions cannot start new voice tracks. Screenshots use the packaged controls with a simulated player and companion.
