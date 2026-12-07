import math
import subprocess
from pathlib import Path

import numpy as np
import sounddevice as sd


def decode(path: Path, rate: int | None = None) -> tuple[np.ndarray, int]:
    if rate is None:
        probe = [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=sample_rate",
            "-of",
            "csv=p=0",
            str(path),
        ]
        rate = int(subprocess.run(probe, capture_output=True, check=True, text=True).stdout.strip())
    cmd = ["ffmpeg", "-v", "error", "-i", str(path), "-f", "s16le", "-ac", "1", "-ar", str(rate), "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.int16), rate


class Player:
    def __init__(self, path: Path):
        self.samples, self.rate = decode(path)
        self.duration = len(self.samples) / self.rate
        self.frame = 0
        self.playing = False
        self.anchor = None
        self.origin = 0
        # the callback needs the GIL, which the UI holds while drawing; "low" gives sub-ms buffers that underrun
        self.stream = sd.OutputStream(
            samplerate=self.rate, channels=1, dtype="int16", latency=0.1, callback=self.callback
        )
        self.stream.start()

    def callback(self, out, frames, time, status):
        if not self.playing:
            out.fill(0)
            return
        chunk = self.samples[self.frame : self.frame + frames]
        out[: len(chunk), 0] = chunk
        out[len(chunk) :] = 0
        # audio position minus stream clock, from the DAC time of this buffer's first sample, so pos tracks
        # what is audible rather than what is queued. PortAudio sometimes reports a DAC time one device buffer
        # early, which only ever inflates the value, hence the min over the current run
        offset = self.frame / self.rate - time.outputBufferDacTime
        self.anchor = offset if self.anchor is None else min(self.anchor, offset)
        self.frame += len(chunk)
        if len(chunk) < frames:
            self.playing = False

    @property
    def pos(self) -> float:
        anchor = self.anchor
        if not self.playing or anchor is None:
            return self.frame / self.rate
        return max(self.stream.time + anchor, self.origin / self.rate)

    @property
    def ended(self) -> bool:
        return self.frame >= len(self.samples)

    def seek(self, t: float) -> None:
        self.anchor = None
        self.frame = self.origin = min(max(math.ceil(t * self.rate), 0), len(self.samples))

    def play(self) -> None:
        if self.ended:
            return
        self.anchor = None
        self.origin = self.frame
        self.playing = True

    def pause(self) -> None:
        self.playing = False

    def close(self) -> None:
        self.stream.stop()
        self.stream.close()
