# pile_group_lateral.py
"""Phase 3 / T4 (3-d): lateral group analysis - AASHTO p-multipliers.

ADDITIVE module (approved plan section 3-d, peer spec 2026-12-29).
Wired post-run by api/index.py ONLY when payload.group.enabled is true;
attaches group_info["lateral"] and adds per-pile row_class / pm_lateral
keys.  Payloads without the group key (or enabled=false) never reach
this module -> byte-identical responses.  Receives the ORIGINAL payload
(payload_root): the redirected critical-pile copy strips payload.group,
which would lose the group.lateral options (max_iter).

THE CRITICAL PEER POINT - p_m scales the FULL p-y curve, NOT p_u alone:
    p_group(y)   = p_m * p_single(y)          on sand/clay nodes
    k_sec_group  = p_m * k_sec_single(y)      (automatic: the secant
    iteration inside py_curves.solve_nonlinear derives the springs from
    the TRUE curve, so the initial slope k*z and the ultimate p_u are
    both reduced by the SAME ratio p_m - reducing p_u alone would leave
    the small-displacement slope k*z unreduced).
    ROCK nodes are NEVER reduced (p_m = 1.0 on the Vesic linear spring)
    - documented in the response (peer spec).

Row classes (AASHTO LRFD p-multiplier table; s = s_min from 3-a):
    s/D < 3        : hold the 3D values + LOUD non-conservative warning
                     (outside the AASHTO table)
    3D <= s/D <= 5D: linear interpolation per row class between
                     3D (0.8 / 0.4 / 0.3) and 5D (1.0 / 0.85 / 0.7)
    5D < s/D < 8D  : hold the 5D values + note (conservative hold)
    s/D >= 8D      : 1.0 (no interaction assumed - outside the table)
                     + note (peer reading of the "< 8D" clause; flip to
                     a held-5D on request).
Classes: a single row perpendicular to the load (nx = 1) -> ALL row1;
    nx = 2 -> row1, row2; nx >= 3 -> row1, row2, row3+.  FREE layouts:
    piles ranked by DISTINCT x-projections from the LEADING edge
    (max x), capped at row3+.  REVERSAL: both +x and -x directions are
    enveloped; a symmetric grid yields the SAME class set, so the
    per-class solves are shared (per-pile classes swap leading/trailing
    between the two directions - both assignments are reported).

SLS/ULS separation (peer spec): each DISTINCT p_m gets ONE nonlinear
p-y pair of solves on the engine model (same D / EI / node grid / head
as the critical pile):
    SLS:  H_i = H_group / n        with M_t = 0 - the accidental
          out-of-plumb (e = 75 mm) and the 3%P / P/75 lateral checks
          are already covered by the 3-a critical-pile run
    ULS:  1.5 * H_i
y0 per pm = head displacement (SLS); Mmax per pm = max |M| (ULS).
V_i = H/n equal share is the stated MVP simplification (a real stiff
cap transfers more shear to the leading row).
Any non-converged pass -> converged = False on that class AND on the
block (explicit, never silent - same philosophy as py_curves).

fd_linear (and the legacy reese_matlock default): NOT reduced - the
p-multipliers apply to py_nonlinear ONLY (explicit note); the reported
envelope is then the critical-pile lateral result, unreduced.

H_group = 0: clean guard - y0 = Mmax = 0 with an explicit note (no
error, no solves); the 3-a critical run still covers 3%P / P/75.

All strings are English (the web layer stays 100% English).
"""
import math

import numpy as np

from py_bridge import build_py_model, _ei_knm2, _head_mode, _z_grid
from py_curves import solve_nonlinear

AASHTO_3D = (0.8, 0.4, 0.3)          # row1 / row2 / row3+ at s/D = 3
AASHTO_5D = (1.0, 0.85, 0.7)         # row1 / row2 / row3+ at s/D = 5
CLASS_NAMES = ("row1", "row2", "row3+")
ULS_FACTOR = 1.5                     # peer spec: ULS pass at 1.5 * H_i
_X_ROUND = 9                         # distinct-level dedup precision


