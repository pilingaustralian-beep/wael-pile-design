# gates_p3_t1.py - Phase 3 / T1 (3-a) acceptance gates.
# Peer-approved set (plan section 3-a + the four peer engineering controls):
#   g1 no-group byte-parity (full response SHA vs the PRE-EDIT golden
#      + golden_v330 fingerprint layer),
#   g2 distribution hand-check (the verified plan worked example),
#   g3 moment equilibrium identity on a biaxial free layout,
#   g4 peer control 3 guard 1 (single row/column, no division by zero),
#   g5 peer control 3 guard 2 (free auto-centroid + shift invariance),
#   g6 explicit enabled=false == absent group (SHA equality),
#   g7 end-to-end critical-pile wiring (group run == direct single-pile
#      run at P_max / T_run / H/n),
#   g8 tension pile path (open point 8) + rock cone-overlap warning,
#   g9 collinear free layout fallback (1D projection, unresisted moment),
#   g10 peer-review envelope fix: T_crit = max(max(0,-min(P_i)), T/n)
#      (P and T are SEPARATE envelopes - no double counting),
#   g11 preventive cone-overlap advisory when uplift upgrades are OFF.
# Run from repo root:  python3 scripts/gates/gates_p3_t1.py
import hashlib
import json
import math
import os
import sys

sys.path.insert(0, os.path.join(os.getcwd(), "api"))
if os.path.join(os.getcwd(), "scripts", "gates") not in sys.path:
    sys.path.insert(0, os.path.join(os.getcwd(), "scripts", "gates"))

import index  # noqa: E402
import pile_group  # noqa: E402
from capture_golden_v330 import GOLDEN_PAYLOADS, fingerprint  # noqa: E402

HERE = os.path.dirname(__file__)
RESULTS = []


def gate(num, name, ok, detail=""):
    RESULTS.append((num, name, bool(ok), detail))
    print(("PASS" if ok else "FAIL") + f"  g{num}  {name}" + (f"  [{detail}]" if detail else ""))


def close(a, b, tol=1e-9):
    return abs(float(a) - float(b)) <= tol * max(1.0, abs(float(b)))


def group_payload(**overrides):
    """P1 engine stack + the plan worked-example group loads (3x3, P=3600,
    H=300, ex=0.30)."""
    p = json.loads(json.dumps(GOLDEN_PAYLOADS["P1"]))
    p["loads"] = {"vertical": 3600, "tension": 0, "horizontal": 300, "moment": 0}
    p["group"] = {
        "enabled": True, "layout": "grid", "nx": 3, "ny": 3,
        "sx_m": 2.0, "sy_m": 2.0, "ex_m": 0.30, "ey_m": 0.0,
        "cap_bx_m": 5.0, "cap_by_m": 5.0,
    }
    for k, v in overrides.items():
        if k in ("loads", "group"):
            p[k].update(v)
        else:
            p[k] = v
    return p


# ================================================== g1 no-group byte parity
def g1():
    with open(os.path.join(HERE, "golden_p3_full.json")) as fh:
        golden_full = json.load(fh)
    with open(os.path.join(HERE, "golden_v330.json")) as fh:
        golden_fp = json.load(fh)

    ok = True
    det = []
    for key, payload in GOLDEN_PAYLOADS.items():
        resp = index.action_calculate(json.loads(json.dumps(payload)))
        blob = json.dumps(resp, sort_keys=True, allow_nan=False)
        sha = hashlib.sha256(blob.encode()).hexdigest()
        match = sha == golden_full[key]["sha256"]
        no_group_key = "group" not in resp
        ok &= match and no_group_key
        det.append(f"{key}: {'match' if match else 'MISMATCH ' + sha[:8]}"
                   f"{'' if no_group_key else ' + group key LEAKED'}")
        # second, finer layer: the golden_v330 fingerprint on _compute_all
        ctx = index._compute_all(json.loads(json.dumps(payload)))
        fp_blob = json.dumps(fingerprint(ctx), sort_keys=True, allow_nan=False)
        ok &= hashlib.sha256(fp_blob.encode()).hexdigest() == golden_fp[key]["sha256"]
    gate(1, "no-group byte-parity: full response SHA + v330 fingerprint layer",
         ok, "; ".join(det))


