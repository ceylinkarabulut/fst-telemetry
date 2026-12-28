"""The exported DBC, read back with an independent decoder (cantools)."""
import cantools
import numpy as np
import pytest

from fsttelem.signals import SignalDB


@pytest.fixture(scope="module")
def db():
    return SignalDB.load()


@pytest.fixture(scope="module")
def dbc(db):
    return cantools.database.load_string(db.to_dbc(), "dbc", strict=True)


def test_messages_survive_the_export(db, dbc):
    assert {m.frame_id for m in dbc.messages} == set(db.by_id)
    for m in dbc.messages:
        ours = db.by_id[m.frame_id]
        assert (m.name, m.length, m.senders) == (ours.name, ours.dlc, [ours.sender])
        assert m.cycle_time == pytest.approx(1000 / ours.rate_hz, abs=0.5)


def test_signals_survive_the_export(db, dbc):
    exported = {s.name: s for m in dbc.messages for s in m.signals}
    assert set(exported) == set(db.signals)
    for name, s in exported.items():
        ours = db.signals[name]
        assert (s.unit or "") == ours.unit, name
        assert (s.comment or "") == ours.desc, name
        if ours.min is not None and ours.max is not None:
            assert (s.minimum, s.maximum) == (ours.min, ours.max), name


def test_cantools_decodes_the_same_values(db, dbc):
    rng = np.random.default_rng(0)
    for msg in db.messages:
        # random payloads reach every bit, also the sign bits
        for data in rng.integers(0, 256, size=(200, msg.dlc), dtype=np.uint8):
            ours = msg.decode_bytes(data.tobytes())
            theirs = dbc.decode_message(msg.id, data.tobytes())
            assert ours == pytest.approx(theirs), msg.name


def test_cantools_encodes_the_same_frames(db, dbc):
    rng = np.random.default_rng(1)
    for msg in db.messages:
        for _ in range(50):
            # start from raw values, so that both sides round the same way
            word = msg.encode({s.name: rng.uniform(s.min, s.max) for s in msg.signals})
            values = {k: float(v[0]) for k, v in msg.decode(word).items()}
            assert dbc.encode_message(msg.id, values) == msg.encode_bytes(values), msg.name
