import warnings

import numpy as np
import pytest

from fsttelem import logfile


def test_bad_lines_are_skipped_not_fatal(tmp_path):
    path = tmp_path / "mixed.log"
    path.write_text(
        "(1.000000) can0 100#1122334455667788\n"
        "(1.001000) can0 100#R\n"                       # remote frame
        "(1.002000) can0 100##1AABBCCDDEEFF0011223344\n"  # CAN FD
        "(1.003000) can0 101#XYZ\n"                     # garbage
        "\n"
        "(1.004000) can0 18FF0001#0102\n"               # 29-bit id, short frame
    )
    with pytest.warns(UserWarning, match="skipped 3"):
        ts, ids, words = logfile.read_log(path)
    assert list(ids) == [0x100, 0x18FF0001]
    assert words[1] == 0x0201


def test_frames_are_sorted_by_time(tmp_path):
    path = tmp_path / "unsorted.log"
    path.write_text(
        "(2.0) can0 100#01\n"
        "(1.0) can1 100#02\n"
    )
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        ts, ids, words = logfile.read_log(path)
    assert np.all(np.diff(ts) >= 0)
    assert list(words) == [2, 1]
