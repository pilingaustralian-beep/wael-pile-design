# gates_p3_t2.py - Phase 3 / T2 (3-b) acceptance gates.
# Peer-approved set (plan section 3-b + the peer engineering controls):
#   g1  no-group byte-parity (full response SHA vs the golden layers),
#   g2  Converse-Labarre vs the FIVE plan reference values,
#   g3  Skempton N_c CANONICAL reference checks (peer-corrected form:
#       D=B -> 7.2, deep sq -> 9.0, deep 1:3 -> 8.0, deep strip -> 7.5),
#   g4  clay block end-to-end hand-check (2x2, N_c cap, single_sum governs),
#   g5  long-friction clay 5x5 (block GOVERNS, eta=1.0 at s=3D boundary),
#   g6  sand CL path governs at s<3D + warning (eta on sand shaft+toe),
#   g7  free layout: CL disabled note + bounding-box block hand-check,
#   g8  single-pile group trivial path (no block, Q_group = Qu),
#   g9  toe outside layer profile -> loud block-base warning,
#   g10 response completeness + naming discipline (Q_group only, no P_group).
# Run from repo root:  python3 scripts/gates/gates_p3_t2.py
import hashlib
import json
import math
import os
import sys

sys.path.insert(0, os.path.join(os.getcwd(), "api"))
if os.path.join(os.getcwd(), "scripts", "gates") not in sys.path:
    sys.path.insert(0, os.path.join(os.getcwd(), "scripts", "gates"))

import index  # noqa: E402
import pile_group_capacity as pgc  # noqa: E402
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
        "loads": loads or {"vertical": 1200, "tension": 0,
                           "horizontal": 0, "moment": 0},
        "settings": settings or {"fcu": 40, "fy": 460, "fos_geotech": 2.5,
                                 "socket_mode": False},
        "layers": layers,
        "group": group or {"enabled": False},
    }


def run(p):
    return index._compute_all(json.loads(json.dumps(p)))


CLAY = {"name": "Clay", "type": "clay", "top": 0, "bottom": 40,
        "gamma": 18, "strength": 60, "coef": 1.0, "es": 15000}
CLAY_GEOM = {"dia": 700, "length": 10.0, "cut_off": 0.0, "ground": 0.0,
             "gwt": -99.0, "cover": 75}


# ================================================== g1 no-group byte parity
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
        no_group = "group" not in resp and "capacity" not in json.dumps(resp)
        ok &= match and no_group
        det.append(f"{key}: {'match' if match else 'MISMATCH'}")
    gate(1, "no-group byte-parity intact after the 3-b wiring (SHA + no "
            "capacity leak)", ok, "; ".join(det))


# ==================== g2 Converse-Labarre: five plan reference values
def g2():
    # theta = atan(D/s) in degrees; eta = 1 - theta*[(m-1)n+(n-1)m]/(90*m*n)
    cases = [
        (3, 3, 1.0, 3.0, 0.727),   # 3x3 @ 3D
        (2, 2, 1.0, 3.0, 0.795),   # 2x2 @ 3D
        (4, 4, 1.0, 3.0, 0.693),   # 4x4 @ 3D
        (2, 3, 1.0, 3.0, 0.761),   # 2x3 @ 3D
        (3, 3, 1.0, 2.0, 0.606),   # 3x3 @ 2D
    ]
    ok = True
    det = []
    for m, n, D, s, ref in cases:
        eta = pgc.converse_labarre(m, n, D, s)
        good = abs(eta - ref) <= 5e-4
        ok &= good
        det.append(f"{m}x{n}@{s:.0f}D={eta:.4f}vs{ref}"
                   + ("" if good else " FAIL"))
    gate(2, "Converse-Labarre reproduces the five plan reference values "
            "(0.727/0.795/0.693/0.761/0.606, tol 5e-4)", ok, ", ".join(det))


