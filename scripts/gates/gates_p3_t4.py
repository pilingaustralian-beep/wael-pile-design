# gates_p3_t4.py - Phase 3 / T4 (3-d) acceptance gates.
# Peer-approved set (plan section 3-d, peer spec 2026-12-29):
#   g1  no-group byte-parity (full response SHA vs the golden layers),
#   g2  AASHTO pm table: 3D / 4D midpoint / 5D / <3D hold / 5D<s<8D hold /
#       >=8D no-interaction,
#   g3  p_group = p_m * p_single on the FULL curve at SMALL and LARGE
#       displacement together (sand / Matlock / Welch & Reese) + rock
#       UNREDUCED (ratio 1.0),
#   g4  end-to-end 3x3 at s/D < 3D: row classes, y0 AND Mmax increase
#       from the leading to the shielded rows, envelope + governing class,
#       loud non-conservative warning, per-pile classes, reversal swap,
#   g5  y0 DROPS as p_m grows (0.3 -> 0.6 -> 0.9, strict), same for Mmax,
#   g6  fd_linear: NOT reduced by p_m + explicit note (pm applies to
#       py_nonlinear only),
#   g7  non-convergence propagates: converged = False on the class AND
#       the block + loud warning (max_iter override),
#   g8  single row 1 x ny -> ALL row1 (peer spec); 1x1 -> pm = 1.0,
#   g9  H_group = 0: clean guard y0 = Mmax = 0 with a note (no error),
#   g10 response completeness + naming discipline (no Q_group keys).
# Run from repo root:  python3 scripts/gates/gates_p3_t4.py
import hashlib
import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.getcwd(), "api"))
if os.path.join(os.getcwd(), "scripts", "gates") not in sys.path:
    sys.path.insert(0, os.path.join(os.getcwd(), "scripts", "gates"))

import index  # noqa: E402
import pile_group_lateral as pgl  # noqa: E402
import py_bridge  # noqa: E402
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
                           "horizontal": 300, "moment": 0},
        "settings": settings or {"fcu": 40, "fy": 460, "fos_geotech": 2.5,
                                 "socket_mode": False},
        "layers": layers,
        "group": group or {"enabled": False},
    }


def run(p):
    return index._compute_all(json.loads(json.dumps(p)))


SAND = [{"name": "Sand", "type": "sand", "top": 0, "bottom": 20,
         "gamma": 18, "strength": 30, "coef": 20, "es": 20000}]
GEOM = {"dia": 700, "length": 10.0, "cut_off": 0.0, "ground": 0.0,
        "gwt": -99.0, "cover": 75}
GRID_3X3 = {"enabled": True, "layout": "grid", "nx": 3, "ny": 3,
            "sx_m": 1.5, "sy_m": 1.5, "ex_m": 0.0, "ey_m": 0.0}
PY_SETTINGS = {"fcu": 40, "fy": 460, "fos_geotech": 2.5,
               "socket_mode": False, "lateral_method": "py_nonlinear"}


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
        # the single-pile "lateral" block legitimately exists without a
        # group - only the GROUP block (resp["group"] -> .lateral) leaks.
        no_leak = ("group" not in resp
                   and "capacity" not in json.dumps(resp))
        ok &= match and no_leak
        det.append(f"{key}: {'match' if match else 'MISMATCH'}")
    gate(1, "no-group byte-parity intact after the 3-d wiring (SHA + no "
            "group/lateral leak)", ok, "; ".join(det))


# ================================== g2 AASHTO p-multiplier table
def g2():
    ok = True
    det = []
    cases = [
        (3.0, (0.8, 0.4, 0.3), "interpolated"),
        (4.0, (0.9, 0.625, 0.5), "interpolated"),   # plan midpoint 4D
        (5.0, (1.0, 0.85, 0.7), "interpolated"),
        (2.143, (0.8, 0.4, 0.3), "held_3d_below_table"),
        (6.0, (1.0, 0.85, 0.7), "held_5d"),
        (9.0, (1.0, 1.0, 1.0), "no_interaction_beyond_8d"),
    ]
    for ratio, exp, reg in cases:
        v = pgl.pm_row(ratio)
        good = all(close(a, b, 1e-12) for a, b in zip(v[:3], exp)) \
            and v[3] == reg
        ok &= good
        det.append(f"{ratio:.3f}:{v[3]}")
    gate(2, "AASHTO pm table: 3D (0.8/0.4/0.3), 4D midpoint (0.9/0.625/"
            "0.5), 5D (1.0/0.85/0.7), <3D holds 3D, 5D<s<8D holds 5D, "
            ">=8D no interaction", ok, ", ".join(det))


