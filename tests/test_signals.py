import numpy as np
import pytest

from fsttelem.signals import Message, Signal, SignalDB


@pytest.fixture(scope="module")
def db():
    return SignalDB.load()


def test_database_is_consistent(db):
    assert len(db.messages) >= 10
    assert db.bus_load() < 0.5, "keep CAN utilisation below 50%"


def test_roundtrip_every_signal_within_resolution(db):
    rng = np.random.default_rng(0)
    for msg in db.messages:
        values = {}
        for s in msg.signals:
            lo = s.min if s.min is not None else s.raw_bounds[0] * s.scale + s.offset
            hi = s.max if s.max is not None else s.raw_bounds[1] * s.scale + s.offset
            values[s.name] = rng.uniform(lo, hi, 50)
        decoded = msg.decode(msg.encode(values))
        for s in msg.signals:
            err = np.abs(decoded[s.name] - values[s.name])
            assert err.max() <= s.resolution / 2 + 1e-9, f"{msg.name}.{s.name}"


def test_signed_negative_values():
    s = Signal(name="a", start=0, length=16, signed=True, scale=0.1)
    m = Message("M", 0x1, 10, "ECU", (s,))
    assert m.decode_bytes(m.encode_bytes({"a": -12.3}))["a"] == pytest.approx(-12.3)


def test_values_saturate_instead_of_wrapping():
    s = Signal(name="a", start=0, length=8)
    m = Message("M", 0x1, 10, "ECU", (s,))
    assert m.decode_bytes(m.encode_bytes({"a": 9999}))["a"] == 255
    assert m.decode_bytes(m.encode_bytes({"a": -5}))["a"] == 0


def test_frame_layout_is_little_endian():
    s = Signal(name="a", start=0, length=16)
    m = Message("M", 0x1, 10, "ECU", (s,))
    assert m.encode_bytes({"a": 0x1234})[:2] == bytes([0x34, 0x12])


def test_overlapping_signals_are_rejected():
    a = Signal(name="a", start=0, length=16)
    b = Signal(name="b", start=8, length=16)
    with pytest.raises(ValueError, match="overlaps"):
        SignalDB([Message("M", 1, 10, "ECU", (a, b))], 500000, ["ECU"])


def test_dbc_export_contains_every_signal(db):
    dbc = db.to_dbc()
    for msg in db.messages:
        assert f"BO_ {msg.id} {msg.name}:" in dbc
        for s in msg.signals:
            assert f" SG_ {s.name} :" in dbc
    assert " SG_ steer : 0|16@1- (0.1,0)" in dbc
