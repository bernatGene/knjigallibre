"""Machine translation and dictionary entries from macOS, through a small program (helper.swift) that is kept running."""

import json
import subprocess
import threading
from pathlib import Path

SOURCE = Path(__file__).with_name("helper.swift")
BINARY = SOURCE.with_suffix("")


class Error(Exception):
    pass


class Helper:
    def __init__(self):
        self.lock = threading.Lock()
        self.process = None

    def start(self) -> None:
        try:
            if not BINARY.exists() or BINARY.stat().st_mtime < SOURCE.stat().st_mtime:
                build = ["swiftc", "-O", "-parse-as-library", SOURCE, "-o", BINARY]
                subprocess.run(build, check=True, capture_output=True, text=True)
            self.process = subprocess.Popen(
                [BINARY], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8"
            )
        except OSError as error:
            raise Error(f"Translation and dictionary need macOS with the Swift compiler ({error}).") from error
        except subprocess.CalledProcessError as error:
            raise Error(f"{SOURCE.name} does not build: {error.stderr.strip()}") from error

    def call(self, **request) -> dict:
        # one request at a time: two translation jobs at once stalled each other
        with self.lock:
            if self.process is None or self.process.poll() is not None:
                self.start()
            self.process.stdin.write(json.dumps(request) + "\n")
            self.process.stdin.flush()
            line = self.process.stdout.readline()
        if not line:
            raise Error("The macOS helper stopped.")
        reply = json.loads(line)
        if "error" in reply:
            raise Error(reply["error"])
        return reply

    def translate(self, texts: list[str], lang: str, target: str) -> list[str]:
        return self.call(op="translate", texts=texts, lang=lang, target=target)["texts"]

    def define(self, word: str, lang: str, target: str) -> dict:
        """{"translation": entry, "definition": entry}: the bilingual dictionary and the one in the word's language.

        An entry is {"dictionary": name, "text": text}, or None when no downloaded dictionary has the word.
        """
        return self.call(op="define", word=word, lang=lang, target=target)
