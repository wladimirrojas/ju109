import re

ANNOTATION = re.compile(rb"^\d+-\d+ uart(?:-\d+)?: ([0-9a-fA-F]{2})\s*$")


class MidiParser:
    def __init__(self):
        self.status = 0
        self.data = []

    def feed(self, value):
        if value >= 248:
            return None
        if value & 128:
            self.status = value if value < 240 else 0
            self.data.clear()
        elif self.status:
            self.data.append(value)
            size = 1 if self.status >> 4 in (12, 13) else 2
            if len(self.data) == size:
                message = [self.status, *self.data]
                self.data.clear()
                return message
        return None
