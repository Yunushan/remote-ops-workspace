import pytest

from remote_ops_workspace.terminal_emulation import (
    ANSI_16_COLOR_PALETTE,
    ANSI_DEFAULT_BACKGROUND,
    ANSI_DEFAULT_FOREGROUND,
    SOFT_LINE_BREAK,
    TERMINAL_EMULATOR_BACKEND,
    AnsiTerminalTranscript,
    ansi_256_color,
)


@pytest.mark.parametrize("reflow", [False, True])
@pytest.mark.parametrize("prefix", ["", "continued", "\x1b[31", "原文\r", "\x1b[?1049h"])
def test_bulk_transcript_matches_streaming_parser(reflow, prefix) -> None:
    bulk, streamed = (
        AnsiTerminalTranscript(max_scrollback_lines=30, primary_reflow=reflow, reflow_on_cursor_address=True)
        for _ in range(2)
    )
    for terminal in (bulk, streamed):
        terminal.feed("start\n" * 25 + "\x1b[s" + prefix)
    payload = ("plain\r\n\x1b[32mgreen\x1b[0m\n" + "abcdef" * 23 + "\n") * 12 + "tail\x1b[3"
    bulk.feed(payload)
    for offset in range(0, len(payload), 97):
        streamed.feed(payload[offset:offset + 97])
    for suffix in ("", "5mnext\x1b[0m", "\x1b[?1049l\x1b[u!\x1b[6n"):
        if suffix:
            bulk.feed(suffix)
            streamed.feed(suffix)
        assert bulk.screen_text() == streamed.screen_text()
        assert bulk.styled_fragments() == streamed.styled_fragments()
        assert bulk.cursor_display_position() == streamed.cursor_display_position()
        assert bulk.transcript_start_row() == streamed.transcript_start_row()
        assert bulk.take_pending_responses() == streamed.take_pending_responses()


@pytest.mark.parametrize("control", ["\t", "\r", "\x1b[2J", "\x1b[6n", "界", "\x1b[" + "1" * 64 + "m"])
def test_bulk_parser_leaves_non_log_controls_to_stream_parser(control) -> None:
    terminal = AnsiTerminalTranscript()
    assert terminal._append_log_rows("row\n" * 300 + control + "end\n") == 0
    assert terminal.text() == ""


def test_complete_bulk_rows_trim_cached_text_and_keep_ansi_state() -> None:
    terminal = AnsiTerminalTranscript(max_scrollback_lines=8)
    terminal.feed("previous\nstart")
    for batch in ("12345\n" * 200, "\x1b[32mgreen\x1b[m\r\n" * 100, "\n" * 1024):
        cached = terminal.feed(batch)
        terminal._text_cache = None
        assert cached == terminal.text()
        assert cached.count("\n") == 8
    assert terminal.feed("z" * 1024).endswith("z" * 1024)


def test_bulk_row_edit_does_not_restyle_neighbouring_rows() -> None:
    bulk = AnsiTerminalTranscript()
    reference = AnsiTerminalTranscript()
    line = "\x1b[32m" + "abcdef" * 10 + "\x1b[0m\r\n"
    bulk.feed(line * 24)
    for _ in range(24):
        reference.feed(line)
    for edit in ("\x1b[2;1H\x1b[31mZ", "\x1b[1J", "\x1b[J"):
        assert bulk.feed(edit) == reference.feed(edit)
        assert bulk.styled_fragments() == reference.styled_fragments()


def test_ansi_transcript_rewrites_carriage_return_progress_and_backspaces() -> None:
    terminal = AnsiTerminalTranscript()

    assert terminal.feed("download 10%\rdownload 42%") == "download 42%"
    assert terminal.feed("\b\bOK") == "download 4OK"


@pytest.mark.parametrize("command", ["G", "C"])
def test_primary_cursor_cannot_allocate_padding_beyond_the_viewport(command: str) -> None:
    terminal = AnsiTerminalTranscript()
    terminal.set_screen_size(20, 5)
    terminal.feed(f"abc\x1b[{'9' * 60}{command}")
    assert terminal.cursor_column == 19
    assert terminal.feed("x") == "abc" + " " * 16 + "x"


def test_primary_transcript_preserves_long_literals_and_ignores_non_ascii_csi() -> None:
    terminal = AnsiTerminalTranscript()
    content = "x" * 100
    assert terminal.feed(content + "\x1b[²G\x1b[²m!") == content + "!"


def test_unwrapped_text_leaves_styled_rows_lazy_for_a_trailing_range() -> None:
    terminal = AnsiTerminalTranscript()
    terminal.feed("first\r\n界z\r\n")
    assert terminal.append_complete_log(("middle\r\n" * 160) + "\x1b[31mred\x1b[0m\r\n") == "red"
    text = terminal.text(cache_styles=False)

    assert text == "first\n界z\n" + ("middle\n" * 160) + "red\n"
    assert terminal._render_rows_cache is None
    start = text.index("red")
    fragments = terminal.styled_fragments(start=start, end=start + 3)
    assert terminal._render_rows_cache is None
    assert [part.text for part in fragments] == ["red"]
    assert fragments[0].style.foreground == ANSI_16_COLOR_PALETTE[1]

    terminal.styled_fragments()
    assert terminal.styled_fragments(start=start, end=start + 3) == fragments


