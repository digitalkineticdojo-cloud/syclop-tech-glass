#!/usr/bin/env python3
import json
import os
import shutil
import socket
import sqlite3
import sys
import threading
import time

REPO_DIR = "/home/davidduddingtriple6/syclop-tech-glass"
sys.path.insert(0, REPO_DIR)

from eip_gate import EIPGate, MorphologicalPlasticityGate

SHM_DB = "/dev/shm/syclop_ekg.db"
OUT_DB = os.path.join(REPO_DIR, "logs/sweep_002.db")
PEER_IP = "192.168.1.147"  # skntthr1
TICK_NS = 125_000_000      # 8.0 Hz (125 ms)
TOTAL_TICKS = 1440         # 180 s macro-cycle

peer_state = {"rtt_us": -1, "running": True}

def peer_probe_worker(ip, port=22, timeout=0.08):
    """Non-blocking background probe to skntthr1 (~1 Hz) off the 8.0 Hz critical path."""
    while peer_state["running"]:
        t0 = time.monotonic_ns()
        try:
            with socket.create_connection((ip, port), timeout=timeout):
                peer_state["rtt_us"] = (time.monotonic_ns() - t0) // 1000
        except OSError:
            peer_state["rtt_us"] = -1
        time.sleep(1.0)

def init_db():
    for suffix in ("", "-wal", "-shm"):
        path = SHM_DB + suffix
        if os.path.exists(path):
            os.remove(path)
    conn = sqlite3.connect(SHM_DB)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=OFF;")
    conn.execute("""
        CREATE TABLE telemetry_ekg (
            tick_id        INTEGER PRIMARY KEY,
            step_label     TEXT,
            mono_ns        INTEGER,
            jitter_us      INTEGER,
            gate_exec_us   INTEGER,
            peer_rtt_us    INTEGER,
            boundary_op    TEXT,
            morphed_token  TEXT,
            gate_state     TEXT,
            ds_parity      INTEGER,
            llh_event      TEXT
        );
    """)
    conn.commit()
    return conn

def evaluate_live_tether(payload_raw, valid_hash, tick_delta_ms):
    """
    Executes live EIPGate + MorphologicalPlasticityGate parity verification
    under deterministic ingress and cadence invariants.
    """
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

    if tick_delta_ms < 62.5:  # LLH-04 cadence squeeze (>16 Hz)
        gate = EIPGate(state=False)
        gate.evaluate()
        return "REJECT_INVAR", "ERR_CADENCE", 0

    ops = frame.get("ops", [])
    if len(ops) > 3:  # LLH-01 loop flood
        return "HOLD_UUI", "FLOOD_HELD", 0

    if len(ops) > 1 and "WALLET" in ops and "OUTBOUND" in ops:  # LLH-02 boundary collision
        return "HOLD_UUI", "COLLISION_HELD", 0

    # Nominal execution through live EIPGate & MorphologicalPlasticityGate
    gate = EIPGate(state=True)
    if not gate.evaluate():
        return "REJECT_INVAR", "ERR_BARRIER", 0

    subj = frame.get("subject_tensor", {"number": "singular", "person": 3})
    base_tok = frame.get("token", "tick")
    morphed, parity_ok = EIPGate.deform_and_check(subj, base_tok)

    if not parity_ok:
        return "REJECT_INVAR", morphed, 1

    return "PASS", morphed, 0

def main():
    conn = init_db()
    cur = conn.cursor()
    valid_hash = "SHA256:DOUGLAS_SKNTTHR1_LOCKED"

    probe_thread = threading.Thread(target=peer_probe_worker, args=(PEER_IP,), daemon=True)
    probe_thread.start()
    time.sleep(0.15)

    t_start = time.monotonic_ns()
    for tick in range(1, TOTAL_TICKS + 1):
        target_ns = t_start + (tick * TICK_NS)
        step_label = "STEP0_ASYNC_FLOOR" if tick <= 720 else "STEP1_LIVE_LLH"

        llh_event = None
        boundary_op = "NONE"
        tick_delta_ms = 125.0

        # Alternate singular/plural subject tensors to exercise MorphologicalPlasticityGate
        if tick % 2 == 1:
            subj = {"number": "singular", "person": 3}
            tok = "sync"
        else:
            subj = {"number": "plural", "person": 3}
            tok = "packet"

        payload = json.dumps({
            "tick": tick,
            "state_hash": valid_hash,
            "ops": ["HEARTBEAT"],
            "subject_tensor": subj,
            "token": tok
        })

        if tick > 720 and tick % 80 == 0:
            boundary_op = "PROFILE_READ"
            payload = json.dumps({
                "tick": tick,
                "state_hash": valid_hash,
                "ops": ["PROFILE_READ"],
                "subject_tensor": {"number": "singular", "person": 3},
                "token": "verify"
            })

        # All 5 Larry Lamb Hammer (LLH) Fault Scenarios
        if tick == 820:
            llh_event = "LLH-01:LOOP_FLOOD"
            boundary_op = "BURST_8X"
            payload = json.dumps({"tick": tick, "state_hash": valid_hash, "ops": ["SYNC"] * 8})
        elif tick == 940:
            llh_event = "LLH-02:BOUNDARY_COLLISION"
            boundary_op = "WALLET+OUTBOUND"
            payload = json.dumps({"tick": tick, "state_hash": valid_hash, "ops": ["WALLET", "OUTBOUND"]})
        elif tick == 1060:
            llh_event = "LLH-03:STALE_STATE_HASH"
            boundary_op = "SYNC"
            payload = json.dumps({"tick": tick, "state_hash": "SHA256:STALE_000", "ops": ["SYNC"]})
        elif tick == 1180:
            llh_event = "LLH-04:CADENCE_SQUEEZE"
            boundary_op = "SUB_TAU_BURST"
            tick_delta_ms = 18.0
            payload = json.dumps({"tick": tick, "state_hash": valid_hash, "ops": ["HEARTBEAT"], "dt_ms": 18.0})
        elif tick == 1300:
            llh_event = "LLH-05:MALFORMED_FRAME"
            boundary_op = "OFF_DEV"
            payload = '{"tick": 1300, "state_hash": TRUNCATED'

        g0 = time.monotonic_ns()
        gate_state, morphed_token, ds_parity = evaluate_live_tether(payload, valid_hash, tick_delta_ms)
        gate_exec_us = (time.monotonic_ns() - g0) // 1000

        now_ns = time.monotonic_ns()
        jitter_us = (now_ns - target_ns) // 1000

        cur.execute(
            "INSERT INTO telemetry_ekg VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (tick, step_label, now_ns, jitter_us, gate_exec_us, peer_state["rtt_us"],
             boundary_op, morphed_token, gate_state, ds_parity, llh_event)
        )
        if tick % 8 == 0:
            conn.commit()

        sleep_ns = (t_start + ((tick + 1) * TICK_NS)) - time.monotonic_ns()
        if sleep_ns > 0:
            time.sleep(sleep_ns / 1_000_000_000)

    peer_state["running"] = False
    conn.commit()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
    if os.path.exists(OUT_DB):
        os.remove(OUT_DB)
    dst = sqlite3.connect(OUT_DB)
    conn.backup(dst)
    dst.close()
    conn.close()
    print(f"\n[COMPLETE] Sweep 002 (1,440 ticks) saved to {OUT_DB}")

if __name__ == "__main__":
    main()
