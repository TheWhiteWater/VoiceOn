#!/usr/bin/env python3
"""Latin → Cyrillic for Russian TTS engines that skip Latin script (Silero v5).

  python3 translit.py in.txt > out.txt       # rewrite a text
  python3 translit.py --list in.txt          # show what would be replaced (check before voicing)

Dictionary first (brands, names, slang as they are pronounced), then all-caps acronyms letter by
letter, then rule-based English reading for anything unknown. Add words to WORDS as they turn up.
Then digits → words (num2words) and STRESS overrides ("п+ушками") for words Silero stresses wrong.
"""
import re, sys

WORDS = {
    "blood": "блад", "bloods": "бладс", "toyota": "тойота", "corolla": "королла", "blackberry": "блэкберри",
    "tupperware": "тапервэр", "marriott": "мэрриотт", "lexus": "лексус", "gap": "гэп", "new": "нью", "york": "йорк",
    "times": "таймс", "netflix": "нетфликс", "narcos": "наркос", "facebook": "фейсбук", "ford": "форд",
    "taurus": "таурус", "sequoia": "секвойя", "expedition": "экспедишн", "infiniti": "инфинити", "magnum": "магнум",
    "iceberg": "айсберг", "jay-z": "джей-зи", "jeopardy": "джепарди", "justified": "джастифайд", "the": "зе",
    "wire": "уайр", "wings": "уингз", "western": "вестерн", "union": "юнион", "true": "тру", "religion": "релиджн",
    "young": "янг", "jack": "джек", "prince": "принс", "la": "ла", "quinta": "кинта", "seminole": "семинол",
    "ozark": "озарк", "ruth's": "рутс", "ruth’s": "рутс", "kenny's": "кеннис", "kenny’s": "кеннис", "hard": "хард",
    "rock": "рок", "full": "фул", "ten": "тен", "us": "ас", "my": "май", "paid": "пэйд", "fault": "фолт",
    "secrets": "сикретс", "of": "оф", "in": "ин", "from": "фром", "and": "энд", "or": "ор", "pilz": "пильц",
    "ost-pilz.com": "ост-пильц точка ком", "m": "эм",
    "applebee's": "эпплбиз", "applebee’s": "эпплбиз", "architectural": "аркитекчерал", "digest": "дайджест",
    "backwoods": "бэквудс", "beer": "бир", "blow": "блоу", "bmw": "бэ-эм-вэ", "buffalo": "баффало", "bills": "биллс",
    "but": "бат", "café": "кафе", "cafe": "кафе", "cargill": "каргилл", "century": "сенчури", "charger": "чарджер",
    "chevy": "шеви", "chris": "крис", "city": "сити", "commandments": "коммандментс", "country": "кантри",
    "crack": "крэк", "cruze": "круз", "cyhi": "сайхай", "daniels": "дэниелс", "deliver": "деливер", "dodge": "додж",
    "dolph": "дольф", "es": "и-эс", "eva": "ева", "glock": "глок", "i": "ай", "inc": "инк", "mafia": "мафия",
    "midland": "мидленд", "monsanto": "монсанто", "murano": "мурано", "nissan": "ниссан", "puff": "пафф",
    "sperry": "сперри", "three": "сри", "town": "таун", "twitter": "твиттер", "ups": "ю-пи-эс", "walmart": "уолмарт",
    "zubaz": "зубаз", "amsterdam": "амстердам", "archer": "арчер", "berner": "бёрнер",
}
LETTERS = {"a": "эй", "b": "би", "c": "си", "d": "ди", "e": "и", "f": "эф", "g": "джи", "h": "эйч", "i": "ай", "j": "джей",
           "k": "кей", "l": "эл", "m": "эм", "n": "эн", "o": "оу", "p": "пи", "q": "кью", "r": "ар", "s": "эс", "t": "ти",
           "u": "ю", "v": "ви", "w": "дабл-ю", "x": "экс", "y": "уай", "z": "зед"}
