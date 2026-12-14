#!/usr/bin/env python3
import os
import sqlite3
import time

SHM_DB = "/dev/shm/syclop_ekg.db"

def render_trace(jitter_us, gate_state, llh_event):
    abs_ms = abs(jitter_us) / 1000.0
    if llh_event or gate_state != "PASS":
        return f"\033[91m──▲▲▲── [{gate_state}] {llh_event or ''}\033[0m"
    if abs_ms < 1.0:
        return "\033[92m──▲──\033[0m"
    elif abs_ms < 3.0:
        return "\033[93m──▲▲──\033[0m"
    return "\033[91m──▲▲▲──\033[0m"

def main():
    print("Waiting for /dev/shm/syclop_ekg.db ...")
    while not os.path.exists(SHM_DB):
        time.sleep(0.1)

    # Wait until telemetry_ekg table is committed
    while True:
        try:
            conn = sqlite3.connect(f"file:{SHM_DB}?mode=ro", uri=True)
            conn.execute("SELECT 1 FROM telemetry_ekg LIMIT 1").fetchone()
            break
        except sqlite3.OperationalError:
            time.sleep(0.1)

    last_tick = 0
    print("TICK | STEP              | JITTER   | GATE | MORPH    | skntthr1 | dS | GATE         | EKG TRACE")
    print("-" * 105)

    while True:
        rows = conn.execute(
            "SELECT tick_id, step_label, jitter_us, gate_exec_us, morphed_token, peer_rtt_us, ds_parity, gate_state, llh_event "
            "FROM telemetry_ekg WHERE tick_id > ? ORDER BY tick_id ASC",
            (last_tick,)
        ).fetchall()

        for tick_id, step, jit_us, g_us, morph, rtt_us, ds, gate, llh in rows:
            last_tick = tick_id
            if tick_id % 4 == 0 or llh is not None or gate != "PASS" or tick_id in (1, 720, 721, 1440):
                rtt_str = f"{rtt_us/1000:5.1f}ms" if rtt_us >= 0 else "OFFLINE"
                trace = render_trace(jit_us, gate, llh)
                print(f"{tick_id:04d} | {step:<17} | {jit_us/1000:+6.2f}ms | {g_us:3d}u | {morph:<8} | {rtt_str:>8} |  {ds} | {gate:<12} | {trace}")

        if last_tick >= 1440:
            print("-" * 105)
            print("SWEEP 002 COMPLETE (1,440 ticks). Ready for summary.")
            break
        time.sleep(0.12)

if __name__ == "__main__":
    main()