# ------------------------------------------------------------ pm table ----
def pm_row(ratio):
    """(pm_row1, pm_row2, pm_row3plus, regime) for s/D = ratio per the
    peer-approved AASHTO table handling."""
    r = float(ratio)
    if r < 3.0:
        return AASHTO_3D + ("held_3d_below_table",)
    if r <= 5.0:
        f = (r - 3.0) / 2.0
        vals = tuple(a + f * (b - a) for a, b in zip(AASHTO_3D, AASHTO_5D))
        return vals + ("interpolated",)
    if r < 8.0:
        return AASHTO_5D + ("held_5d",)
    return (1.0, 1.0, 1.0, "no_interaction_beyond_8d")


# --------------------------------------------------------- row classes ----
def row_class_indices(pts, direction=1.0):
    """Class index (0 = row1, 1 = row2, 2 = row3+) per pile for ONE load
    direction: piles ranked by DISTINCT x-projections measured from the
    LEADING edge (max x * direction), capped at row3+.  A single distinct
    level (1 x ny single row) -> ALL row1 (peer spec)."""
    xs = [round(float(p[0]) * float(direction), _X_ROUND) for p in pts]
    levels = sorted(set(xs), reverse=True)          # leading edge first
    rank = {lv: k for k, lv in enumerate(levels)}
    return [min(rank[x], 2) for x in xs]


# -------------------------------------------------------- curve wrapper ----
def wrap_py_fn(model, pm):
    """p_group(y) = p_m * p_single(y) on sand/clay nodes; rock UNREDUCED.
    solve_nonlinear derives k_sec from the TRUE curve, so the secant
    springs scale by p_m as well (initial slope k*z AND p_u together)."""
    base = model["py_fn"]
    rock = model["rock_mask"]

    def py_fn_group(z_arr, y_arr):
        p = base(z_arr, y_arr)
        if pm == 1.0:
            return p
        return np.where(rock, p, pm * p)

    return py_fn_group


# ---------------------------------------------------------- class solve ----
def solve_class(model, pm, h_i, fos, head, max_iter=100):
    """One p-multiplier class: SLS solve at H_i (M_t = 0) + ULS solve at
    1.5*H_i on the engine py model.  Returns the class result dict."""
    py_group = wrap_py_fn(model, pm)
    res_s = solve_nonlinear(model["z"], model["ei"], py_group,
                            y_floor=model["y_floor"], H=h_i, M_t=0.0,
                            head=head, max_iter=max_iter)
    res_u = solve_nonlinear(model["z"], model["ei"], py_group,
                            y_floor=model["y_floor"], H=ULS_FACTOR * h_i,
                            M_t=0.0, head=head, max_iter=max_iter)
    return {
        "y0_mm": float(res_s["y"][0]) * 1000.0,
        "Mmax_kNm": float(np.max(np.abs(res_u["M"]))),
        "converged_sls": bool(res_s["meta"]["converged"]),
        "iterations_sls": int(res_s["meta"]["iterations"]),
        "converged_uls": bool(res_u["meta"]["converged"]),
        "iterations_uls": int(res_u["meta"]["iterations"]),
    }


# ---------------------------------------------------------------- attach ----
def attach_lateral(payload, group_info, layers, pile, options, lateral):
    """Compute the lateral group block and attach it to group_info.
    Post-run call - needs the ENGINE pile/options (D, EI, head), the
    built layers, the critical-pile lateral dict (for the unreduced
    modes) and the ORIGINAL payload (group.lateral options).  Never
    raises: on any internal problem a loud note is attached instead."""
    try:
        group_info["lateral"] = _lateral(payload, group_info, layers,
                                         pile, options, lateral)
        # per-pile row class + pm (primary +x direction; the reversed
        # assignment is reported in the block) - additive keys for 3-e.
        lat = group_info["lateral"]
        for p in group_info.get("piles") or []:
            i = int(p.get("i", 0))
            p["row_class"] = lat["per_pile_row_class"][i]
            p["pm_lateral"] = lat["per_pile_pm"][i]
    except Exception as exc:                      # pragma: no cover
        group_info["lateral"] = {
            "task": "3-d (T4) lateral group",
            "error_note": f"lateral group could not be computed: {exc}",
        }


