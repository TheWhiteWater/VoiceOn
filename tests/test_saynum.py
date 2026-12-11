"""0.23 (docs/spec/video-dub.md): a long number is written in words before it is voiced. The voice read 18650 as
"8650" and 21700 as "2700" at its own pace (0 of 5 right, measured 2026-12-09); in words, 4 of 5."""
import pytest

pytest.importorskip("num2words")

import saynum


def test_a_long_number_is_spelled_out():
    assert (saynum.spell("две ячейки 18650 для Raspberry Pi 5", "ru")
            == "две ячейки восемнадцать тысяч шестьсот пятьдесят для Raspberry Pi 5")
    assert saynum.spell("a 21700 cell", "en") == "a twenty-one thousand, seven hundred cell"
    # four digits too: 8192 was read as "80 192", "1 400" as "200-400" (ITKn1lpFsUk, the voice's own pace)
    assert saynum.spell("машину из 8192 чипов", "ru") == "машину из восемь тысяч сто девяносто два чипов"
    assert saynum.spell("более чем 1 400 баллов", "ru") == "более чем одна тысяча четыреста баллов"
    assert saynum.spell("по цене 45 000 долларов", "ru") == "по цене сорок пять тысяч долларов"


def test_numbers_the_voice_reads_right_stay_as_digits():
    for text in ("В период с 1957 по 1970 год", "в первой половине 2027 года", "684 часа", "от 902 до 928 МГц",
                 "У M4 2,74 трлн параметров", "около $17.60 в час", "число 3.14159", "1,234,567 views", "Pi 5 и 4 батареи"):
        assert saynum.spell(text, "ru") == text


def test_a_number_inside_a_word_stays():
    for text in ("чип GB30000 от Nvidia", "модель MM61080A", "id-123456x"):
        assert saynum.spell(text, "ru") == text


def test_a_language_without_number_words_is_left_alone():
    assert saynum.spell("电池 18650", "zh") == "电池 18650"