# ============================================ g2 plan worked example (exact)
def g2():
    resp = index._compute_all(group_payload())
    g = resp["group"]
    ok = close(g["I_y_m2"], 24.0, 1e-12) and close(g["M_y_kNm"], 1080.0, 1e-12)
    pis = sorted({round(pl["P_i_kN"], 9) for pl in g["piles"]})
    ok &= pis == [310.0, 400.0, 490.0]
    ok &= close(g["equilibrium"]["sum_P_kN"], 3600.0, 1e-12)
    ok &= close(g["equilibrium"]["sum_Px_kNm"], 1080.0, 1e-12)
    ok &= g["equilibrium"]["moment_ok"]
    ok &= close(g["piles"][0]["V_i_kN"], 300.0 / 9.0, 1e-12)
    ok &= close(g["P_max_kN"], 490.0, 1e-12) and close(g["P_min_kN"], 310.0, 1e-12)
    ok &= g["distribution_mode"] == "separated"
    # the max-flagged pile really carries 490 kN
    flagged = [pl for pl in g["piles"] if pl.get("flag") == "max"]
    ok &= len(flagged) == 1 and close(flagged[0]["P_i_kN"], 490.0, 1e-12)
    # unit-level distribute() agrees with the full-payload run
    piles, meta = pile_group.distribute(3600.0, 0.30, 0.0,
                                        [(-2, -2), (0, -2), (2, -2),
                                         (-2, 0), (0, 0), (2, 0),
                                         (-2, 2), (0, 2), (2, 2)])
    ok &= sorted({round(pl["P_i_kN"], 9) for pl in piles}) == [310.0, 400.0, 490.0]
    ok &= meta["mode"] == "separated"
    gate(2, "hand-check: 3x3 s=2.0 P=3600 ex=0.30 -> 310/400/490, "
            "sum=3600, sumPx=1080=My, V_i=33.333, sum(x^2)=24",
         ok, f"P_i={pis}, I_y={g['I_y_m2']}, M_y={g['M_y_kNm']}, "
             f"V_i={g['piles'][0]['V_i_kN']:.4f}, mode={g['distribution_mode']}")


# ============================== g3 equilibrium identity (biaxial free L)
def g3():
    p = group_payload(group={
        "layout": "free", "nx": None, "ny": None,
        "points": [[0, 0], [1, 0], [2, 0], [0, 1], [0, 2]],
        "ex_m": 0.4, "ey_m": 0.25,
    })
    p["loads"]["vertical"] = 2000
    g = index._compute_all(p)["group"]
    ok = g["distribution_mode"] == "biaxial" and abs(g["I_xy_m2"]) > 1e-9
    P, M_y, M_x = 2000.0, 2000.0 * 0.4, 2000.0 * 0.25
    s_p = sum(pl["P_i_kN"] for pl in g["piles"])
    s_px = sum(pl["P_i_kN"] * pl["x_m"] for pl in g["piles"])
    s_py = sum(pl["P_i_kN"] * pl["y_m"] for pl in g["piles"])
    ok &= close(s_p, P, 1e-9) and close(s_px, M_y, 1e-9) and close(s_py, M_x, 1e-9)
    ok &= g["equilibrium"]["moment_ok"]
    # every pile finite (with this eccentricity the compression-side corner
    # pile legitimately goes into net tension - identity is the gate here)
    ok &= all(math.isfinite(pl["P_i_kN"]) for pl in g["piles"])
    gate(3, "biaxial I_xy identity on free L: sum(P_i)=P, sum(Px)=M_y, "
            "sum(Py)=M_x (1e-9)",
         ok, f"I_xy={g['I_xy_m2']:.3f}, sum={s_p:.6f}, "
             f"sPx={s_px:.6f} vs {M_y}, sPy={s_py:.6f} vs {M_x}")


