# gates_p3_t3.py - Phase 3 / T3 (3-c) acceptance gates.
# Peer-approved set (plan section 3-c, peer spec 2026-12-29):
#   g1  no-group byte-parity (full response SHA vs the golden layers) +
#       no settlement leak without the group key,
#   g2  friction clay + mv: closed forms (z_raft = 2L/3, Delta_sigma(0),
#       first slice) + INDEPENDENT re-derivation of the slice integration,
#   g3  clay via Cc/e0: closed-form first slice + independent total,
#   g4  clay WITHOUT mv/Cc/e0 -> SKIPPED with loud underestimation
#       warning; sand integrated elastically with Es; GWT buoyancy in
#       sigma'_0 (independent loop),
#   g5  end-bearing SOCKET raft: z_raft = rock top + 2/3*L_socket,
#       rock integrated elastically (es supplied),
#   g6  INCOMPRESSIBLE rock stop (raw es absent): integration stops at
#       the rock TOP - never defaulting rock stiffness,
#   g7  profile ends before the 10% criterion -> LOUD LOWER BOUND warning,
#   g8  Tomlinson 1H:4V spread option: raft plan (B_B + L/3)(L_B + L/3),
#   g9  naming discipline + P_group source: settlement block carries
#       P_group_kN (service, == payload vertical) and NO Q_group key,
#   g10 robustness: free layout, 1x1 group (note), unknown spread
#       fallback to 2V:1H with warning,
#   g11 P_group = 0 -> S_group = 0 with an explicit note.
# Run from repo root:  python3 scripts/gates/gates_p3_t3.py
import hashlib
import json
import math
import os
import sys

sys.path.insert(0, os.path.join(os.getcwd(), "api"))
if os.path.join(os.getcwd(), "scripts", "gates") not in sys.path:
    sys.path.insert(0, os.path.join(os.getcwd(), "scripts", "gates"))

import index  # noqa: E402
from capture_golden_v330 import GOLDEN_PAYLOADS  # noqa: E402

RESULTS = []


def gate(num, name, ok, detail=""):
    RESULTS.append((num, name, bool(ok), detail))
    print(("PASS" if ok else "FAIL") + f"  g{num}  {name}"
          + (f"  [{detail}]" if detail else ""))


def close(a, b, tol=1e-6):
    return abs(float(a) - float(b)) <= tol * max(1.0, abs(float(b)))


def payload(geom, layers, settings=None, group=None, loads=None):
    return {
        "geometry": geom,
        "loads": loads or {"vertical": 1800, "tension": 0,
                           "horizontal": 0, "moment": 0},
        "settings": settings or {"fcu": 40, "fy": 460, "fos_geotech": 2.5,
                                 "socket_mode": False},
        "layers": layers,
        "group": group or {"enabled": False},
    }


def run(p):
    return index._compute_all(json.loads(json.dumps(p)))


def run_settlement(layers, geom=None, group=None, loads=None):
    p = payload(geom or CLAY_GEOM, layers,
                group=group if group is not None else dict(GRID_2X2),
                loads=loads)
    return run(p)["group"]["settlement"]


CLAY_GEOM = {"dia": 700, "length": 10.0, "cut_off": 0.0, "ground": 0.0,
             "gwt": -99.0, "cover": 75}
CLAY_MV = {"name": "Clay", "type": "clay", "top": 0, "bottom": 40,
           "gamma": 18, "strength": 60, "coef": 1.0, "es": 15000,
           "mv": 2e-5}
GRID_2X2 = {"enabled": True, "layout": "grid", "nx": 2, "ny": 2,
            "sx_m": 2.0, "sy_m": 2.0, "ex_m": 0.0, "ey_m": 0.0}


