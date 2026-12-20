import json
import os
import pty
import queue
import shutil
import subprocess
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

import rtmidi
from engine import Engine
from midi_d0 import ANNOTATION, MidiParser

ROOT = Path(__file__).resolve().parent
PREF = Path.home() / "Library/Application Support/JU109 Studio/ajustes.json"
BUFFER = {"Mínimo": 0, "64": 64, "128": 128, "256": 256, "512": 512}
WHITE = [key for key in range(21, 109) if key % 12 in (0, 2, 4, 5, 7, 9, 11)]


class Studio:
    def __init__(self, window):
        self.window = window
        window.title("JU109 Studio")
        window.minsize(790, 380)
        window.geometry("980x440")
        self.catalog = {}
        folder = ROOT / "sfz"
        for line in (folder / "catalogo.tsv").read_text(encoding="utf-8-sig").splitlines():
            family, name, file = line.split("\t")
            self.catalog[f"{family} · {name}"] = folder / file
        for bank in sorted((ROOT / "pianos").glob("*.sf2")):
            self.catalog["Pianos · " + bank.stem] = bank
        try:
            prefs = json.loads(PREF.read_text())
        except (OSError, ValueError):
            prefs = {}
        self.buffer = tk.StringVar(value=prefs.get("buffer", "128"))
        self.instrument = tk.StringVar(value=prefs.get("piano", next(iter(self.catalog))))
        self.fx = tk.StringVar(value="Seco")
        self.level = tk.IntVar(value=prefs.get("volumen", 100))
        self.touch = tk.IntVar(value=prefs.get("toque", 3))
        self.mono = tk.BooleanVar(value=prefs.get("mono", False))
        self.close = tk.BooleanVar(value=prefs.get("cercano", True))
        self.status = tk.StringVar(value="Yamaha desconectado")
        self.audio = Engine(BUFFER[self.buffer.get()])
        self.audio.load(self.catalog[self.instrument.get()])
        self.current = self.instrument.get()
        self.output = rtmidi.MidiOut()
        self.output.open_virtual_port("JU109 Studio")
        self.extra = None
        self.process = None
        self.changes = queue.SimpleQueue()
        self.held = set()
        self.mouse = None
        self.curve = 1
        panel = ttk.Frame(window, padding=18)
        panel.pack(fill="both", expand=True)
        panel.columnconfigure(1, weight=1)
        panel.columnconfigure(3, weight=1)
        ttk.Label(panel, text="JU109 Studio", font=("Helvetica Neue", 23, "bold")).grid(row=0, column=0, columnspan=2, sticky="w")
        self.connect = ttk.Button(panel, text="Conectar Yamaha", command=self.capture)
        self.connect.grid(row=0, column=2, pady=6)
        ttk.Button(panel, text="Silenciar", command=self.panic).grid(row=0, column=3, sticky="e")
        def selector(row, col, label, var, options, action, width=11):
            ttk.Label(panel, text=label).grid(row=row, column=col, sticky="w", padx=(0, 8))
            box = ttk.Combobox(panel, state="readonly", textvariable=var, values=list(options), width=width)
            box.grid(row=row, column=col+1, sticky="ew", pady=5, padx=(0, 12))
            box.bind("<<ComboboxSelected>>", lambda event: action())
        selector(1, 0, "Instrumento", self.instrument, self.catalog, self.load, 32)
        selector(1, 2, "Búfer", self.buffer, BUFFER, self.resize_audio)
        selector(2, 0, "Efecto", self.fx, ["Seco", "Sala", "Coro", "Phaser", "Eco"], lambda: self.audio.effect(self.fx.get()))
        selector(2, 2, "Sensibilidad", self.touch, range(1, 6), self.mix)
        self.ports = tk.StringVar(value="Solo puerto virtual")
        names = [p for p in self.output.get_ports() if p != "JU109 Studio"]
        selector(3, 0, "Salida MIDI", self.ports, ["Solo puerto virtual", *names], self.route)
        ttk.Checkbutton(panel, text="Mono", variable=self.mono, command=self.mix).grid(row=3, column=2)
        ttk.Checkbutton(panel, text="Cercano · audífonos", variable=self.close, command=self.mix).grid(row=3, column=3)
        self.gain = ttk.Label(panel)
        self.gain.grid(row=4, column=0, sticky="w")
        tk.Scale(panel, from_=0, to=200, orient="horizontal", variable=self.level, showvalue=False,
                 command=lambda _: self.mix()).grid(row=4, column=1, columnspan=3, sticky="ew")
        self.keys = tk.Canvas(panel, height=124, highlightthickness=0, background="#181a20")
        self.keys.grid(row=5, column=0, columnspan=4, sticky="nsew", pady=12)
        panel.rowconfigure(5, weight=1)
        self.keys.bind("<Configure>", lambda event: self.draw())
        self.keys.bind("<Button-1>", self.preview)
        self.keys.bind("<B1-Motion>", self.preview)
        self.keys.bind("<ButtonRelease-1>", lambda event: self.mouse_note(None))
        ttk.Label(panel, textvariable=self.status).grid(row=6, column=0, columnspan=4, sticky="w")
        self.mix()
        window.protocol("WM_DELETE_WINDOW", self.shutdown)
        self.tick()

    def mix(self):
        self.audio.volume = self.level.get() / 100
        self.audio.mono, self.audio.close = self.mono.get(), self.close.get()
        self.curve = [1.9, 1.35, 1, 1/1.35, 1/1.9][self.touch.get()-1]
        self.gain.config(text=f"Volumen {self.level.get()} %")

    def emit(self, msg):
        if msg[0] >> 4 == 9 and msg[2]:
            msg = [*msg[:2], 1 + round(126 * ((msg[2]-1)/126)**self.curve)]
        self.audio.events.put(msg)
        self.output.send_message(msg)
        if self.extra:
            self.extra.send_message(msg)
        if msg[0] >> 4 in (8, 9):
            self.changes.put(("note", (msg[1], msg[0] >> 4 == 9 and msg[2] > 0)))

    def route(self):
        new = None
        try:
            if self.ports.get() != "Solo puerto virtual":
                new = rtmidi.MidiOut()
                new.open_port(new.get_ports().index(self.ports.get()))
            self.panic()
            self.extra = new
        except Exception as exc:
            messagebox.showerror("Salida MIDI", str(exc))

    def panic(self):
        self.emit([176, 64, 0])
        self.emit([176, 120, 0])
        self.emit([176, 123, 0])
        self.changes.put(("clear", None))

    def load(self):
        try:
            self.audio.load(self.catalog[self.instrument.get()])
            self.current = self.instrument.get()
        except Exception as exc:
            self.instrument.set(self.current)
            messagebox.showerror("Instrumento", str(exc))

    def resize_audio(self):
        try:
            self.audio.change_buffer(BUFFER[self.buffer.get()])
        except Exception as exc:
            self.buffer.set(next(k for k,v in BUFFER.items() if v == self.audio.stream.blocksize))
            messagebox.showerror("CoreAudio", str(exc))

    def capture(self):
        if self.process:
            if self.process.poll() is None:
                self.process.terminate()
            return
        cli = shutil.which("sigrok-cli")
        if not cli:
            messagebox.showerror("Captura", "Se necesita sigrok-cli. Ejecuta Preparar JU109.command.")
            return
        master, slave = pty.openpty()
        errors = tempfile.TemporaryFile()
        try:
            proc = subprocess.Popen([cli, "-d", "fx2lafw:conn=0925.3881", "-c", "samplerate=2MHz",
                "--continuous", "-C", "D0", "-P", "uart:rx=D0:baudrate=31250",
                "-A", "uart=rx-data", "--protocol-decoder-samplenum"], stdout=slave, stderr=errors)
        except OSError as exc:
            os.close(master)
            errors.close()
            messagebox.showerror("Captura", str(exc))
            return
        finally:
            os.close(slave)
        self.process = proc
        self.connect.config(text="Desconectar")
        self.status.set("Escuchando D0 · USB")
        def read():
            parser = MidiParser()
            try:
                with os.fdopen(master, "rb") as stream:
                    for line in stream:
                        match = ANNOTATION.match(line)
                        if match:
                            msg = parser.feed(int(match[1], 16))
                            if msg: self.emit(msg)
            except OSError:
                pass
            finally:
                if proc.poll() is None: proc.terminate()
                proc.wait()
                errors.seek(0)
                detail = errors.read().decode(errors="replace").strip()
                errors.close()
                self.changes.put(("end", detail[-240:] or "Captura detenida"))
        threading.Thread(target=read, daemon=True).start()

    def draw(self):
        width, height = self.keys.winfo_width()/52, self.keys.winfo_height()
        self.keys.delete("all")
        for i, note in enumerate(WHITE):
            self.keys.create_rectangle(i*width, 0, (i+1)*width, height, fill="#ffbd73" if note in self.held else "#f2eee5", tags=(str(note),))
        for i, note in enumerate(WHITE[:-1]):
            if WHITE[i+1] == note+2:
                self.keys.create_rectangle((i+.71)*width, 0, (i+1.29)*width, height*.61,
                    fill="#d68a56" if note+1 in self.held else "#242832", tags=(str(note+1),))

    def mouse_note(self, key):
        if key == self.mouse: return
        if self.mouse is not None: self.emit([128, self.mouse, 0])
        self.mouse = key
        if key is not None: self.emit([144, key, 88])

    def preview(self, event):
        items = self.keys.find_overlapping(event.x, event.y, event.x, event.y)
        self.mouse_note(int(self.keys.gettags(items[-1])[0]) if items else None)

    def tick(self):
        redraw = False
        while not self.changes.empty():
            kind, value = self.changes.get()
            if kind == "note":
                key, down = value
                (self.held.add if down else self.held.discard)(key)
            elif kind == "end":
                self.process = None
                self.connect.config(text="Conectar Yamaha")
                self.panic()
                self.status.set(value)
            else: self.held.clear()
            redraw = True
        if redraw: self.draw()
        self.window.after(25, self.tick)

    def shutdown(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            self.process.wait()
        self.panic()
        self.audio.shutdown()
        PREF.parent.mkdir(parents=True, exist_ok=True)
        PREF.write_text(json.dumps(dict(buffer=self.buffer.get(), piano=self.current, volumen=self.level.get(),
            toque=self.touch.get(), mono=self.mono.get(), cercano=self.close.get())))
        self.window.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    try:
        studio = Studio(root)
        root.mainloop()
    except Exception as error:
        messagebox.showerror("JU109 Studio", str(error))
        raise
