from dataclasses import dataclass


@dataclass(frozen=True)
class DeviceState:
    serial: str
    window: str
    revision: int
    spent: bool
    image_digest: str
    gains: dict[str, int]

    def describe(self):
        return {**vars(self), 'gains': self.gains.copy()}


@dataclass(frozen=True)
class FlashReceipt:
    revision: int
    window: str
    digest: str
    label: str

    def describe(self):
        return dict(vars(self))