def test_primary_grid_reflows_wide_cells_styles_and_cursor_reports_on_resize() -> None:
    terminal = AnsiTerminalTranscript(primary_reflow=True)
    terminal.set_screen_size(20, 5)
    prefix = "x" * 19
    logical = prefix + "界\u0301z"
    terminal.feed(prefix + "\x1b[31m界\u0301z\x1b[0m\x1b[6n")
    assert terminal.text() == prefix + SOFT_LINE_BREAK + "界\u0301z"
    assert terminal.cursor_display_position() == (1, 3)
    assert terminal.take_pending_responses() == (b"\x1b[2;4R",)
    assert terminal.styled_fragments()[-1].text == "界\u0301z"
    assert terminal.styled_fragments()[-1].style.foreground == ANSI_16_COLOR_PALETTE[1]

    terminal.set_screen_size(25, 5)
    assert terminal.screen_text() == logical
    assert terminal.cursor_display_position() == (0, 22)
    terminal.feed("\x1b[?1049h")
    terminal.set_screen_size(20, 7)
    terminal.feed("\x1b[?1049l")
    assert terminal.text().replace(SOFT_LINE_BREAK, "") == logical
    assert terminal.cursor_display_position() == (1, 3)


def test_primary_grid_addresses_wrapped_rows_and_bounds_scrollback() -> None:
    terminal = AnsiTerminalTranscript(primary_reflow=True, max_scrollback_lines=4)
    terminal.set_screen_size(20, 5)
    terminal.feed("a" * 20 + "b" * 20 + "c" * 10)
    terminal.feed("\x1b[2;4H\x1b[K!")
    assert terminal.text() == "a" * 20 + SOFT_LINE_BREAK + "bbb!" + " " * 16 + SOFT_LINE_BREAK + "c" * 10
    terminal.feed("\x1b[1A\x1b[2D\x1b[1C\x1b[8GZ")
    assert terminal.text().startswith("a" * 7 + "Z")
    terminal.feed("\x1b[1E\x1b[1F\x1b[2d\x1b[1;2f")
    assert terminal.cursor_display_position() == (0, 1)
    terminal.feed("\x1b[2;2H\x1b[1K\x1b[2;1H\x1b[2K\x1b[9K")
    assert terminal.text().split(SOFT_LINE_BREAK)[1] == " " * 20
    terminal.feed("\x1b[5;4H!\x1b[6n")
    assert terminal.take_pending_responses() == (b"\x1b[5;5R",)
    assert terminal.text().endswith("\n\n   !")
    terminal.feed("\nlast\x1b[1;1H\x1b[6n")
    assert terminal.take_pending_responses() == (b"\x1b[1;1R",)
    assert len(terminal.text().splitlines()) == 5


def test_primary_grid_line_controls_stay_on_the_addressed_visual_row() -> None:
    terminal = AnsiTerminalTranscript(primary_reflow=True)
    terminal.set_screen_size(20, 5)
    terminal.feed("short\x1b[2K\r" + "a" * 20 + "b" * 20 + "end")
    assert terminal.text().split(SOFT_LINE_BREAK) == ["a" * 20, "b" * 20, "end"]
    terminal.feed("\x1b[1;7H\n\x1b[2K\tX\bY")
    assert terminal.text().split(SOFT_LINE_BREAK) == ["a" * 20, " " * 8 + "Y" + " " * 11, "end"]
    terminal.feed("\x1b[3;1H\x1b[2K")
    assert terminal.cursor_display_position() == (2, 0)
    assert terminal.text().split(SOFT_LINE_BREAK)[2] == " " * 3
    terminal.feed("\r\nfresh")
    assert terminal.text().endswith(" " * 3 + "\nfresh")


def test_primary_grid_keeps_viewport_top_when_resize_hides_blank_rows() -> None:
    terminal = AnsiTerminalTranscript(primary_reflow=True)
    terminal.set_screen_size(25, 9)
    terminal.feed("header\r\n" + "x" * 22 + "\x1b[9;1H\x1b[2;5H")
    terminal.set_screen_size(20, 5)
    terminal.feed("\x1b[Hnew")
    display = terminal.screen_text().replace(SOFT_LINE_BREAK, "\n")
    assert display.split("\n") == ["newder", "x" * 20, "xx", "", ""]
    assert terminal.cursor_display_position() == (0, 3)
    terminal.feed("\x1b[5;1H\nnext\x1b[H\x1b[6n")
    assert terminal.take_pending_responses() == (b"\x1b[1;1R",)
    assert terminal.text().splitlines()[0] == "newder"


def test_primary_grid_clear_display_preserves_scrollback_and_cursor() -> None:
    terminal = AnsiTerminalTranscript(primary_reflow=True)
    terminal.set_screen_size(20, 5)
    terminal.feed("\n".join(f"line-{index}" for index in range(8)))
    terminal.feed("\x1b[2;4H\x1b[s\x1b[4;8H\x1b[2J\x1b[6n")

    assert terminal.text().split("\n") == ["line-0", "line-1", "line-2", "", "", "", "", ""]
    assert terminal.take_pending_responses() == (b"\x1b[4;8R",)
    terminal.feed("\x1b[uX\x1b[Hnew prompt")
    assert terminal.text().split("\n")[:5] == ["line-0", "line-1", "line-2", "new prompt", "   X"]


@pytest.mark.parametrize("clear", ["\x1b[2J", "\x1b[3J"])
def test_primary_grid_erase_keeps_the_correct_half_of_a_line_that_spans_the_viewport(clear: str) -> None:
    terminal = AnsiTerminalTranscript(primary_reflow=True)
    terminal.set_screen_size(20, 5)
    saved_history = "a" * 18 + "界\u0301"
    visible = "b" * 20 + "c" * 20 + "d" * 20 + "e" * 20 + "end"
    terminal.feed(saved_history + "\x1b[31m" + visible + "\x1b[0m")
    terminal.feed("\x1b[1;2H\x1b[s\x1b[2;3H" + clear + "\x1b[6n")

    if clear == "\x1b[2J":
        assert terminal.text() == saved_history + "\n" * 5
    else:
        assert terminal.text().replace(SOFT_LINE_BREAK, "") == visible
        assert terminal.styled_fragments()[0].style.foreground == ANSI_16_COLOR_PALETTE[1]
    assert terminal.take_pending_responses() == (b"\x1b[2;3R",)
    terminal.feed("\x1b[u\x1b[6n")
    assert terminal.take_pending_responses() == (b"\x1b[1;2R",)