# ========= g3 p_group = p_m * p_single on the FULL curve + rock exempt
def g3():
    ok = True
    det = []
    D, EI = 0.7, math.pi * 0.7 ** 4 / 64.0 * 30000.0 * 1000.0
    z = np.linspace(0.0, 10.0, 201)
    gwt = 99.0
    pm = 0.4
    profiles = [
        ("sand", [{"name": "Sand", "type": "sand", "top": 0, "bottom": 20,
                   "gamma": 18, "strength": 30, "es": 20000}]),
        ("matlock", [{"name": "Clay", "type": "clay", "top": 0,
                      "bottom": 20, "gamma": 18, "strength": 60,
                      "coef": 1.0, "es": 15000}]),
        ("welch_reese", [{"name": "Clay", "type": "clay", "top": 0,
                          "bottom": 20, "gamma": 18, "strength": 150,
                          "coef": 1.0, "es": 30000}]),
        ("rock", [{"name": "Rock", "type": "rock", "top": 0, "bottom": 20,
                   "gamma": 23, "strength": 5, "es": 500000}]),
    ]
    for name, raw in profiles:
        layers = index.build_layers({"layers": raw})
        model = py_bridge.build_py_model(layers, D, EI, z, gwt)
        base = model["py_fn"]
        wrapped = pgl.wrap_py_fn(model, pm)
        for label, yv in (("small", 1e-6), ("large", 0.05)):
            y_arr = np.full(z.shape, yv)
            p_b = base(z, y_arr)
            p_w = wrapped(z, y_arr)
            nz = np.abs(p_b) > 1e-12
            exp = 1.0 if name == "rock" else pm
            good = (np.allclose(p_w[nz] / p_b[nz], exp, rtol=1e-9,
                                atol=1e-12)
                    and np.allclose(p_w[~nz], 0.0, atol=1e-12))
            ok &= good
            det.append(f"{name}@{label}={float(np.nanmean(p_w[nz] / p_b[nz])):.4f}")
    gate(3, "wrap: p_group = p_m * p_single on sand/Matlock/Welch&Reese at "
            "SMALL and LARGE y alike (initial slope k*z AND p_u reduced "
            "together); rock ratio = 1.0 (never reduced)", ok,
         ", ".join(det))


# ============= g4 end-to-end 3x3 at s/D < 3D (classes + warning + swap)
def g4():
    p = payload(GEOM, SAND, settings=dict(PY_SETTINGS),
                group=dict(GRID_3X3))
    resp = run(p)
    lat = resp["group"]["lateral"]
    cls = {c["pm"]: c for c in lat["classes"]}
    ok = (lat["mode"] == "pm_scaled_py_nonlinear"
          and close(lat["H_i_kN"], 300.0 / 9.0, 1e-12)
          and len(lat["classes"]) == 3
          and close(lat["s_over_D"], 1.5 / 0.7, 1e-12)
          and any("NON-CONSERVATIVE" in w for w in lat["warnings"]))
    y0s = [cls[v]["y0_mm"] for v in (0.8, 0.4, 0.3)]
    mms = [cls[v]["Mmax_kNm"] for v in (0.8, 0.4, 0.3)]
    ok &= (y0s[0] < y0s[1] < y0s[2]) and (mms[0] < mms[1] < mms[2])
    ok &= (close(lat["y0_env_mm"], y0s[2], 1e-12)
           and close(lat["Mmax_env_kNm"], mms[2], 1e-12)
           and lat["governing_class"] == "row3+"
           and lat["governing_pm"] == 0.3)
    ok &= lat["converged"] and all(c["converged"] for c in lat["classes"])
    # per-pile classes: x = -1.5 -> row3+, x = 0 -> row2, x = +1.5 -> row1
    pl = resp["group"]["piles"]
    counts = {}
    for q in pl:
        counts[q["row_class"]] = counts.get(q["row_class"], 0) + 1
    ok &= counts == {"row3+": 3, "row2": 3, "row1": 3}
    i_back = next(q["i"] for q in pl if q["row_class"] == "row3+")
    i_front = next(q["i"] for q in pl if q["row_class"] == "row1")
    ok &= (lat["per_pile_row_class_neg"][i_back] == "row1"
           and lat["per_pile_row_class_neg"][i_front] == "row3+"
           and lat["reversal"]["same_class_set"] is True)
    gate(4, "3x3 s=1.5 (s/D=2.14 < 3D): pm held 0.8/0.4/0.3 + LOUD "
            f"non-conservative warning; y0 {y0s[0]:.3f} -> {y0s[1]:.3f} -> "
            f"{y0s[2]:.3f} mm and Mmax {mms[0]:.1f} -> {mms[1]:.1f} -> "
            f"{mms[2]:.1f} kNm from the leading to the shielded rows; "
            "envelope/governing = row3+; reversal swaps leading/trailing",
         ok, f"y0_env={lat['y0_env_mm']:.4f}, "
             f"Mmax_env={lat['Mmax_env_kNm']:.2f}, conv={lat['converged']}")