# ============================ g4 guard 1: single row/column, no /0 crash
def g4():
    ok = True
    det = []
    # nx=1 (single column in x) with e_x entered -> warning, uniform P_i (P/3 = 1200)
    g = index._compute_all(group_payload(group={
        "nx": 1, "ny": 3, "ex_m": 0.5, "ey_m": 0.0}))["group"]
    w = " ".join(g["warnings"])
    ok &= "single column in x" in w and close(g["P_max_kN"], 1200.0, 1e-12)
    ok &= all(close(pl["P_i_kN"], 1200.0, 1e-12) for pl in g["piles"])
    det.append("1x3+ex: warn+uniform")
    # ny=1 (single row in y) with e_y entered -> warning, uniform P_i (P/3 = 1200)
    g = index._compute_all(group_payload(group={
        "nx": 3, "ny": 1, "ex_m": 0.0, "ey_m": 0.5}))["group"]
    w = " ".join(g["warnings"])
    ok &= "single row in y" in w
    ok &= all(close(pl["P_i_kN"], 1200.0, 1e-12) for pl in g["piles"])
    det.append("3x1+ey: warn+uniform")
    # nx=1 with ONLY e_y -> e_y still distributes (no e_x warning):
    # P_i = 1200 + (3600*0.5)/sum(y^2=8) * y_i = 1200 +/- 450
    g = index._compute_all(group_payload(group={
        "nx": 1, "ny": 3, "ex_m": 0.0, "ey_m": 0.5}))["group"]
    w = " ".join(g["warnings"])
    pis = sorted({round(pl["P_i_kN"], 9) for pl in g["piles"]})
    ok &= "single column" not in w and pis == [750.0, 1200.0, 1650.0]
    det.append(f"1x3+ey only: {pis}")
    # 1x1 with both eccentricities -> both warnings, P_1 = P, finite
    g = index._compute_all(group_payload(group={
        "nx": 1, "ny": 1, "ex_m": 0.3, "ey_m": 0.2}))["group"]
    w = " ".join(g["warnings"])
    ok &= ("single column in x" in w and "single row in y" in w
           and close(g["piles"][0]["P_i_kN"], 3600.0, 1e-12))
    det.append("1x1: both warns")
    # nothing NaN anywhere
    for pl in g["piles"]:
        ok &= math.isfinite(pl["P_i_kN"]) and math.isfinite(pl["V_i_kN"])
    gate(4, "guard 1 (peer control 3): single row/column skips the term with "
            "warning, never divides by zero, e_y still works on 1x3",
         ok, "; ".join(det))


# ==================== g5 guard 2: free auto-centroid + shift invariance
def g5():
    raw = [[5, 5], [7, 5], [5, 7], [7, 7], [9, 5]]
    p = group_payload(group={"layout": "free", "points": raw,
                             "ex_m": 0.3, "ey_m": 0.2})
    p["loads"]["vertical"] = 2000
    g = index._compute_all(p)["group"]
    sx = sum(pl["x_m"] for pl in g["piles"])
    sy = sum(pl["y_m"] for pl in g["piles"])
    ok = abs(sx) <= 1e-9 and abs(sy) <= 1e-9
    ok &= g["distribution_mode"] == "biaxial" and abs(g["I_xy_m2"]) > 1e-9
    # shift invariance: the same RELATIVE layout pre-centered gives identical P_i
    centered = pile_group.pile_points({"layout": "free", "points": raw})
    p2 = group_payload(group={"layout": "free",
                              "points": [[x, y] for x, y in centered],
                              "ex_m": 0.3, "ey_m": 0.2})
    p2["loads"]["vertical"] = 2000
    g2_ = index._compute_all(p2)["group"]
    a = [pl["P_i_kN"] for pl in sorted(g["piles"], key=lambda r: (r["x_m"], r["y_m"]))]
    b = [pl["P_i_kN"] for pl in sorted(g2_["piles"], key=lambda r: (r["x_m"], r["y_m"]))]
    ok &= all(close(x, y, 1e-12) for x, y in zip(a, b))
    ok &= g2_["distribution_mode"] == "biaxial"
    gate(5, "guard 2 (peer control 3): free layout auto-shifted to centroid "
            "(sum(x)=sum(y)=0) + shift-invariant P_i + I_xy biaxial mode",
         ok, f"sum_x={sx:.2e} sum_y={sy:.2e}, I_xy={g['I_xy_m2']:.2f}, "
             f"max|dP|={max(abs(x - y) for x, y in zip(a, b)):.2e}")