def test_primary_grid_clear_history_preserves_visible_hard_lines() -> None:
    terminal = AnsiTerminalTranscript(primary_reflow=True)
    terminal.set_screen_size(20, 5)
    terminal.feed("\n".join(f"line-{index}" for index in range(8)))
    terminal.feed("\x1b[3J\x1b[6n")

    assert terminal.text().split("\n") == [f"line-{index}" for index in range(3, 8)]
    assert terminal.take_pending_responses() == (b"\x1b[5;7R",)
    terminal.feed("\x1b[2J\x1b[Hnew prompt")
    assert terminal.text() == "new prompt" + "\n" * 4


@pytest.mark.parametrize(
    ("save", "restore"),
    [("\x1b7", "\x1b8"), ("\x1b[s", "\x1b[u"), ("\x1b[?1048h", "\x1b[?1048l")],
)
def test_primary_grid_saved_cursor_tracks_bounded_history(save: str, restore: str) -> None:
    terminal = AnsiTerminalTranscript(max_scrollback_lines=6, primary_reflow=True)
    terminal.set_screen_size(20, 5)
    terminal.feed("\n".join(f"line-{index}" for index in range(7)))
    terminal.feed(f"\x1b[2;2H{save}\x1b[5;1H\nline-7{restore}X")

    assert terminal.text().split("\n")[2] == "lXne-3"
    terminal.feed("\x1b[5;1H" + "\nmore" * 8 + restore + "Y")
    assert terminal.text().startswith("Yore\n")


def test_dec_and_csi_share_the_saved_position_only_on_the_same_screen() -> None:
    terminal = AnsiTerminalTranscript(primary_reflow=True)
    terminal.feed("\x1b[3;4H\x1b7\x1b[8;12H")
    terminal.feed("\x1b[?1049h\x1b[2;5H\x1b[s\x1b[8;12H\x1b8\x1b[6n")
    terminal.feed("\x1b[?1049l\x1b[u\x1b[6n")
    assert terminal.take_pending_responses() == (b"\x1b[2;5R", b"\x1b[3;4R")


@pytest.mark.parametrize(
    ("save", "restore"),
    [("\x1b7", "\x1b8"), ("\x1b[s", "\x1b[u"), ("\x1b[?1048h", "\x1b[?1048l")],
)
def test_pipe_addresses_and_restores_real_cells_after_linear_output(save: str, restore: str) -> None:
    terminal = AnsiTerminalTranscript(reflow_on_cursor_address=True)
    terminal.set_screen_size(20, 9)
    long_line = "x" * 24
    assert terminal.feed(long_line + "\r\n") == long_line + "\n"
    terminal.feed("\x1b[?1049h\x1b[4;5H\x1b[?1049l")
    assert terminal.text() == long_line + "\n"
    assert not terminal.primary_reflow

    terminal.feed("\x1b[3;")
    terminal.feed("4H\x1b[6n" + save + "\x1b[8;12f\x1b[6nB")
    terminal.feed(restore + "\x1b[6nA\x1b[1D!")
    assert terminal.take_pending_responses() == (b"\x1b[3;4R", b"\x1b[8;12R", b"\x1b[3;4R")
    assert terminal.text().splitlines() == ["x" * 20, "xxxx", "   !", "", "", "", "", " " * 11 + "B"]
    terminal.feed("\x1b[;6fZ\x1b[8;H\x1b[6n\x1b[H\x1b[6n")
    assert terminal.take_pending_responses() == (b"\x1b[8;1R", b"\x1b[1;1R")
    transcript = terminal.text()
    assert transcript.startswith("xxxxxZ") and SOFT_LINE_BREAK in transcript
    assert terminal.end_of_stream() == transcript
    terminal.set_screen_size(25, 9)
    assert terminal.text().splitlines()[1] == "   !"
    terminal.reset()
    assert terminal.feed(long_line * 3) == long_line * 3
    assert not terminal.primary_reflow


def test_pipe_saved_cursor_survives_line_eviction_before_first_vertical_address() -> None:
    terminal = AnsiTerminalTranscript(reflow_on_cursor_address=True, max_scrollback_lines=4)
    terminal.set_screen_size(20, 5)
    terminal.feed("old\nline\nmark\x1b7\nthird\nfourth\nfifth")
    terminal.feed("\x1b[5d\x1b8!")
    assert terminal.text().splitlines() == ["line", "mark!", "third", "fourth", "fifth"]


def test_ansi_transcript_replaces_normal_readline_history_rows() -> None:
    terminal = AnsiTerminalTranscript()

    terminal.feed("root# first\r\nroot# ")
    terminal.feed("\x1b[A\r\x1b[2Kroot# first")

    assert terminal.text() == "root# first\nroot# "
    assert "root# firstroot#" not in terminal.text()

    terminal.feed("\x1b[B\r\x1b[2Kroot# second")
    assert terminal.text() == "root# first\nroot# second"


def test_ansi_transcript_clear_home_starts_the_next_prompt_at_row_zero() -> None:
    terminal = AnsiTerminalTranscript()

    terminal.feed("old output\r\nroot# stale")
    terminal.feed("\x1b[H\x1b[2Jroot# fresh")

    assert terminal.text() == "root# fresh"
    assert terminal.cursor_row == 0
    assert terminal.cursor_column == len("root# fresh")


def test_ansi_transcript_marks_cursor_rewrites_for_a_full_gui_redraw() -> None:
    terminal = AnsiTerminalTranscript()

    terminal.feed("prompt")
    assert terminal.consume_full_redraw_hint() is False

    terminal.feed("\rprogress")
    assert terminal.consume_full_redraw_hint() is True
    assert terminal.consume_full_redraw_hint() is False

    terminal.feed("\x1b[2Jscreen")
    assert terminal.consume_full_redraw_hint() is True


