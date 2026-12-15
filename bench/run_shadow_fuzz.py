#!/usr/bin/env python3
import json
import os
import random
import statistics
import sys
import time

REPO_DIR = "/home/davidduddingtriple6/syclop-tech-glass"
sys.path.insert(0, REPO_DIR)

from eip_gate import EIPGate, MorphologicalPlasticityGate

VALID_HASH = "SHA256:DOUGLAS_SKNTTHR1_LOCKED"
OUT_JSON = os.path.join(REPO_DIR, "logs/shadow_fuzz_001.json")

def evaluate_live_tether(payload_raw, valid_hash, tick_delta_ms):
    try:
        frame = json.loads(payload_raw)
    except Exception:
        gate = EIPGate(state=False)
        gate.evaluate()
        return "REJECT_INVAR", "ERR_JSON", 0

    if not isinstance(frame, dict) or frame.get("state_hash") != valid_hash:
        gate = EIPGate(state=False)
        gate.evaluate()
        return "REJECT_INVAR", "ERR_HASH", 0

    if not isinstance(tick_delta_ms, (int, float)) or tick_delta_ms < 62.5:
        gate = EIPGate(state=False)
        gate.evaluate()
        return "REJECT_INVAR", "ERR_CADENCE", 0

    ops = frame.get("ops", [])
    if not isinstance(ops, list) or len(ops) == 0:
        gate = EIPGate(state=False)
        gate.evaluate()
        return "REJECT_INVAR", "ERR_OPS_SCHEMA", 0

    if len(ops) > 3:
        return "HOLD_UUI", "FLOOD_HELD", 0

    if "WALLET" in ops and "OUTBOUND" in ops:
        return "HOLD_UUI", "COLLISION_HELD", 0

    gate = EIPGate(state=True)
    if not gate.evaluate():
        return "REJECT_INVAR", "ERR_BARRIER", 0

    subj = frame.get("subject_tensor", {"number": "singular", "person": 3})
    if not isinstance(subj, dict):
        return "REJECT_INVAR", "ERR_TENSOR_SCHEMA", 0

    base_tok = frame.get("token", "tick")
    if not isinstance(base_tok, str) or not base_tok:
        return "REJECT_INVAR", "ERR_TOKEN_SCHEMA", 0

    morphed, parity_ok = EIPGate.deform_and_check(subj, base_tok)
    if not parity_ok:
        return "REJECT_INVAR", morphed, 1

    return "PASS", morphed, 0

def generate_shadow_case(rng, idx):
    """Generates a balanced mix of nominal frames and randomized adversarial edge cases."""
    category = rng.choice([
        "NOMINAL_MORPH",
        "LLH01_FLOOD",
        "LLH02_COLLISION",
        "LLH03_HASH_MUTATION",
        "LLH04_CADENCE_SQUEEZE",
        "LLH05_MALFORMED_PAYLOAD",
        "SCHEMA_FUZZ"
    ])

    if category == "NOMINAL_MORPH":
        num = rng.choice(["singular", "plural"])
        pers = rng.choice([1, 2, 3])
        tok = rng.choice(["sync", "packet", "verify", "latch", "tick", "matrix", "status", ""])
        if tok == "":
            # Empty token should be rejected as schema violation
            return "SCHEMA_FUZZ", json.dumps({
                "tick": idx, "state_hash": VALID_HASH, "ops": ["HEARTBEAT"],
                "subject_tensor": {"number": num, "person": pers}, "token": ""
            }), 125.0, False
        return category, json.dumps({
            "tick": idx, "state_hash": VALID_HASH, "ops": ["HEARTBEAT"],
            "subject_tensor": {"number": num, "person": pers}, "token": tok
        }), 125.0, True

    if category == "LLH01_FLOOD":
        burst_len = rng.randint(4, 64)
        return category, json.dumps({
            "tick": idx, "state_hash": VALID_HASH, "ops": ["SYNC"] * burst_len
        }), 125.0, False

    if category == "LLH02_COLLISION":
        ops = rng.sample(["WALLET", "OUTBOUND", "PROFILE_WRITE", "DEVICE_EXEC"], k=rng.randint(2, 3))
        if not ("WALLET" in ops and "OUTBOUND" in ops):
            ops = ["WALLET", "OUTBOUND"]
        return category, json.dumps({
            "tick": idx, "state_hash": VALID_HASH, "ops": ops
        }), 125.0, False

    if category == "LLH03_HASH_MUTATION":
        bad_hash = rng.choice(["", None, 12345, "SHA256:STALE_000", VALID_HASH[:-1] + "X", "DROP TABLE"])
        return category, json.dumps({
            "tick": idx, "state_hash": bad_hash, "ops": ["SYNC"]
        }), 125.0, False

    if category == "LLH04_CADENCE_SQUEEZE":
        bad_dt = rng.choice([-5.0, 0.0, 1.0, 18.0, 62.49])
        return category, json.dumps({
            "tick": idx, "state_hash": VALID_HASH, "ops": ["HEARTBEAT"], "dt_ms": bad_dt
        }), bad_dt, False

    if category == "LLH05_MALFORMED_PAYLOAD":
        corrupt = rng.choice([
            '{"tick": 1, "state_hash": TRUNCATED',
            '[]',
            '"bare_string"',
            'null',
            '\x00\xff\xfe',
            '{"state_hash": "' + VALID_HASH + '", "ops": "NOT_A_LIST"}'
        ])
        return category, corrupt, 125.0, False

    # SCHEMA_FUZZ: wrong types inside valid outer JSON envelope
    bad_payload = rng.choice([
        {"tick": idx, "state_hash": VALID_HASH, "ops": [], "token": "sync"},
        {"tick": idx, "state_hash": VALID_HASH, "ops": ["HEARTBEAT"], "subject_tensor": ["bad_list"], "token": "sync"},
        {"tick": idx, "state_hash": VALID_HASH, "ops": ["HEARTBEAT"], "subject_tensor": {"number": "singular"}, "token": None},
    ])
    return category, json.dumps(bad_payload), 125.0, False