# =============================== g3 Skempton N_c reference checks
def g3():
    # PEER-CORRECTED canonical form (external review 2026-12-29, 4 sources):
    #   N_c = 5*(1 + 0.2*B/L) * min(1 + 0.2*D/B, 1.5),  B = SHORTER side.
    # The 1.5 cap sits on the DEPTH factor - a final cap at 9.0 would give
    # a deep strip 9.0 instead of 7.5 (the very bug the review caught).
    ok = True
    det = []
    # square block, D_B = B_B -> 5*1.2*1.2 = 7.2 (plan + peer reference)
    nc = pgc.skempton_nc(2.7, 2.7, 2.7)
    ok &= close(nc, 7.2, 1e-12)
    det.append(f"D=B:{nc:.4f}")
    # deep square (D_B/B_B >= 2.5) -> 5*1.2*1.5 = 9.0 (plan + peer reference)
    nc = pgc.skempton_nc(2.4, 2.4, 12.0)
    ok &= close(nc, 9.0, 1e-12)
    det.append(f"deep_sq:{nc:.4f}")
    # shallow square D_B = 0.5*B_B -> 5*1.2*1.1 = 6.6
    nc = pgc.skempton_nc(3.0, 3.0, 1.5)
    ok &= close(nc, 6.6, 1e-12)
    det.append(f"shallow:{nc:.4f}")
    # PEER CASE 1: deep 1:3 rectangle at D_B/B_B = 3.0
    #   5*(1 + 0.2/3)*min(1 + 0.6, 1.5) = 5*(16/15)*1.5 = 8.0
    nc = pgc.skempton_nc(1.0, 3.0, 3.0)
    ok &= close(nc, 8.0, 1e-12)
    det.append(f"rect1:3:{nc:.4f}")
    # PEER CASE 2: square D_B = B_B -> 7.2 (explicit peer reference)
    nc = pgc.skempton_nc(4.2, 4.2, 4.2)
    ok &= close(nc, 7.2, 1e-12)
    det.append(f"peer_sq:{nc:.4f}")
    # strip (L/B -> inf): deep -> 7.5 (NOT 9.0 - the inverted pre-review
    # form + final 9.0 cap gave 9.0 here, +20% unconservative)
    nc = pgc.skempton_nc(1.0, 5000.0, 12.0)
    ok &= close(nc, 7.5, 1e-3)
    det.append(f"strip_deep:{nc:.4f}")
    # strip ~surface (D_B -> 0+, guard needs D_B > 0) -> 5.0
    nc = pgc.skempton_nc(1.0, 5000.0, 0.01)
    ok &= close(nc, 5.0, 5e-3)
    det.append(f"strip_srf:{nc:.4f}")
    # square ~surface -> 6.0 (D_B -> 0+ asymptote)
    nc = pgc.skempton_nc(2.4, 2.4, 0.012)
    ok &= close(nc, 6.0, 5e-3)
    det.append(f"sq_srf:{nc:.4f}")
    # 2:1 rectangle, D_B/B_B = 1: 5*(1 + 0.2*0.5)*1.2 = 6.6
    # (the INVERTED pre-review form gave 8.4 here - caught and fixed)
    nc = pgc.skempton_nc(3.0, 6.0, 3.0)
    ok &= close(nc, 6.6, 1e-12)
    det.append(f"rect2:1:{nc:.4f}")
    # degenerate input -> None (no crash)
    ok &= pgc.skempton_nc(0.0, 2.0, 3.0) is None
    gate(3, "Skempton N_c canonical: D=B -> 7.2, deep sq -> 9.0, deep 1:3 "
            "-> 8.0, deep strip -> 7.5 (not 9.0), ~surface strip -> 5.0, "
            "~surface sq -> 6.0, shallow sq -> 6.6, 2:1 rect D/B=1 -> 6.6, "
            "degenerate -> None",
         ok, ", ".join(det))


