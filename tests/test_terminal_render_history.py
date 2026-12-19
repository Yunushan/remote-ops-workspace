"""Check incremental normal-screen rendering against fresh cell projections."""

from __future__ import annotations

import pytest

from remote_ops_workspace.terminal_emulation import AnsiTerminalTranscript


class FreshProjection(AnsiTerminalTranscript):
    """Keep the existing physical-row rules, recomputing the plain scrollback."""

    def _cached_render_rows(self):
        if self.primary_reflow:
            return super()._cached_render_rows()
        return tuple(self._render_rows())


@pytest.mark.parametrize(
    "settings",
    [{}, {"primary_reflow": True}, {"reflow_on_cursor_address": True}],
)
def test_every_render_boundary_matches_fresh_projection(settings):
    actual = AnsiTerminalTranscript(max_scrollback_lines=6, **settings)
    expected = FreshProjection(max_scrollback_lines=6, **settings)
    actual_dirs, expected_dirs = [], []
    for chunk in (
        "first\x1b7\r\n",
        "界e\u0301\x1b[34mredraw\x1b[0m\r\nthird\r\n",
        "\x1b8!\x1b[K",
        "\x1b[3;1Hprogress 75%",
        "\r\x1b[1mprogress 99%\x1b[0m\r",
        "\nnext\trow\r\n\x1b[",
        "2A\x1b[3G\x1b[32mOK\x1b[0m\x1b[6n",
        "\x1b[1J",
        "\x1b[Jagain\r\n",
        "\x1b]7;file:///tmp/test\x1b",
        "\\\x1b[?1049h\x1b[?2004h\x1b[2;3Heditor",
        "\x1b[?1049lrestored\r\n",
        "1234567890" * 12 + "界\r\nnext\r\n",
        "\x1b[3Jtail\r\n",
        "row\r\n" * 19,
        "\x1b[2Jrestart\r\n",
        "\x1bcreset\r\n",
        "X\r\nY\r\nZ\r\n",
        "\x1b[2A\r!\x1b[2K\r\n",
    ):
        assert actual.feed(chunk, directory_report=actual_dirs.append) == expected.feed(
            chunk, directory_report=expected_dirs.append
        )
        assert actual.screen_text() == expected.screen_text()
        assert actual.styled_fragments(screen=True) == expected.styled_fragments(screen=True)
        assert actual.cursor_display_position() == expected.cursor_display_position()
        assert actual.take_pending_responses() == expected.take_pending_responses()
        assert actual.transcript_start_row() == expected.transcript_start_row()
        assert actual_dirs == expected_dirs
        if "editor" in chunk or "界\r" in chunk:
            for model in (actual, expected):
                model.set_screen_size(26, 7)
            assert actual.screen_text() == expected.screen_text()
    assert actual.feed_literal("notice\r\n") == expected.feed_literal("notice\r\n")
    assert actual.end_of_stream() == expected.end_of_stream()


def test_normal_eviction_retains_text_and_style_at_the_default_limit():
    model = AnsiTerminalTranscript()
    model.feed("old\r\n" * 9999 + "\x1b[31m界e\u0301\x1b[0m\r\nnew")
    assert model.transcript_start_row() == 0
    model.feed(" tail\r\n")
    assert model.transcript_start_row() == 1
    assert model.text() == "old\n" * 9998 + "界e\u0301\nnew tail\n"
    assert model._cached_render_rows() == tuple(model._render_rows())
    model.feed("replacement\r\n" * 10001)
    assert model.text() == "replacement\n" * 10000
    model.reset()
    assert model.feed("fresh") == "fresh"


