"""Exercise the production sentence splitter without model stubs."""

import pytest

from services.room.adapters.local import take_sentence


@pytest.mark.parametrize(
    ("source", "sentence", "tail"),
    [
        ("Hello there. How are", "Hello there.", "How are"),
        ("ठीक है। How are you", "ठीक है।", "How are you"),
        ("Really?!  Yes", "Really?!", "Yes"),
        ("Version 2.5 is ready", "", "Version 2.5 is ready"),
        ("A partial sentence.", "", "A partial sentence."),
        ("No punctuation yet", "", "No punctuation yet"),
    ],
)
def test_sentence_boundary(source, sentence, tail):
    assert take_sentence(source) == (sentence, tail)