# ---------------- independent reference (written FROM the 3-c spec) ----
def ref_sigma(layers, gwt, depth):
    """Independent effective overburden: gamma above GWT, gamma - 9.81
    below (peer spec: engine-consistent sigma'_v), raw layer dicts."""
    s = 0.0
    for l in layers:
        t = l["top"]
        b = min(l["bottom"], depth)
        if b > t:
            if b <= gwt:
                s += (b - t) * l["gamma"]
            elif t >= gwt:
                s += (b - t) * (l["gamma"] - 9.81)
            else:
                s += (gwt - t) * l["gamma"]
                s += (b - gwt) * (l["gamma"] - 9.81)
        if l["bottom"] >= depth:
            break
    return s


def ref_integrate(P, B_r, L_r, z_raft, layers, gwt, compress_of,
                  incompressible=None, profile_bottom=None, dz=1.0):
    """Independent equivalent-raft integration straight from the 3-c spec:
    fixed 1.0 m slices along layer boundaries, stress at slice MIDPOINTS,
    the slice that first reaches dsigma <= 0.10*sigma'_v at its BOTTOM is
    fully included then integration stops; optional incompressible-rock
    stop at the layer top.  compress_of(i, layer, ds, s0, dz) -> mm.
    Returns (S_mm, stop_reason, z_stop)."""
    total = 0.0
    bottom = (profile_bottom if profile_bottom is not None
              else max(l["bottom"] for l in layers))
    for i, l in enumerate(layers):
        z1 = max(l["top"], z_raft)
        z2 = min(l["bottom"], bottom)
        if z2 <= z1:
            continue
        if incompressible and incompressible(i, l):
            return total, "incompressible_rock", z1
        z = z1
        while z < z2 - 1e-12:
            zt = z
            zb = min(z + dz, z2)
            zm = 0.5 * (zt + zb)
            w = zm - z_raft
            ds = P / ((B_r + w) * (L_r + w))
            s0 = ref_sigma(layers, gwt, zm)
            total += compress_of(i, l, ds, s0, zb - zt)
            wb = zb - z_raft
            dsb = P / ((B_r + wb) * (L_r + wb))
            s0b = ref_sigma(layers, gwt, zb)
            if dsb <= 0.10 * s0b:
                return total, "10pct", zb
            z = zb
    return total, "profile_end", bottom


def keys_of(obj):
    ks = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            ks.add(k)
            ks |= keys_of(v)
    elif isinstance(obj, list):
        for v in obj:
            ks |= keys_of(v)
    return ks


# ================================================== g1 no-group parity
def g1():
    with open(os.path.join(os.path.dirname(__file__),
                           "golden_p3_full.json")) as fh:
        golden = json.load(fh)
    ok = True
    det = []
    for key, pl in GOLDEN_PAYLOADS.items():
        resp = index.action_calculate(json.loads(json.dumps(pl)))
        blob = json.dumps(resp, sort_keys=True, allow_nan=False)
        sha = hashlib.sha256(blob.encode()).hexdigest()
        match = sha == golden[key]["sha256"]
        # key-based leak check: the golden responses legitimately carry
        # the single-pile "settlement_mm" keys - only an actual
        # "group"/"settlement" BLOCK key would leak.
        no_leak = ("group" not in resp
                   and "settlement" not in keys_of(resp)
                   and "capacity" not in keys_of(resp))
        ok &= match and no_leak
        det.append(f"{key}: {'match' if match else 'MISMATCH'}")
    gate(1, "no-group byte-parity intact after the 3-c wiring (SHA + no "
            "group/settlement leak)", ok, "; ".join(det))