# ==================== g5 y0 DROPS as p_m grows (unit-level solves)
def g5():
    layers = index.build_layers({"layers": [dict(SAND[0])]})
    D, EI = 0.7, math.pi * 0.7 ** 4 / 64.0 * 30000.0 * 1000.0
    z = np.linspace(0.0, 10.0, 201)
    model = py_bridge.build_py_model(layers, D, EI, z, 99.0)
    h_i = 300.0 / 9.0
    y0s, mms = [], []
    for pm in (0.3, 0.6, 0.9):
        r = pgl.solve_class(model, pm, h_i, 1.5, "fixed", 100)
        y0s.append(r["y0_mm"])
        mms.append(r["Mmax_kNm"])
        ok_conv = r["converged_sls"] and r["converged_uls"]
        if not ok_conv:
            gate(5, "y0 drops as p_m grows", False, "class not converged")
            return
    ok = (y0s[0] > y0s[1] > y0s[2]) and (mms[0] > mms[1] > mms[2])
    gate(5, "monotonic stiffness: y0 strictly DROPS as p_m grows "
            f"({y0s[0]:.4f} -> {y0s[1]:.4f} -> {y0s[2]:.4f} mm for pm "
            f"0.3 -> 0.6 -> 0.9), same for Mmax ({mms[0]:.1f} -> "
            f"{mms[1]:.1f} -> {mms[2]:.1f} kNm)",
         ok, f"y0s={['%.4f' % v for v in y0s]}")


# ==================== g6 fd_linear NOT reduced + explicit note
def g6():
    st = {"fcu": 40, "fy": 460, "fos_geotech": 2.5, "socket_mode": False,
          "lateral_method": "fd_linear"}
    p = payload(GEOM, SAND, settings=st,
                group={"enabled": True, "layout": "grid", "nx": 2, "ny": 2,
                       "sx_m": 1.5, "sy_m": 1.5, "ex_m": 0.0, "ey_m": 0.0})
    resp = run(p)
    lat = resp["group"]["lateral"]
    fd_y0 = resp["lateral"]["y0_mm"]
    fd_m = resp["lateral"]["Mmax"]
    ok = (lat["mode"] == "unreduced"
          and close(lat["y0_env_mm"], fd_y0, 1e-12)
          and close(lat["Mmax_env_kNm"], fd_m, 1e-12)
          and any("py_nonlinear ONLY" in n for n in lat["notes"])
          and all(c["solved"] is False for c in lat["classes"])
          and lat["reversal"]["enveloped"] is False)
    gate(6, "fd_linear: envelope = critical-pile fd_linear result "
            f"(y0={fd_y0:.4f} mm, Mmax={fd_m:.1f} kNm) UNREDUCED, explicit "
            "note that pm applies to py_nonlinear only", ok,
         f"mode={lat['mode']}")