def _lateral(payload, group_info, layers, pile, options, lateral):
    piles = group_info.get("piles") or []
    pts = [(p["x_m"], p["y_m"]) for p in piles]
    n = len(piles)
    if n == 0:
        raise ValueError("no pile coordinates in the group block")

    H = float(group_info.get("H_group_kN", 0.0) or 0.0)
    h_i = H / n
    s_min = group_info.get("s_min_m")
    D_m = pile.diameter / 1000.0
    ratio = (s_min / D_m) if (s_min and D_m > 0) else None

    settings = payload.get("settings", {}) or {}
    method = str(settings.get("lateral_method", "reese_matlock")
                 or "reese_matlock").strip().lower()
    cyclic = bool(settings.get("py_cyclic", False))
    graw = payload.get("group", {}) or {}
    lg = graw.get("lateral", {}) or {}
    max_iter = int(lg.get("max_iter") or 100)
    fos = float(options.fos_structural)

    warnings, notes = [], []
    out = {
        "task": "3-d (T4) lateral group",
        "lateral_method": method,
        "H_total_kN": H,
        "H_i_kN": h_i,
        "n_piles": n,
        "s_min_m": s_min,
        "s_over_D": ratio,
        "ul_factor": ULS_FACTOR,
        "warnings": warnings,
        "notes": notes,
    }

    # ---- p-multiplier table (info for every mode) ----------------------
    pm_vec = (1.0, 1.0, 1.0)
    regime = "no_spacing_single_pile"
    if ratio is not None:
        pm_vec, regime = pm_row(ratio)[:3], pm_row(ratio)[3]
        out["pm_table"] = {"row1": pm_vec[0], "row2": pm_vec[1],
                           "row3plus": pm_vec[2], "regime": regime}
        if regime == "held_3d_below_table":
            warnings.append(
                f"Group spacing s_min/D = {ratio:.2f} is BELOW the AASHTO "
                "table range (3D): the 3D p-multipliers are HELD - this "
                "is on the NON-CONSERVATIVE side for the trailing rows; "
                "verify with a specialised group analysis.")
        elif regime == "held_5d":
            notes.append(
                f"s_min/D = {ratio:.2f} is beyond 5D: the 5D "
                "p-multipliers are held (conservative) up to 8D.")
        elif regime == "no_interaction_beyond_8d":
            notes.append(
                f"s_min/D = {ratio:.2f} >= 8D: no interaction assumed "
                "(pm = 1.0) - outside the AASHTO table (engineering "
                "judgment).")
    else:
        out["pm_table"] = {"row1": 1.0, "row2": 1.0, "row3plus": 1.0,
                           "regime": regime}
        notes.append("No spacing (single pile or unknown s_min): "
                     "p-multipliers = 1.0.")

    # ---- row classes, both directions ----------------------------------
    cls_pos = row_class_indices(pts, +1.0)
    cls_neg = row_class_indices(pts, -1.0)
    pm_pos = [pm_vec[c] for c in cls_pos]
    pm_neg = [pm_vec[c] for c in cls_neg]
    same_set = set(pm_pos) == set(pm_neg)
    out["per_pile_row_class"] = [CLASS_NAMES[c] for c in cls_pos]
    out["per_pile_pm"] = pm_pos
    out["per_pile_row_class_neg"] = [CLASS_NAMES[c] for c in cls_neg]
    out["per_pile_pm_neg"] = pm_neg
    out["reversal"] = {
        "enveloped": True,
        "same_class_set": bool(same_set),
        "note": ("Reversal (-x) swaps leading/trailing rows; the class "
                 "SET is identical for this layout, so the per-class "
                 "solves are shared and the envelope is exact."
                 if same_set else
                 "Reversal (-x) yields a DIFFERENT class set for this "
                 "asymmetric layout - every distinct pm of BOTH "
                 "directions is solved and enveloped."),
    }
    if not same_set:
        notes.append(out["reversal"]["note"])

    # ---- distinct pm values across both directions ----------------------
    distinct_pms = sorted(set(pm_pos) | set(pm_neg), reverse=True)
    names_for_pm = {}
    for v in distinct_pms:
        names = [CLASS_NAMES[k] for k in range(3)
                 if abs(pm_vec[k] - v) <= 1e-12]
        idxs = [i for i in range(n)
                if abs(pm_pos[i] - v) <= 1e-12
                or abs(pm_neg[i] - v) <= 1e-12]
        names_for_pm[v] = (names, idxs)

    classes = []
    y0_env = None
    mmax_env = None
    gov_pm = None
    all_conv = True
    non_conv = []

    if method == "py_nonlinear":
        if H <= 0.0:
            notes.append(
                "H_group = 0: no lateral demand on the group - y0 and "
                "Mmax set to 0 (the 3%P assumed lateral load and the "
                "P/75 out-of-plumb component are already checked in the "
                "3-a critical-pile run).")
            y0_env, mmax_env, gov_pm = 0.0, 0.0, None
            for v in distinct_pms:
                names, idxs = names_for_pm[v]
                classes.append({"pm": v, "classes": names, "piles": idxs,
                                "y0_mm": 0.0, "Mmax_kNm": 0.0,
                                "converged": True, "solved": False})
        else:
            d_m = D_m
            ei = _ei_knm2(options, d_m)
            z = _z_grid(pile)
            gwt = abs(float(pile.gwt_level) - float(pile.ground_level))
            model = build_py_model(layers, d_m, ei, z, gwt, cyclic=cyclic)
            head = _head_mode(options)
            for v in distinct_pms:
                names, idxs = names_for_pm[v]
                r = solve_class(model, v, h_i, fos, head, max_iter)
                conv = r["converged_sls"] and r["converged_uls"]
                all_conv &= conv
                if not conv:
                    non_conv.append(f"pm={v:.3f}")
                classes.append({
                    "pm": v, "classes": names, "piles": idxs,
                    "y0_mm": r["y0_mm"], "Mmax_kNm": r["Mmax_kNm"],
                    "converged_sls": r["converged_sls"],
                    "iterations_sls": r["iterations_sls"],
                    "converged_uls": r["converged_uls"],
                    "iterations_uls": r["iterations_uls"],
                    "converged": bool(conv), "solved": True,
                })
                if y0_env is None or r["y0_mm"] > y0_env:
                    y0_env = r["y0_mm"]
                if mmax_env is None or r["Mmax_kNm"] > mmax_env:
                    mmax_env = r["Mmax_kNm"]
                    gov_pm = v
            out["mode"] = "pm_scaled_py_nonlinear"
            notes.append(
                "p_m scales the FULL p-y curve on sand/clay nodes: "
                "p_group(y) = p_m * p_single(y) and the secant springs "
                "k_sec scale by the same p_m (initial slope k*z and p_u "
                "reduced together); rock nodes are NEVER reduced "
                "(peer spec).")
            notes.append(
                "V_i = H/n equal share is the MVP simplification; the "
                "accidental out-of-plumb (e = 75 mm) and the 3%P / P/75 "
                "lateral checks stay in the 3-a critical-pile run - the "
                "group pass uses the NET share H/n with M_t = 0.")
            if max_iter != 100:
                notes.append(f"group.lateral.max_iter = {max_iter} "
                             "(payload override).")
    else:
        out["mode"] = "unreduced"
        out["reversal"]["enveloped"] = False
        notes.append(
            f"lateral_method = '{method}': the p-multipliers apply to "
            "py_nonlinear ONLY - this mode is NOT reduced by p_m; the "
            "reported envelope is the critical-pile result, unreduced "
            "(peer spec).  The row classes and pm values are reported "
            "for information.")
        y0_env = (float(lateral.get("y0_mm"))
                  if lateral and lateral.get("y0_mm") is not None
                  else None)
        mmax_env = (float(lateral.get("Mmax"))
                    if lateral and lateral.get("Mmax") is not None
                    else None)
        gov_pm = None
        for v in distinct_pms:
            names, idxs = names_for_pm[v]
            classes.append({"pm": v, "classes": names, "piles": idxs,
                            "y0_mm": None, "Mmax_kNm": None,
                            "converged": True, "solved": False})

    if non_conv:
        warnings.append(
            "Lateral p-y iteration DID NOT CONVERGE for class(es) "
            + ", ".join(non_conv)
            + " - results are NOT reliable; increase iterations, reduce "
              "the load step or review the soil model.")

    out.update({
        "classes": classes,
        "y0_env_mm": y0_env,
        "Mmax_env_kNm": mmax_env,
        "governing_pm": gov_pm,
        "governing_class": (names_for_pm[gov_pm][0][0]
                            if gov_pm is not None
                            and names_for_pm.get(gov_pm) else None),
        "converged": bool(all_conv),
        "max_iter": max_iter,
    })
    return out