# rule-based fallback: longest patterns first
RULES = [("tsch", "ч"), ("sch", "ш"), ("tch", "ч"), ("igh", "ай"), ("eau", "о"), ("ough", "аф"),
         ("sh", "ш"), ("ch", "ч"), ("th", "т"), ("ph", "ф"), ("ck", "к"), ("wh", "у"), ("qu", "кв"), ("kn", "н"),
         ("ee", "и"), ("ea", "и"), ("oo", "у"), ("ou", "ау"), ("ow", "оу"), ("ay", "эй"), ("ai", "эй"), ("ey", "и"),
         ("oi", "ой"), ("oy", "ой"), ("au", "о"), ("aw", "о"), ("ie", "и"), ("ew", "ью"), ("ue", "ью"),
         ("a", "а"), ("b", "б"), ("c", "к"), ("d", "д"), ("e", "е"), ("f", "ф"), ("g", "г"), ("h", "х"), ("i", "и"),
         ("j", "дж"), ("k", "к"), ("l", "л"), ("m", "м"), ("n", "н"), ("o", "о"), ("p", "п"), ("q", "к"), ("r", "р"),
         ("s", "с"), ("t", "т"), ("u", "а"), ("v", "в"), ("w", "у"), ("x", "кс"), ("y", "и"), ("z", "з")]
# --- numbers: Silero v5 drops digits, so spell them out (num2words, Russian) ---
try:
    from num2words import num2words
except ImportError:  # pragma: no cover
    num2words = None
NUM = re.compile(r"(?<![\w.])(\.?\d+(?:[.,]\d+)?)(?:(?=[.,]?\s*(году|года|год)\b))?")


def _ordinal(n, case):
    """Year ordinal in the case the following word asks for: 'в 2015 году', 'с 1999 года', '1999 год'."""
    w = num2words(n, lang="ru", to="ordinal")              # "две тысячи пятнадцатый"
    end = {"году": {"ый": "ом", "ий": "ем", "ой": "ом"}, "года": {"ый": "ого", "ий": "его", "ой": "ого"}}.get(case)
    return re.sub(r"(ый|ий|ой)$", lambda m: end[m.group(1)], w) if end else w


def numbers_to_words(text):
    if num2words is None:
        return text
    def rep(m):
        raw, year = m.group(1), m.group(2)
        if raw == "911":
            return "девять один один"
        if raw.startswith("."):                       # .357 → калибр
            return num2words(int(raw[1:]), lang="ru")
        if "," in raw:
            raw = raw.replace(",", ".")
        if year:
            return _ordinal(int(raw), year)           # the year word itself stays in the text
        try:
            return num2words(float(raw) if "." in raw else int(raw), lang="ru")
        except Exception:
            return raw
    return NUM.sub(rep, text)

