"""Fake device drivers for `agent-desk devices` tests: each factory is an entry point target."""

from agent_desk.core.devices import Candidate, Identity, match, needs_location
from agent_desk.core.inputs import InputSink

PAD_A = Identity(0x1189, 0x8890, location=17825792)
PAD_B = Identity(0x1189, 0x8890, location=1048576)
LCD = Identity(0x1A86, 0x5722, serial="USB35INCHIPSV2")
HOSTILE = Identity(0x1A86, 0x5722, serial="‮evil\x07" + "x" * 10_000)


class _Lister:
    name = "fake"
    role = "pad"

    def __init__(self, present: list[tuple[Identity, str]], note: str | None = None) -> None:
        self._present = present
        self._note = note

    def start(self, sink: InputSink) -> None:
        raise AssertionError("devices must not start a driver")

    def stop(self) -> None:
        pass

    def candidates(self, selected: Identity | None) -> list[Candidate]:
        identities = [i for i, _ in self._present]
        chosen = match(selected, identities).identity if selected else None
        out = []
        for identity, name in self._present:
            if self._note is not None:
                out.append(
                    Candidate(identity, name, self.name, "display", "unsupported", self._note)
                )
            elif identity == chosen:
                out.append(Candidate(identity, name, self.name, "pad", "selected"))
            else:
                note = "devices.note.ambiguous" if needs_location(identity, identities) else None
                out.append(Candidate(identity, name, self.name, "pad", "available", note))
        return out


def two_pads() -> _Lister:
    return _Lister([(PAD_A, "CH57x"), (PAD_B, "CH57x")])


def one_pad() -> _Lister:
    return _Lister([(PAD_A, "CH57x")])


def unsupported_display() -> _Lister:
    return _Lister([(LCD, "Turing 3.5")], note="devices.note.permission")


def hostile_display() -> _Lister:
    return _Lister([(HOSTILE, "‮name\x1b[31m")])


def empty() -> _Lister:
    return _Lister([])


def none() -> None:
    return None  # a driver with nothing for this machine


class _Raising(_Lister):
    def candidates(self, selected: Identity | None) -> list[Candidate]:
        raise OSError("IOKit said no at /secret/path")


def raising() -> _Raising:
    return _Raising([])


def crashing_factory() -> _Lister:
    raise RuntimeError("factory broke")
