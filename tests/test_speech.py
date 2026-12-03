import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app import speech

ROOT = Path(__file__).resolve().parent.parent
CASES = [
    ("", "en"), ("Hello there", "en"), ("In 2026 we hit 50% & more!", "en"), ("Top 10 — “GG” ...", "en"),
    ("R$ 1.500,00 em #jogos", "pt-BR"), ("２０２６年に100%", "ja"), ("价格 3.5 元", "zh"), ("a  b\n\tc", "es"),
    ("1", "ja"), ("12", "ja"), ("123", "zh"),
]


def test_plain_text_counts_characters():
    assert speech.spoken_length("Hello there", "en") == 11


def test_digits_and_symbols_count_as_spoken():
    assert speech.spoken_length("2026", "en") == 16      # "twenty twenty-six"
    assert speech.spoken_length("50%", "en") == 8 + 7    # "fifty percent"
    assert speech.spoken_length("you & me", "en") == len("you me") + 3  # "you and me"
    assert speech.spoken_length("2026", "ja") == 6       # dense scripts: digits are short


def test_quotes_and_extra_spaces_are_silent():
    assert speech.spoken_length("“GG”   wp", "en") == len("GG wp")


SLOT = {"ideal": 2.0, "max": 2.5}


def test_pick_longest_version_that_fits():
    versions = ["x" * 50, "y" * 33, "z" * 20]          # 3.3s, 2.2s, 1.3s at 15 cps
    assert speech.pick(versions, SLOT, "en", 15) == ("y" * 33, "verde")


def test_pick_falls_back_to_the_pause_then_to_the_shortest():
    assert speech.pick(["x" * 50, "y" * 36], SLOT, "en", 15) == ("y" * 36, "amarelo")
    assert speech.pick(["x" * 60, "y" * 50], SLOT, "en", 15) == ("y" * 50, "vermelho")
    assert speech.pick(["", "  "], SLOT, "en", 15) == ("", "vazio")


def test_pick_never_prefers_padding():
    # a short faithful line is kept: there is no "too short" rejection
    assert speech.pick(["curta"], SLOT, "en", 15) == ("curta", "verde")


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js not installed")
def test_js_version_gives_the_same_lengths():
    script = (f"const {{ spokenLength }} = require({json.dumps(str(ROOT / 'ui' / 'speech.js'))});"
              f"console.log(JSON.stringify({json.dumps(CASES)}.map(([t, l]) => spokenLength(t, l))));")
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", check=True).stdout
    assert json.loads(out) == [speech.spoken_length(t, lang) for t, lang in CASES]
