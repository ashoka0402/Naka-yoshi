from services.room.audio_input import InputBuffer


def test_continuous_pre_roll_preserves_first_word_across_reply_cancel():
    buffer = InputBuffer()
    buffer.push(b"\x01\x00" * 12_000)
    buffer.push(b"\x02\x00" * 480)  # The beginning of "wait", before detector candidate.
    buffer.onset()
    before = bytes(buffer.utterance)
    # Reply cancellation has no method that resets the capture stream.
    buffer.push(b"\x03\x00" * 480)
    assert len(before) == 12_000  # 250 ms, two bytes/sample.
    assert b"\x02\x00" * 480 in before
    assert bytes(buffer.utterance).endswith(b"\x03\x00" * 480)
    assert buffer.total_samples == 12_960


def test_raw_buffers_are_bounded_and_clearable():
    buffer = InputBuffer(max_utterance_seconds=1)
    buffer.onset()
    for _ in range(100):
        buffer.push(b"\x01\x00" * 960)
    assert buffer.prefix_bytes == 12_000
    assert len(buffer.utterance) == 48_000
    assert buffer.overflowed
    buffer.clear()
    assert buffer.utterance is None and buffer.prefix_bytes == 0