# ============== g7 non-convergence propagates (max_iter override)
def g7():
    grp = dict(GRID_3X3, lateral={"max_iter": 2})
    p = payload(GEOM, SAND, settings=dict(PY_SETTINGS), group=grp,
                loads={"vertical": 1800, "tension": 0, "horizontal": 2000,
                       "moment": 0})
    resp = run(p)
    lat = resp["group"]["lateral"]
    some_nc = any(not c["converged"] for c in lat["classes"])
    ok = (lat["max_iter"] == 2
          and some_nc
          and lat["converged"] is False
          and any("DID NOT CONVERGE" in w for w in lat["warnings"]))
    gate(7, "non-convergence: with group.lateral.max_iter=2 under H=2000 "
            "the class passes report converged=False, the block carries "
            "converged=False and a LOUD warning", ok,
         f"converged={lat['converged']}, "
         f"nc={[c['pm'] for c in lat['classes'] if not c['converged']]}")


# ==================== g8 single row 1 x ny -> ALL row1; 1x1 pm = 1.0
def g8():
    grp = {"enabled": True, "layout": "grid", "nx": 1, "ny": 3,
           "sx_m": 1.5, "sy_m": 1.5, "ex_m": 0.0, "ey_m": 0.0}
    p = payload(GEOM, SAND, settings=dict(PY_SETTINGS), group=grp)
    lat = run(p)["group"]["lateral"]
    pl = run(p)["group"]["piles"]
    ok = (all(q["row_class"] == "row1" for q in pl)
          and len(lat["classes"]) == 1
          and lat["classes"][0]["classes"] == ["row1"]
          and close(lat["classes"][0]["pm"], 0.8, 1e-12))
    # 1x1: no spacing -> pm = 1.0
    grp1 = {"enabled": True, "layout": "grid", "nx": 1, "ny": 1,
            "sx_m": 1.5, "sy_m": 1.5, "ex_m": 0.0, "ey_m": 0.0}
    p1 = payload(GEOM, SAND, settings=dict(PY_SETTINGS), group=grp1)
    lat1 = run(p1)["group"]["lateral"]
    ok &= (close(lat1["pm_table"]["row1"], 1.0, 1e-12)
           and any("No spacing" in n for n in lat1["notes"]))
    gate(8, "1 x ny single row: ALL piles row1 (peer spec) with the row1 "
            "pm; 1x1 group: pm = 1.0 with the no-spacing note", ok,
         f"pm={lat['classes'][0]['pm']}")


# ==================== g9 H_group = 0 clean guard
def g9():
    p = payload(GEOM, SAND, settings=dict(PY_SETTINGS), group=dict(GRID_3X3),
                loads={"vertical": 1800, "tension": 0, "horizontal": 0,
                       "moment": 0})
    lat = run(p)["group"]["lateral"]
    ok = (close(lat["y0_env_mm"], 0.0, 1e-12)
          and close(lat["Mmax_env_kNm"], 0.0, 1e-12)
          and any("H_group = 0" in n for n in lat["notes"])
          and lat["converged"] is True
          and "error_note" not in lat
          and all(c["solved"] is False for c in lat["classes"]))
    gate(9, "H_group = 0: y0 = Mmax = 0 with the explicit note (no error, "
            "no solves; 3%P / P/75 stay in the 3-a critical run)", ok,
         f"y0_env={lat['y0_env_mm']}")


# ============== g10 completeness + naming discipline
def g10():
    p = payload(GEOM, SAND, settings=dict(PY_SETTINGS), group=dict(GRID_3X3))
    resp = run(p)
    lat = resp["group"]["lateral"]
    required = ["task", "lateral_method", "H_total_kN", "H_i_kN", "n_piles",
                "s_min_m", "s_over_D", "pm_table", "classes", "y0_env_mm",
                "Mmax_env_kNm", "governing_class", "converged", "reversal",
                "per_pile_row_class", "warnings", "notes"]
    ok = all(k in lat for k in required)
    ok &= not any(k.startswith("Q_group") for k in keys_of(lat))
    pl = resp["group"]["piles"]
    ok &= all("row_class" in q and "pm_lateral" in q for q in pl)
    gate(10, "lateral block complete (all keys), naming discipline (no "
            "Q_group keys), per-pile row_class / pm_lateral present",
         ok, f"keys={len(keys_of(lat))}")


def main():
    print("=== Phase 3 / T4 (3-d) gates ===")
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
    failed = [r for r in RESULTS if not r[2]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} gates passed")
    if failed:
        print("FAILED:", [f"g{r[0]} {r[1]}" for r in failed])
        sys.exit(1)


if __name__ == "__main__":
    main()
