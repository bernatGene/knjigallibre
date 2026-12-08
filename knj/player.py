import math
import threading
from pathlib import Path

import sounddevice as sd
import soundfile as sf


class Player:
    """Plays straight from the file: nothing is decoded ahead, so opening and seeking do not depend on its length."""

    def __init__(self, path: Path):
        self.file = sf.SoundFile(path)
        self.rate = self.file.samplerate
        self.duration = self.file.frames / self.rate
        self.frame = 0
        self.playing = False
        self.ended = False
        self.anchor = None
        self.origin = 0
        # the file is read by the audio thread and moved by the UI thread
        self.lock = threading.Lock()
        # the callback needs the GIL, which the UI holds while drawing; "low" gives sub-ms buffers that underrun
        self.stream = sd.OutputStream(
            samplerate=self.rate, channels=self.file.channels, dtype="int16", latency=0.1, callback=self.callback
        )
        self.stream.start()

    def callback(self, out, frames, time, status):
        with self.lock:
            if not self.playing:
                out.fill(0)
                return
            chunk = self.file.read(out=out)
            out[len(chunk) :] = 0
            # audio position minus stream clock, from the DAC time of this buffer's first sample, so pos tracks
            # what is audible rather than what is queued. PortAudio sometimes reports a DAC time one device buffer
            # early, which only ever inflates the value, hence the min over the current run
            offset = self.frame / self.rate - time.outputBufferDacTime
            self.anchor = offset if self.anchor is None else min(self.anchor, offset)
            self.frame += len(chunk)
            if len(chunk) < frames:
                self.playing = False
                self.ended = True

    @property
    def pos(self) -> float:
        anchor = self.anchor
        if not self.playing or anchor is None:
            return self.frame / self.rate
        return max(self.stream.time + anchor, self.origin / self.rate)

    def seek(self, t: float) -> None:
        with self.lock:
            self.anchor = None
            self.ended = False
            self.frame = self.origin = self.file.seek(min(max(math.ceil(t * self.rate), 0), self.file.frames))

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
        self.file.close()