def test_ansi_transcript_consumes_sgr_and_erases_the_current_line() -> None:
    terminal = AnsiTerminalTranscript()

    assert terminal.feed("\x1b[31mwarning\x1b[0m\x1b[2Kready") == "ready"


def test_ansi_transcript_bounds_scrollback_and_supports_screen_clear() -> None:
    terminal = AnsiTerminalTranscript(max_scrollback_lines=2)

    assert terminal.feed("one\ntwo\nthree\n") == "two\nthree\n"
    assert terminal.feed("\x1b[2Jready") == "ready"
    assert TERMINAL_EMULATOR_BACKEND == "ansi-transcript-v1"


def test_newline_after_cursor_rewrite_preserves_following_history() -> None:
    terminal = AnsiTerminalTranscript()
    terminal.feed("first\nsecond\nthird")

    assert terminal.feed("\x1b[2A\r\x1b[2Krewritten\n") == "rewritten\nsecond\nthird"
    assert (terminal.cursor_row, terminal.cursor_column) == (1, 0)
    assert terminal.feed("\x1b[2Kreplacement") == "rewritten\nreplacement\nthird"


def test_ansi_transcript_supports_primary_cursor_erase_and_save_restore_controls() -> None:
    erase_to_end = AnsiTerminalTranscript()
    erase_to_end.feed("one\ntwo\nthree\nfour")
    assert erase_to_end.feed("\x1b[2A\x1b[1C\x1b[0J") == "one\ntwo\n\nfour"
    erase_to_end.feed("\x1b[5J")

    erase_to_start = AnsiTerminalTranscript()
    erase_to_start.feed("one\ntwo\nthree")
    assert erase_to_start.feed("\x1b[1A\x1b[1D\x1b[1J") == "\n   \nthree"

    cursor = AnsiTerminalTranscript()
    cursor.feed("one\ntwo")
    cursor.feed("\x1b[1E")
    assert (cursor.cursor_row, cursor.cursor_column) == (1, 0)
    cursor.feed("\x1b[2d")
    cursor.feed("\x1b[s\x1b[2C\x1b[1B\x1b[u")
    assert (cursor.cursor_row, cursor.cursor_column) == (1, 0)


def test_ansi_transcript_bounds_alternate_screen_redraws_and_restores_shell() -> None:
    terminal = AnsiTerminalTranscript()
    terminal.set_screen_size(40, 6)
    terminal.feed("shell prompt\n")

    assert terminal.feed(
        "\x1b[?1049h\x1b[2J\x1b[1;1Hone\n\x1b[1;1Htwo"
    ) == "two"
    assert terminal.screen_text().startswith("two\n")
    assert terminal.screen_text().count("\n") == 5
    assert terminal.feed("\x1b[?1049l") == "shell prompt\n"


def test_ansi_transcript_editor_exit_discards_full_screen_content() -> None:
    terminal = AnsiTerminalTranscript()
    terminal.set_screen_size(40, 8)
    terminal.feed("root# ")

    terminal.feed(
        "\x1b[?1049h\x1b[2J\x1b[1;1H"
        "GNU nano 7.2\x1b[8;1H^X Exit"
    )
    assert terminal.alternate_screen_active is True
    assert "GNU nano" in terminal.screen_text()

    restored = terminal.feed("\x1b[?1049l\x1b[?25h\r\x1b[2Kroot# ")
    assert terminal.alternate_screen_active is False
    assert "GNU nano" not in restored
    assert restored == "root# "


def test_conpty_primary_repaint_starts_after_scrollback() -> None:
    terminal = AnsiTerminalTranscript(conpty_cursor_addressing=True)
    terminal.set_screen_size(40, 5)
    terminal.feed("oldest\r\nolder\r\n1\r\n2\r\n3\r\n4\r\nshell>\x1b[1C")
    terminal.feed("\x1b[?1049h\x1b[Hfull-screen program")
    terminal.set_screen_size(40, 6)

    # ConPTY restores the primary viewport with home and a full repaint.
    assert terminal.feed(
        "\x1b[?1049l\x1b[?25l\x1b[H1\x1b[K\r\n2\x1b[K\r\n3\x1b[K\r\n4\x1b[K\r\n"
        "shell>\x1b[K\r\n\x1b[K\x1b[5;7H\x1b[?25h\r\nnext>\x1b[1C"
    ) == "oldest\nolder\n1\n2\n3\n4\nshell>\nnext>"
    assert (terminal.cursor_row, terminal.cursor_column) == (7, 6)
    assert not terminal.primary_reflow


def test_conpty_cursor_addressing_can_reach_an_unused_row() -> None:
    terminal = AnsiTerminalTranscript(conpty_cursor_addressing=True)
    terminal.set_screen_size(20, 5)
    terminal.feed("header\x1b[20;40H*")
    assert terminal.text() == "header\n\n\n\n" + " " * 19 + "*"


def test_ansi_transcript_handles_vim_scroll_regions_and_cursor_save_restore() -> None:
    terminal = AnsiTerminalTranscript()
    terminal.set_screen_size(20, 6)

    terminal.feed("\x1b[?1049h\x1b[2J\x1b[1;1Hheader")
    assert terminal.alternate_screen_active is True
    terminal.feed("\x1b[2;1Hbefore\x1b[3;1Hmiddle\x1b[4;1Hafter")

    # Vim uses a scroll region plus insert/delete line and character controls
    # during redraw. Those controls must stay bounded inside the alternate
    # screen rather than corrupting the normal shell transcript.
    terminal.feed("\x1b[2;5r\x1b[3;1H\x1b[1Linserted\x1b[3;2H\x1b[1P")
    terminal.feed("\x1b7\x1b[6;6Hz\x1b8Q")
    assert "header" in terminal.text()
    assert "erted" in terminal.text()
    assert terminal.feed("\x1b[?1049l") == ""
    assert terminal.alternate_screen_active is False


