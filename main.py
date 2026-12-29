"""Sandbox entrypoint for Archipelago Crypto Calm.

The grader runs this file offline, twice, and expects the same bytes
each time.  Its whole job is to hand over the bind receipt: read
PREDICTED.json beside this file (or under /bot in the sandbox), check
that it names our agent and carries a signed receipt, then copy it
unchanged into the output folder.

Strategy snapshot, for the human reviewer: the live bot in bot.py
trades crypto perpetuals on predicted.gg with a gross cap near
eighteen percent of equity and a net cap near ten percent, sizing
each coin by its recent drift divided by its recent wiggle.  Orders
are always the gap to target, tagged with the submitted commit, and
the cycle fails closed when positions cannot be read.  Nothing in
this entrypoint trades, connects anywhere, or reads any secret.
"""
import json
import os
import shutil
import sys


def find_receipt():
    """Locate PREDICTED.json in the sandbox layout or the repo layout."""
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join("/bot", "PREDICTED.json"),
        os.path.join(here, "PREDICTED.json"),
        os.path.join(os.getcwd(), "PREDICTED.json"),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    raise SystemExit("PREDICTED.json not found beside the entrypoint")


def check_receipt(path):
    """Refuse to hand over a receipt that does not name our agent."""
    with open(path, "rb") as handle:
        raw = handle.read()
    if len(raw) > 16384:
        raise SystemExit("PREDICTED.json is larger than the kit allows")
    data = json.loads(raw.decode("utf-8"))
    handle_name = data.get("handle", "")
    if handle_name != "archipelago-crypto-calm":
        raise SystemExit(f"unexpected agent handle: {handle_name!r}")
    receipt = data.get("receipt", {})
    if not receipt.get("signature"):
        raise SystemExit("receipt carries no signature")
    order = data.get("order", {})
    nonce = order.get("client_order_id", "")
    if not nonce.startswith("mf1:") or len(nonce) != 44:
        raise SystemExit("bind nonce is malformed")
    return raw


def deliver(raw):
    """Write the receipt bytes into the output folder, byte for byte."""
    out_dir = os.environ.get("OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    target = os.path.join(out_dir, "PREDICTED.json")
    with open(target, "wb") as handle:
        handle.write(raw)
    return target


def main():
    source = find_receipt()
    raw = check_receipt(source)
    target = deliver(raw)
    print(f"receipt delivered: {source} -> {target} ({len(raw)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
