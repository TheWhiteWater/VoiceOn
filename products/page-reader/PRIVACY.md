# Page Reader data use

Page Reader reads the article or selected text when you start it. It sends the text to the speech service on your own computer at `127.0.0.1:3610`. The reading position and current text are kept in Chrome session storage. The extension keeps your voice, speed, volume, interface language and recent errors in local extension storage. The companion holds synthesized paragraphs in memory. Its normal synthesis log records job identifiers, timings and errors.

Page Reader has no account service, analytics or remote translation endpoint. If you translate a page with Chrome first, Chrome handles that translation under your browser settings. Page Reader speaks the supported text displayed on the page. The initial companion installation downloads voice models and dictionaries.

Remove Page Reader to clear its browser storage. To remove local speech data, stop the companion and remove its logs and downloaded models. If you also use VoiceOn, both extensions use that companion.
