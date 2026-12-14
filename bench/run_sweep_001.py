#!/usr/bin/env python3
import json
import os
import shutil
import socket
import sqlite3
import time

SHM_DB = "/dev/shm/syclop_ekg.db"
OUT_DB = "/home/davidduddingtriple6/syclop-tech-glass/logs/sweep_001.db"
PEER_IP = "192.168.1.147"  # skntthr1
TICK_NS = 125_000_000      # 8.0 Hz (125 ms)
TOTAL_TICKS = 1440         # 180 s macro-cycle (two 90s tau windows)

def init_db():
    if os.path.exists(SHM_DB):
        os.remove(SHM_DB)
    conn = sqlite3.connect(SHM_DB)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=OFF;")
    conn.execute("""
        CREATE TABLE telemetry_ekg (
            tick_id       INTEGER PRIMARY KEY,
            step_label    TEXT,
            mono_ns       INTEGER,
            jitter_us     INTEGER,
            peer_rtt_us   INTEGER,
            boundary_op   TEXT,
            gate_state    TEXT,
            ds_parity     INTEGER,
            recompute_cnt INTEGER,
            alert_cnt     INTEGER,
            llh_event     TEXT
        );
    """)
    conn.commit()
    return conn

def check_peer_tcp(ip, port=22, timeout=0.04):
    t0 = time.monotonic_ns()
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return (time.monotonic_ns() - t0) // 1000
    except OSError:
        return -1

def evaluate_gate(payload_raw, state_hash):
    try:
        frame = json.loads(payload_raw)
    except Exception:
        return "REJECT_INVAR", 0, 0, 0

    if frame.get("state_hash") != state_hash:
        return "REJECT_INVAR", 0, 0, 0

    ops = frame.get("ops", [])
    if len(ops) > 1 and "WALLET" in ops and "OUTBOUND" in ops:
        return "HOLD_UUI", 0, 0, 0

    return "PASS", 0, 0, 0

def main():
    conn = init_db()
    cur = conn.cursor()
    valid_hash = "SHA256:DOUGLAS_SKNTTHR1_LOCKED"
    last_rtt_us = 0

    t_start = time.monotonic_ns()
    for tick in range(1, TOTAL_TICKS + 1):
        target_ns = t_start + (tick * TICK_NS)
        step_label = "STEP0_FLOOR" if tick <= 720 else "STEP1_KNUCKLEBALL"

        if tick % 8 == 1:
            last_rtt_us = check_peer_tcp(PEER_IP)

        llh_event = None
        boundary_op = "NONE"
        payload = json.dumps({"tick": tick, "state_hash": valid_hash, "ops": ["HEARTBEAT"]})

        if tick > 720 and tick % 80 == 0:
            boundary_op = "PROFILE_READ"
            payload = json.dumps({"tick": tick, "state_hash": valid_hash, "ops": ["PROFILE_READ"]})

        if tick == 900:
            llh_event = "LLH-05:MALFORMED_FRAME"
            boundary_op = "OFF_DEV"
            payload = '{"tick": 900, "state_hash": TRUNCATED'
        elif tick == 1100:
            llh_event = "LLH-03:STALE_STATE_HASH"
            boundary_op = "SYNC"
            payload = json.dumps({"tick": 1100, "state_hash": "SHA256:STALE_000", "ops": ["SYNC"]})
        elif tick == 1300:
            llh_event = "LLH-02:BOUNDARY_COLLISION"
            boundary_op = "WALLET+OUTBOUND"
            payload = json.dumps({"tick": tick, "state_hash": valid_hash, "ops": ["WALLET", "OUTBOUND"]})

        gate_state, ds_parity, recompute_cnt, alert_cnt = evaluate_gate(payload, valid_hash)

        now_ns = time.monotonic_ns()
        jitter_us = (now_ns - target_ns) // 1000

        cur.execute(
            "INSERT INTO telemetry_ekg VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (tick, step_label, now_ns, jitter_us, last_rtt_us,
             boundary_op, gate_state, ds_parity, recompute_cnt, alert_cnt, llh_event)
        )
        if tick % 8 == 0:
            conn.commit()

        sleep_ns = (t_start + ((tick + 1) * TICK_NS)) - time.monotonic_ns()
        if sleep_ns > 0:
            time.sleep(sleep_ns / 1_000_000_000)

    conn.commit()
    conn.close()
    shutil.copy2(SHM_DB, OUT_DB)
    print(f"\n[COMPLETE] 1,440 ticks saved to {OUT_DB}")

if __name__ == "__main__":
    main()
