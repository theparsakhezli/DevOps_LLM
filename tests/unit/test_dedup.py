from __future__ import annotations

from devopsllm.ingestion.dedup import (
    find_near_duplicates,
    jaccard_estimate,
    minhash,
    signature_from_bytes,
    signature_to_bytes,
)

BASE = (
    "To publish a container port to the host, use the -p flag with docker run. "
    "The format is host_port:container_port. By default Docker binds to all interfaces, "
    "so restrict it with 127.0.0.1:8080:80 when the service must stay local. " * 3
)


def test_identical_and_roundtrip() -> None:
    a = minhash(BASE)
    assert jaccard_estimate(a, minhash(BASE)) == 1.0
    assert (signature_from_bytes(signature_to_bytes(a)) == a).all()


def test_whitespace_and_case_insensitive() -> None:
    assert jaccard_estimate(minhash(BASE), minhash(BASE.upper().replace(" ", "  "))) == 1.0


def test_near_vs_different() -> None:
    near = BASE.replace("By default", "Out of the box")
    other = "PromQL selects time series by metric name and label matchers like {job='api'}. " * 4
    assert jaccard_estimate(minhash(BASE), minhash(near)) > 0.8
    assert jaccard_estimate(minhash(BASE), minhash(other)) < 0.2


def test_find_near_duplicates_respects_group_and_priority() -> None:
    near = BASE + " Note."
    items = [
        (1, "docker", minhash(BASE)),  # canonical (first = highest priority)
        (2, "docker", minhash(near)),
        (3, "kubernetes", minhash(near)),  # different software: never merged
        (4, "docker", minhash("completely unrelated text about systemd unit files " * 5)),
    ]
    assert find_near_duplicates(items) == {2: 1}
