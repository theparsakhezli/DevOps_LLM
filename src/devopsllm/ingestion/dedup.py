"""Deduplication: exact (sha256) and near-duplicate (MinHash + LSH).

MinHash signatures are computed once per *new* chunk (vectorised with numpy over
character 5-gram hashes) and stored, so the LSH pass over 100k+ chunks is cheap.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable

import numpy as np
import numpy.typing as npt

NUM_PERM = 128
BANDS = 32  # 32 bands × 4 rows → ~0.9 Jaccard threshold region
ROWS = NUM_PERM // BANDS
SHINGLE = 5
_MERSENNE = np.uint64((1 << 61) - 1)
_rng = np.random.default_rng(0x5EED)
_A = _rng.integers(1, (1 << 61) - 1, size=NUM_PERM, dtype=np.uint64)
_B = _rng.integers(0, (1 << 61) - 1, size=NUM_PERM, dtype=np.uint64)

Signature = npt.NDArray[np.uint32]


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip()


def minhash(text: str) -> Signature:
    data = np.frombuffer(normalise(text).encode("utf-8"), dtype=np.uint8).astype(np.uint64)
    if data.size < SHINGLE:
        data = np.pad(data, (0, SHINGLE - data.size))
    # polynomial rolling hash of each 5-byte window (fits in 64 bits, wraps harmlessly)
    n = data.size - SHINGLE + 1
    h = np.zeros(n, dtype=np.uint64)
    for k in range(SHINGLE):
        h = h * np.uint64(257) + data[k : k + n]
    h = np.unique(h & np.uint64(0xFFFFFFFF))
    # (a*x + b) mod p for every permutation; uint64 overflow is acceptable as a hash family
    with np.errstate(over="ignore"):
        perm = (_A[:, None] * h[None, :] + _B[:, None]) % _MERSENNE
    return (perm.min(axis=1) & np.uint64(0xFFFFFFFF)).astype(np.uint32)


def signature_to_bytes(sig: Signature) -> bytes:
    return sig.astype("<u4").tobytes()


def signature_from_bytes(b: bytes) -> Signature:
    return np.frombuffer(b, dtype="<u4").astype(np.uint32)


def jaccard_estimate(a: Signature, b: Signature) -> float:
    return float(np.mean(a == b))


def find_near_duplicates(
    items: Iterable[tuple[int, str, Signature]], threshold: float = 0.9
) -> dict[int, int]:
    """items: (id, group_key, signature) in *priority order* (canonical first).

    Returns {duplicate_id: canonical_id}. Only items in the same group (e.g. same
    software) are compared.
    """
    buckets: dict[tuple[str, int, bytes], list[int]] = defaultdict(list)
    sigs: dict[int, Signature] = {}
    dup_of: dict[int, int] = {}
    for item_id, group, sig in items:
        sigs[item_id] = sig
        candidates: set[int] = set()
        keys = []
        for band in range(BANDS):
            key = (group, band, sig[band * ROWS : (band + 1) * ROWS].tobytes())
            keys.append(key)
            candidates.update(buckets.get(key, ()))
        best = None
        for cand in sorted(candidates):
            canon = dup_of.get(cand, cand)
            if jaccard_estimate(sig, sigs[canon]) >= threshold:
                best = canon
                break
        if best is not None:
            dup_of[item_id] = best
        else:
            for key in keys:
                buckets[key].append(item_id)
    return dup_of