# ============================ g6 explicit enabled=false == absent group
def g6():
    with open(os.path.join(HERE, "golden_p3_full.json")) as fh:
        golden = json.load(fh)
    p = json.loads(json.dumps(GOLDEN_PAYLOADS["P1"]))
    p["group"] = {"enabled": False, "layout": "grid", "nx": 3, "ny": 3,
                  "sx_m": 2.0, "sy_m": 2.0, "ex_m": 0.3}
    resp = index.action_calculate(p)
    blob = json.dumps(resp, sort_keys=True, allow_nan=False)
    sha = hashlib.sha256(blob.encode()).hexdigest()
    ok = sha == golden["P1"]["sha256"] and "group" not in resp
    gate(6, "group.enabled=false explicit -> response identical to no-group "
            "(same full-response SHA, no group key)",
         ok, f"sha={'match' if sha == golden['P1']['sha256'] else 'MISMATCH'}")


# ==================== g7 end-to-end critical-pile wiring (engine parity)
def g7():
    grp = index._compute_all(group_payload())
    run = grp["group"]["run_loads"]
    ok = (close(run["vertical_kN"], 490.0, 1e-12)
          and close(run["tension_kN"], 0.0, 1e-12)
          and close(run["horizontal_kN"], 300.0 / 9.0, 1e-12))
    # direct single-pile run at the critical-pile loads (no group key)
    single = json.loads(json.dumps(GOLDEN_PAYLOADS["P1"]))
    single["loads"] = {"vertical": 490.0, "tension": 0.0,
                       "horizontal": 300.0 / 9.0, "moment": 0}
    ref = index._compute_all(single)
    ok &= close(grp["geo"]["Qu"], ref["geo"]["Qu"], 1e-12)
    ok &= close(grp["geo"]["FoS"], ref["geo"]["FoS"], 1e-12)
    ok &= close(grp["structural"]["Mmax_knm"], ref["structural"]["Mmax_knm"], 1e-12)
    ok &= close(grp["lateral"]["Mmax"], ref["lateral"]["Mmax"], 1e-12)
    ok &= close(grp["structural"]["N_ult_kn"], ref["structural"]["N_ult_kn"], 1e-12)
    # group response still carries the distribution + equilibrium
    ok &= grp["group"]["equilibrium"]["moment_ok"]
    gate(7, "end-to-end: engine run redirected to the critical pile "
            "(490 kN, H/9) - geo/structural/lateral byte-equal to a direct "
            "single-pile run at the same loads",
         ok, f"run={run['vertical_kN']:.1f}/{run['tension_kN']:.1f}/"
             f"{run['horizontal_kN']:.4f} kN, Qu={grp['geo']['Qu']:.2f} kN, "
             f"Mmax={grp['structural']['Mmax_knm']:.2f} kNm")


