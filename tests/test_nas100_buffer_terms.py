from features.strategy.nas100_cellophane_data.buffer import Buffer

SHORT_TERM = {"id": "macro.DGS10.value", "term": 5, "d": 0.0}
LONG_TERM = {"id": "macro.DGS10.value", "term": 10, "d": 0.0}


def test_same_indicator_keeps_the_longest_term_in_any_order():
    assert Buffer([SHORT_TERM, LONG_TERM]).sheets["macro.DGS10.value"]["term"] == 10
    assert Buffer([LONG_TERM, SHORT_TERM]).sheets["macro.DGS10.value"]["term"] == 10
