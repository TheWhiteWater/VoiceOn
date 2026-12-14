"""Regressions for turn boundaries and per-clip recovery."""
import json
import numpy as np
import pytest
import phrases
import translate
from voiceon import phrases_audio, speech


def line(text, start=0, **extra):
    return dict(text=text, start=start, duration=2, **extra)


def test_turns_inside_caption_and_across_marker_only_line():
    rows = [line("yes >> no"), line(">>>", 2), line("[Music]", 2), line("так", 3)]
    units = phrases.units(rows)
    assert [u["text"] for u in units] == ["yes", "no", "так"]
    assert [bool(u.get("turn")) for u in units] == [False, True, True]
    assert units[1]["start"] == pytest.approx(1.2)
    assert [p["text"] for p in phrases.group(rows)] == ["yes", "no", "так"]


def test_timed_turn_keeps_word_clock():
    rows = [line("wait >> why", words=[dict(t=0,w="wait"),dict(t=.3,w=">>"),dict(t=.72,w="why")]),
            line("now", 1, words=[dict(t=1,w="now")])]
    assert [(x["start"],x["text"]) for x in phrases.group(rows)] == [(0,"wait"),(.72,"why now")]
    units = phrases.units(rows)
    assert units[1]["turn"] and units[1]["start"] == .72
    assert "turn" not in units[2]


def test_one_request_turn_integrity_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(translate.caption_language,"mismatch",lambda *_:False)
    calls = []
    def provider(prompt):
        lines = json.loads(prompt.splitlines()[-1])
        calls.append(lines)
        if lines[1].get("turn"):
            return '{"sentences":[[1,1,"Really?"],[2,2,"Yes."]]}'
        return '{"sentences":[[1,2,"Really? Yes."]]}'

    def run(mark):
        units = phrases.units([line("wirklich"),line(mark+"ja",2)])
        return translate.sentences_cached(units,"dialogue","de","en",tmp_path,complete=provider)

    assert len(run("")) == 1
    assert len(run(">> ")) == len(run(">> ")) == 2
    assert len(calls) == 2 and calls[-1][1]["turn"] == 1
    assert calls[-1][1]["t"] == "ja"


@pytest.mark.parametrize("answer",['[[1,2,"Really? Yes."]]', '[[1,1,"Really?"],[2,2,">> Yes."]]'])
def test_bad_turn_stops_before_tts(tmp_path,answer):
    calls = []
    with pytest.raises(translate.Untranslated, match="invalid_script"):
        translate.sentences_cached(phrases.units([line("wirklich >> ja")]),"bad","de","en",tmp_path,
                                   complete=lambda p:calls.append(p) or answer)
    assert len(calls) == 1 and not list(tmp_path.iterdir())


def test_dialogue_ids_cover_continuations_and_short_replies(tmp_path):
    units = phrases.units([line("Wo fährt"), line("der Zug ab?", 2), line(">> Gleis sieben.", 4)])
    def provider(prompt):
        rows = json.loads(prompt.splitlines()[-1])
        assert [r["t"] for r in rows] == ["Wo fährt der Zug ab?", "Gleis sieben."]
        assert rows[0]["y"] == "Where does the train leave?"
        return '[[1,1,"Where does the train leave?"],[2,2,"Platform seven."]]'
    out = translate.sentences_cached(units, "platform", "de", "en", tmp_path, complete=provider,
                                     drafts=["Where does", "the train leave?", ""])
    assert [(e["a"],e["b"],e["text"]) for e in out] == [
        (0,1,"Where does the train leave?"), (2,2,"Platform seven.")]


def test_unreachable_local_api_has_actionable_reason(tmp_path, monkeypatch):
    from urllib.error import URLError
    def offline(*args, **kwargs):
        raise URLError(ConnectionRefusedError())
    monkeypatch.setattr(translate, "complete", offline)
    with pytest.raises(translate.Untranslated, match="^local_unreachable$"):
        translate.sentences_cached(phrases.units([line("Hallo!")]), "offline", "de", "en", tmp_path,
                                   provider={"kind":"local","model":"gemma"})
    assert not list(tmp_path.iterdir())


def test_retry_changes_temperature_only_for_failed_audio(monkeypatch):
    calls = []
    def synth(items, *, steps=32):
        calls.append([(i["text"],i["position_temperature"],steps) for i in items])
        return [(np.ones(24000) if i["text"] != "No." or len(calls)==3 else np.zeros(24000),24000)
                for i in items]
    monkeypatch.setattr(speech,"worker_synth_batch",synth)
    clips = phrases_audio.synthesize(["No.","Platform seven."],"en","omnivoice:test",lambda:None,steps=16)
    assert all(x is not None for x in clips)
    assert calls == [[("No.",0,16),("Platform seven.",0,16)],[("No.",2.5,32)],[("No.",5,32)]]


def test_merged_caption_replies_keep_original_clock_and_cache(tmp_path, monkeypatch):
    from voiceon.render import spoken_turns
    monkeypatch.setattr(translate.caption_language, "mismatch", lambda *_: False)
    units = phrases.units([line("wirklich ja", 4)])
    calls = []
    def answer(prompt):
        calls.append(prompt)
        return '{"sentences":[[1,1,["Really?","Yes."]]]}'
    for _ in range(2):
        said = translate.sentences_cached(units,"merged","de","en",tmp_path,complete=answer)
        items, texts = spoken_turns(units, said)
        assert texts == ["Really?", "Yes."]
        assert items[0]["start"] == 4 and items[1]["end"] == 6
        assert items[0]["end"] == items[1]["start"]
        assert "".join(u["text"] for u in items) == "wirklich ja"
    assert len(calls) == 1


@pytest.mark.parametrize("answer", ['[[1,2,["Yes.","No."]]]','[[1,1,["", "No."]]]','[[1,1,[1,"No."]]]'])
def test_invalid_nested_replies(answer):
    assert translate.unpack_replies(translate.parse_sentences(answer)) is None


def test_auto_micro_batch_avoids_repeatable_silence(monkeypatch):
    calls = []
    def synth(items, *, steps=32):
        calls.extend((i["text"], i["position_temperature"]) for i in items)
        return [(np.ones(40000),24000) for _ in items]
    monkeypatch.setattr(speech,"worker_synth_batch",synth)
    phrases_audio.synthesize(["No.","I will wait outside the station."],"en","omnivoice:test",
                             lambda:None,steps="auto")
    assert dict(calls) == {"No.":5.0,"I will wait outside the station.":0.0}
