"""usage: knj [LIBRARY_DIR]  (default ./books)"""

import json
import sys
from bisect import bisect_left, bisect_right
from collections.abc import Callable
from pathlib import Path

from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widget import Widget
from textual.widgets import Input, OptionList, Static
from textual.widgets.option_list import Option

from knj import book, lookup, timing, translation
from knj.doc import Doc
from knj.player import Player
from knj.translation import Translation

VOICE = "bold black on yellow"
CURSOR = "black on cyan"
SELECTED = "on #1f4b7a"
SCROLLOFF = 3
# aligned starts sit a few tens of ms after the acoustic onset; without this a seek clips the word
PREROLL = 0.06
HINTS = ": all commands · space play · enter play from cursor · s sentence · K word · tab translation · q back"

Command = tuple[str, str, Callable[[], object]]


def clock(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"


class Palette(ModalScreen):
    """Every command with its key. Typing narrows the list, enter runs the one picked."""

    DEFAULT_CSS = """
    Palette { align: center top; }
    Palette Vertical {
        width: 64; height: auto; margin-top: 2; border: round $accent; background: $surface;
        border-subtitle-color: $text-muted;
    }
    Palette Input, Palette Input:focus { border: none; height: 1; padding: 0 1; background: $surface; }
    Palette OptionList { border: none; height: auto; padding: 0 1; background: $surface; }
    """

    def __init__(self, commands: list[Command]):
        super().__init__()
        self.commands = commands

    def compose(self) -> ComposeResult:
        with Vertical() as box:
            box.border_subtitle = "↑↓ ctrl+n ctrl+p move · enter run · escape close"
            yield Input(placeholder="command or key")
            yield OptionList()

    def on_mount(self) -> None:
        self.query_one(OptionList).can_focus = False
        self.narrow("")

    def on_resize(self) -> None:
        # what the screen has left under the margin, the frame and the input
        self.query_one(OptionList).styles.max_height = max(self.size.height - 6, 1)

    def narrow(self, query: str) -> None:
        words = query.lower().split()
        self.shown = [c for c in self.commands if all(w in f"{c[0]} {c[1]}".lower() for w in words)]
        options = self.query_one(OptionList)
        options.clear_options()
        options.add_options([Text.assemble((f"{key:<8}", "bold"), name) for key, name, _ in self.shown])
        options.highlighted = 0 if self.shown else None

    def on_input_changed(self, event: Input.Changed) -> None:
        self.narrow(event.value)

    def on_input_submitted(self) -> None:
        picked = self.query_one(OptionList).highlighted
        self.dismiss(None if picked is None else self.shown[picked][2])

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(self.shown[event.option_index][2])

    def on_key(self, event: events.Key) -> None:
        options = self.query_one(OptionList)
        match event.key:
            case "escape":
                self.dismiss(None)
            case "down" | "ctrl+n":
                options.action_cursor_down()
            case "up" | "ctrl+p":
                options.action_cursor_up()
            case _:
                return
        event.stop()


class Sidebar(Widget):
    """The translation as a running text next to the book, kept level with the word being read."""

    DEFAULT_CSS = "Sidebar { width: 1fr; height: 1fr; display: none; padding: 0 2; border-left: solid $panel; }"

    def __init__(self):
        super().__init__()
        self.word = self.row = 0

    def load(self, doc: Doc, edition: Translation | None, mt: Translation | None) -> None:
        # the published translation where it has the paragraph, the machine one (in italics) where it does not
        ranges = [(*r, False) for r in zip(edition.starts, edition.ends, edition.texts)] if edition else []
        for a, z, text in zip(mt.starts, mt.ends, mt.texts) if mt else ():
            if not (edition and edition.over(a, z)):
                ranges.append((a, z, text, edition is not None))
        self.ranges = sorted(ranges)
        self.starts = [a for a, *_ in self.ranges]
        self.source = edition.name if edition else mt.name if mt else "no translation"
        parts, self.spans, size = [], [], 0
        for i, (a, _, text, _) in enumerate(self.ranges):
            # sentences of one paragraph run on, as they do in the book
            same = i and bisect_right(doc.paragraphs, a) == bisect_right(doc.paragraphs, self.starts[i - 1])
            joint = " " if same else "\n" if i else ""
            self.spans.append((size + len(joint), size + len(joint) + len(text)))
            parts += [joint, text]
            size = self.spans[-1][1]
        self.span_starts = [start for start, _ in self.spans]
        self.flow = Doc("".join(parts))
        self.on_resize()

    def on_resize(self) -> None:
        self.lines = self.flow.layout(max(self.size.width, 10))
        self.line_starts = [a for a, _ in self.lines]
        self.refresh()

    def track(self, word: int, row: int) -> None:
        if (word, row) == (self.word, self.row):
            return
        self.word, self.row = word, row
        self.refresh()

    def render(self) -> Text:
        if not self.ranges:
            return Text(
                "No translation for this chapter yet.\nMake one with: python -m knj.build BOOK_DIR", style="dim"
            )
        current = max(bisect_right(self.starts, self.word) - 1, 0)
        a, z, _, _ = self.ranges[current]
        start, end = self.spans[current]
        inside = a <= self.word < z
        # as far into the translation as the word is into its stretch of the book, on the row the word is on
        share = (self.word - a) / (z - a) if inside else self.word >= z
        level = bisect_right(self.line_starts, start + share * (end - start - 1)) - 1
        rows = []
        for n in range(level - self.row, level - self.row + self.size.height):
            if not 0 <= n < len(self.lines):
                rows.append(Text())
                continue
            line_start, line_end = self.lines[n]
            row = Text(self.flow.text[line_start:line_end])
            for i in range(max(bisect_right(self.span_starts, line_start) - 1, 0), len(self.spans)):
                lo, hi = self.spans[i]
                if lo >= line_end:
                    break
                style = ("" if inside and i == current else "dim ") + ("italic" if self.ranges[i][3] else "")
                row.stylize(style.strip(), max(lo, line_start) - line_start, min(hi, line_end) - line_start)
            rows.append(row)
        return Text("\n", no_wrap=True).join(rows)


class Popup(VerticalScroll, can_focus=False):
    """What was looked up, over the half of the screen the looked-up words are not in."""

    DEFAULT_CSS = """
    Popup {
        layer: popup; dock: bottom; height: auto; max-height: 50%; margin-bottom: 1; padding: 0 1;
        border: round $accent; background: $surface; display: none;
    }
    Popup.top { dock: top; margin-bottom: 0; }
    """
    BORDER_SUBTITLE = "j k scroll · any other key closes"

    def compose(self) -> ComposeResult:
        yield Static()

    def show(self, sections: list[tuple[str, str, str]]) -> None:
        parts = [Text.assemble((label and label + "\n", "dim"), (text, style)) for label, text, style in sections]
        self.query_one(Static).update(Text("\n\n").join(parts))
        self.display = True
        self.scroll_home(animate=False)


class Reader(Widget, can_focus=True):
    DEFAULT_CSS = "Reader { width: 1fr; height: 1fr; }"

    def __init__(self, book: book.Book):
        super().__init__()
        self.book = book
        self.sidebar = Sidebar()
        self.popup = Popup()
        self.player = None
        self.pending = ""
        self.keymap = {key: run for key, _, run in self.commands()}
        self.status = ""
        self.ticket = 0
        self.mark = json.loads(book.bookmark.read_text()) if book.bookmark.exists() else {"chapter": 0, "word": 0}
        self.open(min(self.mark["chapter"], len(book.chapters) - 1), word=self.mark["word"])

    def open(self, index: int, play: bool = False, word: int = 0) -> None:
        if not 0 <= index < len(self.book.chapters):
            return
        if self.player:
            self.player.close()
        chapter = self.book.chapters[index]
        self.index = index
        self.doc = Doc.load(chapter.text)
        self.player = Player(chapter.audio)
        self.timing = timing.load(chapter.timing, self.doc)
        self.mt = translation.load(chapter.mt, self.doc)
        self.edition = translation.load(chapter.edition, self.doc)
        self.sidebar.load(self.doc, self.edition, self.mt)
        self.anchor = None
        self.close_popup()
        self.voice = self.floor = self.cursor = min(word, len(self.doc.words) - 1)
        self.top = self.col = 0
        self.follow = True
        if word:
            self.player.seek(self.timing.starts[self.voice] - PREROLL)
        self.on_resize()
        if play:
            self.player.play()

    def save(self) -> None:
        mark = {"chapter": self.index, "word": self.voice}
        if mark == self.mark:
            return
        self.mark = mark
        self.book.bookmark.write_text(json.dumps(mark))

    # layout

    def on_resize(self) -> None:
        self.width = max(min(self.size.width - 4, 80), 10)
        self.lines = self.doc.layout(self.width)
        self.line_starts = [a for a, _ in self.lines]
        self.reveal()
        self.refresh()

    def line_of(self, word: int) -> int:
        return bisect_right(self.line_starts, self.doc.starts[word]) - 1

    def words_on(self, line: int) -> range:
        a, b = self.lines[line]
        return range(bisect_left(self.doc.starts, a), bisect_left(self.doc.starts, b))

    def word_near(self, line: int, direction: int) -> int:
        while 0 <= line < len(self.lines) and not self.words_on(line):
            line += direction
        if not 0 <= line < len(self.lines):
            return self.cursor
        words = self.words_on(line)
        a = self.lines[line][0]
        return max((w for w in words if self.doc.starts[w] - a <= self.col), default=words[0])

    def reveal(self) -> None:
        height = self.size.height
        if self.follow:
            self.top = max(self.line_of(self.voice) - height // 3, 0)
            return
        line = self.line_of(self.cursor)
        margin = min(SCROLLOFF, (height - 1) // 2)
        self.top = max(min(max(self.top, line - height + 1 + margin), line - margin), 0)

    def render(self) -> Text:
        pad = " " * ((self.size.width - self.width) // 2)
        first, last = self.selected()
        lo, hi = (self.doc.starts[first], self.doc.words[last - 1][1]) if last else (0, 0)
        rows = []
        for a, b in self.lines[self.top : self.top + self.size.height]:
            row = Text(pad + self.doc.text[a:b])
            if lo < b and hi > a:
                row.stylize(SELECTED, len(pad) + max(lo, a) - a, len(pad) + min(hi, b) - a)
            for word, style in ((self.cursor, CURSOR), (self.voice, VOICE)):
                start, end = self.doc.words[word]
                if a <= start < b:
                    row.stylize(style, len(pad) + start - a, len(pad) + end - a)
            rows.append(row)
        return Text("\n", no_wrap=True).join(rows)

    # cursor

    def move(self, word: int, keep_col: bool = False) -> None:
        self.cursor = min(max(word, 0), len(self.doc.words) - 1)
        self.follow = False
        if not keep_col:
            self.col = self.doc.starts[self.cursor] - self.lines[self.line_of(self.cursor)][0]
        self.reveal()
        self.refresh()

    def move_lines(self, delta: int, scroll: bool = False) -> None:
        last = len(self.lines) - 1
        if scroll:
            self.top = min(max(self.top + delta, 0), last)
        line = min(max(self.line_of(self.cursor) + delta, 0), last)
        self.move(self.word_near(line, 1 if delta > 0 else -1), keep_col=True)

    def scroll_view(self, delta: int) -> None:
        height = self.size.height
        margin = min(SCROLLOFF, (height - 1) // 2)
        self.top = min(max(self.top + delta, 0), len(self.lines) - 1)
        line = self.line_of(self.cursor)
        clamped = min(max(line, self.top + margin), self.top + height - 1 - margin)
        word = self.cursor if clamped == line else self.word_near(clamped, 1 if delta > 0 else -1)
        top = self.top
        self.move(word, keep_col=True)
        self.top = top

    def on_mouse_scroll_down(self) -> None:
        self.scroll_view(3)

    def on_mouse_scroll_up(self) -> None:
        self.scroll_view(-3)

    @staticmethod
    def next_mark(marks: list[int], word: int) -> int:
        i = bisect_right(marks, word)
        return marks[i] if i < len(marks) else word

    @staticmethod
    def prev_mark(marks: list[int], word: int) -> int:
        return marks[max(bisect_left(marks, word) - 1, 0)]

    # translation

    def selected(self) -> tuple[int, int]:
        """The words to show as picked: the ones being looked up, or the ones visual mode has so far. May be none."""
        if self.marked:
            return self.marked
        if self.anchor is None:
            return 0, 0
        return min(self.anchor, self.cursor), max(self.anchor, self.cursor) + 1

    def machine(self, text: str) -> tuple[str, str, str]:
        try:
            return "machine translation", self.app.helper.translate([text], self.book.lang, self.book.target)[0], ""
        except lookup.Error as error:
            return "machine translation", str(error), "red"

    def translate(self, a: int, z: int) -> None:
        doc, mt, edition = self.doc, self.mt, self.edition

        def sections() -> list[tuple[str, str, str]]:
            ready = mt and mt.exact(a, z)
            out = [(mt.name, ready, "")] if ready else [self.machine(doc.text[doc.cut(a) : doc.cut(z)].strip())]
            # the published translation is only matched down to the paragraph
            around = [edition.texts[i] for i in edition.over(a, z)] if edition else []
            return out + [(edition.name, "\n".join(around), "")] if around else out

        self.look_up(a, z, sections)

    def define(self, word: int) -> None:
        text = self.doc.word(word)

        def sections() -> list[tuple[str, str, str]]:
            found = self.app.helper.define(text, self.book.lang, self.book.target)
            entries = [found["translation"], found["definition"]]
            entries = [(e["dictionary"], e["text"].strip(), "") for e in entries if e]
            # out of context the translator often picks the wrong sense, so only when no dictionary translates it
            if not found["translation"]:
                entries.insert(0, self.machine(text))
            if not found["definition"]:
                entries.append(
                    ("dictionary", "No entry. Dictionaries are downloaded in Dictionary.app > Settings.", "dim")
                )
            return entries

        self.look_up(word, word + 1, sections)

    def look_up(self, a: int, z: int, sections) -> None:
        """Shows what sections() returns for words a..z. It may take a while, so it runs off the UI thread."""
        self.ticket += 1
        ticket = self.ticket
        self.marked = (a, z)
        self.popup.set_class(self.line_of(a) - self.top >= self.size.height // 2, "top")
        self.popup.show([("", "…", "dim")])
        self.refresh()

        def work() -> None:
            try:
                found = sections()
            except lookup.Error as error:
                found = [("", str(error), "red")]
            self.app.call_from_thread(self.answer, ticket, found)

        self.run_worker(work, thread=True)

    def answer(self, ticket: int, sections: list[tuple[str, str, str]]) -> None:
        # an answer to an earlier question is of no use
        if ticket == self.ticket:
            self.popup.show(sections)

    def close_popup(self) -> None:
        self.ticket += 1
        self.marked = None
        self.popup.display = False
        self.refresh()

    # voice

    def voice_to(self, word: int, play: bool = False) -> None:
        self.player.seek(self.timing.starts[word] - PREROLL)
        self.voice = self.floor = self.cursor = word
        self.follow = True
        if play:
            self.player.play()
        self.reveal()
        self.refresh()

    def skip(self, marks: list[int], direction: int) -> None:
        if direction > 0:
            target = self.next_mark(marks, self.voice)
            if target != self.voice:
                self.voice_to(target)
            return
        # like a track-back button: restart the current unit, or the previous one when within 1s of its start
        earlier = self.timing.word_at(self.player.pos - 1.0)
        self.voice_to(marks[max(bisect_right(marks, earlier) - 1, 0)])

    def toggle(self) -> None:
        if self.player.playing:
            self.player.pause()
            return
        self.follow = True
        self.cursor = self.voice
        self.reveal()
        self.refresh()
        self.player.play()

    def tick(self) -> None:
        if self.player.ended and not self.player.playing and self.index + 1 < len(self.book.chapters):
            self.open(self.index + 1, play=True)
        voice = max(self.timing.word_at(self.player.pos), self.floor)
        if voice != self.voice:
            self.voice = voice
            if self.follow:
                self.cursor = voice
                self.reveal()
            self.refresh()
        self.sidebar.track(self.cursor, self.line_of(self.cursor) - self.top)
        state = "▶" if self.player.playing else "⏸"
        status = (
            f" {state} {self.book.title} {self.index + 1}/{len(self.book.chapters)}"
            f" · {clock(self.player.pos)} / {clock(self.player.duration)}"
            f"{' · VISUAL' if self.anchor is not None else ''}"
            f"{' · ' + self.sidebar.source if self.sidebar.display else ''}   {HINTS}"
        )
        if status != self.status:
            self.status = status
            self.screen.query_one(".status", Static).update(status)

    # keys

    def commands(self) -> list[Command]:
        """Every key the reader takes, in the order the palette lists them. Nothing is bound anywhere else."""
        return [
            ("space", "play / pause", self.toggle),
            ("enter", "play from the cursor", lambda: self.voice_to(self.cursor, play=True)),
            ("←", "audio: start of the sentence, or the one before", lambda: self.skip(self.doc.sentences, -1)),
            ("→", "audio: next sentence", lambda: self.skip(self.doc.sentences, 1)),
            ("↑", "audio: start of the paragraph, or the one before", lambda: self.skip(self.doc.paragraphs, -1)),
            ("↓", "audio: next paragraph", lambda: self.skip(self.doc.paragraphs, 1)),
            ("]]", "next chapter", lambda: self.open(self.index + 1, play=self.player.playing)),
            ("[[", "previous chapter", lambda: self.open(self.index - 1, play=self.player.playing)),
            ("s", "translate the sentence, or the selection", self.translate_here),
            ("K", "look up the word", lambda: self.define(self.cursor)),
            ("tab", "translation sidebar", self.toggle_sidebar),
            ("v", "select text", self.select),
            ("escape", "selection off, or cursor back to the audio", self.escape),
            ("h", "cursor: left", lambda: self.move(max(self.cursor - 1, self.on_line()[0]))),
            ("l", "cursor: right", lambda: self.move(min(self.cursor + 1, self.on_line()[-1]))),
            ("j", "cursor: down", lambda: self.move_lines(1)),
            ("k", "cursor: up", lambda: self.move_lines(-1)),
            ("w", "cursor: next word", lambda: self.move(self.cursor + 1)),
            ("b", "cursor: previous word", lambda: self.move(self.cursor - 1)),
            ("0", "cursor: start of the line", lambda: self.move(self.on_line()[0])),
            ("$", "cursor: end of the line", lambda: self.move(self.on_line()[-1])),
            (")", "cursor: next sentence", lambda: self.move(self.next_mark(self.doc.sentences, self.cursor))),
            ("(", "cursor: previous sentence", lambda: self.move(self.prev_mark(self.doc.sentences, self.cursor))),
            ("}", "cursor: next paragraph", lambda: self.move(self.next_mark(self.doc.paragraphs, self.cursor))),
            ("{", "cursor: previous paragraph", lambda: self.move(self.prev_mark(self.doc.paragraphs, self.cursor))),
            ("gg", "cursor: start of the chapter", lambda: self.move(0)),
            ("G", "cursor: end of the chapter", lambda: self.move(len(self.doc.words) - 1)),
            ("ctrl+d", "cursor: half a page down", lambda: self.move_pages(1)),
            ("ctrl+u", "cursor: half a page up", lambda: self.move_pages(-1)),
            ("ctrl+f", "cursor: a page down", lambda: self.move_pages(2)),
            ("ctrl+b", "cursor: a page up", lambda: self.move_pages(-2)),
            (":", "all commands", lambda: self.app.push_screen(Palette(self.commands()), lambda run: run and run())),
            ("q", "back to the library", lambda: self.app.pop_screen()),
        ]

    def on_line(self) -> range:
        return self.words_on(self.line_of(self.cursor))

    def move_pages(self, halves: int) -> None:
        self.move_lines(halves * max(self.size.height // 2, 1), scroll=True)

    def select(self) -> None:
        self.anchor = None if self.anchor is not None else self.cursor
        self.follow = False
        self.refresh()

    def escape(self) -> None:
        if self.anchor is None:
            self.follow = True
            self.cursor = self.voice
            self.reveal()
        self.anchor = None
        self.refresh()

    def toggle_sidebar(self) -> None:
        self.sidebar.display = not self.sidebar.display

    def translate_here(self) -> None:
        sentences = self.doc.sentences
        i = bisect_right(sentences, self.cursor)
        sentence = sentences[i - 1], sentences[i] if i < len(sentences) else len(self.doc.words)
        self.translate(*(sentence if self.anchor is None else self.selected()))
        self.anchor = None

    def on_key(self, event: events.Key) -> None:
        names = {"space": "space", "left": "←", "right": "→", "up": "↑", "down": "↓"}
        key = names.get(event.key) or (event.character if event.is_printable else event.key)
        if self.popup.display:
            half = max(self.size.height // 2, 1)
            scroll = {"j": 1, "k": -1, "ctrl+d": half, "ctrl+u": -half}.get(key)
            if scroll:
                self.popup.scroll_relative(y=scroll, animate=False)
            else:
                self.close_popup()
            event.stop()
            return
        run = self.keymap.get(self.pending + key)
        starts_pair = any(len(k) == 2 and k[0] == key for k in self.keymap)
        self.pending = key if starts_pair and not run else ""
        if run:
            run()
        if run or starts_pair:
            event.stop()


class ReaderScreen(Screen):
    def __init__(self, book: book.Book):
        super().__init__()
        self.reader = Reader(book)

    def compose(self) -> ComposeResult:
        with Horizontal():
            yield self.reader
            yield self.reader.sidebar
        yield self.reader.popup
        yield Static(classes="status")

    def on_mount(self) -> None:
        self.reader.focus()
        self.set_interval(1 / 30, self.reader.tick)
        # so that a killed terminal loses a few seconds at most
        self.set_interval(5, self.reader.save)

    def on_unmount(self) -> None:
        self.reader.save()
        self.reader.player.close()


class Menu(Screen):
    def __init__(self, root: Path):
        super().__init__()
        self.root = root
        self.books = [b for b in book.library(root) if b.chapters]

    def compose(self) -> ComposeResult:
        if not self.books:
            yield Static(f"No books in {self.root.resolve()}\n\n{book.__doc__}", classes="empty")
        yield OptionList(*(Option(self.label(b), disabled=not self.aligned(b)) for b in self.books))
        yield Static(" j/k move · enter open · q quit", classes="status")

    def on_mount(self) -> None:
        if not self.books:
            return
        read = [b.bookmark.stat().st_mtime if b.bookmark.exists() else 0 for b in self.books]
        self.query_one(OptionList).highlighted = read.index(max(read))

    @staticmethod
    def aligned(b: book.Book) -> bool:
        return all(c.timing.exists() for c in b.chapters)

    def label(self, b: book.Book) -> Text:
        chapters = f"{len(b.chapters)} chapter{'s' if len(b.chapters) > 1 else ''}"
        details = [b.author, b.lang, chapters, "" if self.aligned(b) else f"not aligned: python -m knj.build {b.path}"]
        return Text.assemble((b.title, "bold"), ("   " + " · ".join(d for d in details if d), "dim"))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.app.push_screen(ReaderScreen(self.books[event.option_index]))

    def on_key(self, event: events.Key) -> None:
        options = self.query_one(OptionList)
        match event.key:
            case "j":
                options.action_cursor_down()
            case "k":
                options.action_cursor_up()
            case "q":
                self.app.exit()


class KnjApp(App):
    ENABLE_COMMAND_PALETTE = False
    CSS = """
    .status { dock: bottom; height: 1; background: $panel; color: $text-muted; }
    ReaderScreen { layers: base popup; }
    .empty { padding: 1 2; }
    Menu OptionList { height: 1fr; border: none; padding: 1 2; background: $background; }
    """

    def __init__(self, root: Path):
        super().__init__()
        self.root = root
        self.helper = lookup.Helper()

    def on_mount(self) -> None:
        self.push_screen(Menu(self.root))


def main() -> None:
    KnjApp(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("books")).run()


if __name__ == "__main__":
    main()
