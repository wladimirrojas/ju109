import ctypes as ct
import os
import queue
import threading

import numpy as np
import sounddevice as sd
from pedalboard import Chorus, Phaser, Reverb, Delay, Pedalboard
from soundfont import SoundFont


class Engine:
    def __init__(self, frames):
        self.dll = ct.CDLL(os.environ["JU109_SFIZZ"])
        ptr, integer = ct.c_void_p, ct.c_int
        for name, result, args in [
            ("create_synth", ptr, []), ("free", None, [ptr]),
            ("set_sample_rate", None, [ptr, ct.c_float]),
            ("set_samples_per_block", None, [ptr, integer]),
            ("load_file", ct.c_bool, [ptr, ct.c_char_p]),
            ("get_num_preloaded_samples", ct.c_size_t, [ptr]),
            ("send_note_on", None, [ptr, integer, integer, integer]),
            ("send_note_off", None, [ptr, integer, integer, integer]),
            ("send_cc", None, [ptr, integer, integer, integer]),
            ("all_sound_off", None, [ptr]),
            ("render_block", None, [ptr, ct.POINTER(ptr), integer, integer]),
        ]:
            fn = getattr(self.dll, "sfizz_" + name)
            fn.restype, fn.argtypes = result, args
        self.rate = int(sd.query_devices(kind="output")["default_samplerate"])
        self.lock = threading.Lock()
        self.events = queue.SimpleQueue()
        self.synth = None
        self.sf2 = None
        self.volume, self.mono, self.close = 1.0, False, True
        self.effects = None
        self.stream = None
        self.audio = np.empty((2, 1024), dtype="float32")
        self.ptrs = (ptr * 2)(*(row.ctypes.data for row in self.audio))
        self.start(frames)

    def start(self, frames):
        stream = sd.OutputStream(channels=2, dtype="float32", samplerate=self.rate,
                                 blocksize=frames, latency="low", callback=self.render)
        try:
            stream.start()
        except Exception:
            stream.close()
            raise
        self.stream = stream

    def change_buffer(self, frames):
        previous = self.stream.blocksize
        self.stream.close()
        try:
            self.start(frames)
        except Exception:
            self.start(previous)
            raise

    def load(self, path):
        if path.suffix.lower() == ".sf2":
            bank = SoundFont(path, self.rate)
            self.swap(None, bank)
            return
        synth = self.dll.sfizz_create_synth()
        if not synth:
            raise MemoryError("No se pudo crear el sintetizador")
        try:
            self.dll.sfizz_set_sample_rate(synth, self.rate)
            self.dll.sfizz_set_samples_per_block(synth, 1024)
            if not self.dll.sfizz_load_file(synth, os.fsencode(path)) or not self.dll.sfizz_get_num_preloaded_samples(synth):
                raise ValueError("No se encontraron muestras en " + str(path))
        except Exception:
            self.dll.sfizz_free(synth)
            raise
        self.swap(synth, None)

    def swap(self, synth, bank):
        with self.lock:
            previous, self.synth = self.synth, synth
            old_bank, self.sf2 = self.sf2, bank
        if old_bank: old_bank.free()
        if previous:
            self.dll.sfizz_free(previous)

    def effect(self, name):
        choices = {"Sala": lambda: Reverb(wet_level=.16, dry_level=.84),
                   "Coro": Chorus, "Phaser": Phaser,
                   "Eco": lambda: Delay(delay_seconds=.22, feedback=.24, mix=.19)}
        self.effects = Pedalboard([choices[name]()]) if name in choices else None

    def render(self, out, frames, timing, status):
        with self.lock:
            if not self.synth and not self.sf2:
                out.fill(0)
                return
            while True:
                try:
                    message = self.events.get_nowait()
                except queue.Empty:
                    break
                cmd = message[0] & 240
                if self.sf2:
                    self.sf2.send(message)
                    continue
                if cmd == 176 and message[1] == 120:
                    self.dll.sfizz_all_sound_off(self.synth)
                elif cmd in (128, 144, 176):
                    fn = {128: self.dll.sfizz_send_note_off, 144: self.dll.sfizz_send_note_on,
                          176: self.dll.sfizz_send_cc}[cmd]
                    if cmd == 144 and message[2] == 0:
                        fn = self.dll.sfizz_send_note_off
                    fn(self.synth, 0, message[1], message[2])
            for offset in range(0, frames, 1024):
                count = min(1024, frames - offset)
                if self.sf2: self.sf2.render(count, self.ptrs)
                else: self.dll.sfizz_render_block(self.synth, self.ptrs, 2, count)
                data = self.audio[:, :count]
                effects = self.effects
                if effects is not None:
                    data = effects(data, self.rate, reset=False)
                target = out[offset:offset + count]
                if self.mono:
                    target[:] = data.mean(axis=0)[:, None]
                else:
                    target[:] = data.T
                target *= self.volume * (2 if self.close else 1)
                peaks = np.max(np.abs(target), axis=1, keepdims=True)
                target /= np.maximum(1, peaks / .89)

    def shutdown(self):
        if self.stream:
            self.stream.close()
        if self.synth:
            self.dll.sfizz_free(self.synth)
        if self.sf2: self.sf2.free()