# ============= g4 clay block end-to-end hand-check (single_sum governs)
def g4():
    # Clay-only: cu = 60 kPa, alpha = Nc_layer = coef = 1.0, D = 0.7 m,
    # L = 10 m, 2x2 @ s = 2.0 m (s/D = 2.857 < 3).
    #   Single: Qs1 = pi*0.7*10*60 = 1319.469; Qb1 = 1.0*60*Ab = 23.091
    #           Qu1 = 1342.560 -> single_sum = 5370.238
    #   eta: CL fired (info) but Qs_sand = 0 -> Q_cl == single_sum
    #   Block: B=L=2.7, O=10.8, A=7.29
    #          N_c = 5*1.2*min(1 + 0.2*10/2.7, 1.5) = 5*1.2*1.5 = 9.0
    #          Qs_blk = 60*10.8*10 = 6480; q_b = 9*60 = 540 kPa
    #          Qb_blk = 540*7.29 = 3936.60 -> Q_blk = 10416.60
    #   Q_group = 5370.238 (single_sum), Qall = /2.5 = 2148.095
    p = payload(CLAY_GEOM, [dict(CLAY)],
                group={"enabled": True, "layout": "grid", "nx": 2, "ny": 2,
                       "sx_m": 2.0, "sy_m": 2.0, "ex_m": 0.0, "ey_m": 0.0})
    g = run(p)["group"]
    cap = g["capacity"]
    Ab = math.pi * 0.7 ** 2 / 4
    q_single_sum = 4 * (math.pi * 0.7 * 10 * 60 + 60 * Ab)
    blk = cap["block"]
    ok = (close(cap["candidates_kN"]["single_sum"], q_single_sum, 1e-9)
          and close(cap["candidates_kN"]["cl_sand"], q_single_sum, 1e-9)
          and close(blk["B_B_m"], 2.7, 1e-12) and close(blk["A_B_m2"], 7.29, 1e-9)
          and close(blk["N_c"], 9.0, 1e-12)
          and close(blk["Qs_block_kN"], 6480.0, 1e-9)
          and close(blk["q_b_base_kPa"], 540.0, 1e-12)
          and close(blk["Qb_block_kN"], 3936.60, 1e-9)
          and close(cap["candidates_kN"]["block"], 10416.60, 1e-9)
          and close(cap["Q_group_kN"], q_single_sum, 1e-9)
          and cap["governing"] == "single_sum"
          and close(cap["Qall_group_kN"], q_single_sum / 2.5, 1e-9)
          and cap["eta"]["basis"] == "cl_sand"
          and any("BELOW 3D" in w for w in cap["warnings"]))
    gate(4, "clay 2x2 s=2.0: single_sum=5370.24 governs, block "
            "N_c=9/Qs=6480/Qb=3936.6/Q=10416.6, eta fired but inert "
            "(no sand), warning at s<3D, Qall=2148.10",
         ok, f"Q_group={cap['Q_group_kN']:.2f}, gov={cap['governing']}, "
             f"eta={cap['eta']['value']:.4f}")


# ============ g5 long-friction clay 5x5 (block governs, s=3D boundary)
def g5():
    # Clay-only, D = 0.5 m, L = 30 m, 5x5 @ s = 1.5 m (s/D = 3.0 exactly).
    #   Single: Qs1 = pi*0.5*30*60 = 2827.433; Qb1 = 60*1*Ab = 11.781
    #           single_sum = 25*2839.214 = 70980.36
    #   Block: B=L=6.5, O=26, A=42.25
    #          N_c = 5*1.2*min(1 + 0.2*30/6.5, 1.5) = 5*1.2*1.5 = 9.0
    #          Qs_blk = 60*26*30 = 46800; Qb_blk = 540*42.25 = 22815
    #          Q_blk = 69615  <- GOVERNS (Qb share tiny, classic case)
    #   eta = 1.0 (boundary s>=3D) with cl_would_be = 0.6723 (info only).
    geom = {"dia": 500, "length": 30.0, "cut_off": 0.0, "ground": 0.0,
            "gwt": -99.0, "cover": 75}
    p = payload(geom, [dict(CLAY)],
                group={"enabled": True, "layout": "grid", "nx": 5, "ny": 5,
                       "sx_m": 1.5, "sy_m": 1.5, "ex_m": 0.0, "ey_m": 0.0})
    g = run(p)["group"]
    cap = g["capacity"]
    blk = cap["block"]
    q_single_sum = 25 * (math.pi * 0.5 * 30 * 60 + 60 * (math.pi * 0.25 / 4))
    ok = (close(blk["Qs_block_kN"], 46800.0, 1e-9)
          and close(blk["Qb_block_kN"], 22815.0, 1e-9)
          and close(cap["candidates_kN"]["block"], 69615.0, 1e-9)
          and close(cap["candidates_kN"]["single_sum"], q_single_sum, 1e-9)
          and cap["governing"] == "block"
          and close(cap["Q_group_kN"], 69615.0, 1e-9)
          and cap["eta"]["basis"] == "unity_3d"
          and close(cap["eta"]["value"], 1.0, 1e-12)
          and close(cap["eta"].get("cl_would_be", 0.0),
                    1 - math.degrees(math.atan(0.5 / 1.5)) * 40 / (90 * 25),
                    1e-9)
          and not any("BELOW 3D" in w for w in cap["warnings"]))
    gate(5, "clay 5x5 s=1.5 L=30 (s/D=3.0 boundary): block GOVERNS "
            "Q_blk=69615 < single_sum=70980.36, eta=1.0 (CL 0.6723 "
            "reported, not applied), no s<3D warning",
         ok, f"Q_group={cap['Q_group_kN']:.1f}, gov={cap['governing']}, "
             f"cl_would={cap['eta'].get('cl_would_be', 0):.4f}")


