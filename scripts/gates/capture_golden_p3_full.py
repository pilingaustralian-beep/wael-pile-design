# capture_golden_p3_full.py - Phase 3 / T1 prep: capture the FULL
# action_calculate response SHA-256 (byte-stable) from the PRE-EDIT engine
# (main @ 01bb2c0) so the no-group-key byte-parity gate of the Phase-3 group
# wiring can prove that payloads WITHOUT the group key produce byte-identical
# responses. The fingerprint layer of golden_v330.json (gates_t3 g1) stays as
# the second, finer-grained layer.
# Run from repo root:  python3 scripts/gates/capture_golden_p3_full.py
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.join(os.getcwd(), "api"))

import index  # noqa: E402  (api/index.py - pre-edit v3.3.0 engine)
from capture_golden_v330 import GOLDEN_PAYLOADS  # noqa: E402


def main():
    out = {}
    for key, payload in GOLDEN_PAYLOADS.items():
        resp = index.action_calculate(json.loads(json.dumps(payload)))
        blob = json.dumps(resp, sort_keys=True, allow_nan=False)
        out[key] = {
            "sha256": hashlib.sha256(blob.encode()).hexdigest(),
            "keys": sorted(resp.keys()),
        }
    dst = os.path.join(os.path.dirname(__file__), "golden_p3_full.json")
    with open(dst, "w") as fh:
        json.dump(out, fh, indent=2, sort_keys=True)
    print(json.dumps(out, indent=2, sort_keys=True))
    print("saved ->", dst)


if __name__ == "__main__":
    main()
