# gates_t3.py - Phase 2 T3-a/T3-b acceptance gates (peer-approved set
# g1..g9 + the dimensional gate). Run from repo root:
#   python3 scripts/gates/gates_t3.py
import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.getcwd(), "api"))

import index  # noqa: E402
import py_bridge  # noqa: E402
import py_curves  # noqa: E402
import beam_1d  # noqa: E402
from inputs import SoilLayer, PileGeometry, Loads, DesignOptions, SoilType, PileHeadType  # noqa: E402

HERE = os.path.dirname(__file__)
RESULTS = []


def gate(num, name, ok, detail=""):
    RESULTS.append((num, name, bool(ok), detail))
    print(("PASS" if ok else "FAIL") + f"  g{num}  {name}" + (f"  [{detail}]" if detail else ""))


def close(a, b, tol=1e-9):
    return abs(float(a) - float(b)) <= tol * max(1.0, abs(float(b)))


# ---------------------------------------------------------------- payloads
P1 = {
    "geometry": {"dia": 700, "length": 20.0, "cut_off_level": 0.0,
                 "ground_level": 0.0, "gwt_level": -2.0, "cover": 75},
    "loads": {"vertical": 3500, "tension": 0, "horizontal": 150, "moment": 0},
    "reinf": {"bar_dia": 20, "num_bars": 10, "stirrup_dia": 10, "stirrup_sp": 150},
    "settings": {"fcu": 40, "fy": 460, "fos_geotech": 2.5, "fos_structural": 1.5,
                 "nh": 5, "rho_min": 0.4, "socket_mode": True,
                 "gulf_lateral": False, "head_type": "fixed",
                 "quc_unit": "MPa", "rock_method": "rosenberg"},
    "layers": [
        {"name": "Sandy Fill", "type": "sand", "top": 0, "bottom": 2,
         "gamma": 17, "strength": 28, "coef": 50, "es": 15000},
        {"name": "Firm Clay", "type": "clay", "top": 2, "bottom": 5.2,
         "gamma": 18, "strength": 60, "coef": 0.65, "es": 18000},
        {"name": "Weak Rock", "type": "rock", "top": 5.2, "bottom": 22,
         "gamma": 24, "strength": 1.5, "coef": 30, "es": 200000,
         "alpha_rock": 0.4, "rqd": 0.9},
    ],
}


def with_settings(payload, **kw):
    p = json.loads(json.dumps(payload))
    p["settings"].update(kw)
    return p


# =============================================================== g1 parity
def g1():
    with open(os.path.join(HERE, "golden_v330.json")) as fh:
        golden = json.load(fh)
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import capture_golden_v330 as cg

    ok = True
    det = []
    import hashlib
    for key, payload in (("P1", P1),):
        resp = index._compute_all(json.loads(json.dumps(payload)))
        blob = json.dumps(cg.fingerprint(resp), sort_keys=True,
                          allow_nan=False)
        sha = hashlib.sha256(blob.encode()).hexdigest()
        match = sha == golden[key]["sha256"]
        ok &= match
        det.append(f"{key}: {'match' if match else 'MISMATCH ' + sha[:8]}")
    gate(1, "default reese_matlock path byte-identical to pre-edit v3.3.0",
         ok, "; ".join(det))


