// Shared by the popup, service worker, YouTube controls and local server page.
// Content scripts can be injected again when a tab is restored.
var VoiceOnUI = globalThis.VoiceOnUI || (() => {
  const messages = {
    // Toolbar and preferences
    interfaceLanguage: ["Interface language", "Язык интерфейса"],
    actionTitle: ["VoiceOn: read aloud", "VoiceOn: прочитать страницу"],
    checkServer: ["Check the server connection", "Проверить соединение с сервером"],
    connecting: ["Connecting…", "Подключение…"],
    serverReady: ["Server ready", "Сервер готов"],
    loadingVoices: ["Loading voices", "Загрузка голосов"],
    disconnected: ["Disconnected", "Нет соединения"],
    pageReader: ["Page reader", "Чтение страницы"],
    previousParagraph: ["Previous paragraph", "Предыдущий абзац"],
    nextParagraph: ["Next paragraph", "Следующий абзац"],
    readPage: ["Read page", "Читать страницу"],
    readSelection: ["Read selection", "Читать выделенное"],
    selectionHint: ["Read the selected text aloud", "Читать выделенный на странице текст"],
    readThisTab: ["Read this tab", "Читать эту вкладку"],
    playback: ["Playback", "Воспроизведение"],
    speed: ["Speed", "Скорость"],
    volume: ["Volume", "Громкость"],
    serverDown: ["Server unavailable", "Сервер не отвечает"],
    startServer: ["Start server", "Запустить сервер"],
    helperBefore: ["To start the server from the browser, run ", "Для запуска из браузера нужен помощник. В папке VoiceOn выполните "],
    helperAfter: [" in the VoiceOn folder, then reload the extension.", " и перезагрузите расширение."],
    manualSetup: ["Installation and manual startup", "Установка и ручной запуск"],
    setupBefore: ["In the VoiceOn folder, install the models with ", "В папке VoiceOn установите модели командой "],
    setupBetween: [". To start the server manually, run ", ". Для ручного запуска выполните "],
    settings: ["Settings", "Настройки"],
    back: ["Back", "Назад"],
    backToReader: ["Back to the reader", "Назад к основной панели"],
    settingsSections: ["Settings sections", "Разделы настроек"],
    reading: ["Reading", "Чтение"],
    video: ["Video", "Видео"],
    textLanguage: ["Text language", "Язык текста"],
    autoDetect: ["Detect automatically", "Определять автоматически"],
    alwaysRussian: ["Always Russian", "Всегда русский"],
    alwaysEnglish: ["Always English", "Всегда английский"],
    langRu: ["Russian", "Русский"],
    langEn: ["English", "Английский"],
    langZh: ["Chinese", "Китайский"],
    voice: ["Voice", "Голос"],
    ruVoice: ["Russian voice", "Русский голос"],
    enVoice: ["English voice", "Английский голос"],
    ruSpeed: ["Russian reading speed", "Скорость для русского"],
    enSpeed: ["English reading speed", "Скорость для английского"],
    translator: ["Caption translator", "Переводчик субтитров"],
    localModel: ["Local model", "Локальная модель"],
    ownKey: ["Your API key", "Свой API-ключ"],
    ownKeyHint: ["Use an OpenAI-compatible service with your own key", "OpenAI-совместимый сервис со своим ключом"],
    agent: ["MCP agent", "Агент через MCP"],
    groq: ["Groq via Station", "Groq через Station"],
    apiUrl: ["API URL", "Адрес API"],
    model: ["Model", "Модель"],
    apiKey: ["API key", "Ключ API"],
    saveTranslator: ["Save translation settings", "Сохранить настройки перевода"],
    dubStorage: ["Stored voice tracks", "Хранение озвучек"],
    spaceLimit: ["Storage limit", "Лимит места"],
    gigabytes: ["{amount} GB", "{amount} ГБ"],
    cacheLimit: ["Up to {amount}", "до {amount}"],
    cacheUsed: ["Used: {amount}", "Занято {amount}"],
    preparingVoices: ["Preparing voices", "Подготовка голосов"],
    waitVoices: ["You can start reading once the voices have loaded.", "VoiceOn будет готов к чтению, когда загрузятся модели."],
    localSpeech: ["The local server generates speech for pages and videos.", "Локальный сервер создаёт голос для страниц и видео."],
    videoDubbing: ["Video voice-over", "Озвучка видео"],
    openInPlayer: ["Open VoiceOn next to the captions button in the YouTube player.", "Откройте VoiceOn в плеере YouTube, рядом с кнопкой субтитров."],
    preparingText: ["Preparing text…", "Подготовка текста…"],
    paragraphOf: ["Paragraph {current} of {total}", "Абзац {current} из {total}"],
    pause: ["Pause", "Пауза"],
    resume: ["Resume", "Продолжить"],
    readingSpeed: ["Reading speed", "Скорость чтения"],
    speedFor: ["Reading speed · {language}", "Скорость чтения · {language}"],
    voiceNumber: ["Voice {number}", "Голос {number}"],
    videoRequiresGPU: ["Video voice-over requires OmniVoice on a GPU (CUDA or ROCm).", "Для озвучки видео нужен OmniVoice на GPU (CUDA или ROCm)."],
    phrasesReady: ["Voiced {done} of {total} phrases.", "Озвучено фраз: {done} из {total}."],
    voiceoverFailed: ["Could not generate the voice-over.", "Не удалось озвучить видео."],
    retryFromMenu: ["{result} You can retry from the VoiceOn player menu.", "{result} Повторить можно в меню VoiceOn в плеере."],
    preparingProgress: ["Preparing voice-over: {done} of {total}.", "Готовим озвучку: {done} из {total}."],
    dubPaused: ["Voice-over paused.", "Озвучка на паузе."],
    dubOn: ["Voice-over on", "Озвучка включена"],
    startFailed: ["Could not start the server: {reason}", "Не удалось запустить сервер: {reason}"],
    noReply: ["no response", "нет ответа"],
    noServerReply: ["no response from the server", "нет ответа сервера"],
    configFailed: ["Could not load settings. Reconnecting…", "Не удалось загрузить настройки. Повторяем подключение…"],
    claudeHint: ["Anthropic receives the captions through your Claude Code subscription.", "Текст субтитров получит Anthropic через вашу подписку Claude Code."],
    groqHint: ["Groq receives the captions. Configure its API key in Station.", "Текст субтитров получит Groq. Для доступа нужен ключ в Station."],
    agentHint: ["Your connected MCP agent receives the captions. Its settings control translation.", "Субтитры получит подключённый MCP-агент. Перевод зависит от его настроек."],
    urlHint: ["Enter the HTTP or HTTPS address of your translator.", "Укажите HTTP(S)-адрес сервиса перевода."],
    localHint: ["The translator on this computer receives the captions.", "Субтитры получит переводчик на этом компьютере."],
    remoteHint: ["Captions will be sent to {origin}.", "Субтитры будут отправлены на {origin}."],
    keyRemoved: ["Changing the address removes the saved key. Enter a new one if needed.", "При смене адреса сохранённый ключ будет удалён. При необходимости введите новый."],
    savedKey: ["Saved. Enter a new key to replace it.", "Сохранён. Введите новый для замены"],
    invalidUrl: ["Check the API URL.", "Проверьте адрес API."],
    saving: ["Saving…", "Сохраняем…"],
    saveFailed: ["Could not save settings: {reason}.", "Не удалось сохранить: {reason}."],
    saved: ["Saved", "Сохранено"],
    cacheFailed: ["Could not save the cache limit: {reason}.", "Не удалось сохранить лимит кэша: {reason}."],
    // Menus, reading and helper status
    contextSelection: ["Read selection aloud", "Озвучить выделенное"],
    contextPage: ["Read page aloud", "Читать страницу вслух"],
    helperSilent: ["the browser helper did not respond", "посредник не ответил"],
    serverTimeout: ["the server did not respond within 90 seconds. See logs/server.log", "сервер не ответил за 90 секунд, смотри logs/server.log"],
    localUnavailable: ["The local server did not respond", "Нет ответа от локального сервера"],
    installFirst: ["Run sh install.sh in {folder}, then try starting the server again.", "В папке {folder} запустите sh install.sh, затем повторите запуск сервера."],
    scriptUnavailable: ["the page script did not load", "скрипт страницы не загрузился"],
    cannotReadPage: ["This page cannot be read: {reason}", "На этой странице читать нельзя: {reason}"],
    noPageText: ["No readable text was found on this page.", "На странице не нашлось текста для чтения."],
    selectFirst: ["Select some text on the page, then choose “Read selection”.", "Выделите текст на странице и нажмите «Читать выделенное»."],
    selectedText: ["Selected text", "Выделенный текст"],
    textRejectedStatus: ["The server did not accept the text (HTTP {status}).", "Сервер не принял текст (HTTP {status})."],
    textRejected: ["The server did not accept the text: {reason}", "Сервер не принял текст: {reason}"],
    noSpeech: ["Could not read the text aloud.", "Не удалось озвучить текст."],
    retryReading: ["Reason: {reason}. Try reading again when the server is available.", "Причина: {reason}. Повторите чтение после восстановления сервера."],
    skipped: ["Reading finished. Skipped {count} of {total} paragraphs due to an error.", "Чтение завершено. Пропущено из-за ошибки: {count} из {total}."],
    finished: ["Finished reading.", "Дочитано до конца."],
    endOfText: ["Reached the end of the text.", "Достигнут конец текста."],
    audioHttp: ["the server did not return audio (HTTP {status})", "сервер не отдал звук (HTTP {status})"],
    audioFailed: ["could not load or play audio", "не удалось загрузить или воспроизвести аудио"],
    missingEnglish: ["No English voice is installed. Run sh install.sh --cpu in the VoiceOn folder and restart the server.", "Нет английского голоса. Запустите sh install.sh --cpu из папки VoiceOn и перезапустите сервер."],
    missingChinese: ["To read Chinese, install OmniVoice with CUDA or ROCm support.", "Для чтения по-китайски установите OmniVoice с поддержкой CUDA или ROCm."],
    // YouTube and status overlays
    menuTitle: ["VoiceOn voice-over", "Озвучка VoiceOn"],
    voiceover: ["Voice-over", "Озвучка"],
    translateTo: ["Translate to", "Перевод на"],
    subtitles: ["Captions", "Субтитры"],
    translatedCaptions: ["Translated captions", "Субтитры перевода"],
    captionSettings: ["Caption settings", "Настройки субтитров"],
    subtitleSource: ["Caption source", "Источник для ролика"],
    backCaptions: ["Back to caption settings", "К настройкам субтитров"],
    backVoiceover: ["Back to the voice-over menu", "В меню озвучки"],
    copyCaptions: ["Copy captions", "Копировать субтитры"],
    voiceVolume: ["Voice-over volume", "Громкость озвучки"],
    originalVolume: ["Original audio", "Звук ролика"],
    translatorStorage: ["Translator and storage", "Переводчик и хранение"],
    retryDub: ["Retry voice-over", "Повторить озвучку"],
    gpuHint: ["For video voice-over, install OmniVoice on a computer with a GPU (CUDA or ROCm). Page reading works on CPU.", "Для озвучки видео установите OmniVoice на компьютере с GPU (CUDA или ROCm). Чтение страниц доступно на CPU."],
    partialDub: ["Voiced {done} of {total} phrases. Some phrases have no audio.", "Озвучено фраз: {done} из {total}. В части фраз озвучки нет."],
    failedDub: ["Could not generate the voice-over. Turn it off to continue with the original audio.", "Не удалось озвучить видео. Чтобы продолжить с исходным звуком, выключите озвучку."],
    serverOfflineTitle: ["VoiceOn server unavailable", "Сервер VoiceOn не отвечает"],
    startFromPopup: ["Start it from the extension popup.", "Запустите его из панели расширения."],
    autoSource: ["Auto", "Авто"],
    autoHint: ["Use captions when available, otherwise recognize speech", "субтитры, а если их нет — распознавание речи"],
    recognize: ["Recognize speech", "Распознать речь"],
    whisperHint: ["Use Whisper even when captions are available", "Whisper, даже если субтитры есть"],
    autoCaptions: ["{name}, auto-generated captions", "{name}, автосубтитры"],
    youtubeTranslation: ["YouTube translation", "перевод YouTube"],
    ownTranslation: ["Configured translator", "свой перевод"],
    captionOrigin: ["Source: {source}", "Источник: {source}"],
    preparingDub: ["Preparing voice-over", "Готовлю озвучку"],
    gettingCaptions: ["Retrieving captions", "Готовлю озвучку: беру субтитры"],
    listening: ["Recognizing speech", "Готовлю озвучку: распознаю речь"],
    translating: ["Translating captions", "Готовлю озвучку: перевожу"],
    waitingAgent: ["Waiting for the agent to translate", "Готовлю озвучку: жду перевода от агента"],
    voicing: ["Generating speech", "Готовлю озвучку: озвучиваю"],
    serviceLost: ["Waiting for the voice-over server to reconnect", "Нет связи с сервером озвучки, жду"],
    retryJob: ["Voice-over failed. Retrying…", "Сбой озвучки, пробую снова"],
    translatorFailed: ["The translator did not return a translation. Check the translator settings in this menu.", "Переводчик не переводит — озвучки не будет. Проверьте его: шестерёнка в этой панели."],
    phrasesFailed: ["Could not voice the phrases. Retry from the VoiceOn menu or turn voice-over off.", "Не удалось озвучить фразы. Повторите попытку в меню VoiceOn или выключите озвучку."],
    loadingDub: ["Loading voice-over", "Загружаю озвучку"],
    voicePercent: ["Generating speech: {percent}%", "Озвучиваю: {percent}%"],
    voiceEta: ["Generating speech: {percent}% (about {minutes} min left)", "Озвучиваю: {percent}%, ещё ~{minutes} мин"],
    waitingDub: ["Waiting for voice-over", "Ждём озвучку"],
    buffered: ["Waiting for voice-over: {done} of {total} ready", "Ждём озвучку: озвучено {done} из {total}"],
    autoResume: ["The video will resume when enough audio is ready.", "Видео продолжит воспроизведение, когда будет готово достаточно звука."],
    voicedProgress: ["Voiced {done} of {total}. The rest is being prepared.", "Озвучено {done} из {total}, остальное готовится."],
    playerControlHint: ["Use the player to pause or seek. The voice-over stays in sync.", "Пауза и перемотка — кнопками плеера, озвучка следует за видео."],
    cloudTip: ["Voice-over in {language}. A cloud translator receives captions only if you select it.", "Язык озвучки: {language}. Для облачного перевода субтитры получит выбранный сервис."],
    copying: ["Getting captions from this page…", "Беру субтитры со страницы…"],
    copied: ["Copied {name} · {words}", "Скопировано: {name}, {words}"],
    copyFailed: ["Could not copy: {reason}", "Не скопировано: {reason}"],
    clipboardDenied: ["the browser blocked clipboard access", "браузер не дал записать в буфер"],
    readCaptionsFailed: ["Could not retrieve captions. Try again.", "Не получилось взять субтитры со страницы, нажмите ещё раз"],
    noCopyWhisper: ["Speech recognition is selected. There are no captions to copy.", "Источник текста — «Распознать речь»: субтитров для копирования нет"],
    noCaptions: ["This video has no captions.", "У этого видео нет субтитров"],
    extensionSilent: ["The extension did not respond. Try again.", "Расширение не ответило, попробуйте ещё раз"],
    wordsOne: ["{n} word", "{n} слово"],
    wordsFew: ["{n} words", "{n} слова"],
    wordsMany: ["{n} words", "{n} слов"],
    // Voice descriptions
    femaleMiddle: ["Female, middle-aged", "Женский, средних лет"],
    femaleYoung: ["Female, young adult", "Женский, молодой"],
    femaleElderly: ["Female, elderly", "Женский, пожилой"],
    maleMiddle: ["Male, middle-aged", "Мужской, средних лет"],
    maleLow: ["Male, low pitch", "Мужской, низкий"],
    maleYoung: ["Male, young adult", "Мужской, молодой"],
    maleElderly: ["Male, elderly", "Мужской, пожилой"],
    // Local companion page
    testTitle: ["VoiceOn server check", "VoiceOn: проверка сервера"],
    testIntro: ["Listen to a sample or enter your own text. The first paragraph starts playing while the next ones are being prepared.", "Прослушайте пример или введите свой текст. Первый абзац начинает звучать, пока готовятся следующие."],
    sampleText: ["Text to read aloud", "Текст для чтения вслух"],
    testRead: ["Read aloud", "Прочитать"],
    stop: ["Stop", "Стоп"],
    sampleError: ["Paragraph {index}: audio request failed (HTTP {status}).", "Абзац {index}: ошибка получения звука (HTTP {status})."],
    sampleTiming: ["Paragraph {index}: audio received in {wait} s, {seconds} s of speech.", "Абзац {index}: звук получен за {wait} с, длительность речи {seconds} с."],
    startTiming: ["Playback started after {wait} s.", "Воспроизведение началось через {wait} с."],
    sampleRequestFailed: ["Could not read the sample: {reason}", "Не удалось прочитать пример: {reason}"],
    sampleUnavailable: ["The server did not return audio.", "Сервер не вернул звук."],
    sampleLineOne: ["The path follows the edge of the lake. A small wooden bridge crosses the stream.", "Тропа идёт вдоль берега озера. Небольшой деревянный мост ведёт через ручей."],
    sampleLineTwo: ["Across the water, the first light reaches the mountains.", "На другом берегу первые лучи солнца освещают горы."],
  };
  let language = 'en';
  function setLanguage(value) {
    language = value === 'ru' ? 'ru' : 'en';
    return language;
  }
  // Messages kept in session state carry their arguments, so a language change also updates an active job.
  const msg = (key, args) => args ? { key, args } : { key };
  function t(key, args = {}) {
    return messages[key][language === 'ru' ? 1 : 0].replace(/\{(\w+)\}/g, (_, name) => format(args[name]));
  }
  function format(value) {
    return value && typeof value === 'object' && Object.hasOwn(messages, value.key)
      ? t(value.key, value.args) : String(value ?? '');
  }
  // Versions through 0.30.1 stored rendered Russian messages in session storage and returned them from the helper.
  // Only call this on VoiceOn status fields. Article text, titles, captions and provider details stay verbatim.
  function fromPrevious(value, keys) {
    if (typeof value !== 'string' || !value) return value;
    for (const key of keys) {
      const template = messages[key][1];
      if (template === value) return msg(key);
      if (!template.includes('{')) continue;
      const parts = template.split(/\{(\w+)\}/);
      const pattern = parts.map((part, i) => i % 2 ? '(.+?)' : part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('');
      const match = new RegExp('^' + pattern + '$', 's').exec(value);
      if (match) {
        const args = {};
        for (let i = 1; i < parts.length; i += 2) args[parts[i]] = match[(i + 1) / 2];
        return msg(key, args);
      }
    }
    return value;
  }
  const names = { en: 'langEn', ru: 'langRu', zh: 'langZh' };
  function languageName(code, fallback = '') {
    if (Object.hasOwn(names, code)) return t(names[code]);
    if (!code) return fallback;
    try { return new Intl.DisplayNames(language, { type: 'language', fallback: 'none' }).of(code) || fallback || code; }
    catch { return fallback || code; }
  }
  function translateDocument(doc) {
    doc.documentElement.lang = language;
    for (const el of doc.querySelectorAll('[data-i18n]')) el.textContent = t(el.dataset.i18n);
    for (const [data, attr] of [['data-i18n-title', 'title'], ['data-i18n-aria', 'aria-label']]) {
      for (const el of doc.querySelectorAll('[' + data + ']')) el.setAttribute(attr, t(el.getAttribute(data)));
    }
  }
  function wordCount(n) {
    const form = new Intl.PluralRules(language).select(n);
    return t(form === 'one' ? 'wordsOne' : form === 'few' ? 'wordsFew' : 'wordsMany', { n });
  }
  return { t, msg, format, fromPrevious, setLanguage, languageName, translateDocument, wordCount, get language() { return language; } };
})();
