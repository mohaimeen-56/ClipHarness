from clipharness.llm import parse_llm_ranking


def test_parse_valid_json():
    raw = '{"clips":[{"index":0,"score":8.5,"hook":"1v4 clutch","title":"Clutch"},{"index":1,"score":3}]}'
    picks = parse_llm_ranking(raw, n=2)
    assert picks[0].score == 8.5 and picks[0].hook_text == "1v4 clutch"
    assert picks[1].score == 3.0 and picks[1].hook_text == ""


def test_parse_clamps_and_ignores_bad_entries():
    raw = 'text before {"clips":[{"index":0,"score":99,"hook":"one two three four five six seven eight"},' \
          '{"index":7,"score":5},{"index":"x"},{"index":1,"score":"nan"}]} after'
    picks = parse_llm_ranking(raw, n=2)
    assert picks[0].score == 10.0
    assert len(picks[0].hook_text.split()) <= 6
    assert 7 not in picks and 1 not in picks


def test_parse_garbage():
    assert parse_llm_ranking("not json", n=3) == {}
    assert parse_llm_ranking("", n=3) == {}