# ================================================ g2 T2 generator prints
def g2():
    ok = True
    det = []
    C1, C2, C3 = py_curves.api_sand_coeffs(30.0)
    ok &= close(C1, 1.9117, 1e-3) and close(C2, 2.6667, 1e-3) and close(C3, 28.7451, 1e-3)
    det.append(f"C1={C1:.4f} C2={C2:.4f} C3={C3:.4f}")
    A = py_curves.api_sand_A(np.array([0.75 * 0.8]), 0.8, cyclic=False)[0]
    ok &= close(A, 2.400, 1e-9)
    A_c = py_curves.api_sand_A(np.array([0.75 * 0.8]), 0.8, cyclic=True)[0]
    ok &= close(A_c, 0.900, 1e-9)
    det.append(f"A(0.75D) static={A:.3f} cyclic={A_c:.3f}")
    # hinge: A reaches its 0.9 floor at z/D = 2.625
    A_h = py_curves.api_sand_A(np.array([2.625 * 0.8]), 0.8, cyclic=False)[0]
    ok &= close(A_h, 0.9, 1e-9)
    D, cu, sv, e50, J = 0.8, 50.0, 30.0, 0.010, 0.5
    y50 = py_curves.matlock_y50(D, e50)
    ys = np.array([0.125 * y50, 1.0 * y50, 8.0 * y50, 10.0 * y50])
    ps = py_curves.matlock_py(ys, ys, D, cu, sv, e50, J)
    ratios = ps / py_curves.matlock_pu(ys, D, cu, sv, J)
    ok &= close(ratios[0], 0.25, 1e-6) and close(ratios[1], 0.5, 1e-6) \
        and close(ratios[2], 1.0, 1e-6) and close(ratios[3], 1.0, 1e-6)
    det.append("Matlock " + "/".join(f"{r:.3f}" for r in ratios))
    ys = np.array([0.0625 * y50, 1.0 * y50, 16.0 * y50, 20.0 * y50])
    ps = py_curves.welch_reese_py(ys, ys, D, cu, sv, e50, J)
    ratios = ps / py_curves.matlock_pu(ys, D, cu, sv, J)
    ok &= close(ratios[0], 0.25, 1e-6) and close(ratios[1], 0.5, 1e-6) \
        and close(ratios[2], 1.0, 1e-6) and close(ratios[3], 1.0, 1e-6)
    det.append("W&R " + "/".join(f"{r:.3f}" for r in ratios))
    # tanh limit: p/(k z y) -> 1 as y -> 0
    k = 16000.0
    y_small = np.array([1e-9])
    p_small = py_curves.api_sand_py(np.array([1.0]), y_small, 0.8, 30.0,
                                    np.array([30.0]), k)
    ok &= close(p_small[0] / (k * 1.0 * y_small[0]), 1.0, 1e-6)
    det.append("tanh limit k*z ok")
    gate(2, "T2 generator fingerprints (coeffs / hinge / saturation / points)",
         ok, "; ".join(det))


# ============================================ g3 reference case converges
def g3():
    resp = index._compute_all(with_settings(P1, lateral_method="py_nonlinear"))
    lat = resp["lateral"]
    ok = lat.get("method") != "unavailable" and lat.get("converged_sls") \
        and lat.get("converged_uls")
    gate(3, "reference case (sand+clay+rock) py_nonlinear converges (SLS+ULS)",
         ok, f"it_s={lat.get('iterations_sls')} it_u={lat.get('iterations_uls')} "
             f"rel={lat.get('max_rel_uls'):.2e} Mu={lat.get('Mu_max_kNm'):.1f} "
             f"y0={lat.get('y0_mm'):.2f}mm")


# ================================================ g4 softening direction
def g4():
    lat = index._compute_all(with_settings(P1, lateral_method="py_nonlinear"))["lateral"]
    mu = lat["Mu_max_kNm"]
    ms = lat["M_service_kNm"]
    ok = mu >= 1.5 * ms
    gate(4, "M_u(1.5H) >= 1.5*M_service (p-y softening -> superlinear)",
         ok, f"Mu={mu:.1f} vs 1.5*Ms={1.5 * ms:.1f} (ratio {mu / max(ms, 1e-9):.3f})")


# ========================================== g5 anti-double-factoring shear
def g5():
    resp = index._compute_all(with_settings(P1, lateral_method="py_nonlinear"))
    lat = resp["lateral"]
    st = resp["structural"]
    v_u = st["shear"]["V_u_kn"]
    vu_max = lat["Vu_max_kN"]
    ok = close(v_u, vu_max, 1e-9)
    v_service = max(abs(row[3]) for row in lat["curve"])
    gate(5, "shear consumes ULS V_u directly (fos_load=1.0, no 1.5x double count)",
         ok, f"shear.V_u={v_u:.1f} == Vu_max={vu_max:.1f} (1.5*Vs={1.5 * v_service:.1f})")