# ==================== g6 sand CL path governs at s<3D + loud warning
def g6():
    # Sand-only: phi = 30, Nq = coef = 20, L = 8 m (< z_c = 10.5 -> no cap),
    # dry (gwt -99), 2x2 @ s = 1.5 m (s/D = 2.143 < 3).
    #   fs = (1-sin30)*sigma(4)*tan(27) = 0.5*72*tan(27) = 18.3430 kPa
    #   Qs1 = pi*0.7*8*fs;  Qb1 = sigma(8)*20*Ab
    #   eta = 1 - atan(0.7/1.5)deg*4/360 = 0.722035 -> CL path governs
    #   ETA SCOPE (peer review 2026-12-29): the toe sits in SAND ->
    #   eta applies to Q_s,sand AND Q_b,sand (overlapping stress bulbs
    #   under adjacent toes at s < 3D):
    #       q_cl = eta*4*(Qs1 + Qb1) + 4*(Qu - Qs1 - Qb1)  ~ eta*single_sum
    #   Block (SAND base): q_b = Qb/Ab = sigma(8)*20 = 2880 kPa on A_B=4.84
    layers = [{"name": "Sand", "type": "sand", "top": 0, "bottom": 12,
               "gamma": 18, "strength": 30, "coef": 20, "es": 20000}]
    geom = {"dia": 700, "length": 8.0, "cut_off": 0.0, "ground": 0.0,
            "gwt": -99.0, "cover": 75}
    p = payload(geom, layers,
                group={"enabled": True, "layout": "grid", "nx": 2, "ny": 2,
                       "sx_m": 1.5, "sy_m": 1.5, "ex_m": 0.0, "ey_m": 0.0})
    g = run(p)["group"]
    cap = g["capacity"]
    fs = 0.5 * (18 * 4.0) * math.tan(math.radians(27))
    Qs1 = math.pi * 0.7 * 8.0 * fs
    Qb1 = (18 * 8.0) * 20 * (math.pi * 0.7 ** 2 / 4)
    eta = 1 - math.degrees(math.atan(0.7 / 1.5)) * 4 / 360
    q_cl = eta * 4 * (Qs1 + Qb1)
    # NOTE: the module reuses the ENGINE segments whose fs_kpa is rounded
    # to 2 dp (approved no-re-derivation rule) -> ~1e-5 relative drift on
    # Q_cl; tolerance 5e-4 accommodates it (single_sum uses exact Qu).
    ok = (close(cap["candidates_kN"]["single_sum"], 4 * (Qs1 + Qb1), 1e-6)
          and close(cap["candidates_kN"]["cl_sand"], q_cl, 5e-4)
          and cap["governing"] == "cl_sand"
          and close(cap["Q_group_kN"], q_cl, 5e-4)
          and close(cap["eta"]["value"], eta, 1e-9)
          and cap["eta"]["basis"] == "cl_sand"
          and cap["eta"]["scope"] == "sand_shaft+sand_toe"
          and close(cap["block"]["q_b_base_kPa"], 2880.0, 1e-6)
          and any("BELOW 3D" in w for w in cap["warnings"]))
    gate(6, "sand 2x2 s=1.5 (SAND base): eta on sand shaft AND sand toe "
            f"-> Q_cl {q_cl:.1f} governs over single_sum {4 * (Qs1 + Qb1):.1f}, "
            "scope reported, sand base q_b = 2880 kPa on A_B, loud s<3D "
            "warning",
         ok, f"Q_group={cap['Q_group_kN']:.2f}, gov={cap['governing']}, "
             f"eta={cap['eta']['value']:.4f}, "
             f"Q_blk={cap['candidates_kN']['block']:.1f}")


