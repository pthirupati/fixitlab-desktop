"""The device layer shared by the GPU consoles: catalog facts, the NVIDIA device record and one provider per vendor.

A provider owns its vendor's strings. State lives inside the engine's own session dict (no storage of its own), reached
through `load_fleet` / `save_fleet` so a shared state store can replace that later in one place.
"""
from __future__ import annotations


def load_fleet(S: dict) -> dict | None:
    """The non-NVIDIA node record of a session, or None for the NVIDIA node model (`S["gpus"]`)."""
    return S.get("fleet")


def save_fleet(S: dict, node: dict) -> None:
    S["fleet"] = node