def test_ansi_transcript_handles_vim_origin_insert_and_wrap_modes() -> None:
    terminal = AnsiTerminalTranscript()
    terminal.set_screen_size(20, 6)

    terminal.feed("\x1b[?1049h\x1b[2;5r\x1b[?6h\x1b[1;1Horigin")

    assert terminal.origin_mode_active is True
    assert terminal.cursor_row == 1
    assert terminal.text().splitlines()[1].startswith("origin")

    terminal.feed("\x1b[?6l\x1b[2J\x1b[?7l\x1b[1;20HX")
    terminal.feed("Y")
    assert terminal.screen_text().splitlines()[0][-1] == "Y"
    assert terminal.screen_text().splitlines()[1].strip() == ""

    terminal.feed("\x1b[?7h\x1b[1;20HX")
    terminal.feed("Y")
    assert terminal.screen_text().splitlines()[1].startswith("Y")

    terminal.feed("\x1b[1;1HAB\x1b[1;2H\x1b[4hX")
    assert terminal.insert_mode_active is True
    assert terminal.screen_text().splitlines()[0].startswith("AXB")
    terminal.feed("\x1b[4l\x1b[?1049l")


def test_sgr_mouse_reporting_requires_supported_tracking_and_encoding() -> None:
    terminal = AnsiTerminalTranscript()
    assert terminal.feed("\x1b[?1000h") == ""
    assert terminal.sgr_mouse_tracking_mode == 0
    terminal.feed("\x1b[?1006h")
    assert terminal.sgr_mouse_tracking_mode == 1000
    terminal.feed("\x1b[?1002h\x1b[?1000l\x1b[?1016l")
    assert terminal.sgr_mouse_tracking_mode == 1002
    terminal.feed("\x1b[?1049h\x1b[?1003h\x1b[?1049l")
    assert terminal.sgr_mouse_tracking_mode == 1003
    terminal.feed("\x1b[?1016h")
    assert terminal.sgr_mouse_tracking_mode == 0
    terminal.feed("\x1b[?1006h\x1b[?1001h")
    assert terminal.sgr_mouse_tracking_mode == 0
    terminal.feed("\x1b[?1003h\x1b[?1006l")
    assert terminal.sgr_mouse_tracking_mode == 0
    terminal.feed("\x1b[?1006h\x1b[?1003l")
    assert terminal.sgr_mouse_tracking_mode == 0
    terminal.feed("\x1b[?1000h")
    terminal.end_of_stream()
    assert terminal.sgr_mouse_tracking_mode == 0
    terminal.feed("\x1b[?1000;1006h")
    terminal.reset()
    assert terminal.sgr_mouse_tracking_mode == 0
    terminal.set_screen_size(40, 12)
    assert terminal.mouse_report_cell(-2, 99) == (1, 12)
    assert terminal.mouse_report_cell(99, 0) == (40, 1)


def test_ansi_transcript_restores_primary_modes_when_alternate_screen_closes() -> None:
    terminal = AnsiTerminalTranscript()

    # Readline commonly owns bracketed paste before Vim starts.  The editor
    # then changes several terminal modes and may leave without restoring all
    # of them, especially when it is interrupted during a redraw.
    terminal.feed("\x1b[?2004h")
    terminal.feed(
        "\x1b[?1049h\x1b[?1h\x1b[?25l\x1b[?6h\x1b[4h\x1b[?7l"
    )
    assert terminal.bracketed_paste_active is True
    assert terminal.application_cursor_keys_active is True
    assert terminal.cursor_visible is False
    assert terminal.origin_mode_active is True
    assert terminal.insert_mode_active is True
    assert terminal.auto_wrap_active is False

    terminal.feed("\x1b[?1049l")

    assert terminal.alternate_screen_active is False
    assert terminal.bracketed_paste_active is True
    assert terminal.application_cursor_keys_active is False
    assert terminal.cursor_visible is True
    assert terminal.origin_mode_active is False
    assert terminal.insert_mode_active is False
    assert terminal.auto_wrap_active is True


def test_ansi_transcript_answers_full_screen_queries_and_tracks_bracketed_paste() -> None:
    terminal = AnsiTerminalTranscript()
    terminal.set_screen_size(80, 24)

    terminal.feed("\x1b[?1049h\x1b[?2004h\x1b[6n\x1b[?1;2c")

    assert terminal.alternate_screen_active is True
    assert terminal.bracketed_paste_active is True
    assert terminal.take_pending_responses() == (
        b"\x1b[1;1R",
        b"\x1b[?1;2c",
    )
    assert terminal.take_pending_responses() == ()

    terminal.feed("\x1b[?2004l\x1b[?1049l")
    assert terminal.bracketed_paste_active is False


def test_literal_notice_is_not_consumed_or_styled_by_child_escape_state() -> None:
    terminal = AnsiTerminalTranscript()

    terminal.feed("prefix\x1b[")
    assert terminal.feed_literal("[host notice]\n") == "prefix[host notice]\n"
    terminal.feed("31mred")

    fragments = terminal.styled_fragments()
    notice = next(fragment for fragment in fragments if "[host notice]" in fragment.text)
    red = next(fragment for fragment in fragments if fragment.text == "red")
    assert notice.style.foreground is None
    assert notice.style.background is None
    assert red.style.foreground == ANSI_16_COLOR_PALETTE[1]


def test_end_of_stream_discards_partial_ansi_and_restores_primary_screen() -> None:
    terminal = AnsiTerminalTranscript()
    terminal.set_screen_size(40, 8)
    terminal.feed("shell prompt\n")
    terminal.feed("\x1b[?1h\x1b[?2004h\x1b[?25l\x1b[?1049hALT\x1b[")

    assert terminal.end_of_stream() == "shell prompt\n"
    assert terminal.alternate_screen_active is False
    assert terminal.application_cursor_keys_active is False
    assert terminal.bracketed_paste_active is False
    assert terminal.cursor_visible is True
    assert terminal.feed_literal("[process exited]\n") == (
        "shell prompt\n[process exited]\n"
    )