# ============= g7 free layout: CL disabled + bounding-box block hand-check
def g7():
    # L-shaped free layout [[0,0],[2,0],[4,0],[0,2]] (auto-centred by 3-a):
    # bbox centres 4 x 2 m -> +D = 0.7: B_B = 2.7, L_B = 4.7 (min/max),
    # O_B = 2*(2.7+4.7) = 14.8, A_B = 12.69.
    # Clay cu=60 alpha=1, L=10: Qs_blk = 60*14.8*10 = 8880
    # N_c = 5*(1+0.2*2.7/4.7)*min(1+0.2*10/2.7, 1.5) = 5*1.114894*1.5
    #     = 8.3617  (PRE-REVIEW the inverted form gave 9.0 here)
    # q_b = 8.3617*60 = 501.702 kPa -> Qb_blk = 501.702*12.69 = 6366.60
    # Q_blk = 8880 + 6366.60 = 15246.60 -> single_sum governs.
    p = payload(CLAY_GEOM, [dict(CLAY)],
                group={"enabled": True, "layout": "free",
                       "points": [[0, 0], [2, 0], [4, 0], [0, 2]],
                       "ex_m": 0.0, "ey_m": 0.0})
    g = run(p)["group"]
    cap = g["capacity"]
    blk = cap["block"]
    ok = (cap["eta"]["basis"] == "free_no_cl"
          and "DISABLED" in cap["eta"]["note"]
          and close(blk["B_B_m"], 2.7, 1e-12)
          and close(blk["L_B_m"], 4.7, 1e-12)
          and close(blk["O_B_m"], 14.8, 1e-12)
          and close(blk["A_B_m2"], 12.69, 1e-9)
          and close(blk["Qs_block_kN"], 8880.0, 1e-9)
          and close(blk["N_c"], 5.0 * (1 + 0.2 * 2.7 / 4.7) * 1.5, 1e-12)
          and close(cap["candidates_kN"]["block"],
                    8880.0 + (5.0 * (1 + 0.2 * 2.7 / 4.7) * 1.5 * 60)
                    * 12.69, 1e-9)
          and cap["governing"] == "single_sum"
          and not any("BELOW 3D" in w for w in cap["warnings"]))
    gate(7, "free L-layout: CL DISABLED (explicit note), block on bounding "
            "box B_B=2.7/L_B=4.7/O=14.8/A=12.69, N_c=8.3617, "
            "Q_blk=15246.60, single_sum governs",
         ok, f"gov={cap['governing']}, Q_blk={cap['candidates_kN']['block']:.1f}")


# ========================= g8 single-pile group trivial path
def g8():
    p = payload(CLAY_GEOM, [dict(CLAY)],
                group={"enabled": True, "layout": "grid", "nx": 1, "ny": 1,
                       "sx_m": 2.0, "sy_m": 2.0, "ex_m": 0.0, "ey_m": 0.0})
    g = run(p)["group"]
    cap = g["capacity"]
    geo_qu = g["run_loads"]
    resp = run(p)
    qu = resp["geo"]["Qu"]
    ok = (cap["eta"]["basis"] == "single_pile"
          and "block" not in cap
          and close(cap["Q_group_kN"], qu, 1e-9)
          and cap["governing"] == "single_sum"
          and close(cap["Qall_group_kN"], qu / 2.5, 1e-9))
    gate(8, "1x1 group: trivial path - Q_group = Qu, no block check, "
            "Qall = Qu/FoS", ok, f"Q_group={cap['Q_group_kN']:.2f}")


# ============== g9 toe outside the layer profile -> loud block warning
def g9():
    clay_short = dict(CLAY, bottom=20)          # toe at 30 m -> outside
    geom = {"dia": 500, "length": 30.0, "cut_off": 0.0, "ground": 0.0,
            "gwt": -99.0, "cover": 75}
    p = payload(geom, [clay_short],
                group={"enabled": True, "layout": "grid", "nx": 2, "ny": 2,
                       "sx_m": 1.5, "sy_m": 1.5, "ex_m": 0.0, "ey_m": 0.0})
    cap = run(p)["group"]["capacity"]
    ok = (any("OUTSIDE the defined soil layer" in w for w in cap["warnings"])
          and close(cap["block"]["q_b_base_kPa"], 0.0, 1e-12)
          and close(cap["block"]["Qb_block_kN"], 0.0, 1e-12))
    gate(9, "toe below the deepest layer bottom: block base = 0 + LOUD "
            "warning to extend the profile", ok,
         f"gov={cap['governing']}, q_b={cap['block']['q_b_base_kPa']}")