# =================== g2 friction clay + mv: closed forms + ref total
def g2():
    st = run_settlement([dict(CLAY_MV)])
    P, B, L = 1800.0, 2.7, 2.7
    z_raft = 2.0 * 10.0 / 3.0
    ok = (close(st["P_group_kN"], 1800.0, 1e-12)
          and st["path"] == "friction"
          and close(st["z_raft_m"], round(z_raft, 4), 1e-12)
          and close(st["B_raft_m"], 2.7, 1e-12)
          and close(st["dsigma_raft_kPa"], round(P / (B * L), 4), 1e-12)
          and close(P / (B * L), 246.91358024691357, 1e-12))
    # first slice closed form: [6.6667, 7.6667], mid 7.16667, w = 0.5
    ds1 = P / ((B + 0.5) * (L + 0.5))                 # 175.78125
    dS1 = 2e-5 * ds1 * 1.0 * 1000.0                   # 3.515625 mm
    ok &= close(st["slices"][0]["dsigma_kPa"], round(ds1, 2), 1e-12)
    ok &= close(st["slices"][0]["dS_mm"], round(dS1, 4), 1e-12)
    ok &= st["slices"][0]["model"] == "consolidation_mv"
    S_ref, reason, z_stop = ref_integrate(
        P, B, L, z_raft, [dict(CLAY_MV)], 99.0,
        compress_of=lambda i, l, ds, s0, dz: 2e-5 * ds * dz * 1000.0)
    ok &= (reason == "10pct" and close(z_stop, 13.666667, 1e-4)
           and st["stop"]["reason"] == "10pct"
           and close(st["stop"]["z_stop_m"], round(13.666667, 4), 1e-4)
           and close(st["S_group_mm"], round(S_ref, 3), 1e-9)
           and st["n_slices"] == 7
           and close(S_ref, 9.479498, 1e-6))
    gate(2, "friction clay mv: z_raft = 2L/3 = 6.6667, dsigma(0) = "
            "246.9136 = 1800/7.29, slice1 ds = 175.78/dS = 3.5156 mm, "
            "7 slices, 10% stop @ 13.6667, S = 9.4795 mm (independent "
            "re-derivation)", ok,
         f"S={st['S_group_mm']}, ref={S_ref:.6f}, stop={z_stop:.4f}")


# ============================== g3 clay via Cc/e0
def g3():
    clay_cc = dict(CLAY_MV, mv=None)
    clay_cc.pop("mv")
    clay_cc["Cc"] = 0.4
    clay_cc["e0"] = 1.0
    st = run_settlement([dict(clay_cc)])
    P, B, L = 1800.0, 2.7, 2.7
    z_raft = 2.0 * 10.0 / 3.0
    ds1 = P / ((B + 0.5) * (L + 0.5))
    s01 = 18.0 * (z_raft + 0.5)
    dS1 = (0.4 / (1.0 + 1.0)) * 1.0 * math.log10((s01 + ds1) / s01) * 1000.0
    ok = (st["slices"][0]["model"] == "consolidation_Cc_e0"
          and close(st["slices"][0]["dS_mm"], round(dS1, 4), 1e-9))
    S_ref, reason, _ = ref_integrate(
        P, B, L, z_raft, [dict(clay_cc)], 99.0,
        compress_of=lambda i, l, ds, s0, dz:
            (0.4 / 2.0) * dz * math.log10((s0 + ds) / s0) * 1000.0)
    ok &= (close(st["S_group_mm"], round(S_ref, 3), 1e-9)
           and st["stop"]["reason"] == reason == "10pct"
           and st["n_slices"] == 7)
    gate(3, "clay Cc/e0: slice1 dS = [Cc/(1+e0)]*dz*log10((s0+ds)/s0) = "
            f"{dS1:.4f} mm closed form, 7 slices, total matches the "
            "independent re-derivation", ok,
         f"S={st['S_group_mm']}, ref={S_ref:.6f}")