# ================================================ g6 rock spring dimension
def g6():
    ok = True
    det = []
    d_m, ei = 0.7, 1000.0 * 30000.0 * math.pi * 0.7 ** 4 / 64.0
    k1 = py_bridge.vesic_k1(200000.0, d_m, ei)
    y = 0.01
    p = k1 * y                                  # kN/m by construction
    ok &= k1 > 0.3 * 200000.0 and k1 < 3.0 * 200000.0   # same order as E_m
    # 1-d core consistency: peer nu factor = 0.65/(1-0.25^2)/0.65 = 1.0667
    root = ((200000.0 * d_m ** 4) / ei) ** (1.0 / 12.0)
    k1_1d = 0.65 * root * 200000.0
    ok &= close(k1 / k1_1d, 1.0 / (1.0 - 0.25 ** 2), 1e-12)
    det.append(f"k1={k1:.0f} kN/m2, p({y}m)={p:.1f} kN/m, k1/E_m={k1 / 200000.0:.2f}")
    # end-to-end: py mode with a rock layer present runs, p(z) col present
    lat = index._compute_all(with_settings(P1, lateral_method="py_nonlinear"))["lateral"]
    has_p = len(lat["curve_uls"][0]) == 5
    ok &= has_p
    det.append(f"curve_uls 5-col={has_p}")
    gate(6, "rock spring: k1 in kN/m2 (Vesic+nu_r), p=k1*y in kN/m, consistent with 1-d core",
         ok, "; ".join(det))


# ============================================ g7 non-convergence is loud
def g7():
    resp = index._compute_all(with_settings(P1, lateral_method="py_nonlinear"))
    lat_ok = resp["lateral"]["converged_uls"]
    payload = with_settings(P1, lateral_method="py_nonlinear")
    layers = index.build_layers(payload)
    pile, loads, options, _, _, _ = index.build_core_objects(payload)
    forced = py_bridge.run_py_nonlinear(layers, pile, loads, options, max_iter=2)
    ok = (not forced["converged_uls"]) and lat_ok
    gate(7, "non-convergence surfaced explicitly (forced max_iter=2 -> False)",
         ok, f"forced converged={forced['converged_uls']} it={forced['iterations_uls']}")


# ============================================ g8 backward compat + autos
def g8():
    resp = index._compute_all(P1)   # NO lateral_method, NO k_py/eps50/J keys
    lat = resp["lateral"]
    ok = lat.get("method") == "Simplified (Reese-Matlock)"
    # auto-derive check on the same stack, py mode, no overrides given
    lat_py = index._compute_all(with_settings(P1, lateral_method="py_nonlinear"))["lateral"]
    info = {li["name"]: li for li in lat_py["layers_py"]}
    clay = info["Firm Clay"]
    ok &= close(clay["eps50"], 0.007, 1e-12) and clay["model"] == "matlock" \
        and close(clay["J"], 0.5, 1e-12)
    sand = info["Sandy Fill"]
    ok &= sand["k_py_source"] == "api_table" and close(sand["k_py_knm3"],
                                                       6800.0, 1e-9)
    rock = info["Weak Rock"]
    ok &= rock["k1_rock_knm2"] > 0
    gate(8, "saved-project compat: no new keys -> default mode + auto tables",
         ok, f"clay eps50={clay['eps50']} {clay['model']} J={clay['J']}; "
             f"sand k_py={sand['k_py_knm3']} kN/m3 ({sand['k_py_source']}); "
             f"rock k1={rock['k1_rock_knm2']:.0f} kN/m2")