def test_small_packets_keep_deep_history_compact_and_match_streaming(monkeypatch):
    actual = AnsiTerminalTranscript(max_scrollback_lines=64)
    streamed = FreshProjection(max_scrollback_lines=64)
    monkeypatch.setattr(FreshProjection, "_append_log_rows", lambda *_: 0)
    seed = "old\r\n" * 63 + "\x1b[31m界e\u0301\r\nlast"
    for model in (actual, streamed):
        model.feed(seed)

    for packet in (
        "!",
        " part\r\n\x1b[mnext\n\n",
        "\x1b[32mgreen\r\n" * 3 + "mor",
        "e",
        " tail\r\n\x1b[31mred\x1b[m plain\x1b[32m",
        " next",
        "\n" * 70,
    ):
        expected = streamed.feed(packet)
        # Recompute even when the whole packet was one printable run.
        streamed._text_cache = None
        assert actual.feed(packet) == streamed.text() == expected
        assert actual.transcript_start_row() == streamed.transcript_start_row()
        assert actual.cursor_display_position() == streamed.cursor_display_position()
        for start in (0, len(expected) - 22, len(expected) - 1):
            assert actual.styled_fragments(start, start + 21) == streamed.styled_fragments(start, start + 21)
        assert actual._render_rows_cache is None
    assert actual.styled_fragments() == streamed.styled_fragments()


@pytest.mark.parametrize("tail", ["\rX", "\x1b[6n", "\x1b[", "\x1b[?1049h", "\t", "界", "e\u0301"])
def test_short_log_falls_back_to_streaming_for_non_plain_tail(tail):
    actual = AnsiTerminalTranscript(max_scrollback_lines=40)
    streamed = AnsiTerminalTranscript(max_scrollback_lines=40)
    for model in (actual, streamed):
        model.feed("row\n" * 40)
    for chunk in ("one\r\n\x1b[32mtwo\n" + tail, "31mX\x1b[?1049l", "\x1b[2A\r!\x1b[6n"):
        actual.feed(chunk)
        for char in chunk:
            streamed.feed(char)
        assert actual.screen_text() == streamed.screen_text()
        assert actual.styled_fragments(screen=True) == streamed.styled_fragments(screen=True)
        assert actual.cursor_display_position() == streamed.cursor_display_position()
        assert actual.take_pending_responses() == streamed.take_pending_responses()


def test_only_completed_unchanged_rows_are_reused(monkeypatch):
    from remote_ops_workspace import terminal_emulation

    calls = []
    project = terminal_emulation._display_cells

    def record(cells, styles):
        calls.append("".join(cells))
        return project(cells, styles)

    monkeypatch.setattr(terminal_emulation, "_display_cells", record)
    model = AnsiTerminalTranscript(max_scrollback_lines=2)
    model.feed("one\r\ntwo\r\nlive")
    calls.clear()
    assert model.feed("\x1b[32m!\x1b[0m") == "one\ntwo\nlive!"
    assert calls == ["live!"]
    calls.clear()
    assert model.feed("\r\ntail") == "two\nlive!\ntail"
    assert calls == ["live!", "tail"]
    assert len(model._completed_render_rows) == 2
    model.reset()
    assert model._completed_render_rows == []


def test_split_cursor_restore_and_erase_invalidate_completed_rows():
    model = AnsiTerminalTranscript()
    model.feed("\x1b7one\r\ntwo\r\nthree")
    model.feed("\x1b")
    assert model.feed("8\x1b[31mX") == "Xne\ntwo\nthree"
    assert model.styled_fragments()[0].style.foreground == "#cd3131"
    assert model.feed("\x1b[E\x1b[1J") == "\n wo\nthree"
    assert model._cached_render_rows() == tuple(model._render_rows())


@pytest.mark.parametrize("reflow", [False, True])
def test_suffix_styles_and_partial_ranges_match_the_complete_index(reflow):
    model = AnsiTerminalTranscript(primary_reflow=reflow)
    indexed = AnsiTerminalTranscript(primary_reflow=reflow)
    for engine in (model, indexed):
        engine.set_screen_size(20, 20)
        engine.feed(
            "prefix\r\n" * 4
            + "\x1b[34m界 e\u0301 "
            + "wrap" * 10
            + "\x1b[0m\r\n\r\n\x1b[31m尾😀\x1b[0m\r\n"
        )
    indexed._cached_render_row_offsets()
    end = len(model.text())
    for start in range(end // 2 + 1, end):
        for stop in (start + 1, start + 3, end):
            assert model.styled_fragments(start, stop) == indexed.styled_fragments(start, stop)
    assert model._render_row_offsets_cache is None
    assert model.styled_fragments(0) == indexed.styled_fragments(0)
    assert model._render_row_offsets_cache == indexed._render_row_offsets_cache
