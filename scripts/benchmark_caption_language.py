"""Compare local detectors on UD test data. Fetch only public files, never upload text.

Run with py3langid and lingua-language-detector installed. Sources and licences:
https://universaldependencies.org/ (release r2.16, individual treebank READMEs).
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter
from urllib.request import urlopen
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import caption_language

LANGS = dict(en="English", de="German", es="Spanish", pt="Portuguese", fr="French",
             it="Italian", pl="Polish", sv="Swedish", fi="Finnish", tr="Turkish",
             ru="Russian", uk="Ukrainian", ja="Japanese", ko="Korean", zh="Chinese")
RELEASE = "r2.16"


def fetch(code):
    bank = "IU" if code == "uk" else "PUD"
    name = f"{code}_{bank.lower()}-ud-test.conllu"
    path = ROOT / "logs" / "ud" / RELEASE / name
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://raw.githubusercontent.com/UniversalDependencies/UD_{LANGS[code]}-{bank}/{RELEASE}/{name}"
        with urlopen(url, timeout=35) as reply:
            data = reply.read()
        if data.count(b"# text = ") < 500:
            raise ValueError(name)
        path.write_bytes(data)
    lines = [s[9:] for s in path.read_text().splitlines() if s.startswith("# text = ")]
    usable = [text for text in lines if any(c.isalpha() for c in text)]
    if len(usable) < 500:
        raise ValueError(name)
    return code, usable[:500]


def run():
    from lingua import LanguageDetectorBuilder
    with ThreadPoolExecutor(5) as pool:
        corpus = dict(pool.map(fetch, LANGS))
    print("Test sentences", {code:len(lines) for code, lines in corpus.items()}, flush=True)
    lingua = LanguageDetectorBuilder.from_all_languages().build()
    def detect_lingua(text):
        lang = lingua.detect_language_of(text)
        return lang.iso_code_639_1.name.lower() if lang else None
    detectors = {"py3langid":lambda s:caption_language._model().classify(s)[0],
                 "lingua":detect_lingua, "VoiceOn-label-en":lambda s:caption_language.identify({"language":"en","segments":[{"text":s}]})[0]}
    for name, predict in detectors.items():
        for size in (1, 10):
            start = perf_counter()
            total = correct = unknown = false_en = 0
            details = {}
            for code, lines in corpus.items():
                guesses = [predict(" ".join(lines[i:i+size])) for i in range(0,len(lines),size)]
                details[code] = guesses.count(code)
                correct += details[code]
                total += len(guesses)
                unknown += guesses.count(None)
                if code != "en":
                    false_en += guesses.count("en")
            print(name, size, correct, total, "unknown", unknown, "false_en", false_en,
                  "seconds", round(perf_counter()-start, 2), details, flush=True)


if __name__ == "__main__":
    run()