# --- stress overrides for Silero: "+" before the stressed vowel. Capital letters do nothing (checked:
# the audio for "пУшками" is byte-identical to "пушками"); "п+ушками" does change it. Keys are whole
# word forms, lower-case; the replacement keeps the original capitalisation of the first letter.
STRESS = {
    # Silero v5 accentor errors found on «Секреты наркобизнеса» (2026-10-30); reviewed by ear/ASR.
    # names and brands
    "хьюи": "хь+юи", "кармайкл": "карм+айкл", "кармайкла": "карм+айкла", "брутуса": "бр+утуса", "брутусу": "бр+утусу",
    "брутусом": "бр+утусом", "мэрриотт": "м+эрриотт", "айви": "+айви", "малик": "м+алик", "малика": "м+алика",
    "маликом": "м+аликом", "малику": "м+алику", "хиллз": "х+иллз", "хиллзе": "х+иллзе", "хиллза": "х+иллза",
    "хилла": "х+илла", "лоуренсу": "л+оуренсу", "эпплбиз": "+эпплбиз", "маунтинсайд": "м+аунтинсайд",
    "ромео": "ром+ео", "нетфликс": "н+етфликс", "наркос": "н+аркос", "тапервэр": "т+апервэр",
    "инфинити": "инфин+ити", "рэмзи": "р+эмзи", "сенчури": "с+енчури", "томлинсон": "т+омлинсон",
    "кинта": "к+инта", "скарборо": "ск+арборо", "шеви": "ш+еви", "денвера": "д+енвера", "арчер": "+арчер",
    "индианаполиса": "индиан+аполиса", "мэрион": "м+эрион", "уайр": "у+айр", "бернаби": "б+ернаби",
    "ньюарка": "нь+юарка", "маслкар": "м+аслкар",
    # chapters 3-4 (2026-10-31)
    "мендосино": "мендос+ино", "калаверас": "калав+ерас", "калавераса": "калав+ераса", "калаверасу": "калав+ерасу",
    "калаверасе": "калав+ерасе", "хури": "х+ури", "гейнсвиллского": "г+ейнсвиллского", "эндрюса": "+эндрюса", "эндрюс": "+эндрюс",
    "вулверин": "в+улверин", "кархартт": "карх+артт", "кубенсис": "куб+енсис", "кубенсиса": "куб+енсиса",
    "сабвуферы": "сабв+уферы", "триплетт": "трипл+етт",
    # chapters 9-17 (2026-10-31)
    "вихаан": "в+ихаан", "вихаана": "в+ихаана", "вихаану": "в+ихаану", "вихааном": "в+ихааном",
    "луис": "лу+ис", "луиса": "лу+иса", "луисе": "лу+исе", "луисом": "лу+исом",
    "анджелес": "+анджелес", "анджелесе": "+анджелесе", "анджелеса": "+анджелеса",
    "леблан": "лебл+ан", "леблана": "лебл+ана", "леблану": "лебл+ану", "лебланом": "лебл+аном",
    "джайлз": "дж+айлз", "джайлза": "дж+айлза", "джайлзу": "дж+айлзу", "джайлзом": "дж+айлзом",
    "лаше": "лаш+е", "балтимор": "балтим+ор", "балтимора": "балтим+ора", "балтиморе": "балтим+оре",
    "кэпитал": "к+эпитал", "хатча": "х+атча", "овер": "+овер", "чидл": "ч+идл", "норвегии": "норв+егии",
    "кори": "к+ори", "делома": "дел+ома", "скотта": "ск+отта", "стоктон": "ст+октон", "стоктоне": "ст+októне".replace("ó","+о").replace("+о+","+о"),
    "тори": "т+ори", "бойду": "б+ойду", "киммела": "к+иммела", "киммелом": "к+иммелом",
    "пенсильванском": "пенсильв+анском", "коммонуэлсе": "коммону+элсе", "верида": "вер+ида", "веридиан": "вер+идиан",
    "хеллфайр": "х+еллфайр", "тойота": "той+ота", "тойоте": "той+оте", "тойоты": "той+оты", "стейтмент": "ст+ейтмент",
    "класе": "кл+асе", "джайентс": "дж+айентс", "яэль": "я+эль", "яэлю": "я+элю", "эдвард": "+эдвард", "огайо": "ог+айо",
    "ванкувер": "ванк+увер", "ванкувера": "ванк+увера", "ванкувере": "ванк+увере", "грифтопия": "грифт+опия",
    "мэрриотте": "м+эрриотте", "мэрриоттах": "м+эрриоттах", "окленд": "+окленд", "окленде": "+окленде", "оклендском": "+оклендском",
    # common words the accentor gets wrong in this text (whole word forms)
    "пушками": "п+ушками", "пушкой": "п+ушкой", "пушку": "п+ушку",
    "уже": "уж+е",          # accentor prefers «у́же» (narrower); in prose it is almost always «уже́»
    "потом": "пот+ом",      # «по́том» = sweat; here always «пото́м»
    "руки": "р+уки", "ноги": "н+оги",   # nominative/accusative plural in this book
    "начал": "н+ачал",
    # ё is always written explicitly in our translations, so a bare «все» means «все» (people/all of them) and
    # «самое» is never «самоё»; RUAccent would yo-fy both by guesswork. A marked word is protected from it.
    "все": "вс+е", "самое": "с+амое",
}
# context-dependent forms: the phrase decides the case/number. Matched case-insensitively on the first letter.
PHRASES = {
    "Брутус дома": "Брутус д+ома", "уже дома": "уже д+ома", "вдоль стены": "вдоль стен+ы",
    "обе стороны": "обе ст+ороны", "места ограбления": "м+еста ограбления", "слова не сказал": "сл+ова не сказал",
    "внутрь дела": "внутрь д+ела", "подняла головы": "подняла голов+ы", "из земли": "из земл+и",
    "нашей семьи": "нашей семь+и", "той ночи": "той н+очи", "моего тела": "моего т+ела",
    "налёты на дома": "налёты на дом+а", "длиннее руки": "длиннее рук+и",
    "Пол Делом": "Пол Дел+ом", "Но Делом": "Но Дел+ом", "Делом, Джей": "Дел+ом, Джей",   # Delhomme, not «делом»
    "чем Лен…": "чем Л+ен…",   # a cut-off «Леннокс», RUAccent would make it «Лён»
}
STRESS_RE = re.compile(r"[А-Яа-яЁё]+")