# ========= g4 clay skipped + sand Es elastic (GWT buoyancy in sigma')
def g4():
    clay_no_params = {"name": "Clay", "type": "clay", "top": 0, "bottom": 8,
                      "gamma": 18, "strength": 60, "coef": 1.0, "es": 15000}
    sand = {"name": "Sand", "type": "sand", "top": 8, "bottom": 40,
            "gamma": 18, "strength": 30, "coef": 20, "es": 20000}
    geom = dict(CLAY_GEOM, gwt=-3.0)
    st = run_settlement([clay_no_params, sand], geom=geom)
    layers = [clay_no_params, sand]
    ok = (st["clay_layers_skipped"] == ["Clay"]
          and any("UNDERESTIMATE" in w for w in st["warnings"])
          and any("skipped_no_mv_Cc_e0" == s["model"]
                  for s in st["slices"] if s["layer"] == "Clay")
          and any(s["model"] == "elastic_Es" and s["layer"] == "Sand"
                  for s in st["slices"]))
    # buoyancy spot check: sigma'_v(10) = 18*3 + (18-9.81)*7 = 111.33
    ok &= close(ref_sigma(layers, 3.0, 10.0), 18 * 3 + 8.19 * 7, 1e-9)
    z_raft = 2.0 * 10.0 / 3.0
    S_ref, reason, z_stop = ref_integrate(
        1800.0, 2.7, 2.7, z_raft, layers, 3.0,
        compress_of=lambda i, l, ds, s0, dz:
            0.0 if l["type"] == "clay" else ds * dz / 20000.0 * 1000.0)
    ok &= (close(st["S_group_mm"], round(S_ref, 3), 1e-9)
           and st["stop"]["reason"] == reason == "10pct"
           and close(st["stop"]["z_stop_m"], round(z_stop, 4), 1e-4))
    gate(4, "clay without mv/Cc/e0 SKIPPED (loud UNDERESTIMATE warning) + "
            "sand elastic Es=20 MPa, sigma'_v buoyant below GWT -3 m "
            "(spot check 111.33 kPa @10 m), totals match the independent "
            "re-derivation", ok,
         f"S={st['S_group_mm']}, ref={S_ref:.6f}, stop={z_stop:.4f}")


# ==================== g5 end-bearing SOCKET raft + elastic rock
def g5():
    sand = {"name": "Sand", "type": "sand", "top": 0, "bottom": 12,
            "gamma": 18, "strength": 30, "coef": 20, "es": 20000}
    rock = {"name": "Rock", "type": "rock", "top": 12, "bottom": 30,
            "gamma": 23, "strength": 5, "es": 500000}
    geom = {"dia": 700, "length": 15.0, "cut_off": 0.0, "ground": 0.0,
            "gwt": -99.0, "cover": 75}
    grp = {"enabled": True, "layout": "grid", "nx": 2, "ny": 2,
           "sx_m": 1.5, "sy_m": 1.5, "ex_m": 0.0, "ey_m": 0.0}
    st = run_settlement([sand, rock], geom=geom, group=grp,
                        loads={"vertical": 1200, "tension": 0,
                               "horizontal": 0, "moment": 0})
    P, B = 1200.0, 2.2
    ok = (st["path"] == "end_bearing_socket"
          and close(st["z_raft_m"], 14.0, 1e-12)          # 12 + 2/3*3
          and close(st.get("L_socket_m"), 3.0, 1e-12)
          and close(st["dsigma_raft_kPa"], round(P / (B * B), 4), 1e-12)
          and all(s["model"] == "rock_elastic_Es" for s in st["slices"]))
    S_ref, reason, z_stop = ref_integrate(
        P, B, B, 14.0, [sand, rock], 99.0,
        compress_of=lambda i, l, ds, s0, dz: ds * dz / 500000.0 * 1000.0)
    ok &= (close(st["S_group_mm"], round(S_ref, 3), 1e-9)
           and st["stop"]["reason"] == reason == "10pct"
           and close(st["stop"]["z_stop_m"], round(z_stop, 4), 1e-4))
    gate(5, "end-bearing socket: z_raft = rock top 12 + 2/3*L_socket 3 = "
            "14.0 m, dsigma(0) = 1200/4.84 = 247.9339 kPa, rock elastic "
            "(es 500 MPa), totals match the independent re-derivation", ok,
         f"S={st['S_group_mm']}, ref={S_ref:.6f}, stop={z_stop:.4f}")