# ============ g8 tension pile path (open point 8) + cone-overlap warning
def g8():
    p = group_payload(
        settings={"lateral_method": "py_nonlinear", "head_type": "free",
                  "uplift_upgrades": True, "xi_sand": 0.75, "xi_clay": 1.0},
        group={"nx": 2, "ny": 2, "sx_m": 1.6, "sy_m": 1.6, "ex_m": 1.0},
        loads={"vertical": 2000, "tension": 0, "horizontal": 200},
    )
    resp = index._compute_all(p)
    g = resp["group"]
    # 2x2 s=1.6: x = +/-0.8, sum(x^2)=2.56, M_y=2000 -> P_i = 500 +/- 625
    ok = close(g["P_max_kN"], 1125.0, 1e-9) and close(g["P_min_kN"], -125.0, 1e-9)
    ok &= g["uplift_pile_active"]
    run = g["run_loads"]
    ok &= (close(run["vertical_kN"], 1125.0, 1e-9)
           and close(run["tension_kN"], 125.0, 1e-9)      # envelope: max(125, 0)
           and close(run["horizontal_kN"], 50.0, 1e-9))
    # tension pile flagged
    tens = [pl for pl in g["piles"] if pl.get("flag") == "tension"]
    ok &= len(tens) == 1 and close(tens[0]["P_i_kN"], -125.0, 1e-9)
    # the clean ULS pass (1.5*V_i, 0) fired inside the redirected run (g9 machinery)
    lat = resp["lateral"]
    ok &= lat.get("method") != "unavailable" and "Mu_tens_clean_kNm" in lat
    # rock breakout cone exists and the overlap warning fires (2*R_top > s_min)
    cone = g.get("cone_overlap") or {}
    ok &= cone.get("checked") and cone.get("R_top_m", 0) > 0
    ok &= cone.get("overlaps") and 2.0 * cone["R_top_m"] > cone["s_min_m"]
    ok &= any("cones overlap" in w for w in g["warnings"])
    gate(8, "tension pile in group: P_min=-125 -> uplift path + clean ULS "
            "pass on V_i=50 kN + rock cone-overlap warning (2*R_top > s_min)",
         ok, f"P_i=[{g['P_min_kN']:.1f}, {g['P_max_kN']:.1f}], "
             f"run={run['vertical_kN']:.0f}/{run['tension_kN']:.0f}/"
             f"{run['horizontal_kN']:.0f}, Mu_tens={lat.get('Mu_tens_clean_kNm', 0):.1f}, "
             f"2R={2.0 * cone.get('R_top_m', 0):.2f} m vs s_min={cone.get('s_min_m')} m")


# ===================== g9 collinear free layout -> 1D projection fallback
def g9():
    p = group_payload(group={"layout": "free",
                             "points": [[0, 0], [1, 1], [2, 2], [3, 3]],
                             "ex_m": 0.3, "ey_m": 0.0})
    p["loads"]["vertical"] = 1000
    g = index._compute_all(p)["group"]
    ok = g["distribution_mode"] == "collinear"
    ok &= "unresisted_moment_kNm" in g and g["unresisted_moment_kNm"] > 0
    ok &= any("NOT resisted axially" in w for w in g["warnings"])
    # axial equilibrium still exact; no NaN; the resisted component = 0.7071*M_y
    s_p = sum(pl["P_i_kN"] for pl in g["piles"])
    ok &= close(s_p, 1000.0, 1e-9)
    ok &= all(math.isfinite(pl["P_i_kN"]) for pl in g["piles"])
    # closed form: t_i = ct*x_i + st*y_i, sum(t^2) = I_x + I_y = 10,
    # m_r = 300*cos(45) = 212.13 -> delta P_i = m_r*t_i/10 = +/-45, +/-15
    pis = sorted({round(pl["P_i_kN"], 6) for pl in g["piles"]})
    ok &= pis == [205.0, 235.0, 265.0, 295.0]
    gate(9, "collinear free layout (45 deg row): 1D projection fallback, "
            "unresisted perpendicular moment reported, no NaN, sum exact",
         ok, f"P_i={pis}, unresisted={g.get('unresisted_moment_kNm', 0):.1f} kNm "
             f"(M_y=300 -> 0.7071*300=212.1)")


