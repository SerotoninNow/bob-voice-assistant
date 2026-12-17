from assistant.sentences import SentenceSplitter, clean


def test_markdown_link_is_spoken_as_its_text():
    assert clean("Check [weather.com](https://weather.com/us/flint) for more.") == "Check weather.com for more."


def test_bare_web_addresses_are_dropped():
    assert clean("High near 36 (https://www.weather.gov/dtx/forecast?x=1).") == "High near 36."
    assert clean("See www.example.com/page for details.") == "See for details."


def test_ordinary_dotted_text_is_kept():
    assert clean("It's 3.5 degrees at B.O.B.'s place, e.g. Flint.") == "It's 3.5 degrees at B.O.B.'s place, e.g. Flint."


def test_link_split_across_deltas_is_cleaned():
    sp = SentenceSplitter()
    out = []
    for d in ["Tomorrow will be cold, with snow. Source: [the Weather", " Service](https://weather.gov/x)", " today. "]:
        out += sp.feed(d)
    out += sp.flush()
    joined = " ".join(out)
    assert "http" not in joined and "the Weather Service" in joined
