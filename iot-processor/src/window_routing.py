"""Stable routing for one prediction per eligible source-time window."""

import hashlib


def window_role(seed, ratio, machine_id, recording_id, window_end):
    """Repeat the assignment across replays of the same recording and seed."""
    key = f"{seed}:{machine_id}:{recording_id}:{window_end}".encode()
    draw = int.from_bytes(hashlib.sha256(key).digest()[:8], "big") / 2**64
    return "champion" if draw < ratio else "challenger"
