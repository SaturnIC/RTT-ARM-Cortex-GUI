from libs.log.log_controller import LogProcessor


def test_batch_append_filter_and_highlight():
    processor = LogProcessor(max_lines=100)
    update = processor.process_batch(
        ["INFO one\n", "ERROR two\n", "error three\n"],
        filter_string="error",
        highlight_string="two",
    )

    assert update == {
        "highlighted_text_list": [("ERROR two", True), ("error three", False)],
        "append": False,
    }
    assert processor.raw_lines() == ["INFO one", "ERROR two", "error three"]

    update = processor.process_batch(["ERROR four\n"])
    assert update == {"highlighted_text_list": [("ERROR four", False)], "append": True}


def test_pause_releases_accumulated_lines_and_clear_is_isolated():
    first = LogProcessor(max_lines=100)
    second = LogProcessor(max_lines=100)
    first.process_batch(["one\n"])
    first.process_batch([], pause_string="Unpause")
    first.process_batch(["two\n"])

    update = first.process_batch([], pause_string="Pause")
    assert update["append"] is False
    assert [line for line, _ in update["highlighted_text_list"]] == ["one", "two"]
    assert second.raw_lines() == []

    assert first.process_batch(clear=True)["append"] is False
    assert first.raw_lines() == []


def test_retention_is_bounded_for_long_batches():
    processor = LogProcessor(max_lines=500)
    update = processor.process_batch(f"line {index}\n" for index in range(5_000))

    assert len(processor.raw_lines()) == 500
    assert len(update["highlighted_text_list"]) == 5_000
    assert update["highlighted_text_list"][-1][0] == "line 4999"
    highlight_update = processor.process_batch([], highlight_string="line")
    assert len(highlight_update["highlighted_text_list"]) == 500


def test_while_paused_new_data_is_retained_but_not_rendered():
    processor = LogProcessor(max_lines=100)
    processor.process_batch(["one\n"])
    processor.process_batch([], pause_string="Unpause")
    update = processor.process_batch(["two\n"])

    assert update == {"highlighted_text_list": [], "append": True}
    assert processor.raw_lines() == ["one", "two"]