# ==================== g6 incompressible rock stop (raw es absent)
def g6():
    sand = {"name": "Sand", "type": "sand", "top": 0, "bottom": 12,
            "gamma": 18, "strength": 30, "coef": 20, "es": 20000}
    rock = {"name": "Rock", "type": "rock", "top": 12, "bottom": 30,
            "gamma": 23, "strength": 5}          # NO es -> incompressible
    st = run_settlement([sand, rock])
    layers = [sand, rock]
    ok = (st["path"] == "friction"            # toe at 10 m < rock top 12
          and st["stop"]["reason"] == "incompressible_rock"
          and close(st["stop"]["z_stop_m"], 12.0, 1e-12)
          and "'Rock'" in st["stop"]["note"]
          and not any("LOWER BOUND" in w.upper()
                      for w in st["warnings"]))
    z_raft = 2.0 * 10.0 / 3.0
    S_ref, reason, z_stop = ref_integrate(
        1800.0, 2.7, 2.7, z_raft, layers, 99.0,
        compress_of=lambda i, l, ds, s0, dz: ds * dz / 20000.0 * 1000.0,
        incompressible=lambda i, l: l["type"] == "rock")
    ok &= close(st["S_group_mm"], round(S_ref, 3), 1e-9)
    # the rock slices are NEVER integrated (no rock model in the slices)
    ok &= not any(s["layer"] == "Rock" for s in st["slices"])
    gate(6, "incompressible rock (raw es absent): integration stops at the "
            "rock TOP 12.0 m - rock stiffness NEVER defaulted (engine "
            "build would say 25 MPa), sand totals match the independent "
            "re-derivation, no LOWER BOUND warning", ok,
         f"S={st['S_group_mm']}, ref={S_ref:.6f}, stop={z_stop:.4f}")


# ============== g7 profile ends before the 10% criterion -> LOUD warning
def g7():
    clay = dict(CLAY_MV, bottom=9)
    geom = dict(CLAY_GEOM, length=8.0)
    st = run_settlement([clay], geom=geom,
                        loads={"vertical": 1200, "tension": 0,
                               "horizontal": 0, "moment": 0})
    ok = (st["stop"]["reason"] == "profile_end"
          and close(st["stop"]["z_stop_m"], 9.0, 1e-12)
          and any("LOWER BOUND" in w.upper() for w in st["warnings"]))
    S_ref, reason, z_stop = ref_integrate(
        1200.0, 2.7, 2.7, 2.0 * 8.0 / 3.0, [clay], 99.0,
        compress_of=lambda i, l, ds, s0, dz: 2e-5 * ds * dz * 1000.0)
    ok &= (close(st["S_group_mm"], round(S_ref, 3), 1e-9) and reason == "profile_end")
    gate(7, "profile ends at 9.0 m before the 10% decay: LOUD LOWER BOUND "
            "warning + stop reason profile_end, totals match the "
            "independent re-derivation", ok,
         f"S={st['S_group_mm']}, ref={S_ref:.6f}")


# ==================== g8 Tomlinson 1H:4V spread option
def g8():
    grp = dict(GRID_2X2, settlement={"spread": "1h4v"})
    st = run_settlement([dict(CLAY_MV)], group=grp)
    P = 1800.0
    B_r = 2.7 + 10.0 / 3.0                       # 6.033333
    ok = ("1H:4V" in st["spread"]
          and close(st["B_raft_m"], round(B_r, 4), 1e-12)
          and close(st["dsigma_raft_kPa"], round(P / (B_r * B_r), 4), 1e-12)
          and close(P / (B_r * B_r), 49.44904, 1e-4))
    z_raft = 2.0 * 10.0 / 3.0
    S_ref, reason, z_stop = ref_integrate(
        P, B_r, B_r, z_raft, [dict(CLAY_MV)], 99.0,
        compress_of=lambda i, l, ds, s0, dz: 2e-5 * ds * dz * 1000.0)
    ok &= (close(st["S_group_mm"], round(S_ref, 3), 1e-9)
           and st["stop"]["reason"] == reason == "10pct"
           and st["S_group_mm"] < 9.4795)        # wider raft -> softer
    gate(8, "1H:4V Tomlinson option: raft plan (2.7 + L/3) = 6.0333 m, "
            "dsigma(0) = 49.4490 kPa, settlement smaller than the 2V:1H "
            "case, totals match the independent re-derivation", ok,
         f"S={st['S_group_mm']}, ref={S_ref:.6f}")


