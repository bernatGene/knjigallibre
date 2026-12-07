"""usage: knj [LIBRARY_DIR]  (default ./books)"""

import json
import sys
from bisect import bisect_left, bisect_right
from pathlib import Path

from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.screen import Screen
from textual.widget import Widget
from textual.widgets import OptionList, Static

from knj import book, timing
from knj.doc import Doc
from knj.player import Player

VOICE = "bold black on yellow"
CURSOR = "black on cyan"
SCROLLOFF = 3
# aligned starts sit a few tens of ms after the acoustic onset; without this a seek clips the word
PREROLL = 0.06
HELP = "space play/pause · enter play from cursor · ←→ sentence · ↑↓ paragraph · [] chapter · t timing · +- offset · q back"


def clock(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:04.1f}"


class Reader(Widget, can_focus=True):
    DEFAULT_CSS = "Reader { height: 1fr; }"

    def __init__(self, book: book.Book):
        super().__init__()
        self.book = book
        self.player = None
        self.lead = 0.0
        self.pending_g = False
        self.status = ""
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
        self.timings = [timing.interpolate(self.doc, self.player.duration)]
        if chapter.timing.exists():
            self.timings.insert(0, timing.load(chapter.timing, self.doc))
        self.timing = self.timings[0]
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
        rows = []
        for a, b in self.lines[self.top : self.top + self.size.height]:
            row = Text(pad + self.doc.text[a:b])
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
        voice = max(self.timing.word_at(self.player.pos + self.lead), self.floor)
        if voice != self.voice:
            self.voice = voice
            if self.follow:
                self.cursor = voice
                self.reveal()
            self.refresh()
        state = "▶" if self.player.playing else "⏸"
        mode = "follow" if self.follow else "cursor"
        status = (
            f" {state} {self.book.title} {self.index + 1}/{len(self.book.chapters)}"
            f" · {clock(self.player.pos)} / {clock(self.player.duration)}"
            f" · word {self.voice + 1}/{len(self.doc.words)} · {mode}"
            f" · timing {self.timing.name} · offset {self.lead * 1000:+.0f}ms   {HELP}"
        )
        if status != self.status:
            self.status = status
            self.screen.query_one(".status", Static).update(status)

    # keys

    def on_key(self, event: events.Key) -> None:
        key = event.character if event.is_printable else event.key
        doc, cursor = self.doc, self.cursor
        on_line = self.words_on(self.line_of(cursor))
        half = max(self.size.height // 2, 1)
        if self.pending_g:
            self.pending_g = False
            if key == "g":
                self.move(0)
                return
        match key:
            case " ":
                self.toggle()
            case "enter":
                self.voice_to(cursor, play=True)
            case "escape":
                self.follow = True
                self.cursor = self.voice
                self.reveal()
                self.refresh()
            case "right":
                self.skip(doc.sentences, 1)
            case "left":
                self.skip(doc.sentences, -1)
            case "down":
                self.skip(doc.paragraphs, 1)
            case "up":
                self.skip(doc.paragraphs, -1)
            case "h":
                self.move(max(cursor - 1, on_line[0]))
            case "l":
                self.move(min(cursor + 1, on_line[-1]))
            case "w" | "e":
                self.move(cursor + 1)
            case "b":
                self.move(cursor - 1)
            case "0" | "^":
                self.move(on_line[0])
            case "$":
                self.move(on_line[-1])
            case "j":
                self.move_lines(1)
            case "k":
                self.move_lines(-1)
            case "ctrl+d":
                self.move_lines(half, scroll=True)
            case "ctrl+u":
                self.move_lines(-half, scroll=True)
            case "ctrl+f":
                self.move_lines(2 * half, scroll=True)
            case "ctrl+b":
                self.move_lines(-2 * half, scroll=True)
            case ")":
                self.move(self.next_mark(doc.sentences, cursor))
            case "(":
                self.move(self.prev_mark(doc.sentences, cursor))
            case "}":
                self.move(self.next_mark(doc.paragraphs, cursor))
            case "{":
                self.move(self.prev_mark(doc.paragraphs, cursor))
            case "g":
                self.pending_g = True
            case "G":
                self.move(len(doc.words) - 1)
            case "t":
                self.timing = self.timings[(self.timings.index(self.timing) + 1) % len(self.timings)]
                self.floor = 0
            case "+" | "=":
                self.lead += 0.01
            case "-":
                self.lead -= 0.01
            case "]":
                self.open(self.index + 1, play=self.player.playing)
            case "[":
                self.open(self.index - 1, play=self.player.playing)
            case "q":
                self.app.pop_screen()
            case _:
                return
        event.stop()


class ReaderScreen(Screen):
    def __init__(self, book: book.Book):
        super().__init__()
        self.reader = Reader(book)

    def compose(self) -> ComposeResult:
        yield self.reader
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
        yield OptionList(*map(self.label, self.books))
        yield Static(" j/k move · enter open · q quit", classes="status")

    def on_mount(self) -> None:
        if not self.books:
            return
        read = [b.bookmark.stat().st_mtime if b.bookmark.exists() else 0 for b in self.books]
        self.query_one(OptionList).highlighted = read.index(max(read))

    @staticmethod
    def label(b: book.Book) -> Text:
        timed = sum(c.timing.exists() for c in b.chapters)
        chapters = f"{len(b.chapters)} chapter{'s' if len(b.chapters) > 1 else ''}"
        details = [b.author, b.lang, chapters, "" if timed == len(b.chapters) else f"{timed} aligned"]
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
    .empty { padding: 1 2; }
    OptionList { height: 1fr; border: none; padding: 1 2; background: $background; }
    """

    def __init__(self, root: Path):
        super().__init__()
        self.root = root

    def on_mount(self) -> None:
        self.push_screen(Menu(self.root))


def main() -> None:
    KnjApp(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("books")).run()


if __name__ == "__main__":
    main()