def test_ansi_transcript_tracks_application_cursor_keys_and_remote_cursor() -> None:
    terminal = AnsiTerminalTranscript()
    terminal.set_screen_size(40, 8)

    terminal.feed("\x1b[?1h\x1b[?25l\x1b[?1049h\x1b[4;7H")

    assert terminal.application_cursor_keys_active is True
    assert terminal.cursor_visible is False
    assert terminal.cursor_row == 3
    assert terminal.cursor_column == 6

    terminal.feed("\x1b[?1l\x1b[?25h")
    assert terminal.application_cursor_keys_active is False
    assert terminal.cursor_visible is True

    terminal.feed("\x1bc")
    assert terminal.alternate_screen_active is False
    assert terminal.application_cursor_keys_active is False
    assert terminal.cursor_visible is True
    assert terminal.cursor_row == 0
    assert terminal.cursor_column == 0


def test_ansi_transcript_rejects_non_positive_scrollback_limit() -> None:
    with pytest.raises(ValueError, match="greater than zero"):
        AnsiTerminalTranscript(max_scrollback_lines=0)


def test_ansi_transcript_retains_basic_bright_background_and_reset_styles() -> None:
    terminal = AnsiTerminalTranscript()

    assert (
        terminal.feed(
            "plain \x1b[31mred \x1b[1;4;96;44mbold-cyan-blue"
            "\x1b[22;24;39;49m default\x1b[0m"
        )
        == "plain red bold-cyan-blue default"
    )
    fragments = terminal.styled_fragments()

    assert [fragment.text for fragment in fragments] == [
        "plain ",
        "red ",
        "bold-cyan-blue",
        " default",
    ]
    assert fragments[1].style.foreground == ANSI_16_COLOR_PALETTE[1]
    assert fragments[2].style.foreground == ANSI_16_COLOR_PALETTE[14]
    assert fragments[2].style.background == ANSI_16_COLOR_PALETTE[4]
    assert fragments[2].style.bold is True
    assert fragments[2].style.underline is True
    assert fragments[3].style.foreground is None
    assert fragments[3].style.background is None
    assert fragments[3].style.bold is False
    assert fragments[3].style.underline is False


def test_ansi_transcript_supports_256_rgb_and_inverse_colors_across_chunks() -> None:
    terminal = AnsiTerminalTranscript()

    terminal.feed("\x1b[38;5;")
    assert terminal.feed("196mindexed \x1b[48;2;1;2;3mbackground ") == (
        "indexed background "
    )
    assert terminal.feed("\x1b[7minverse\x1b[27;0m") == "indexed background inverse"
    fragments = terminal.styled_fragments()

    assert fragments[0].style.foreground == "#ff0000"
    assert fragments[1].style.background == "#010203"
    assert fragments[2].style.inverse is True
    assert fragments[2].style.resolved_colors() == ("#010203", "#ff0000")
    assert ansi_256_color(16) == "#000000"
    assert ansi_256_color(231) == "#ffffff"
    assert ansi_256_color(232) == "#080808"
    assert ansi_256_color(255) == "#eeeeee"


def test_ansi_transcript_supports_colon_rgb_with_optional_color_space() -> None:
    terminal = AnsiTerminalTranscript()

    terminal.feed(
        "\x1b[38:2::4:5:6mempty-space "
        "\x1b[48:2:0:7:8:9mzero-space\x1b[0m"
    )
    fragments = terminal.styled_fragments()

    assert fragments[0].style.foreground == "#040506"
    assert fragments[1].style.foreground == "#040506"
    assert fragments[1].style.background == "#070809"


def test_ansi_transcript_inverse_defaults_and_cursor_rewrite_keep_styles_aligned() -> None:
    terminal = AnsiTerminalTranscript()

    assert terminal.feed("\x1b[7mreverse\x1b[0m") == "reverse"
    assert terminal.styled_fragments()[0].style.resolved_colors() == (
        ANSI_DEFAULT_BACKGROUND,
        ANSI_DEFAULT_FOREGROUND,
    )

    assert terminal.feed("\r\x1b[32mready\x1b[0m") == "readyse"
    fragments = terminal.styled_fragments()
    assert fragments[0].text == "ready"
    assert fragments[0].style.foreground == ANSI_16_COLOR_PALETTE[2]
    assert fragments[1].text == "se"
    assert fragments[1].style.foreground is None


def test_ansi_transcript_slices_fragments_and_consumes_osc_payloads() -> None:
    terminal = AnsiTerminalTranscript()

    assert terminal.feed("a\x1b]0;secret title\a\x1b[34mblue\nnext") == "ablue\nnext"
    fragments = terminal.styled_fragments(start=2, end=7)

    assert "".join(fragment.text for fragment in fragments) == "lue\nn"
    assert fragments[0].start == 2
    assert fragments[-1].end == 7
    assert fragments[0].style.foreground == ANSI_16_COLOR_PALETTE[4]
    assert fragments[1].text == "\n"


def test_compact_history_range_matches_materialized_rows() -> None:
    terminal = AnsiTerminalTranscript()
    terminal.feed("start\n")
    text = terminal.feed("\x1b[32mgreen\x1b[0m row\r\n" * 500)
    assert terminal._render_rows_cache is None
    ranges = [(0, 6), (8, 38), (17, 19), (100, 200), (len(text) - 57, len(text))]
    windows = [terminal.styled_fragments(start=a, end=b) for a, b in ranges]
    assert terminal._render_rows_cache is None
    terminal.styled_fragments()
    for (a, b), fragments in zip(ranges, windows, strict=True):
        assert "".join(f.text for f in fragments) == text[a:b]
        assert fragments == terminal.styled_fragments(start=a, end=b)


