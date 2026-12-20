import ctypes as ct
import os


class SoundFont:
    def __init__(self, path, rate):
        lib = self.lib = ct.CDLL(os.environ["JU109_FLUID"])
        ptr, integer = ct.c_void_p, ct.c_int
        for name, ret, args in [
            ("new_fluid_settings", ptr, []), ("delete_fluid_settings", None, [ptr]),
            ("fluid_settings_setnum", integer, [ptr, ct.c_char_p, ct.c_double]),
            ("new_fluid_synth", ptr, [ptr]), ("delete_fluid_synth", None, [ptr]),
            ("fluid_synth_sfload", integer, [ptr, ct.c_char_p, integer]),
            ("fluid_synth_get_sfont_by_id", ptr, [ptr, integer]),
            ("fluid_sfont_iteration_start", None, [ptr]), ("fluid_sfont_iteration_next", ptr, [ptr]),
            ("fluid_preset_get_banknum", integer, [ptr]), ("fluid_preset_get_num", integer, [ptr]),
            ("fluid_synth_program_select", integer, [ptr, integer, integer, integer, integer]),
            ("fluid_synth_write_float", integer, [ptr, integer, ptr, integer, integer, ptr, integer, integer]),
            *[(name, integer, [ptr, integer, integer, integer]) for name in ("fluid_synth_cc", "fluid_synth_noteon")],
            ("fluid_synth_noteoff", integer, [ptr, integer, integer])
        ]:
            fn = getattr(lib, name)
            fn.argtypes, fn.restype = args, ret
        self.settings = lib.new_fluid_settings()
        lib.fluid_settings_setnum(self.settings, b"synth.sample-rate", rate)
        lib.fluid_settings_setnum(self.settings, b"synth.gain", .48)
        self.synth = lib.new_fluid_synth(self.settings)
        try:
            bank = lib.fluid_synth_sfload(self.synth, os.fsencode(path), 1)
            if bank < 0: raise ValueError("Banco SF2 ilegible")
            font = lib.fluid_synth_get_sfont_by_id(self.synth, bank)
            lib.fluid_sfont_iteration_start(font)
            preset = lib.fluid_sfont_iteration_next(font)
            if not preset: raise ValueError("Banco vacío")
            lib.fluid_synth_program_select(self.synth, 0, bank, lib.fluid_preset_get_banknum(preset), lib.fluid_preset_get_num(preset))
        except Exception:
            self.free()
            raise

    def send(self, message):
        cmd = message[0] >> 4
        if cmd == 11: self.lib.fluid_synth_cc(self.synth, 0, *message[1:])
        elif cmd == 9 and message[2]: self.lib.fluid_synth_noteon(self.synth, 0, *message[1:])
        elif cmd in (8, 9): self.lib.fluid_synth_noteoff(self.synth, 0, message[1])

    def render(self, frames, ptrs):
        self.lib.fluid_synth_write_float(self.synth, frames, ptrs[0], 0, 1, ptrs[1], 0, 1)

    def free(self):
        self.lib.delete_fluid_synth(self.synth)
        self.lib.delete_fluid_settings(self.settings)