# ------------------------------------------------------------- extras ----
def extra_min_spacing():
    grid = pile_group.pile_points({"layout": "grid", "nx": 3, "ny": 3,
                                   "sx_m": 2.0, "sy_m": 2.0})
    free_l = pile_group.pile_points(
        {"layout": "free", "points": [[0, 0], [1, 0], [2, 0], [0, 1], [0, 2]]})
    diag = pile_group.pile_points(
        {"layout": "free", "points": [[0, 0], [1, 1], [2, 2], [3, 3]]})
    ok = (close(pile_group.min_spacing(grid), 2.0, 1e-12)
          and close(pile_group.min_spacing(free_l), 1.0, 1e-12)
          and close(pile_group.min_spacing(diag), math.sqrt(2.0), 1e-12))
    gate("S", "s_min: grid = min(sx, sy), free = pairwise minimum",
         ok, f"grid={pile_group.min_spacing(grid)}, L={pile_group.min_spacing(free_l)}, "
             f"diag={pile_group.min_spacing(diag):.4f}")


def extra_invalid_group_400():
    """Invalid group input surfaces as a ValueError -> API 400 (not a 500)."""
    try:
        index._compute_all(group_payload(group={"layout": "hex",
                                                "sx_m": 0.0, "sy_m": -1.0}))
        ok = False
        det = "no error raised"
    except ValueError as exc:
        ok = "Group:" in str(exc)
        det = f"ValueError: {str(exc)[:60]}"
    gate("V", "invalid group input -> loud ValueError (API 400), not a crash",
         ok, det)


def g10():
    # Peer-review envelope fix: P and T are SEPARATE load envelopes.
    # Case A (all-compression, the peer worked example): 2x2, s = 2.0,
    #   P = 1800, e_x = 0.5 -> x = +-1, sum(x^2) = 4*1^2 = 4, M_y = 900
    #   -> delta = 900*1/4 = 225 -> P_i = {225, 675} (all compression,
    #   no tilting uplift); T = 1000 separate -> T_crit = T/n = 250 kN
    #   EXACTLY (the naive min(P_i) - T/n would give -25).
    # Case B (mixed, where the old sum formula really failed):
    #   2x2 s=1.6, P = 2000, e_x = 1.0 -> P_i = {-125, 1125}; T = 1000
    #   separate -> T_crit = max(125, 250) = 250 (the old sum gave 375).
    ok = True
    det = []
    # Case A
    g = index._compute_all(group_payload(
        group={"nx": 2, "ny": 2, "sx_m": 2.0, "sy_m": 2.0, "ex_m": 0.5},
        loads={"vertical": 1800, "tension": 1000, "horizontal": 0})) ["group"]
    pis = sorted({round(pl["P_i_kN"], 9) for pl in g["piles"]})
    ok &= pis == [225.0, 675.0] and close(g["P_min_kN"], 225.0, 1e-12)
    ok &= close(g["uplift_from_pm_kN"], 0.0, 1e-12)
    ok &= close(g["T_crit_kN"], 250.0, 1e-12)
    ok &= close(g["run_loads"]["tension_kN"], 250.0, 1e-12)
    ok &= g["uplift_pile_active"]
    det.append(f"A: P_i={pis}, T_crit={g['T_crit_kN']:.1f}")
    # Case B - the old sum formula would have returned 375 here
    g = index._compute_all(group_payload(
        group={"nx": 2, "ny": 2, "sx_m": 1.6, "sy_m": 1.6, "ex_m": 1.0},
        loads={"vertical": 2000, "tension": 1000, "horizontal": 200}))["group"]
    ok &= close(g["P_min_kN"], -125.0, 1e-9)
    ok &= close(g["uplift_from_pm_kN"], 125.0, 1e-9)
    ok &= close(g["T_crit_kN"], 250.0, 1e-9)
    ok &= close(g["run_loads"]["tension_kN"], 250.0, 1e-9)
    det.append(f"B: P_min={g['P_min_kN']:.0f}, T_crit={g['T_crit_kN']:.1f} "
               "(old sum formula: 375)")
    # T=0 keeps the pure P+M envelope (regression against g8)
    g = index._compute_all(group_payload(
        group={"nx": 2, "ny": 2, "sx_m": 1.6, "sy_m": 1.6, "ex_m": 1.0},
        loads={"vertical": 2000, "tension": 0, "horizontal": 200}))["group"]
    ok &= close(g["T_crit_kN"], 125.0, 1e-9)
    det.append(f"T=0: T_crit={g['T_crit_kN']:.1f}")
    gate(10, "peer envelope fix: T_crit = max(max(0,-min(P_i)), T/n) - "
            "Case A {225,675}+T=1000 -> 250 (not -25), Case B P_min=-125 "
            "+T=1000 -> 250 (old sum: 375), T=0 -> 125",
         ok, "; ".join(det))