def test_ansi_transcript_incremental_fragments_seek_into_large_scrollback() -> None:
    terminal = AnsiTerminalTranscript(max_scrollback_lines=3_000)
    terminal.feed("".join(f"line-{index}\n" for index in range(2_000)))
    terminal.feed("\x1b[31mlatest")

    source = terminal.text()
    start = source.rfind("latest")
    fragments = terminal.styled_fragments(start=start, end=len(source))

    assert "".join(fragment.text for fragment in fragments) == "latest"
    assert fragments[0].start == start
    assert fragments[-1].end == len(source)
    assert fragments[0].style.foreground == ANSI_16_COLOR_PALETTE[1]


def test_adjacent_log_rows_reuse_only_equivalent_style_runs():
    calls = []

    class Tracked(AnsiTerminalTranscript):
        def _append_log_styles(self, row, transitions):
            calls.append(row)
            super()._append_log_styles(row, transitions)

    class Reference(AnsiTerminalTranscript):
        def _append_log_rows(self, *args):
            return 0

    terminal = Tracked(max_scrollback_lines=1000)
    reference = Reference(max_scrollback_lines=1000)
    colored = "abc\x1b[31mred\x1b[0m\n"
    carry = "ab\x1b[32mcd\n"
    data = (
        "lead\n" + "alpha\nbravo\n" * 100 + colored * 2 + colored.replace("abc", "xyz")
        + colored.replace("31m", "32m") + "ab\x1b[32mcred\x1b[0m\n" + carry * 3 + "tail"
    )
    for part in ("start", data, "\r\n\x1b[2A\x1b[0mEDIT", "\x1b[2B!"):
        assert terminal.feed(part) == reference.feed(part)
        assert terminal.styled_fragments() == reference.styled_fragments()
    assert calls.count("alpha") == 1
    assert "bravo" not in calls
    assert colored.replace("abc", "xyz").rstrip() not in calls
    assert calls.count(colored.rstrip()) == 1
    assert calls.count(carry.rstrip()) == 2


def test_repeated_compact_text_preserves_partial_rows_styles_and_independent_edits():
    class Streaming(AnsiTerminalTranscript):
        def _append_log_rows(self, *args):
            return 0

    fast = AnsiTerminalTranscript(max_scrollback_lines=20)
    slow = Streaming(max_scrollback_lines=20)
    line = "message with variable color \x1b[32mOK\x1b[0m\r\n"
    for chunk in ("partial", line * 40, "\x1b[2A\rEDIT", "\x1b[2B\rnext"):
        assert fast.feed(chunk) == slow.feed(chunk)
        assert fast.styled_fragments() == slow.styled_fragments()
        if chunk == line * 40:
            assert len(fast._lines) >= 10
            assert fast._lines[-1] is fast._lines[-2]


def test_interleaved_layouts_share_styles_without_losing_carry_or_edit_isolation():
    class Streaming(AnsiTerminalTranscript):
        def _append_log_rows(self, *args):
            return 0

    fast = AnsiTerminalTranscript(max_scrollback_lines=300)
    slow = Streaming(max_scrollback_lines=300)
    packet = "".join(
        f"row{i:03d}\x1b[32mOK\ncarry{i:03d}\x1b[0m\n" for i in range(80)
    )
    for data in ("partial", packet, "\x1b[2A\r\x1b[31mX", "\x1b[2B\rnext"):
        assert fast.feed(data) == slow.feed(data)
        assert fast.styled_fragments() == slow.styled_fragments()
        if data == packet:
            assert fast._line_styles[-2] is fast._line_styles[-4]
            assert fast._line_styles[-1] is fast._line_styles[-3]
            assert fast._lines[-2] != fast._lines[-4]


def test_layout_cache_overflow_preserves_distinct_widths():
    fast = AnsiTerminalTranscript()
    rows = ["x" * width for width in range(1, 100)]
    fast.feed("\n".join(rows * 2) + "\n")
    assert [len(s) for s in fast._line_styles] == [len(row) for row in rows * 2]
    assert fast._line_styles[0] is fast._line_styles[len(rows)]
    assert fast._line_styles[-1] is fast._line_styles[len(rows) - 1]
    assert len(fast._log_layouts) == 64
    shared = fast._line_styles[-1]
    assert fast.append_complete_log((rows[-1] + "\r\n") * 16) == rows[-1]
    assert fast._line_styles[-1] is shared


def test_layout_cache_adapts_after_saturation_without_clearing_all_entries():
    fast = AnsiTerminalTranscript()
    rows = ["x" * width for width in range(40, 104)]
    first_packet = "\r\n".join(rows) + "\r\n"
    assert fast.append_complete_log(first_packet) == rows[-1]
    assert len(fast._log_layouts) == len(rows)
    warm = list(fast._line_styles)

    new_row = "x" * 104
    assert fast.append_complete_log((new_row + "\r\n") * 16 + first_packet) == rows[-1]
    assert len(fast._log_layouts) == len(rows)
    assert all(old is new for old, new in zip(warm, fast._line_styles[-len(rows):], strict=True))
    assert all(styles is not warm[0] for styles, _ in fast._log_layouts.values())


def test_compact_eviction_preserves_rows_when_packet_cache_is_full():
    fast = AnsiTerminalTranscript()
    wide = ["w" * width for width in range(257, 322)]
    compact = ["c" * width for width in range(1, 67)]
    rows = wide + compact + wide
    assert fast.append_complete_log("\r\n".join(rows) + "\r\n") == rows[-1]
    assert fast.text() == "\n".join(rows) + "\n"
    assert [len(styles) for styles in fast._line_styles] == [len(row) for row in rows]
    assert len(fast._log_layouts) == 64
    assert fast._line_styles[0] is fast._line_styles[-len(wide)]
    assert fast._line_styles[len(wide) - 1] is not fast._line_styles[-1]


