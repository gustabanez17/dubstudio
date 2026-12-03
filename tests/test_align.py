from app import align
from app.translator import PT_CPS


def words(*items):
    """('Olá', 0.0, 0.4), ... -> Whisper-style [[start, end, word]]."""
    return [[s, e, w] for w, s, e in items]


VIDEO = words(
    ("Olá", 0.0, 0.4), ("galera,", 0.4, 0.9), ("tudo", 1.0, 1.3), ("bem?", 1.3, 1.6),
    ("Hoje", 2.0, 2.3), ("vamos", 2.3, 2.6), ("jogar", 2.6, 2.9), ("Minecraft.", 2.9, 3.6),
    ("Bora", 4.0, 4.3), ("lá!", 4.3, 4.8),
)


def assert_ordered(spans):
    for (s1, e1), (s2, _) in zip(spans, spans[1:]):
        assert s1 <= e1 <= s2 + 1e-9, spans


def test_split_paragraphs_ignores_blank_lines():
    assert align.split_paragraphs("  um  \n\n\n dois\n") == ["um", "dois"]
    assert align.split_paragraphs("") == []
    assert align.split_paragraphs(None) == []


def test_norm_drops_accents_case_and_punctuation():
    assert align._norm("Você,") == "voce"
    assert align._norm("LÁ!") == "la"
    assert align._norm("...") == ""


def test_align_exact_script():
    paras = ["Olá galera, tudo bem?", "Hoje vamos jogar Minecraft.", "Bora lá!"]
    assert align.align(paras, VIDEO) == [(0.0, 1.6), (2.0, 3.6), (4.0, 4.8)]


def test_align_corrected_script_still_lines_up():
    # Whisper heard "Minecraft", the script corrects punctuation/accents and changes one word
    paras = ["ola galera tudo bem", "hoje a gente vai jogar Minecraft", "bora la"]
    spans = align.align(paras, VIDEO)
    assert spans[0] == (0.0, 1.6)
    assert spans[1][0] == 2.0 and spans[1][1] == 3.6
    assert spans[2] == (4.0, 4.8)


def test_unmatched_paragraph_is_placed_between_neighbours():
    paras = ["Olá galera, tudo bem?", "xyz abc qwe", "Bora lá!"]
    spans = align.align(paras, VIDEO)
    assert spans[0] == (0.0, 1.6)
    assert spans[2] == (4.0, 4.8)
    assert spans[1] == (1.6, 4.0)
    assert_ordered(spans)


def test_unmatched_paragraphs_split_by_text_length():
    paras = ["Olá galera, tudo bem?", "aaaa", "bbbbbbbbbbbb", "Bora lá!"]
    spans = align.align(paras, VIDEO)
    short, long_ = spans[1], spans[2]
    assert abs((long_[1] - long_[0]) - 3 * (short[1] - short[0])) < 0.01
    assert_ordered(spans)


def test_unmatched_last_paragraph_uses_portuguese_speaking_rate():
    paras = ["Bora lá!", "x" * 28]
    spans = align.align(paras, VIDEO)
    assert spans[1][0] == 4.8
    assert abs(spans[1][1] - (4.8 + 28 / PT_CPS)) < 0.01


def test_nothing_matches():
    spans = align.align(["um", "dois"], [])
    assert spans[0][0] == 0.0
    assert_ordered(spans)


SEGS = [
    {"id": 1, "text": "Olá galera, tudo bem?", "start": 0.0, "end": 1.6},
    {"id": 2, "text": "Hoje vamos jogar Minecraft.", "start": 2.0, "end": 3.6},
    {"id": 3, "text": "Bora lá!", "start": 4.0, "end": 4.8},
]


def test_restructure_unchanged_keeps_everything():
    out = align.restructure(SEGS, [s["text"] for s in SEGS], VIDEO)
    assert out == SEGS


def test_restructure_edit_keeps_id_and_retimes():
    texts = ["Olá galera, tudo bem?", "Hoje vamos jogar Minecraft juntos.", "Bora lá!"]
    out = align.restructure(SEGS, texts, VIDEO)
    assert [s["id"] for s in out] == [1, 2, 3]
    assert out[1]["text"] == texts[1]
    assert (out[1]["start"], out[1]["end"]) == (2.0, 3.6)
    assert all("changed" not in s for s in out)


def test_restructure_insert_gets_new_id_and_delete_drops():
    texts = ["Olá galera, tudo bem?", "Bora lá!", "Parágrafo novo no fim."]
    out = align.restructure(SEGS, texts, VIDEO)
    assert [s["id"] for s in out] == [1, 3, 4]
    assert out[2]["start"] >= out[1]["end"]


def test_restructure_without_words_splits_old_time_range():
    texts = ["Olá galera, tudo bem?", "Hoje vamos", "jogar Minecraft agora mesmo", "Bora lá!"]
    out = align.restructure(SEGS, texts, words=None)
    assert [s["id"] for s in out] == [1, 2, 4, 3]
    # the old paragraph 2 (2.0-3.6) is shared by the two new ones, in order
    assert out[1]["start"] == 2.0 and out[2]["end"] == 3.6
    assert out[1]["end"] == out[2]["start"]


def test_restructure_script_without_video():
    segs = [{"id": 1, "text": "um", "start": None, "end": None}]
    out = align.restructure(segs, ["um", "dois"])
    assert [s["id"] for s in out] == [1, 2]
    assert out[1]["start"] is None
