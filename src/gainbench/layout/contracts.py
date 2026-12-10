from dataclasses import dataclass


@dataclass(frozen=True)
class Head:
    code: str
    default: int
    parts: int
    slots: int
    minimum: int
    maximum: int
    min_live: int

    @property
    def capacity(self):
        return self.parts * self.slots

    def describe(self):
        return {
            'head': self.code,
            'factory_gain': self.default,
            'fragments': self.parts,
            'slots_per_fragment': self.slots,
            'min_live': self.min_live,
            'gain_range': [self.minimum, self.maximum],
        }

    def gain(self, value):
        if type(value) is not int or not self.minimum <= value <= self.maximum:
            raise ValueError(f'{self.code}: gain outside hardware range')
        return value


@dataclass(frozen=True)
class Layout:
    serial: str
    generation: str
    heads: tuple[Head, ...]

    def head(self, code):
        for head in self.heads:
            if head.code == code:
                return head
        raise ValueError(f'unknown head {code!r}')

    def factory_image(self):
        return {head.code: head.default for head in self.heads}

    def describe(self):
        return {
            'serial': self.serial,
            'generation': self.generation,
            'heads': [head.describe() for head in self.heads],
        }