# ================================================ g9 tension clean pass
def g9():
    payload = with_settings(P1, lateral_method="py_nonlinear", head_type="free")
    payload["loads"]["tension"] = 800
    payload["loads"]["horizontal"] = 300     # H_raw (3%P = 0.03*3500 = 105)
    resp = index._compute_all(payload)
    lat = resp["lateral"]
    st = resp["structural"]
    ok = lat.get("method") != "unavailable" and "Mu_tens_clean_kNm" in lat
    # manual reproduction of the clean pass (1.5*H_raw, 0.0)
    layers = index.build_layers(payload)
    pile, loads, options, _, _, _ = index.build_core_objects(payload)
    manual = py_bridge.run_py_nonlinear(layers, pile, loads, options,
                                        clean_pass=(1.5 * 300.0, 0.0))
    ok &= close(lat["Mu_tens_clean_kNm"], manual["Mu_tens_clean_kNm"], 1e-12)
    # contamination guards: clean pass must differ from the main ULS pass
    # (which carries 3%P fallback would be max(300,105)=300 anyway; the
    # decisive guard: recompute with 3%P/Pe contamination and see it differs)
    contaminated = py_bridge.run_py_nonlinear(layers, pile, loads, options,
                                              clean_pass=(1.5 * 405.0, 0.0))
    ok &= abs(contaminated["Mu_tens_clean_kNm"] - lat["Mu_tens_clean_kNm"]) > 1.0
    # FREE head: M(0)=0 -> max moment at depth
    mu = manual["Mu_tens_clean_kNm"]
    m0 = abs(manual["curve_uls"][0][2]) if "curve_uls" in manual else 0.0
    zmax_row = max(manual["curve_sls"], key=lambda r: abs(r[2]))
    ok &= mu > m0 + 1.0 and abs(zmax_row[2]) > 1.0 and zmax_row[0] > 0.5
    # N-M tension point wired
    ok &= close(st["nm_check"]["Mu_tens_knm"], lat["Mu_tens_clean_kNm"], 1e-9)
    gate(9, "tension case: clean ULS pass (1.5*H_raw, 0) - no 3%P/P*e, max|M(z)|, FREE head ok",
         ok, f"Mu_tens={lat.get('Mu_tens_clean_kNm'):.1f} kNm; contaminated(1.5*405)=" 
             f"{contaminated['Mu_tens_clean_kNm']:.1f}; FREE-head M(0)={m0:.1f}")


# ----------------------------------------------------------------- extras
def extra_kpy_table():
    ok = (close(py_bridge.api_k_py_knm3(28, False), 6800.0, 1e-9)
          and close(py_bridge.api_k_py_knm3(32, False), 24400.0, 1e-9)
          and close(py_bridge.api_k_py_knm3(36, False), 61000.0, 1e-9)
          and close(py_bridge.api_k_py_knm3(28, True), 5400.0, 1e-9)
          and close(py_bridge.api_k_py_knm3(32, True), 16300.0, 1e-9)
          and close(py_bridge.api_k_py_knm3(36, True), 34000.0, 1e-9)
          and close(py_bridge.api_k_py_knm3(30, True), 10850.0, 1e-9))
    gate("T", "k_py API table anchors (peer gate reference values)",
         ok, "subm 5.4/16.3/34, above 6.8/24.4/61 MN/m3; phi=30 interp 10.85")


def extra_fd_linear():
    resp = index._compute_all(with_settings(P1, lateral_method="fd_linear"))
    lat = resp["lateral"]
    ok = lat.get("method") != "unavailable" and lat["Mmax"] > 0 \
        and lat["converged_sls"] and lat["converged_uls"]
    gate("F", "fd_linear runs end-to-end (k_py*z sand + Vesic clay/rock)",
         ok, f"Mmax={lat.get('Mmax', 0):.1f} kNm y0={lat.get('y0_mm', 0):.2f}mm")


def extra_unknown_mode():
    """Regression: unknown lateral_method must NOT crash _compute_all.

    Live production catch (HTTP 500): the unknown-mode branch never assigned
    Mmax -> UnboundLocalError at the min-reinforcement check. Gate: graceful
    'unavailable' lateral + explicit error note + axial results intact.
    """
    resp = index._compute_all(with_settings(P1, lateral_method="bogus_mode"))
    lat = resp["lateral"]
    axial_ok = resp["geo"]["Qu"] > 0 and resp["structural"]["N_ult_kn"] > 0
    ok = (lat.get("method") == "unavailable"
          and "unknown lateral_method" in str(lat.get("error", ""))
          and axial_ok)
    gate("X", "unknown lateral_method: graceful fallback, no 500 crash",
         ok, f"method={lat.get('method')} error_note={str(lat.get('error'))[:45]} Qu={resp['geo']['Qu']:.1f} kN")


def main():
    print("=== T3 gates (g1..g9 + extras) ===")
    g1()
    g2()
    g3()
    g4()
    g5()
    g6()
    g7()
    g8()
    g9()
    extra_kpy_table()
    extra_fd_linear()
    extra_unknown_mode()
    failed = [r for r in RESULTS if not r[2]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} gates passed")
    if failed:
        print("FAILED:", [f"g{r[0]} {r[1]}" for r in failed])
        sys.exit(1)


if __name__ == "__main__":
    main()
