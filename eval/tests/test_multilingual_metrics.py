"""Real metric logic tests, not tests of speech recognition models."""

from eval.local_inference_smoke import word_error_rate, words


def test_devanagari_combining_marks_remain_in_words():
    assert words("नमस्ते, कैसे हैं?") == ["नमस्ते", "कैसे", "हैं"]
    assert word_error_rate("मुझे Python पसंद है", "मुझे python पसंद है।") == 0
    assert word_error_rate("मुझे Python पसंद है", "मुझे पसंद है") == 0.25