# ============ g10 response completeness + naming discipline (Q vs P)
def g10():
    p = payload(CLAY_GEOM, [dict(CLAY)],
                group={"enabled": True, "layout": "grid", "nx": 2, "ny": 2,
                       "sx_m": 2.0, "sy_m": 2.0, "ex_m": 0.0, "ey_m": 0.0})
    resp = run(p)
    cap = resp["group"]["capacity"]
    blob = json.dumps(cap, sort_keys=True)
    required = ["Q_group_kN", "Qall_group_kN", "governing", "candidates_kN",
                "block", "eta", "fos_geotech", "s_over_D"]
    ok = all(k in cap for k in required)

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

    # naming discipline: the CAPACITY block owns Q_group; no KEY named
    # P_group* inside it (3-a's approved group block already carries
    # P_group_kN for the service vertical load - 3-c will reuse that key).
    ok &= not any(k.startswith("P_group") for k in keys_of(cap))
    ok &= close(cap["s_over_D"], 2.0 / 0.7, 1e-12)
    ok &= close(cap["candidates_kN"]["block"],
                cap["block"]["Qs_block_kN"] + cap["block"]["Qb_block_kN"],
                1e-9)
    gate(10, "capacity block complete (all keys) + naming discipline: "
            "capacity block owns Q_group only, no P_group inside it",
         ok, f"gov={cap['governing']}, P_group in capacity: "
             f"{[k for k in keys_of(cap) if k.startswith('P_group')] or []}")


# ============ g11 eta scope: ROCK base -> Q_b,rock NEVER reduced
def g11():
    # Sand 0-12 m + rock 12-30 m, toe at 12 m (on the rock top - the layer
    # loop keeps the LAST layer containing the toe -> ROCK base), 2x2 at
    # s = 1.5 m (s/D = 2.143 < 3): CL fires.
    #   eta = 1 - atan(0.7/1.5)deg*4/360 = 0.722035
    #   ETA SCOPE (peer review 2026-12-29): base is ROCK -> eta applies to
    #   the SAND shaft ONLY; the rock toe bearing stays UNREDUCED:
    #       q_cl = eta*4*Qs_sand + 4*(Qu - Qs_sand)
    #   (WRONG reading: eta*4*(Qs_sand + Qb) + 4*(Qu - Qs_sand - Qb))
    layers = [{"name": "Sand", "type": "sand", "top": 0, "bottom": 12,
               "gamma": 18, "strength": 30, "coef": 20, "es": 20000},
              {"name": "Rock", "type": "rock", "top": 12, "bottom": 30,
               "gamma": 23, "strength": 5, "coef": None, "es": 500000}]
    geom = {"dia": 700, "length": 12.0, "cut_off": 0.0, "ground": 0.0,
            "gwt": -99.0, "cover": 75}
    p = payload(geom, layers,
                group={"enabled": True, "layout": "grid", "nx": 2, "ny": 2,
                       "sx_m": 1.5, "sy_m": 1.5, "ex_m": 0.0, "ey_m": 0.0})
    resp = run(p)
    cap = resp["group"]["capacity"]
    eta = 1 - math.degrees(math.atan(0.7 / 1.5)) * 4 / 360
    qu = resp["geo"]["Qu"]
    qb = resp["geo"]["Qb"]
    qs_sand = cap["Qs_sand_kN"]
    q_cl = eta * 4 * qs_sand + 4 * (qu - qs_sand)
    q_cl_wrong = eta * 4 * (qs_sand + qb) + 4 * (qu - qs_sand - qb)
    ok = (cap["block"]["base_type"] == "صخر"
          and cap["eta"]["basis"] == "cl_sand"
          and cap["eta"]["scope"] == "sand_shaft"
          and qb > 0.0
          and close(cap["candidates_kN"]["cl_sand"], q_cl, 1e-9)
          and not close(cap["candidates_kN"]["cl_sand"], q_cl_wrong, 1e-7)
          and cap["governing"] == "cl_sand"
          and any("BELOW 3D" in w for w in cap["warnings"])
          and "never reduced" in cap["eta"]["note"])
    gate(11, "rock base at s<3D: eta on the SAND shaft only - Q_b,rock "
            "UNREDUCED (q_cl = eta*4*Qs_sand + 4*(Qu - Qs_sand)), scope "
            "reported",
         ok, f"gov={cap['governing']}, eta={cap['eta']['value']:.4f}, "
             f"Q_cl={cap['candidates_kN']['cl_sand']:.1f} vs "
             f"wrong-scope {q_cl_wrong:.1f}")


def main():
    print("=== Phase 3 / T2 (3-b) gates ===")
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