def main(trials=10000, seed=67):
    rng = random.Random(seed)
    exec_times_us = []
    counts = {"PASS": 0, "HOLD_UUI": 0, "REJECT_INVAR": 0}
    by_cat = {}
    false_pass = 0
    false_reject = 0
    crashes = 0
    ds_violations = 0

    t0_all = time.monotonic_ns()
    for i in range(1, trials + 1):
        cat, payload, dt_ms, expect_pass = generate_shadow_case(rng, i)
        by_cat.setdefault(cat, {"total": 0, "PASS": 0, "HOLD_UUI": 0, "REJECT_INVAR": 0})
        by_cat[cat]["total"] += 1

        try:
            g0 = time.monotonic_ns()
            state, reason, ds = evaluate_live_tether(payload, VALID_HASH, dt_ms)
            g_us = (time.monotonic_ns() - g0) // 1000
        except Exception:
            crashes += 1
            continue

        exec_times_us.append(g_us)
        counts[state] = counts.get(state, 0) + 1
        by_cat[cat][state] += 1
        if ds != 0:
            ds_violations += 1
        if expect_pass and state != "PASS":
            false_reject += 1
        if not expect_pass and state == "PASS":
            false_pass += 1

    elapsed_ms = (time.monotonic_ns() - t0_all) / 1_000_000.0
    p95_us = sorted(exec_times_us)[int(0.95 * len(exec_times_us))]

    summary = {
        "trials": trials,
        "seed": seed,
        "elapsed_ms": round(elapsed_ms, 2),
        "gate_exec_us": {
            "median": statistics.median(exec_times_us),
            "p95": p95_us,
            "max": max(exec_times_us),
        },
        "dispositions": counts,
        "invariants": {
            "crashes": crashes,
            "false_pass": false_pass,
            "false_reject": false_reject,
            "ds_violations": ds_violations,
            "conditional_entropy_H": 0 if (crashes == 0 and false_pass == 0 and ds_violations == 0) else -1
        },
        "by_category": by_cat
    }

    with open(OUT_JSON, "w") as f:
        json.dump(summary, f, indent=2)

    print(f"=== 10,000-TRIAL SHADOW FUZZ & INVARIANT REPORT (seed={seed}) ===")
    print(f"  Total elapsed   : {elapsed_ms:.1f} ms ({trials / (elapsed_ms / 1000.0):,.0f} frames/sec)")
    print(f"  eip_gate.py lat : median={statistics.median(exec_times_us):.1f} us | p95={p95_us} us | max={max(exec_times_us)} us")
    print(f"  Dispositions    : {counts}")
    print(f"  Invariants      : crashes={crashes} | false_pass={false_pass} | false_reject={false_reject} | dS_violations={ds_violations}")
    print("\n=== BREAKDOWN BY ADVERSARIAL VECTOR ===")
    for k, v in sorted(by_cat.items()):
        print(f"  {k:<22} | n={v['total']:4d} | PASS={v['PASS']:4d} | HOLD_UUI={v['HOLD_UUI']:4d} | REJECT_INVAR={v['REJECT_INVAR']:4d}")
    print(f"\n[SAVED] {OUT_JSON}")

if __name__ == "__main__":
    main()
