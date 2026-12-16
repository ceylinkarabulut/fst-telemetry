"""CAN signal database: load signals.yaml, encode/decode frames, export DBC and docs."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional, Sequence

import numpy as np
import yaml

DEFAULT_DB = Path(__file__).with_name("signals.yaml")


@dataclass(frozen=True)
class Signal:
    name: str
    start: int
    length: int
    signed: bool = False
    scale: float = 1.0
    offset: float = 0.0
    unit: str = ""
    min: Optional[float] = None
    max: Optional[float] = None
    warn_lo: Optional[float] = None
    warn_hi: Optional[float] = None
    crit_lo: Optional[float] = None
    crit_hi: Optional[float] = None
    desc: str = ""
    when: str = ""         # alert limits only apply while this holds, e.g. "rpm > 500"
    message: str = ""

    @property
    def mask(self) -> int:
        return (1 << self.length) - 1

    @property
    def raw_bounds(self) -> tuple[int, int]:
        if self.signed:
            return -(1 << (self.length - 1)), (1 << (self.length - 1)) - 1
        return 0, self.mask

    @property
    def resolution(self) -> float:
        return abs(self.scale)

    def to_raw(self, phys) -> np.ndarray:
        raw = np.rint((np.asarray(phys, dtype=float) - self.offset) / self.scale)
        raw = np.nan_to_num(raw, nan=0.0, posinf=self.raw_bounds[1], neginf=self.raw_bounds[0])
        lo, hi = self.raw_bounds
        return np.clip(raw, lo, hi).astype(np.int64)

    def from_field(self, field: np.ndarray) -> np.ndarray:
        v = field.astype(np.int64)
        if self.signed:
            v = np.where(v >= (1 << (self.length - 1)), v - (1 << self.length), v)
        return v * self.scale + self.offset


@dataclass(frozen=True)
class Message:
    name: str
    id: int
    rate_hz: float
    sender: str
    signals: tuple[Signal, ...]
    dlc: int = 8
    timeout_ms: Optional[float] = None

    @property
    def timeout(self) -> float:
        """Seconds without a frame before the message counts as lost (default: 3 periods)."""
        return self.timeout_ms / 1000 if self.timeout_ms is not None else 3.0 / self.rate_hz

    def encode(self, values: Mapping[str, object]) -> np.ndarray:
        """Vectorised encode: dict of physical values (scalars or arrays) -> uint64 frame words."""
        arrays = {k: np.atleast_1d(np.asarray(v, dtype=float)) for k, v in values.items()}
        n = max((a.size for a in arrays.values()), default=1)
        word = np.zeros(n, dtype=np.uint64)
        for s in self.signals:
            raw = s.to_raw(arrays[s.name]) if s.name in arrays else np.zeros(n, dtype=np.int64)
            word |= (raw & s.mask).astype(np.uint64) << np.uint64(s.start)
        return word

    def decode(self, words) -> dict[str, np.ndarray]:
        words = np.atleast_1d(np.asarray(words, dtype=np.uint64))
        return {
            s.name: s.from_field((words >> np.uint64(s.start)) & np.uint64(s.mask))
            for s in self.signals
        }

    def encode_bytes(self, values: Mapping[str, float]) -> bytes:
        return self.encode(values)[0].astype("<u8").tobytes()[: self.dlc]

    def decode_bytes(self, data: bytes) -> dict[str, float]:
        word = np.frombuffer(data.ljust(8, b"\x00")[:8], dtype="<u8")
        return {k: float(v[0]) for k, v in self.decode(word).items()}


OPS = {">": np.greater, ">=": np.greater_equal, "<": np.less, "<=": np.less_equal}


def parse_when(expr: str) -> tuple[str, str, float]:
    """'rpm > 500' -> ('rpm', '>', 500.0)"""
    parts = expr.split()
    if len(parts) != 3 or parts[1] not in OPS:
        raise ValueError(f"bad condition {expr!r}, expected '<signal> <op> <number>'")
    return parts[0], parts[1], float(parts[2])


class SignalDB:
    def __init__(self, messages: Sequence[Message], bitrate: int, nodes: Sequence[str]):
        self.messages = tuple(messages)
        self.bitrate = bitrate
        self.nodes = tuple(nodes)
        self.by_id = {m.id: m for m in self.messages}
        self.by_name = {m.name: m for m in self.messages}
        self.signals = {s.name: s for m in self.messages for s in m.signals}
        self._validate()

    # ------------------------------------------------------------------ loading
    @classmethod
    def load(cls, path: str | Path | None = None) -> "SignalDB":
        raw = yaml.safe_load(Path(path or DEFAULT_DB).read_text(encoding="utf-8"))
        messages = []
        for m in raw["messages"]:
            sigs = tuple(Signal(message=m["name"], **s) for s in m["signals"])
            messages.append(Message(m["name"], int(m["id"]), float(m["rate_hz"]), m["sender"], sigs,
                                    m.get("dlc", 8), m.get("timeout_ms")))
        bus = raw.get("bus", {})
        return cls(messages, bus.get("bitrate", 500000), bus.get("nodes", []))

    def _validate(self) -> None:
        if len(self.by_id) != len(self.messages):
            raise ValueError("duplicate CAN ids")
        seen: set[str] = set()
        for m in self.messages:
            used = 0
            for s in m.signals:
                if s.name in seen:
                    raise ValueError(f"duplicate signal name {s.name!r}")
                seen.add(s.name)
                if not 1 <= s.length <= 32:
                    raise ValueError(f"{s.name}: length must be 1..32")
                if s.start < 0 or s.start + s.length > 8 * m.dlc:
                    raise ValueError(f"{m.name}.{s.name}: does not fit in {m.dlc} bytes")
                bits = ((1 << s.length) - 1) << s.start
                if used & bits:
                    raise ValueError(f"{m.name}.{s.name}: overlaps another signal")
                used |= bits
            if m.sender not in self.nodes:
                raise ValueError(f"{m.name}: unknown sender {m.sender!r}")
        for s in self.signals.values():
            if s.when and parse_when(s.when)[0] not in self.signals:
                raise ValueError(f"{s.name}: 'when' refers to unknown signal")

    # ------------------------------------------------------------------ helpers
    def decode_frame(self, can_id: int, data: bytes) -> dict[str, float]:
        msg = self.by_id.get(can_id)
        return msg.decode_bytes(data) if msg else {}

    def bus_load(self) -> float:
        """Approximate worst-case bus utilisation (0..1) for 11-bit frames incl. stuffing."""
        bits_per_frame = 135  # 8-byte standard frame with worst-case stuffing + interframe space
        return sum(m.rate_hz for m in self.messages) * bits_per_frame / self.bitrate

    # ------------------------------------------------------------------ exports
    def to_dbc(self) -> str:
        def num(x: float) -> str:
            return f"{x:.10g}"

        out = ['VERSION ""', "", "NS_ :", "", "BS_:", "", "BU_: " + " ".join(self.nodes), ""]
        for m in self.messages:
            out.append(f"BO_ {m.id} {m.name}: {m.dlc} {m.sender}")
            receivers = ",".join(n for n in self.nodes if n != m.sender) or "Vector__XXX"
            for s in m.signals:
                lo = s.min if s.min is not None else 0
                hi = s.max if s.max is not None else 0
                sign = "-" if s.signed else "+"
                out.append(
                    f' SG_ {s.name} : {s.start}|{s.length}@1{sign} ({num(s.scale)},{num(s.offset)}) '
                    f'[{num(lo)}|{num(hi)}] "{s.unit}" {receivers}'
                )
            out.append("")
        for m in self.messages:
            for s in m.signals:
                if s.desc:
                    out.append(f'CM_ SG_ {m.id} {s.name} "{s.desc}";')
        out += ['BA_DEF_ BO_ "GenMsgCycleTime" INT 0 65535;', 'BA_DEF_DEF_ "GenMsgCycleTime" 0;']
        for m in self.messages:
            out.append(f'BA_ "GenMsgCycleTime" BO_ {m.id} {round(1000 / m.rate_hz)};')
        return "\n".join(out) + "\n"

    def to_markdown(self) -> str:
        lines = [
            "# Signal reference",
            "",
            "_Generated from `fsttelem/signals.yaml` - do not edit by hand "
            "(`python -m fsttelem export-docs`)._",
            "",
            f"CAN bitrate: **{self.bitrate // 1000} kbit/s** - estimated worst-case bus load: "
            f"**{self.bus_load() * 100:.0f}%** (keep below ~50% for real hardware).",
            "",
        ]
        for m in self.messages:
            lines += [
                f"## {m.name} (0x{m.id:03X}) - {m.rate_hz:g} Hz - sent by {m.sender} - "
                f"timeout {m.timeout * 1000:g} ms",
                "",
                "| Signal | Bits | Type | Scale | Offset | Unit | Range | Warn | Critical | Description |",
                "|---|---|---|---|---|---|---|---|---|---|",
            ]
            for s in m.signals:
                rng = f"{s.min:g} .. {s.max:g}" if s.min is not None and s.max is not None else ""
                warn = " / ".join(
                    x for x in (f"< {s.warn_lo:g}" if s.warn_lo is not None else "",
                                f"> {s.warn_hi:g}" if s.warn_hi is not None else "") if x
                )
                crit = " / ".join(
                    x for x in (f"< {s.crit_lo:g}" if s.crit_lo is not None else "",
                                f"> {s.crit_hi:g}" if s.crit_hi is not None else "") if x
                )
                typ = ("s" if s.signed else "u") + str(s.length)
                lines.append(
                    f"| `{s.name}` | {s.start}..{s.start + s.length - 1} | {typ} | {s.scale:g} | "
                    f"{s.offset:g} | {s.unit} | {rng} | {warn} | {crit} | {s.desc}"
                    f"{f' (limits only when {s.when})' if s.when else ''} |"
                )
            lines.append("")
        return "\n".join(lines)
