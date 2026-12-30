"""Parse xterm keystrokes — arrows, home/end, history."""

from __future__ import annotations

import re


class TerminalLineEditor:
    """Line editor with cursor position and command history."""

    def __init__(self, history_size: int = 100):
        self.buffer = ""
        self.cursor = 0
        self.history: list[str] = []
        self.history_idx = -1
        self.history_size = history_size
        self._esc_buf = ""
        self.second_tab = False       # the previous key was also Tab (bash lists candidates on the second Tab)
        self._kill = ""               # kill ring (Ctrl-K / Ctrl-U / Ctrl-W, yanked with Ctrl-Y)
        self.search: dict | None = None   # Ctrl-R reverse-i-search state

    def reset(self) -> None:
        self.buffer = ""
        self.cursor = 0
        self.history_idx = -1

    def submit(self) -> str:
        line = self.buffer
        if line.strip():
            if not self.history or self.history[-1] != line:
                self.history.append(line)
                if len(self.history) > self.history_size:
                    self.history.pop(0)
        self.reset()
        return line

    def process(self, data: str) -> list[tuple[str, str]]:
        """Return list of (action, payload) where action is emit|submit|noop."""
        events: list[tuple[str, str]] = []
        i = 0
        while i < len(data):
            ch = data[i]
            if self.search is not None and not self._esc_buf:
                handled = self._search_key(ch, events)
                if handled:
                    i += 1
                    continue
            if ch != "\t":
                self.second_tab = False
            if self._esc_buf:
                if ch == "\x1b":               # Esc again: start over
                    self._esc_buf = ch
                    i += 1
                    continue
                if (ch < " " or ch == "\x7f") and not (self._esc_buf == "\x1b" and ch in "\x7f\b"):
                    self._esc_buf = ""          # a control key ends an unfinished sequence and still counts
                else:
                    self._esc_buf += ch
                    if self._try_escape(events):
                        self._esc_buf = ""
                    elif len(self._esc_buf) > 16:
                        self._esc_buf = ""
                    i += 1
                    continue
            if ch == "\x1b":
                self._esc_buf = ch
                i += 1
                continue
            if ch in ("\r", "\n"):
                events.append(("submit", self.buffer))
                i += 1
                continue
            if ch == "\x7f" or ch == "\b":
                events.extend(self._backspace())
                i += 1
                continue
            if ch == "\x03":  # Ctrl+C
                events.append(("interrupt", ""))
                i += 1
                continue
            if ch == "\x15":  # Ctrl+U
                events.extend(self._clear_line())
                i += 1
                continue
            if ch == "\x0c":  # Ctrl+L
                events.append(("clear_screen", ""))
                i += 1
                continue
            if ch == "\t":
                events.append(("tab", ("1" if self.second_tab else "0") + self.buffer))
                self.second_tab = True
                i += 1
                continue
            if ch == "\x01":  # Ctrl+A
                events.extend(self._home())
                i += 1
                continue
            if ch == "\x05":  # Ctrl+E
                events.extend(self._end())
                i += 1
                continue
            if ch == "\x02":  # Ctrl+B
                events.extend(self._move_left())
                i += 1
                continue
            if ch == "\x06":  # Ctrl+F
                events.extend(self._move_right())
                i += 1
                continue
            if ch == "\x0b":  # Ctrl+K: kill to end of line
                self._kill = self.buffer[self.cursor:]
                self.buffer = self.buffer[: self.cursor]
                events.append(("redraw_line", self.buffer))
                i += 1
                continue
            if ch == "\x17":  # Ctrl+W: kill the word before the cursor
                head = self.buffer[: self.cursor]
                stripped = head.rstrip()
                cut = stripped.rfind(" ") + 1 if " " in stripped else 0
                self._kill = head[cut:]
                self.buffer = head[:cut] + self.buffer[self.cursor:]
                self.cursor = cut
                events.append(("redraw_line", self.buffer))
                i += 1
                continue
            if ch == "\x19":  # Ctrl+Y: yank
                if self._kill:
                    self.buffer = self.buffer[: self.cursor] + self._kill + self.buffer[self.cursor:]
                    self.cursor += len(self._kill)
                    events.append(("redraw_line", self.buffer))
                i += 1
                continue
            if ch == "\x04":  # Ctrl+D: EOF on an empty line, else delete the character under the cursor
                if not self.buffer:
                    events.append(("eof", ""))
                elif self.cursor < len(self.buffer):
                    self.buffer = self.buffer[: self.cursor] + self.buffer[self.cursor + 1:]
                    events.append(("redraw_line", self.buffer))
                i += 1
                continue
            if ch == "\x1a":  # Ctrl+Z
                events.append(("suspend", ""))
                i += 1
                continue
            if ch == "\x12":  # Ctrl+R
                self.search = {"query": "", "idx": len(self.history), "saved": self.buffer, "match": None}
                events.append(("search", self._search_display()))
                i += 1
                continue
            if ch >= " " or ch == "\n":
                events.extend(self._insert(ch))
            i += 1
        # A sequence arrives in one piece, so an Esc left over on its own was the Esc key: it must not eat the next key.
        if self._esc_buf == "\x1b" and data.endswith("\x1b"):
            self._esc_buf = ""
        return events

    def _try_escape(self, events: list[tuple[str, str]]) -> bool:
        """Act on the escape sequence read so far; False while it is still incomplete."""
        seq = self._esc_buf
        intro = seq[1]
        if intro == "[":
            if len(seq) == 2 or not "\x40" <= seq[-1] <= "\x7e":
                return False
            self._csi(seq[2:-1], seq[-1], events)
        elif intro == "O":
            if len(seq) == 2:
                return False
            self._csi("", seq[2], events)
        else:
            self._alt(intro, events)
        return True

    def _csi(self, params: str, final: str, events: list[tuple[str, str]]) -> None:
        """Arrows, Home, End and Delete act; every other key (PageUp, Insert, F-keys, Shift+arrows) is ignored."""
        fields = params.split(";")
        modifier = fields[1] if len(fields) > 1 else ""
        word = modifier in ("3", "5")   # Alt or Ctrl
        if final in "ABCD" and modifier:
            if word and final == "D":
                events.extend(self._word_left())
            elif word and final == "C":
                events.extend(self._word_right())
        elif final == "A":
            events.extend(self._history_up())
        elif final == "B":
            events.extend(self._history_down())
        elif final == "C":
            events.extend(self._move_right())
        elif final == "D":
            events.extend(self._move_left())
        elif final == "H" or (final == "~" and fields[0] in ("1", "7")):
            events.extend(self._home())
        elif final == "F" or (final == "~" and fields[0] in ("4", "8")):
            events.extend(self._end())
        elif final == "~" and fields[0] == "3" and self.cursor < len(self.buffer):
            self.buffer = self.buffer[: self.cursor] + self.buffer[self.cursor + 1:]
            events.append(("redraw_line", self.buffer))

    def _alt(self, key: str, events: list[tuple[str, str]]) -> None:
        if key == "b":
            events.extend(self._word_left())
        elif key == "f":
            events.extend(self._word_right())
        elif key == "d":
            end = self._word_end(self.cursor)
            self._kill = self.buffer[self.cursor:end]
            self.buffer = self.buffer[: self.cursor] + self.buffer[end:]
            events.append(("redraw_line", self.buffer))
        elif key in "\x7f\b":
            start = self._word_start(self.cursor)
            self._kill = self.buffer[start:self.cursor]
            self.buffer = self.buffer[:start] + self.buffer[self.cursor:]
            self.cursor = start
            events.append(("redraw_line", self.buffer))
        elif key == "." and self.history:
            words = self.history[-1].split()
            if words:
                self.buffer = self.buffer[: self.cursor] + words[-1] + self.buffer[self.cursor:]
                self.cursor += len(words[-1])
                events.append(("redraw_line", self.buffer))

    def _word_start(self, j: int) -> int:
        while j > 0 and self.buffer[j - 1] == " ":
            j -= 1
        while j > 0 and self.buffer[j - 1] != " ":
            j -= 1
        return j

    def _word_end(self, j: int) -> int:
        while j < len(self.buffer) and self.buffer[j] == " ":
            j += 1
        while j < len(self.buffer) and self.buffer[j] != " ":
            j += 1
        return j

    def _word_left(self) -> list[tuple[str, str]]:
        self.cursor = self._word_start(self.cursor)
        return [("redraw_line", self.buffer)]

    def _word_right(self) -> list[tuple[str, str]]:
        self.cursor = self._word_end(self.cursor)
        return [("redraw_line", self.buffer)]

    def _insert(self, ch: str) -> list[tuple[str, str]]:
        if self.cursor >= len(self.buffer):
            self.buffer += ch
            self.cursor += 1
            return [("emit", ch)]
        self.buffer = self.buffer[: self.cursor] + ch + self.buffer[self.cursor :]
        self.cursor += 1
        return [("redraw_line", self.buffer)]

    def _backspace(self) -> list[tuple[str, str]]:
        if self.cursor <= 0:
            return []
        self.buffer = self.buffer[: self.cursor - 1] + self.buffer[self.cursor :]
        self.cursor -= 1
        return [("redraw_line", self.buffer)]

    def _move_left(self) -> list[tuple[str, str]]:
        if self.cursor > 0:
            self.cursor -= 1
            return [("cursor_left", "")]
        return []

    def _move_right(self) -> list[tuple[str, str]]:
        if self.cursor < len(self.buffer):
            self.cursor += 1
            return [("cursor_right", "")]
        return []

    def _home(self) -> list[tuple[str, str]]:
        self.cursor = 0
        return [("redraw_line", self.buffer)]

    def _end(self) -> list[tuple[str, str]]:
        self.cursor = len(self.buffer)
        return [("redraw_line", self.buffer)]

    def _clear_line(self) -> list[tuple[str, str]]:
        self.buffer = ""
        self.cursor = 0
        return [("redraw_line", "")]

    def _history_up(self) -> list[tuple[str, str]]:
        if not self.history:
            return []
        if self.history_idx < 0:
            self.history_idx = len(self.history) - 1
        elif self.history_idx > 0:
            self.history_idx -= 1
        self.buffer = self.history[self.history_idx]
        self.cursor = len(self.buffer)
        return [("redraw_line", self.buffer)]

    def _history_down(self) -> list[tuple[str, str]]:
        if not self.history or self.history_idx < 0:
            return []
        if self.history_idx < len(self.history) - 1:
            self.history_idx += 1
            self.buffer = self.history[self.history_idx]
        else:
            self.history_idx = -1
            self.buffer = ""
        self.cursor = len(self.buffer)
        return [("redraw_line", self.buffer)]


    # ------------------------------------------------------------------ Ctrl-R reverse-i-search
    def _search_display(self) -> str:
        sr = self.search or {}
        q = sr.get("query", "")
        m = sr.get("match")
        if m is None and q:
            return f"(failed reverse-i-search)`{q}': {sr.get('saved', '')}"
        return f"(reverse-i-search)`{q}': {m or ''}"

    def _search_find(self, start: int) -> None:
        sr = self.search
        q = sr["query"]
        if not q:
            sr["match"], sr["idx"] = None, len(self.history)
            return
        for k in range(min(start, len(self.history) - 1), -1, -1):
            if q in self.history[k]:
                sr["match"], sr["idx"] = self.history[k], k
                return
        sr["match"] = None

    def _search_key(self, ch: str, events: list) -> bool:
        """Handle one key while searching; return False to let the normal handler see it after leaving search mode."""
        sr = self.search
        if ch in ("\r", "\n"):
            self.buffer = sr["match"] if sr["match"] is not None else sr["saved"]
            self.cursor = len(self.buffer)
            self.search = None
            events.append(("redraw_line", self.buffer))
            events.append(("submit", self.buffer))
            return True
        if ch in ("\x07", "\x03"):  # Ctrl-G / Ctrl-C cancel
            self.buffer, self.cursor = sr["saved"], len(sr["saved"])
            self.search = None
            events.append(("redraw_line", self.buffer))
            return True
        if ch == "\x1b":  # Esc / an arrow key: accept the match for editing, keep reading the escape sequence
            self.buffer = sr["match"] if sr["match"] is not None else sr["saved"]
            self.cursor = len(self.buffer)
            self.search = None
            events.append(("redraw_line", self.buffer))
            self._esc_buf = "\x1b"
            return True
        if ch == "\x12":  # Ctrl-R again: next older match
            self._search_find(sr["idx"] - 1)
            events.append(("search", self._search_display()))
            return True
        if ch in ("\x7f", "\b"):
            sr["query"] = sr["query"][:-1]
            self._search_find(len(self.history) - 1)
            events.append(("search", self._search_display()))
            return True
        if ch.isprintable():
            sr["query"] += ch
            self._search_find(min(sr["idx"], len(self.history) - 1) if sr["match"] is not None else len(self.history) - 1)
            events.append(("search", self._search_display()))
            return True
        # any other control key: leave search with the match in the buffer, then handle the key normally
        self.buffer = sr["match"] if sr["match"] is not None else sr["saved"]
        self.cursor = len(self.buffer)
        self.search = None
        events.append(("redraw_line", self.buffer))
        return False
