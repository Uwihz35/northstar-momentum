"""Northstar Momentum sandbox entrypoint (predicted-crypto-race-01).

The grader sandbox has no network and no secrets, so this file does one
job only: hand the bind proof (PREDICTED.json) to the output folder.
The version that actually traded on predicted.gg was commit
44c4a695 (22 Dec 19:42 WIB). python/bot.py in this commit is a
fresh in-window rewrite (23 Dec 08:58 WIB) with the same strategy
and caps; it has not traded. Nothing here places orders.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def locate_bind_file() -> Path:
    """Find PREDICTED.json next to this entrypoint or in MAKEFUN_BOT_DIR."""
    candidates = []
    env_dir = os.environ.get("MAKEFUN_BOT_DIR")
    if env_dir:
        candidates.append(Path(env_dir) / "PREDICTED.json")
    candidates.append(Path(__file__).resolve().parent / "PREDICTED.json")
    candidates.append(Path("/bot/PREDICTED.json"))
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError(
        "PREDICTED.json not found in: " + ", ".join(str(c) for c in candidates)
    )


def read_bind_proof(path: Path) -> dict:
    """Parse and sanity-check the bind proof before copying it out."""
    proof = json.loads(path.read_text(encoding="utf-8"))
    handle = proof.get("handle")
    order = proof.get("order") or {}
    receipt = proof.get("receipt") or {}
    if not handle:
        raise ValueError("bind proof is missing its agent handle")
    if order.get("id") != receipt.get("order_id"):
        raise ValueError("bind order id does not match the signed receipt")
    if not str(order.get("client_order_id", "")).startswith("mf1:"):
        raise ValueError("bind order is not tagged with the mf1 nonce")
    return proof


def main() -> int:
    try:
        source = locate_bind_file()
        proof = read_bind_proof(source)
    except (OSError, ValueError) as exc:
        print(f"bind proof unusable: {exc}", file=sys.stderr)
        return 1

    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    output_dir.mkdir(parents=True, exist_ok=True)
    destination = output_dir / "PREDICTED.json"
    # Re-serialise the parsed proof so the output is canonical JSON,
    # byte-stable regardless of how the repo copy was formatted.
    destination.write_text(
        json.dumps(proof, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"bind proof for {proof['handle']} written to {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
