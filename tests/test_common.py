from modules.common import slugify


def test_slugify_basic():
    assert slugify("Peg Man Builds a Supercar!") == "peg-man-builds-a-supercar"


def test_slugify_collapses_punctuation():
    assert slugify("watermelon -- SUPERCAR??  build") == "watermelon-supercar-build"


def test_slugify_empty_falls_back():
    assert slugify("   !!!   ") == "untitled"


def test_slugify_truncates_long_text():
    long_text = "word " * 30
    assert len(slugify(long_text)) <= 60