def test_log_layout_reuse_across_packets_survives_edits_and_eviction():
    class Streaming(AnsiTerminalTranscript):
        def _append_log_rows(self, *args):
            return 0

    fast = AnsiTerminalTranscript(max_scrollback_lines=80)
    slow = Streaming(max_scrollback_lines=80)
    first = "\x1b[32mfirst packet row\x1b[0m\r\n" * 50
    second = "\x1b[32mother packet row\x1b[0m\r\n" * 50
    assert fast.feed(first) == slow.feed(first)
    shared = fast._line_styles[-1]
    assert fast.append_complete_log(second) == "other packet row"
    assert fast.text() == slow.feed(second)
    assert fast._line_styles[-1] is shared
    for packet in ("\x1b[1A\r\x1b[31mX", "\x1b[1B\r\x1b[0m", first):
        assert fast.feed(packet) == slow.feed(packet)
        assert fast.styled_fragments() == slow.styled_fragments()
    assert fast._line_styles[-1] is shared
    assert fast._line_styles[-51] is not shared
    assert "first packet row" not in repr(fast._log_layouts)
    fast.feed("\x1b[2J")
    assert not fast._log_layouts
    fast.feed(first)
    assert fast._log_layouts
    fast.reset()
    assert not fast._log_layouts
    fast.feed(first)
    fast.end_of_stream()
    assert not fast._log_layouts


def test_cached_layout_does_not_skip_a_partial_line_prefix():
    fast, slow = AnsiTerminalTranscript(), AnsiTerminalTranscript()
    packet = "\x1b[32mcomplete\x1b[0m\r\n" * 100
    for term in fast, slow:
        term.feed(packet + "partial ")
    assert fast.append_complete_log(packet) == "complete"
    for pos in range(0, len(packet), 64):
        slow.feed(packet[pos:pos + 64])
    assert fast.text() == slow.text()
    assert "partial complete\n" in fast.text()
    assert fast.styled_fragments() == slow.styled_fragments()
    assert fast.cursor_display_position() == slow.cursor_display_position()


@pytest.mark.parametrize("reflow", [False, True])
def test_reused_log_styles_respect_incoming_color_and_escape_position(reflow):
    class Streaming(AnsiTerminalTranscript):
        def _append_log_rows(self, *args):
            return 0

    fast = AnsiTerminalTranscript(max_scrollback_lines=60, primary_reflow=reflow)
    slow = Streaming(max_scrollback_lines=60, primary_reflow=reflow)
    for color, offset in [(31, 5), (32, 5), (31, 13), (31, 5)]:
        row = "x" * offset + "\x1b[4m" + "y" * (26 - offset) + "\x1b[24m\r\n"
        for term in fast, slow:
            term.feed(f"\x1b[{color}m")
            term.feed(row * 48)
            term.set_screen_size(20 + offset, 8)
        assert fast.text() == slow.text()
        assert fast.styled_fragments() == slow.styled_fragments()
        assert fast.cursor_display_position() == slow.cursor_display_position()


@pytest.mark.parametrize("row", ["a" * 257, "\x1b[1m" * 9 + "styled"])
def test_large_log_layouts_are_released_at_the_packet_boundary(row):
    fast = AnsiTerminalTranscript()
    fast.feed((row + "\r\n") * 64)
    assert fast._line_styles[-1] is fast._line_styles[-2]
    assert not fast._log_layouts


@pytest.mark.parametrize("large", ["a" * 320, "\x1b[4m\x1b[24m" * 9 + "wide"])
def test_large_log_layouts_preserve_the_compact_cache(large):
    model = AnsiTerminalTranscript()
    compact = "\x1b[32mshort\x1b[0m\r\n"
    packet = (compact + large + "\r\n") * 24
    assert model.append_complete_log(packet) is not None
    short_styles, large_styles = model._line_styles[:2]
    assert model._line_styles[3] is large_styles

    assert model.append_complete_log(packet) is not None
    assert model._line_styles[48] is short_styles
    assert model._line_styles[49] is not large_styles
    assert model.styled_fragments()[0].style.foreground == ANSI_16_COLOR_PALETTE[2]


def test_complete_log_retains_only_rows_until_text_requested():
    fast = AnsiTerminalTranscript(max_scrollback_lines=80)
    normal = AnsiTerminalTranscript(max_scrollback_lines=80)
    for term in fast, normal:
        term.feed("before\r\npartial")
    for n in range(5):
        packet = "".join(f"\x1b[3{i % 7}m{i} ready {n}\x1b[0m\r\n" for i in range(70))
        assert fast.append_complete_log(packet) == f"69 ready {n}"
        normal.feed(packet)
        assert fast._text_cache is None
    assert fast.text() == normal.text()
    assert fast.styled_fragments() == normal.styled_fragments()
    assert fast.cursor_display_position() == normal.cursor_display_position()
    for data in ("more\r\n" * 200 + "\r\n", "\x1b[2A\rrewrite", "🧭", "\x1b[6n"):
        if fast.append_complete_log(data) is None:
            fast.feed(data)
        normal.feed(data)
        assert fast.text() == normal.text()
        assert fast.styled_fragments() == normal.styled_fragments()
        assert fast.take_pending_responses() == normal.take_pending_responses()


@pytest.mark.parametrize("suffix", ["partial", "한글\r\n", "\x1b[?1049h\n", "\x1b]7;file:///tmp\x07\n"])
def test_complete_log_declines_partial_or_non_log_packets_atomically(suffix):
    model = AnsiTerminalTranscript()
    model.feed("before")
    assert model.append_complete_log("normal\r\n" * 600 + suffix) is None
    assert model.text() == "before"
    assert not model.alternate_screen_active
    model.primary_reflow = True
    assert model.append_complete_log("wrapped\r\n" * 600) is None
    assert model.text() == "before"