def apply_stress(text):
    for a, b in PHRASES.items():
        text = re.sub(r"(?<![А-Яа-яЁё])" + a[0] + a[1:] + r"(?![А-Яа-яЁё])", b, text)
        text = re.sub(r"(?<![А-Яа-яЁё])" + a[0].lower() + a[1:] + r"(?![А-Яа-яЁё])", b[0].lower() + b[1:], text)
    def rep(m):
        w = m.group(0); r = STRESS.get(w.lower())
        if not r:
            return w
        return r[:1].upper() + r[1:] if w[:1].isupper() else r
    return STRESS_RE.sub(rep, text)


TOKEN = re.compile(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'’.\-]*[A-Za-zÀ-ÿ]|[A-Za-zÀ-ÿ]")


def by_rules(w):
    w = w.lower()
    if len(w) > 2 and w.endswith("e") and w[-2] not in "aeiou":
        w = w[:-1]  # silent final e
    out, i = [], 0
    while i < len(w):
        for src, dst in RULES:
            if w.startswith(src, i):
                if src == "c" and i + 1 < len(w) and w[i + 1] in "eiy":
                    dst = "с"
                if src == "y" and (i == 0 or w[i - 1] in "aeiou") and i + 1 < len(w) and w[i + 1] in "aeiou":
                    dst = "й"
                out.append(dst); i += len(src); break
        else:
            out.append(w[i]); i += 1
    return "".join(out)


def word(w):
    core = w.rstrip(".")
    tail = w[len(core):]
    key = core.lower()
    if key in WORDS:
        r = WORDS[key]
    elif core.isupper() and 2 <= len(core) <= 5:
        r = "-".join(LETTERS[c] for c in key)                  # UPS → ю-пи-эс
    elif "-" in core:
        r = "-".join(word(p) for p in core.split("-"))
    else:
        r = by_rules(core)
    if core[:1].isupper():
        r = r[:1].upper() + r[1:]
    return r + tail


def transliterate(text):
    return apply_stress(numbers_to_words(TOKEN.sub(lambda m: word(m.group(0)), text)))


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    text = open(args[0], encoding="utf-8").read() if args else sys.stdin.read()
    if "--list" in sys.argv:
        seen = {}
        for m in TOKEN.finditer(text):
            seen.setdefault(m.group(0), word(m.group(0)))
        for k, v in sorted(seen.items(), key=lambda kv: kv[0].lower()):
            src = "словарь" if k.rstrip(".").lower() in WORDS else ("буквы" if k.rstrip(".").isupper() and 2 <= len(k.rstrip(".")) <= 5 else "правила")
            print(f"{k:20} → {v:22} [{src}]")
    else:
        sys.stdout.write(transliterate(text))