def g11():
    # Preventive advisory (peer review item 3): rock socket + T_crit > 0
    # with uplift upgrades OFF -> R_top = D/2 + L_s*tan(30 deg) estimate,
    # warning when 2*R_top > s_min, zero effect on computed numbers.
    # P1 stack: D = 0.7 m; engine pile: cut_off defaults to -1 m (the
    # payload carries the inert 'cut_off_level' key - the API contract is
    # 'cut_off'), toe at 21 m; rock 5.2-22 m -> L_s = 21 - 5.2 = 15.8 m,
    # R_top_est = 0.35 + 15.8*tan(30 deg) = 9.4721 m, 2R = 18.94 > s_min = 2.
    p = group_payload(loads={"vertical": 1800, "tension": 1000,
                             "horizontal": 0},
                      group={"nx": 2, "ny": 2, "sx_m": 2.0, "sy_m": 2.0,
                             "ex_m": 0.0})
    g = index._compute_all(p)["group"]
    exp_r = 0.35 + 15.8 * math.tan(math.radians(30.0))
    adv = g.get("cone_overlap_advisory") or {}
    ok = (close(g["T_crit_kN"], 250.0, 1e-12)
          and adv.get("checked") and adv.get("advisory_only")
          and close(adv.get("R_top_est_m", 0.0), exp_r, 1e-12)
          and close(adv.get("L_s_m", 0.0), 15.8, 1e-12)
          and adv.get("overlaps_est") is True
          and any("MAY overlap" in w for w in g["warnings"]))
    det = [f"R_top_est={adv.get('R_top_est_m', 0):.4f} m (exp {exp_r:.4f}), "
           f"2R={2 * adv.get('R_top_est_m', 0):.2f} > s_min={adv.get('s_min_m')}"]
    # advisory-only: the engine numbers must be untouched by the advisory
    # (same geometry, T=0 -> no uplift machinery, advisory absent)
    p0 = group_payload(loads={"vertical": 1800, "tension": 0,
                              "horizontal": 0},
                       group={"nx": 2, "ny": 2, "sx_m": 2.0, "sy_m": 2.0,
                              "ex_m": 0.0})
    g0 = index._compute_all(p0)["group"]
    ok &= g0.get("cone_overlap_advisory") is None
    det.append("; T=0 -> no advisory")
    # upgrades ON -> the REAL cone check runs post-run, advisory stays off
    p1 = group_payload(
        settings={"lateral_method": "py_nonlinear", "head_type": "free",
                  "uplift_upgrades": True, "xi_sand": 0.75, "xi_clay": 1.0},
        loads={"vertical": 1800, "tension": 1000, "horizontal": 0},
        group={"nx": 2, "ny": 2, "sx_m": 2.0, "sy_m": 2.0, "ex_m": 0.0})
    g1_ = index._compute_all(p1)["group"]
    ok &= g1_.get("cone_overlap_advisory") is None
    ok &= (g1_.get("cone_overlap") or {}).get("checked")
    det.append("; upgrades ON -> real cone check, no advisory")
    gate(11, "preventive advisory: rock socket + T_crit>0 + upgrades OFF -> "
            "R_top=D/2+L_s*tan(30) warning only, no numbers touched",
         ok, "".join(det))


def main():
    print("=== Phase 3 / T1 (3-a) gates ===")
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
    extra_min_spacing()
    extra_invalid_group_400()
    failed = [r for r in RESULTS if not r[2]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} gates passed")
    if failed:
        print("FAILED:", [f"g{r[0]} {r[1]}" for r in failed])
        sys.exit(1)


if __name__ == "__main__":
    main()
