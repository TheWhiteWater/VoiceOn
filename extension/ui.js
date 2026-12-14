// Shared by the popup, service worker, YouTube controls and local server page.
// Content scripts can be injected again when a tab is restored.
var VoiceOnUI = globalThis.VoiceOnUI || (() => {
  const storeVideo = !!globalThis.chrome?.runtime?.getManifest?.()?.version_name?.endsWith(' Store Public');
  const publicVideo = !!globalThis.chrome?.runtime?.getManifest?.()?.version_name?.endsWith(' Public');
  const messages = {
    localUnreachable: ["Cannot reach the local translation server. Check that it is running and verify its address.", "Нет связи с локальным переводчиком. Проверьте, запущен ли сервер и верно ли указан адрес.", "Немає зв’язку з локальним перекладачем. Перевірте, чи запущено сервер і чи правильна адреса."],
    apiUnreachable: ["Cannot connect to the translation API.", "Нет связи с API перевода.", "Немає зв’язку з API перекладу."],
    apiFailed: ["The translation API returned an error.", "API перевода вернул ошибку.", "API перекладу повернув помилку."],
    apiAuth: ["The translation API denied access. Check your API key.", "API перевода отказал в доступе. Проверьте ключ.", "API перекладу відмовив у доступі. Перевірте ключ."],
    apiRate: ["The translation API reached its request limit.", "Достигнут лимит запросов к API перевода.", "Вичерпано ліміт запитів до API перекладу."],
    apiTimeout: ["The translator took too long to respond.", "Истекло время ожидания ответа переводчика.", "Минув час очікування відповіді перекладача."],
    translationInvalid: ["The translated script failed caption validation.", "Перевод не прошёл проверку соответствия субтитрам.", "Переклад не пройшов перевірку відповідності субтитрам."],
    translationLanguage: ["The translator returned text in the wrong language.", "Переводчик вернул текст на другом языке.", "Перекладач повернув текст іншою мовою."],
    fullTranslationFailed: ["Full translation failed. No audio generated.", "Не удалось перевести весь текст. Озвучка не началась.", "Не вдалося перекласти весь текст. Озвучення не розпочалося."],
    chatgptHint: ["OpenAI receives transcript text. Uses your ChatGPT plan.", "Текст получает OpenAI. Расходуется лимит ChatGPT.", "Текст отримує OpenAI. Використовується ліміт ChatGPT."],
    chatgptSetup: ["Set up ChatGPT ↗", "Настроить ChatGPT ↗", "Налаштувати ChatGPT ↗"],
    chatgptFailed: ["ChatGPT could not finish the translation.", "ChatGPT не завершил перевод.", "ChatGPT не завершив переклад."],
    chatgptAuth: ["Check ChatGPT sign-in and permissions.", "Проверьте вход и разрешения ChatGPT.", "Перевірте вхід і дозволи ChatGPT."],
    chatgptModel: ["Choose another ChatGPT model.", "Выберите другую модель ChatGPT.", "Виберіть іншу модель ChatGPT."],
    changeTranslator: ["Choose another translator", "Выбрать другой переводчик", "Вибрати інший перекладач"],
    retryTranslation: ["Retry translation", "Повторить перевод", "Повторити переклад"],
    chatgptLimit: ["ChatGPT usage limit reached.", "Достигнут лимит ChatGPT.", "Вичерпано ліміт ChatGPT."],
    chatgptRate: ["Too many ChatGPT requests. Try later.", "Слишком много запросов к ChatGPT. Повторите позже.", "Забагато запитів до ChatGPT. Спробуйте пізніше."],
    chatgptNetwork: ["ChatGPT connection interrupted.", "Связь с ChatGPT прервалась.", "Зв’язок із ChatGPT перервався."],
    chatgptUnavailable: ["ChatGPT temporarily unavailable.", "ChatGPT временно недоступен.", "ChatGPT тимчасово недоступний."],
    chatgptIncomplete: ["ChatGPT returned an incomplete translation.", "ChatGPT вернул неполный перевод.", "ChatGPT повернув неповний переклад."],
    chatgptLength: ["Transcript or translation exceeds the model limit.", "Текст или перевод превышает лимит модели.", "Текст або переклад перевищує ліміт моделі."],
    chatgptInvalid: ["ChatGPT translation failed validation.", "Перевод ChatGPT не прошёл проверку.", "Переклад ChatGPT не пройшов перевірку."],
    chatgptFiltered: ["ChatGPT stopped due to a content filter.", "Перевод остановлен фильтром ChatGPT.", "Переклад зупинено фільтром ChatGPT."],
    activeProvider: ["{provider} is still active. Saving replaces it for all video languages.", "Сейчас работает {provider}. Сохранение заменит его для всех языков видео.", "Зараз працює {provider}. Збереження замінить його для всіх мов відео."],
    ukEngine: ["Ukrainian voice engine", "Движок украинской озвучки", "Озвучення українською"],
    ukEngineHint: ["Applies to the next voice-over. Choose a voice in the player.", "Для следующей озвучки. Голос выбирается в плеере.", "Для наступного озвучення. Виберіть голос у програвачі."],
    streamHint: ["VoiceOn checks the full translation before generating speech in parts.", "VoiceOn проверяет весь перевод, затем озвучивает его по частям.", "VoiceOn перевіряє весь переклад, потім озвучує його частинами."],
    // Toolbar and preferences
    interfaceLanguage: ["Interface language", "Язык интерфейса", "Мова інтерфейсу"],
    readerActionTitle: ["Page Reader: read aloud", "Page Reader: читать вслух", "Page Reader: читати вголос"],
    videoActionTitle: ["VoiceOn: YouTube voice-over", "VoiceOn: озвучка YouTube", "VoiceOn: озвучення YouTube"],
    readService: ["The local companion reads text aloud on your computer.", "Локальный сервис читает текст вслух на вашем компьютере.", "Локальний сервер читає текст уголос на вашому комп’ютері."],
    dubService: ["The local companion generates the video’s voice track.", "Локальный сервис создаёт голосовую дорожку видео.", "Локальний сервер створює звукову доріжку відео."],
    videoHome: ["YouTube voice-over", "Озвучка YouTube", "Озвучення YouTube"],
    videoHelp: ["Open a video on YouTube, then choose VoiceOn in the player to hear it in your language.", "Откройте видео на YouTube и нажмите VoiceOn в плеере, чтобы слушать его на своём языке.", "Відкрийте відео на YouTube і виберіть VoiceOn у програвачі, щоб слухати своєю мовою."],
    youtubeLink: ["Open YouTube", "Открыть YouTube", "Відкрити YouTube"],
    backToVideo: ["Back to VoiceOn", "Назад в VoiceOn", "Назад до VoiceOn"],
    checkServer: ["Check the server connection", "Проверить соединение с сервером", "Перевірити з’єднання із сервером"],
    connecting: ["Connecting…", "Подключение…", "Підключення…"],
    speechReady: ["Speech server ready", "Сервер озвучки готов", "Сервер озвучення готовий"],
    speechCheck: ["Check the speech server. This does not test the translator.", "Проверить сервер озвучки. Доступность переводчика здесь не проверяется.", "Перевірте сервер озвучення. Ця перевірка не охоплює перекладач."],
    serverReady: ["Server ready", "Сервер готов", "Сервер готовий"],
    loadingVoices: ["Loading voices", "Загрузка голосов", "Завантаження голосів"],
    disconnected: ["Disconnected", "Нет соединения", "З’єднання втрачено"],
    pageReader: ["Page reader", "Чтение страницы", "Читання сторінок"],
    previousParagraph: ["Previous paragraph", "Предыдущий абзац", "Попередній абзац"],
    nextParagraph: ["Next paragraph", "Следующий абзац", "Наступний абзац"],
    readPage: ["Read page", "Читать страницу", "Прочитати сторінку"],
    readSelection: ["Read selection", "Читать выделенное", "Прочитати виділене"],
    selectionHint: ["Read the selected text aloud", "Читать выделенный на странице текст", "Прочитати виділений текст уголос"],
    readThisTab: ["Read this tab", "Читать эту вкладку", "Прочитати цю вкладку"],
    playback: ["Playback", "Воспроизведение", "Відтворення"],
    speed: ["Speed", "Скорость", "Швидкість"],
    volume: ["Volume", "Громкость", "Гучність"],
    serverDown: ["Server unavailable", "Сервер не отвечает", "Сервер недоступний"],
    startServer: ["Start server", "Запустить сервер", "Запустити сервер"],
    helperBefore: ["To start the server from the browser, run ", "Для запуска из браузера нужен помощник. В папке VoiceOn выполните ", "Щоб запускати сервер із браузера, виконайте "],
    helperAfter: [" in the VoiceOn folder, then reload the extension.", " и перезагрузите расширение.", " у папці VoiceOn і перезавантажте розширення."],
    manualSetup: ["Installation and manual startup", "Установка и ручной запуск", "Встановлення та запуск вручну"],
    setupBefore: ["In the VoiceOn folder, install the models with ", "В папке VoiceOn установите модели командой ", "У папці VoiceOn встановіть моделі командою "],
    setupBetween: [". To start the server manually, run ", ". Для ручного запуска выполните ", ". Щоб запустити сервер вручну, виконайте "],
    settings: ["Settings", "Настройки", "Налаштування"],
    back: ["Back", "Назад", "Назад"],
    backToReader: ["Back to the reader", "Назад к основной панели", "Назад до читання"],
    settingsSections: ["Settings sections", "Разделы настроек", "Розділи налаштувань"],
    reading: ["Reading", "Чтение", "Читання"],
    video: ["Video", "Видео", "Відео"],
    textLanguage: ["Text language", "Язык текста", "Мова тексту"],
    autoDetect: ["Detect automatically", "Определять автоматически", "Визначати автоматично"],
    alwaysRussian: ["Always Russian", "Всегда русский", "Завжди російською"],
    alwaysEnglish: ["Always English", "Всегда английский", "Завжди англійською"],
    langRu: ["Russian", "Русский", "Російська"],
    langEn: ["English", "Английский", "Англійська"],
    langUk: ["Ukrainian", "Украинский", "Українська"],
    langZh: ["Chinese", "Китайский", "Китайська"],
    voice: ["Voice", "Голос", "Голос"],
    ruVoice: ["Russian voice", "Русский голос", "Російський голос"],
    enVoice: ["English voice", "Английский голос", "Англійський голос"],
    ruSpeed: ["Russian reading speed", "Скорость для русского", "Швидкість читання російською"],
    enSpeed: ["English reading speed", "Скорость для английского", "Швидкість читання англійською"],
    ytCaptions: ["Use YouTube captions when available", "Использовать субтитры YouTube, если есть", "Використовувати субтитри YouTube, якщо є"],
    ytTranslate: ["Use YouTube auto-translation when available", "Использовать автоперевод YouTube, если есть", "Використовувати автопереклад YouTube, якщо є"],
    ytWhisper: ["Whisper will transcribe the audio locally.", "Whisper распознает речь на этом устройстве.", "Whisper розпізнає мовлення на цьому пристрої."],
    optionalKey: ["Optional", "Необязательно", "Необов’язково"],
    translator: ["Translation mode", "Режим перевода", "Режим перекладу"],
    localModel: ["Local model or API", "Локальная модель или API", "Локальна модель або API"],
    apiUrl: ["API URL", "Адрес API", "Адреса API"],
    model: ["Model", "Модель", "Модель"],
    apiKey: ["API key", "Ключ API", "Ключ API"],
    saveTranslator: ["Save translation settings", "Сохранить настройки перевода", "Зберегти налаштування перекладу"],
    dubStorage: ["Stored voice tracks", "Хранение озвучек", "Збережені звукові доріжки"],
    spaceLimit: ["Storage limit", "Лимит места", "Ліміт сховища"],
    gigabytes: ["{amount} GB", "{amount} ГБ", "{amount} ГБ"],
    cacheLimit: ["Up to {amount}", "до {amount}", "До {amount}"],
    cacheUsed: ["Used: {amount}", "Занято {amount}", "Використано {amount}"],
    preparingVoices: ["Preparing voices", "Подготовка голосов", "Підготовка голосів"],
    waitVoices: ["You can start reading once the voices have loaded.", "VoiceOn будет готов к чтению, когда загрузятся модели.", "Читання можна почати після завантаження голосів."],
    localSpeech: ["The local server generates speech for pages and videos.", "Локальный сервер создаёт голос для страниц и видео.", "Локальний сервер озвучує сторінки й відео."],
    videoDubbing: ["Video voice-over", "Озвучка видео", "Озвучення відео"],
    openInPlayer: ["Open VoiceOn next to the captions button in the YouTube player.", "Откройте VoiceOn в плеере YouTube, рядом с кнопкой субтитров.", "Відкрийте VoiceOn поруч із кнопкою субтитрів у програвачі YouTube."],
    preparingText: ["Preparing text…", "Подготовка текста…", "Підготовка тексту…"],
    paragraphOf: ["Paragraph {current} of {total}", "Абзац {current} из {total}", "Абзац {current} із {total}"],
    pause: ["Pause", "Пауза", "Пауза"],
    resume: ["Resume", "Продолжить", "Продовжити"],
    readingSpeed: ["Reading speed", "Скорость чтения", "Швидкість читання"],
    speedFor: ["Reading speed · {language}", "Скорость чтения · {language}", "Швидкість читання · {language}"],
    voiceNumber: ["Voice {number}", "Голос {number}", "Голос {number}"],
    videoRequiresGPU: ["Video voice-over requires OmniVoice on a GPU (CUDA or ROCm).", "Для озвучки видео нужен OmniVoice на GPU (CUDA или ROCm).", "Для озвучення відео потрібен OmniVoice на GPU (CUDA або ROCm)."],
    phrasesReady: ["Voiced {done} of {total} phrases.", "Озвучено фраз: {done} из {total}.", "Озвучено {done} із {total} фраз."],
    voiceoverFailed: ["Could not generate the voice-over.", "Не удалось озвучить видео.", "Не вдалося озвучити відео."],
    retryFromMenu: ["{result} You can retry from the VoiceOn player menu.", "{result} Повторить можно в меню VoiceOn в плеере.", "{result} Спробуйте ще раз у меню VoiceOn у програвачі."],
    preparingProgress: ["Preparing voice-over: {done} of {total}.", "Готовим озвучку: {done} из {total}.", "Підготовка озвучення {done} із {total}."],
    dubPaused: ["Voice-over paused.", "Озвучка на паузе.", "Озвучення призупинено."],
    dubOn: ["Voice-over on", "Озвучка включена", "Озвучення ввімкнено"],
    startFailed: ["Could not start the server: {reason}", "Не удалось запустить сервер: {reason}", "Не вдалося запустити сервер. Причина — {reason}"],
    noReply: ["no response", "нет ответа", "немає відповіді"],
    noServerReply: ["no response from the server", "нет ответа сервера", "сервер не відповідає"],
    configFailed: ["Could not load settings. Reconnecting…", "Не удалось загрузить настройки. Повторяем подключение…", "Не вдалося завантажити налаштування. Повторне підключення…"],
    synthesisMode: ["OmniVoice", "OmniVoice", "OmniVoice"],
    autoSynthesis: ["Auto · 8–32 steps", "Авто · 8–32 шага", "Авто · 8–32 кроки"],
    standardSynthesis: ["Standard · 32 steps", "Обычный · 32 шага", "Стандартний · 32 кроки"],
    trialSynthesis: ["Trial · 8 steps", "Пробный · 8 шагов", "Пробний · 8 кроків"],
    fastSynthesis: ["Fast · 16 steps", "Быстрый · 16 шагов", "Швидкий · 16 кроків"],
    synthesisHint: ["Auto estimates phrase length and chooses steps for English and Russian. Ukrainian OmniVoice uses 32 steps. Qwen3 is unchanged.", "Авто прогнозирует длительность фраз и выбирает число шагов для английского и русского. Украинский OmniVoice использует 32 шага. На Qwen3 настройка не влияет.", "Авто прогнозує тривалість фраз і вибирає кількість кроків для англійської та російської. Для української OmniVoice використовує 32 кроки. На Qwen3 налаштування не впливає."],
    synthesisError: ["Could not save the synthesis mode.", "Не удалось сохранить режим синтеза.", "Не вдалося зберегти режим синтезу."],
    chromeDownload: ["Download language pack · {pair}", "Загрузить языковой пакет · {pair}", "Завантажити мовний пакет · {pair}"],
    chromeLoading: ["Preparing Chrome Translator…", "Подготовка Chrome Translator…", "Підготовка перекладача Chrome…"],
    chromeProgress: ["Chrome Translator · {done} of {total}", "Chrome Translator · {done} из {total}", "Перекладач Chrome · {done} із {total}"],
    chromeUnavailable: ["Chrome Translator is unavailable for {pair} in this browser. Choose a different translator in VoiceOn.", "В этом браузере Chrome Translator недоступен для {pair}. Выберите другой переводчик в VoiceOn.", "Перекладач Chrome недоступний для {pair} у цьому браузері. Виберіть інший перекладач у VoiceOn."],
    chromeFailed: ["Chrome translation failed. Turn voice-over off and back on to retry.", "Chrome не смог перевести субтитры. Выключите и снова включите озвучку, чтобы повторить.", "Помилка перекладу в Chrome. Вимкніть і знову ввімкніть озвучення."],
    claudeHint: ["Uses Claude Code on this computer. Sign in there first. Anthropic receives the captions.", "Войдите в Claude Code на этом компьютере. Субтитры получит Anthropic.", "Увійдіть у Claude Code на цьому комп’ютері. Субтитри отримає Anthropic."],
    urlHint: ["Enter the HTTP or HTTPS address of your translator.", "Укажите HTTP(S)-адрес сервиса перевода.", "Введіть адресу HTTP або HTTPS вашого перекладача."],
    localHint: ["Start the API server separately on this computer. Enter a key only if required.", "Сервер API на этом компьютере должен работать. Запустите его отдельно. Ключ нужен только по требованию сервера.", "Запустіть сервер API окремо на цьому комп’ютері. Вкажіть ключ, якщо сервер його вимагає."],
    remoteHint: ["Captions will be sent to {origin}. Enter a key if required.", "Субтитры будут отправлены на {origin}. Введите ключ, если он нужен.", "Субтитри буде надіслано на {origin}. Введіть ключ, якщо потрібно."],
    keyRemoved: ["Changing the address removes the saved key. Enter a new one if needed.", "При смене адреса сохранённый ключ будет удалён. При необходимости введите новый.", "Зміна адреси видаляє збережений ключ. За потреби введіть новий."],
    savedKey: ["Saved. Enter a new key to replace it.", "Сохранён. Введите новый для замены", "Збережено. Щоб замінити ключ, введіть новий."],
    invalidUrl: ["Check the API URL.", "Проверьте адрес API.", "Перевірте адресу API."],
    saving: ["Saving…", "Сохраняем…", "Збереження…"],
    saveFailed: ["Could not save settings: {reason}.", "Не удалось сохранить: {reason}.", "Не вдалося зберегти налаштування. Причина — {reason}."],
    saved: ["Saved", "Сохранено", "Збережено"],
    cacheFailed: ["Could not save the cache limit: {reason}.", "Не удалось сохранить лимит кэша: {reason}.", "Не вдалося зберегти ліміт кешу. Причина — {reason}."],
    // Menus, reading and helper status
    contextSelection: ["Read selection aloud", "Озвучить выделенное", "Прочитати виділене вголос"],
    contextPage: ["Read page aloud", "Читать страницу вслух", "Прочитати сторінку вголос"],
    helperSilent: ["the browser helper did not respond", "посредник не ответил", "помічник браузера не відповів"],
    serverTimeout: ["the server did not respond within 90 seconds. See logs/server.log", "сервер не ответил за 90 секунд, смотри logs/server.log", "сервер не відповів за 90 секунд. Див. logs/server.log"],
    localUnavailable: ["The local server did not respond", "Нет ответа от локального сервера", "Локальний сервер не відповів"],
    installFirst: ["Run sh install.sh in {folder}, then try starting the server again.", "В папке {folder} запустите sh install.sh, затем повторите запуск сервера.", "Виконайте sh install.sh у папці {folder} та спробуйте знову запустити сервер."],
    scriptUnavailable: ["the page script did not load", "скрипт страницы не загрузился", "скрипт сторінки не завантажився"],
    cannotReadPage: ["This page cannot be read: {reason}", "На этой странице читать нельзя: {reason}", "Не вдалося прочитати сторінку. Причина — {reason}"],
    noPageText: ["No readable text was found on this page.", "На странице не нашлось текста для чтения.", "На сторінці немає тексту для читання."],
    selectFirst: ["Select some text on the page, then choose “Read selection”.", "Выделите текст на странице и нажмите «Читать выделенное».", "Виділіть текст і виберіть «Прочитати виділене»."],
    selectedText: ["Selected text", "Выделенный текст", "Виділений текст"],
    textRejectedStatus: ["The server did not accept the text (HTTP {status}).", "Сервер не принял текст (HTTP {status}).", "Сервер відхилив текст (HTTP {status})."],
    textRejected: ["The server did not accept the text: {reason}", "Сервер не принял текст: {reason}", "Сервер відхилив текст. Причина — {reason}"],
    noSpeech: ["Could not read the text aloud.", "Не удалось озвучить текст.", "Не вдалося прочитати текст уголос."],
    retryReading: ["Reason: {reason}. Try reading again when the server is available.", "Причина: {reason}. Повторите чтение после восстановления сервера.", "Причина — {reason}. Повторіть спробу, коли сервер стане доступним."],
    skipped: ["Reading finished. Skipped {count} of {total} paragraphs due to an error.", "Чтение завершено. Пропущено из-за ошибки: {count} из {total}.", "Читання завершено. Через помилку пропущено абзаців — {count} із {total}."],
    finished: ["Finished reading.", "Дочитано до конца.", "Читання завершено."],
    endOfText: ["Reached the end of the text.", "Достигнут конец текста.", "Кінець тексту."],
    audioHttp: ["the server did not return audio (HTTP {status})", "сервер не отдал звук (HTTP {status})", "сервер не повернув аудіо (HTTP {status})"],
    audioFailed: ["could not load or play audio", "не удалось загрузить или воспроизвести аудио", "не вдалося завантажити або відтворити аудіо"],
    missingEnglish: ["No English voice is installed. Run sh install.sh --cpu in the VoiceOn folder and restart the server.", "Нет английского голоса. Запустите sh install.sh --cpu из папки VoiceOn и перезапустите сервер.", "Англійський голос не встановлено. Виконайте sh install.sh --cpu у папці VoiceOn та перезапустіть сервер."],
    missingUkrainian: ["Ukrainian requires OmniVoice.", "Для украинского языка нужен OmniVoice.", "Для української мови потрібен OmniVoice."],
    missingChinese: ["To read Chinese, install OmniVoice with CUDA or ROCm support.", "Для чтения по-китайски установите OmniVoice с поддержкой CUDA или ROCm.", "Для читання китайською встановіть OmniVoice з підтримкою CUDA або ROCm."],
    // YouTube and status overlays
    menuTitle: ["VoiceOn voice-over", "Озвучка VoiceOn", "Озвучення VoiceOn"],
    voiceover: ["Voice-over", "Озвучка", "Озвучення"],
    translateTo: ["Translate to", "Перевод на", "Мова перекладу"],
    subtitles: ["Captions", "Субтитры", "Субтитри"],
    translatedCaptions: ["Translated captions", "Субтитры перевода", "Перекладені субтитри"],
    captionSettings: ["Caption settings", "Настройки субтитров", "Налаштування субтитрів"],
    subtitleSource: ["Caption source", "Источник для ролика", "Джерело субтитрів"],
    backCaptions: ["Back to caption settings", "К настройкам субтитров", "Назад до налаштувань субтитрів"],
    backVoiceover: ["Back to the voice-over menu", "В меню озвучки", "Назад до меню озвучення"],
    copyCaptions: ["Copy captions", "Копировать субтитры", "Копіювати субтитри"],
    voiceVolume: ["Voice-over volume", "Громкость озвучки", "Гучність озвучення"],
    originalVolume: ["Original audio", "Звук ролика", "Оригінальний звук"],
    translatorStorage: ["Translator and storage", "Переводчик и хранение", "Перекладач і сховище"],
    retryDub: ["Retry voice-over", "Повторить озвучку", "Повторити озвучення"],
    gpuHint: ["For video voice-over, install OmniVoice on a computer with a GPU (CUDA or ROCm). Page reading works on CPU.", "Для озвучки видео установите OmniVoice на компьютере с GPU (CUDA или ROCm). Чтение страниц доступно на CPU.", "Для озвучення відео встановіть OmniVoice на комп’ютері з GPU (CUDA або ROCm). Читання сторінок працює на CPU."],
    partialDub: ["Voiced {done} of {total} phrases. Some phrases have no audio.", "Озвучено фраз: {done} из {total}. В части фраз озвучки нет.", "Озвучено {done} із {total} фраз. Для деяких фраз немає аудіо."],
    failedDub: ["Could not generate the voice-over. Turn it off to continue with the original audio.", "Не удалось озвучить видео. Чтобы продолжить с исходным звуком, выключите озвучку.", "Не вдалося озвучити відео. Вимкніть озвучення, щоб продовжити з оригінальним звуком."],
    serverOfflineTitle: ["VoiceOn server unavailable", "Сервер VoiceOn не отвечает", "Сервер VoiceOn недоступний"],
    startFromPopup: ["Start it from the extension popup.", "Запустите его из панели расширения.", "Запустіть його у вікні розширення."],
    autoSource: ["Auto", "Авто", "Автоматично"],
    autoHint: ["Use captions when available, otherwise recognize speech", "субтитры, а если их нет — распознавание речи", "Використовувати наявні субтитри або розпізнавати мовлення"],
    recognize: ["Recognize speech", "Распознать речь", "Розпізнати мовлення"],
    whisperHint: ["Use Whisper even when captions are available", "Whisper, даже если субтитры есть", "Використовувати Whisper навіть за наявності субтитрів"],
    autoCaptions: ["{name}, auto-generated captions", "{name}, автосубтитры", "{name}, автоматичні субтитри"],
    youtubeTranslation: ["YouTube translation", "перевод YouTube", "Переклад YouTube"],
    modelDownloading: ["Downloading {model} · {percent}%", "Загрузка {model} · {percent}%", "Завантаження {model} · {percent}%"],
    modelTitle: ["Models","Модели","Моделі"],
    modelIntro: ["Qwen downloads for Ukrainian. Whisper downloads when captions are missing.","Qwen загружается для украинского, Whisper — если нет субтитров.","Qwen завантажується для української, Whisper — за відсутності субтитрів."],
    modelRequired: ["Required","Обязательная","Обов’язкова"],
    modelInstalled: ["Installed","Установлена","Встановлено"],
    modelShared: ["Shared files","Общие файлы","Спільні файли"],
    modelMissing: ["Run the installer","Запустите установщик","Запустіть інсталятор"],
    modelAvailable: ["On demand","По запросу","За потреби"],
    modelDownload: ["Download","Скачать","Завантажити"],
    modelRemove: ["Remove","Удалить","Видалити"],
    modelRetry: ["Retry","Повторить","Повторити"],
    modelConfirm: ["Remove {name} from VoiceOn? It will download again on next use.","Удалить {name} из VoiceOn? При следующем использовании модель загрузится снова.","Видалити {name} з VoiceOn? Під час наступного використання модель завантажиться знову."],
    modelSpace: ["Not enough disk space","Мало места на диске","Замало місця на диску"],
    modelFailed: ["Download failed","Ошибка загрузки","Помилка завантаження"],
    modelBusy: ["Try again after dubbing finishes.","Повторите после завершения озвучки.","Повторіть після завершення озвучення."],
    modelRuntime: ["Gemma runtime","Сервер Gemma","Сервер Gemma"],
    managedModel: ["Use built-in Gemma 4 12B","Использовать встроенную Gemma 4 12B","Використовувати вбудовану Gemma 4 12B"],
    managedHint: ["Save to install Gemma locally (up to 7 GB). Captions stay on this device.","Сохраните для локальной установки Gemma (до 7 ГБ). Субтитры остаются на устройстве.","Збережіть, щоб установити Gemma локально (до 7 ГБ). Субтитри залишаються на пристрої."],
    mixedTranslation: ["{by}, then YouTube after a translation error", "{by}, после ошибки перевод продолжил YouTube", "{by}, після помилки переклад продовжив YouTube"],
    chooseTranslator: ["Choose a replacement", "Выберите замену", "Виберіть заміну"],
    youtubeFallback: ["YouTube translation (translator failed)", "перевод YouTube (сбой переводчика)", "Переклад YouTube (помилка перекладача)"],
    unchangedText: ["No translation needed", "без перевода", "Переклад не потрібен"],
    translatorUnknown: ["Translator not recorded", "переводчик не записан", "Перекладач невідомий"],
    modelTranslation: ["Model", "Модель", "Модель"],
    apiTranslation: ["Model API", "API модели", "API моделі"],
    agentTranslation: ["MCP agent", "MCP-агент", "Агент MCP"],
    draftRevised: ["YouTube translation revised by {by}", "перевод YouTube с правками {by}", "Переклад YouTube відредаговано · {by}"],
    translatedWith: ["Translated by {by}", "перевод — {by}", "Переклад · {by}"],
    ownTranslation: ["Configured translator", "свой перевод", "Вибраний перекладач"],
    captionOrigin: ["Voice-over text · {source}", "Текст озвучки · {source}", "Текст озвучення · {source}"],
    preparingDub: ["Preparing voice-over", "Готовлю озвучку", "Підготовка озвучення"],
    gettingCaptions: ["Retrieving captions", "Готовлю озвучку: беру субтитры", "Отримання субтитрів"],
    listening: ["Recognizing speech", "Готовлю озвучку: распознаю речь", "Розпізнавання мовлення"],
    translating: ["Translating captions", "Готовлю озвучку: перевожу", "Переклад субтитрів"],
    waitingAgent: ["Waiting for the agent to translate", "Готовлю озвучку: жду перевода от агента", "Очікування перекладу від агента"],
    voicing: ["Generating speech", "Готовлю озвучку: озвучиваю", "Синтез мовлення"],
    serviceLost: ["Waiting for the voice-over server to reconnect", "Нет связи с сервером озвучки, жду", "Очікування відновлення зв’язку із сервером озвучення"],
    retryJob: ["Voice-over failed. Retrying…", "Сбой озвучки, пробую снова", "Помилка озвучення. Повторна спроба…"],
    translatorFailed: ["The translator did not return a translation. Check the translator settings in this menu.", "Переводчик не переводит — озвучки не будет. Проверьте его: шестерёнка в этой панели.", "Перекладач не повернув перекладу. Перевірте налаштування перекладача в цьому меню."],
    phrasesFailed: ["Could not voice the phrases. Retry from the VoiceOn menu or turn voice-over off.", "Не удалось озвучить фразы. Повторите попытку в меню VoiceOn или выключите озвучку.", "Не вдалося озвучити фрази. Спробуйте знову в меню VoiceOn або вимкніть озвучення."],
    loadingDub: ["Loading voice-over", "Загружаю озвучку", "Завантаження озвучення"],
    voicePercent: ["Generating speech: {percent}%", "Озвучиваю: {percent}%", "Синтез мовлення · {percent}%"],
    voiceEta: ["Generating speech: {percent}% (about {minutes} min left)", "Озвучиваю: {percent}%, ещё ~{minutes} мин", "Синтез мовлення · {percent}% (залишилося близько {minutes} хв)"],
    waitingDub: ["Waiting for voice-over", "Ждём озвучку", "Очікування озвучення"],
    buffered: ["Waiting for voice-over: {done} of {total} ready", "Ждём озвучку: озвучено {done} из {total}", "Очікування озвучення · готово {done} із {total}"],
    autoResume: ["The video will resume when enough audio is ready.", "Видео продолжит воспроизведение, когда будет готово достаточно звука.", "Відео продовжиться автоматично, щойно буде готово достатньо аудіо."],
    voicedProgress: ["Voiced {done} of {total}. The rest is being prepared.", "Озвучено {done} из {total}, остальное готовится.", "Озвучено {done} із {total}. Решта готується."],
    playerControlHint: ["Use the player to pause or seek. The voice-over stays in sync.", "Пауза и перемотка — кнопками плеера, озвучка следует за видео.", "Керуйте відтворенням і перемотуванням у програвачі. Озвучення залишиться синхронним."],
    cloudTip: ["Voice-over in {language}. A cloud translator receives captions only if you select it.", "Язык озвучки: {language}. Для облачного перевода субтитры получит выбранный сервис.", "Мова озвучення · {language}. Хмарний перекладач отримує субтитри лише за вашим вибором."],
    copying: ["Getting captions from this page…", "Беру субтитры со страницы…", "Отримання субтитрів із цієї сторінки…"],
    copied: ["Copied {name} · {words}", "Скопировано: {name}, {words}", "Скопійовано {name} · {words}"],
    copyFailed: ["Could not copy: {reason}", "Не скопировано: {reason}", "Не вдалося скопіювати. Причина — {reason}"],
    clipboardDenied: ["the browser blocked clipboard access", "браузер не дал записать в буфер", "браузер заблокував доступ до буфера обміну"],
    readCaptionsFailed: ["Could not retrieve captions. Try again.", "Не получилось взять субтитры со страницы, нажмите ещё раз", "Не вдалося отримати субтитри. Повторіть спробу."],
    noCopyWhisper: ["Speech recognition is selected. There are no captions to copy.", "Источник текста — «Распознать речь»: субтитров для копирования нет", "Вибрано розпізнавання мовлення. Немає субтитрів для копіювання."],
    noCaptions: ["This video has no captions.", "У этого видео нет субтитров", "У цьому відео немає субтитрів."],
    extensionSilent: ["The extension did not respond. Try again.", "Расширение не ответило, попробуйте ещё раз", "Розширення не відповіло. Повторіть спробу."],
    wordsOne: ["{n} word", "{n} слово", "{n} слово"],
    wordsFew: ["{n} words", "{n} слова", "{n} слова"],
    wordsMany: ["{n} words", "{n} слов", "{n} слів"],
    // Voice descriptions
    femaleMiddle: ["Female, middle-aged", "Женский, средних лет", "Жіночий, середнього віку"],
    femaleYoung: ["Female, young adult", "Женский, молодой", "Жіночий, молодий"],
    femaleElderly: ["Female, elderly", "Женский, пожилой", "Жіночий, літній"],
    maleMiddle: ["Male, middle-aged", "Мужской, средних лет", "Чоловічий, середнього віку"],
    maleLow: ["Male, low pitch", "Мужской, низкий", "Чоловічий, низький"],
    maleYoung: ["Male, young adult", "Мужской, молодой", "Чоловічий, молодий"],
    maleElderly: ["Male, elderly", "Мужской, пожилой", "Чоловічий, літній"],
    // Local companion page
    testTitle: ["VoiceOn server check", "VoiceOn: проверка сервера", "Перевірка сервера VoiceOn"],
    testIntro: ["Listen to a sample or enter your own text. The first paragraph starts playing while the next ones are being prepared.", "Прослушайте пример или введите свой текст. Первый абзац начинает звучать, пока готовятся следующие.", "Прослухайте приклад або введіть свій текст. Перший абзац почне звучати, поки готуються наступні."],
    sampleText: ["Text to read aloud", "Текст для чтения вслух", "Текст для читання вголос"],
    testRead: ["Read aloud", "Прочитать", "Прочитати вголос"],
    stop: ["Stop", "Стоп", "Зупинити"],
    sampleError: ["Paragraph {index}: audio request failed (HTTP {status}).", "Абзац {index}: ошибка получения звука (HTTP {status}).", "Абзац {index} · помилка отримання аудіо (HTTP {status})."],
    sampleTiming: ["Paragraph {index}: audio received in {wait} s, {seconds} s of speech.", "Абзац {index}: звук получен за {wait} с, длительность речи {seconds} с.", "Абзац {index} · аудіо отримано за {wait} с, тривалість мовлення {seconds} с."],
    startTiming: ["Playback started after {wait} s.", "Воспроизведение началось через {wait} с.", "Відтворення почалося за {wait} с."],
    sampleRequestFailed: ["Could not read the sample: {reason}", "Не удалось прочитать пример: {reason}", "Не вдалося прочитати приклад. Причина — {reason}"],
    sampleUnavailable: ["The server did not return audio.", "Сервер не вернул звук.", "Сервер не повернув аудіо."],
    sampleLineOne: ["The path follows the edge of the lake. A small wooden bridge crosses the stream.", "Тропа идёт вдоль берега озера. Небольшой деревянный мост ведёт через ручей.", "Стежка йде вздовж берега озера. Невеличкий дерев’яний місток перетинає струмок."],
    sampleLineTwo: ["Across the water, the first light reaches the mountains.", "На другом берегу первые лучи солнца освещают горы.", "На іншому березі перші промені сонця освітлюють гори."],
  };
  const locales = ['en', 'ru', 'uk'];
  if (storeVideo) {
    messages.autoHint = ['Use available YouTube captions', 'Використовувати доступні субтитри YouTube'];
    messages.modelIntro = ['Qwen downloads for Ukrainian.', 'Qwen завантажується для української мови.'];
  }
  if (publicVideo) messages.synthesisHint = messages.synthesisHint.map(s =>
    s.replace('English and Russian', 'English').replace('англійської та російської', 'англійської'));
  let language = 'en';
  function setLanguage(value) {
    language = supportsLocale(value) ? value : 'en';
    return language;
  }
  // Messages kept in session state carry their arguments, so a language change also updates an active job.
  const msg = (key, args) => args ? { key, args } : { key };
  function t(key, args = {}) {
    return messages[key][locales.indexOf(language)].replace(/\{(\w+)\}/g, (_, name) => format(args[name]));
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
  const names = { en: 'langEn', ru: 'langRu', zh: 'langZh', uk: 'langUk' };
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
  const OMNI = 'omnivoice:';
  const VOICES = {
    'female, middle-aged': 'femaleMiddle', 'female, young adult': 'femaleYoung',
    'female, elderly': 'femaleElderly', 'male, middle-aged': 'maleMiddle',
    'male, low pitch': 'maleLow', 'male, young adult': 'maleYoung', 'male, elderly': 'maleElderly',
  };
  const voicePresets = Object.keys(VOICES).map((v) => OMNI + v);   // when the server has not said which it has

  const voiceName = (id) => { const v = String(id || '').replace(OMNI, ''); return VOICES[v] ? t(VOICES[v]) : v; };

  const supportsLocale = code => locales.includes(code) && (!publicVideo || code !== 'ru');
  return { storeVideo, publicVideo, supportsLocale, voiceName, voicePresets, t, msg, format, fromPrevious, setLanguage, languageName, translateDocument, wordCount, get language() { return language; } };
})();