# ============== g9 naming discipline + P_group service-load source
def g9():
    grp = dict(GRID_2X2, ex_m=0.5)
    st = run_settlement([dict(CLAY_MV)], group=grp)
    ok = (close(st["P_group_kN"], 1800.0, 1e-12)     # SERVICE load (3-a)
          and "Q" not in "".join(k for k in keys_of(st)
                                 if k.startswith("Q_group"))
          and not any(k.startswith("Q_group") for k in keys_of(st))
          and all(k in st for k in ("S_group_mm", "slices", "stop",
                                    "z_raft_m", "B_raft_m", "path",
                                    "P_group_kN", "method"))
          and st["method"] == "equivalent_raft")
    # eccentric case: P_group stays the VERTICAL load (not P_max)
    ok &= "P_max" not in json.dumps(st)
    gate(9, "naming discipline: settlement block carries P_group_kN = "
            "service load (1800, not P_max) and NO Q_group key anywhere; "
            "all mandatory keys present", ok,
         f"P_group={st['P_group_kN']}, keys={sorted(k for k in keys_of(st) if 'group' in k.lower())}")


# ============================== g10 robustness
def g10():
    # free layout (bounding-box raft) + 1x1 group + unknown spread fallback
    st_free = run_settlement(
        [dict(CLAY_MV)],
        group={"enabled": True, "layout": "free",
               "points": [[0, 0], [2, 0], [4, 0], [0, 2]],
               "ex_m": 0.0, "ey_m": 0.0})
    ok = (st_free["path"] == "friction"
          and close(st_free["B_raft_m"], 2.7, 1e-12)
          and close(st_free["L_raft_m"], 4.7, 1e-12)
          and st_free["S_group_mm"] > 0.0)
    st_1 = run_settlement(
        [dict(CLAY_MV)],
        group={"enabled": True, "layout": "grid", "nx": 1, "ny": 1,
               "sx_m": 2.0, "sy_m": 2.0, "ex_m": 0.0, "ey_m": 0.0})
    ok &= (close(st_1["B_raft_m"], 0.7, 1e-12)
           and st_1["S_group_mm"] > 0.0
           and any("single pile" in n for n in st_1["notes"]))
    st_bad = run_settlement(
        [dict(CLAY_MV)],
        group=dict(GRID_2X2, settlement={"spread": "3h1v"}))
    ok &= (st_bad["spread"].startswith("2V:1H")
           and close(st_bad["B_raft_m"], 2.7, 1e-12)
           and any("Unknown group.settlement.spread" in w
                   for w in st_bad["warnings"]))
    gate(10, "robustness: free layout bbox raft 2.7x4.7, 1x1 group runs "
            "with the D x D note, unknown spread '3h1v' -> 2V:1H fallback "
            "+ warning", ok,
         f"free S={st_free['S_group_mm']}, 1x1 S={st_1['S_group_mm']}, "
         f"bad S={st_bad['S_group_mm']}")


# ============================== g11 P_group = 0
def g11():
    st = run_settlement([dict(CLAY_MV)],
                        loads={"vertical": 0, "tension": 0,
                               "horizontal": 0, "moment": 0})
    ok = (close(st["S_group_mm"], 0.0, 1e-12)
          and close(st["dsigma_raft_kPa"], 0.0, 1e-12)
          and any("P_group = 0" in n for n in st["notes"])
          and st["stop"]["reason"] == "10pct")
    gate(11, "P_group = 0: zero stress increment -> S_group = 0 with an "
            "explicit note", ok, f"S={st['S_group_mm']}")


def main():
    print("=== Phase 3 / T3 (3-c) gates ===")
    g1()
    g2()
    g3()
    g4()
    g5()
    g6()
    g7()
    g8()
    g9()
    g10()
    g11()
    failed = [r for r in RESULTS if not r[2]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} gates passed")
    if failed:
        print("FAILED:", [f"g{r[0]} {r[1]}" for r in failed])
        sys.exit(1)


if __name__ == "__main__":
    main()
