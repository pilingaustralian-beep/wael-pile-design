# pile_group.py
"""Phase 3 / T1 (3-a): pile group geometry + rigid-cap load distribution.

ADDITIVE module (approved plan section 3-a + the four peer engineering
controls, 2026-12-28).  The single-pile engine files (geotechnical_pro /
py_bridge / beam_1d / py_curves / reese_matlock / structural / report /
inputs) are NOT touched: api/index.py calls THIS module only when
payload.group.enabled is true, redirects the engine run to the CRITICAL
pile, and attaches the distribution to the response under a new additive
"group" key.  Payloads without the group key (or with enabled=false)
produce byte-identical responses (golden SHA parity gates).

Rigid-cap MVP (stated assumption, reported verbatim in the notes):
    P_i = P/n + (P*e_x)*x_i / sum(x_j^2) + (P*e_y)*y_i / sum(y_j^2)   [kN]
    V_i = H/n                                                          [kN]
  Coordinates are measured from the cap centroid so sum(x) = sum(y) = 0
  and the identities
    sum(P_i) = P,   sum(P_i*x_i) = P*e_x (= M_y),
    sum(P_i*y_i) = P*e_y (= M_x)
  hold EXACTLY.  Sign convention: +x piles take more load when e_x > 0.

Peer control 3 guards (BOTH implemented here):
  Guard 1 - single row/column: when sum(x_j^2) == 0 (nx = 1 or a y-aligned
    single row) or sum(y_j^2) == 0 (ny = 1), the corresponding eccentricity
    term is SKIPPED - never divided by zero - and a loud warning is emitted
    when e_x/e_y was entered in that direction (a one-row cap cannot
    distribute that moment through pile axial forces).
  Guard 2 - free layout: coordinates are AUTO-SHIFTED to the centroid
    (sum(x) = sum(y) = 0); when |sum(x*y)| > 1e-9 (non-symmetric layout,
    e.g. an L) the FULL biaxial bending formula with the product of inertia
    I_xy is used instead of the separated one:
      P_i = P/n + a*x_i + b*y_i
      a = (M_y*I_x - M_x*I_xy) / det,   b = (M_x*I_y - M_y*I_xy) / det
      det = I_x*I_y - I_xy^2,  I_x = sum(y^2),  I_y = sum(x^2),
      M_y = P*e_x,  M_x = P*e_y
    which reduces EXACTLY to the separated formula when I_xy = 0.
    Exactly collinear layouts (det -> 0) fall back to the 1D projection
    along the row axis with an explicit unresisted-moment warning (the
    perpendicular moment component cannot be carried by pile axial forces).

Tension inside the group (peer open point 8 + post-review ENVELOPE fix):
  P (vertical + eccentricities) and T (group uplift) are SEPARATE load
  envelopes in this engine - they are never applied simultaneously.
  The critical tension demand is therefore an ENVELOPE, not a sum:
      T_crit = max( max(0, -min(P_i)),  T/n )
    - max(0, -min(P_i)): uplift of the worst pile from the (P, M_x, M_y)
      compression envelope (cap tilting under P+M);
    - T/n: the equal-share uplift envelope of the separate group uplift
      load (same MVP class as V_i = H/n).
  Summing the two double-counts states that never coexist (peer catch:
  2x2, P_min = -125, T = 1000 -> 375 instead of 250).  T_crit routes the
  uplift pile through the EXISTING single-pile uplift machinery
  (Phase 1-b) and the clean ULS pass (1.5*V_i, 0) fires automatically
  when H > 0 (g9 machinery in the redirected engine run).
  When the redirected run produces a rock breakout cone
  (uplift_detail.R_top) and 2*R_top > s_min, the cone-overlap warning of
  peer point 8 fires (attach_cone_overlap, called post-run by
  api/index.py).
  Preventive advisory (peer review item 3): when T_crit > 0 and the pile
  is socketed into a rock layer while uplift_upgrades is OFF (no cone
  exists in the run), R_top = D/2 + L_s*tan(30 deg) is estimated from
  the ENGINE pile geometry + built layers PURELY to warn about possible
  cone overlap - zero effect on any computed number
  (attach_preventive_advisory, post-run by api/index.py; depths come
  from the PileGeometry object itself so the payload key contract
  (cut_off/ground/gwt) is honoured exactly like the engine).

Worked example (gate g2, verified by hand - plan section 3-a):
  3x3 grid, s = 2.0 m, D = 0.7 m, P = 3600 kN, e_x = 0.30 m, H = 300 kN
  -> sum(x^2) = 24 m^2, M_y = 1080 kN.m
  -> P_i = 310 / 400 / 490 kN (min col / center col / max col),
     sum(P_i) = 3600 exact, sum(P_i*x_i) = 1080 = M_y exact,
     V_i = 300/9 = 33.333 kN.

All strings are English (the web layer stays 100% English).
"""
import json
import math

from inputs import SoilType

# |I_xy| threshold above which the FULL biaxial formula is used
# (peer control 3, guard 2 - verbatim threshold).
IXY_BIAXIAL_EPS = 1e-9


def _f(value, default=0.0):
    """Float with fallback (mirrors api/index.py _f)."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _as_bool(value):
    """Boolean payload flag that does NOT turn the string 'false' into True."""
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return bool(value)


def is_enabled(raw_group):
    """True only when payload.group is a dict with enabled truthy."""
    return isinstance(raw_group, dict) and _as_bool(raw_group.get("enabled", False))


# --------------------------------------------------------------- parsing ----
def parse_group(raw):
    """Validate + normalize the payload group dict.
    Returns (clean, errors, warnings) - never raises."""
    errors, warnings = [], []
    clean = {
        "enabled": _as_bool(raw.get("enabled", False)),
        "layout": str(raw.get("layout", "grid")).strip().lower(),
        "nx": int(_f(raw.get("nx"), 3)),
        "ny": int(_f(raw.get("ny"), 3)),
        "sx_m": _f(raw.get("sx_m"), 2.0),
        "sy_m": _f(raw.get("sy_m"), 2.0),
        "points": [],
        "cap_bx_m": _f(raw.get("cap_bx_m"), 0.0),
        "cap_by_m": _f(raw.get("cap_by_m"), 0.0),
        "ex_m": _f(raw.get("ex_m"), 0.0),
        "ey_m": _f(raw.get("ey_m"), 0.0),
    }
    if clean["layout"] not in ("grid", "free"):
        errors.append(
            f"Group: unknown layout '{clean['layout']}' (use 'grid' or 'free')")
    if clean["layout"] == "grid":
        if clean["sx_m"] <= 0 or clean["sy_m"] <= 0:
            errors.append("Group: grid spacing sx_m/sy_m must be > 0")
        if clean["nx"] < 1:
            warnings.append("Group: nx < 1 clamped to 1")
            clean["nx"] = 1
        if clean["ny"] < 1:
            warnings.append("Group: ny < 1 clamped to 1")
            clean["ny"] = 1
    else:
        pts_raw = raw.get("points")
        if not isinstance(pts_raw, (list, tuple)) or len(pts_raw) < 1:
            errors.append(
                "Group: free layout requires a non-empty 'points' list [[x, y], ...]")
        else:
            pts = []
            for k, pr in enumerate(pts_raw):
                try:
                    x, y = float(pr[0]), float(pr[1])
                except (TypeError, ValueError, IndexError):
                    errors.append(
                        f"Group: point #{k + 1} is not a valid [x, y] pair")
                    continue
                if not (math.isfinite(x) and math.isfinite(y)):
                    errors.append(
                        f"Group: point #{k + 1} has non-finite coordinates")
                    continue
                pts.append((x, y))
            clean["points"] = pts
    if clean["cap_bx_m"] < 0 or clean["cap_by_m"] < 0:
        errors.append("Group: cap footprint dimensions cannot be negative")
    return clean, errors, warnings


def pile_points(clean):
    """Pile plan coordinates (m) measured from the cap centroid.
    Grid mode is built centered by construction; free-mode points are
    AUTO-SHIFTED to the centroid (peer control 3, guard 2)."""
    if clean["layout"] == "grid":
        nx, ny = clean["nx"], clean["ny"]
        sx, sy = clean["sx_m"], clean["sy_m"]
        return [((i - (nx - 1) / 2.0) * sx, (j - (ny - 1) / 2.0) * sy)
                for j in range(ny) for i in range(nx)]
    pts = list(clean["points"])
    n = len(pts)
    if n == 0:
        return pts
    mx = sum(p[0] for p in pts) / n
    my = sum(p[1] for p in pts) / n
    return [(x - mx, y - my) for x, y in pts]


def min_spacing(pts):
    """Minimum center-to-center spacing between any two piles (m).
    None for a single-pile group."""
    best = None
    for i in range(len(pts)):
        for j in range(i + 1, len(pts)):
            d = math.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1])
            if best is None or d < best:
                best = d
    return best


# ----------------------------------------------------------- distribution ----
def distribute(P, ex, ey, pts):
    """Rigid-cap axial distribution (kN) over centered pile coordinates.

    ALWAYS re-centers internally first (the closed-form identities and the
    biaxial formula REQUIRE sum(x) = sum(y) = 0; re-centering an already
    centered set is a numerical no-op).

    Returns (piles, meta):
      piles = [{"i", "x_m", "y_m", "P_i_kN"}]
      meta  = {"I_x_m2", "I_y_m2", "I_xy_m2", "M_y_kNm", "M_x_kNm",
               "mode" (separated | biaxial | collinear),
               "unresisted_moment_kNm" (collinear only), "warnings"}
    """
    n = len(pts)
    warnings = []
    # defensive re-center to the centroid (no-op when already centered)
    mx = sum(p[0] for p in pts) / n
    my = sum(p[1] for p in pts) / n
    xs = [p[0] - mx for p in pts]
    ys = [p[1] - my for p in pts]
    coords = list(zip(xs, ys))

    P = float(P)
    I_y = sum(x * x for x in xs)      # second moment about the y-axis
    I_x = sum(y * y for y in ys)      # second moment about the x-axis
    I_xy = sum(x * y for x, y in coords)
    M_y = P * float(ex)               # moment about the y-axis (e_x)
    M_x = P * float(ey)               # moment about the x-axis (e_y)

    a = b = 0.0
    mode = "separated"
    unresisted = None

    if abs(I_xy) > IXY_BIAXIAL_EPS:
        det = I_x * I_y - I_xy * I_xy
        if I_x * I_y <= 0.0 or det <= IXY_BIAXIAL_EPS * I_x * I_y:
            # Exactly collinear layout through the centroid (det -> 0):
            # only the moment component along the row axis is resisted by
            # pile axial forces; the perpendicular component is NOT.
            mode = "collinear"
            far = max(range(n), key=lambda k: xs[k] ** 2 + ys[k] ** 2)
            tx, ty = xs[far], ys[far]
            tn = math.hypot(tx, ty)
            if tn > 0.0:
                ct, st = tx / tn, ty / tn
                st2 = I_x + I_y       # sum(t^2) for centroid-collinear sets
                m_r = M_y * ct + M_x * st
                if st2 > 0.0:
                    # delta P_i = m_r * t_i / sum(t^2), t_i = ct*x_i + st*y_i
                    a = m_r * ct / st2
                    b = m_r * st / st2
                m_perp = abs(M_x * ct - M_y * st)
                if m_perp > 1e-9:
                    unresisted = m_perp
                    warnings.append(
                        "Collinear pile layout (row at "
                        f"{math.degrees(math.atan2(st, ct)):.1f} deg): only the "
                        f"moment component along the row ({m_r:.1f} kN.m) is "
                        "resisted by pile axial forces; the perpendicular "
                        f"component ({m_perp:.1f} kN.m) is NOT resisted axially "
                        "- verify the cap/row fixity or realign the load.")
            else:
                warnings.append(
                    "Collinear layout collapsed to a single point - "
                    "eccentricity terms ignored.")
        else:
            # Peer control 3, guard 2: FULL biaxial bending with I_xy
            # (reduces exactly to the separated formula when I_xy = 0).
            mode = "biaxial"
            a = (M_y * I_x - M_x * I_xy) / det
            b = (M_x * I_y - M_y * I_xy) / det
    else:
        # Guard 1: skip - NEVER divide by zero - the term whose second
        # moment vanishes (nx = 1 / ny = 1 single row), with a loud warning
        # only when the eccentricity was entered in that direction.
        if I_y > 0.0:
            a = M_y / I_y
        elif abs(M_y) > 0.0:
            warnings.append(
                "e_x entered but the group has a single column in x "
                "(sum(x^2) = 0): the e_x moment cannot be distributed axially "
                "and is IGNORED.")
        if I_x > 0.0:
            b = M_x / I_x
        elif abs(M_x) > 0.0:
            warnings.append(
                "e_y entered but the group has a single row in y "
                "(sum(y^2) = 0): the e_y moment cannot be distributed axially "
                "and is IGNORED.")

    piles = [{"i": k, "x_m": coords[k][0], "y_m": coords[k][1],
              "P_i_kN": P / n + a * coords[k][0] + b * coords[k][1]}
             for k in range(n)]
    meta = {
        "I_x_m2": I_x, "I_y_m2": I_y, "I_xy_m2": I_xy,
        "M_y_kNm": M_y, "M_x_kNm": M_x,
        "mode": mode, "warnings": warnings,
    }
    if unresisted is not None:
        meta["unresisted_moment_kNm"] = unresisted
    return piles, meta


# ------------------------------------------------------------ group entry ----
def analyze_group(raw_group, payload):
    """Full 3-a analysis for one payload.  Returns the response 'group' dict.
    Raises ValueError on invalid group input (surfaced as API 400)."""
    clean, errors, warnings = parse_group(raw_group)
    if errors:
        raise ValueError("; ".join(errors))

    pts = pile_points(clean)
    n = len(pts)
    if n < 2:
        warnings.append(
            "Group of a single pile - the distribution is trivial (P_i = P).")

    loads = payload.get("loads", {}) or {}
    P = _f(loads.get("vertical"), 0.0)
    H = _f(loads.get("horizontal"), 0.0)
    T = _f(loads.get("tension"), 0.0)

    piles, meta = distribute(P, clean["ex_m"], clean["ey_m"], pts)
    warnings.extend(meta.pop("warnings"))

    p_vals = [p["P_i_kN"] for p in piles]
    i_max = max(range(n), key=lambda k: p_vals[k])
    i_min = min(range(n), key=lambda k: p_vals[k])
    P_max, P_min = p_vals[i_max], p_vals[i_min]
    piles[i_max]["flag"] = "max"
    if P_min < 0.0:
        piles[i_min]["flag"] = ("max+tension" if i_min == i_max else "tension")

    v_i = H / n
    for p in piles:
        p["V_i_kN"] = v_i

    # Peer-reviewed ENVELOPE fix: P (vertical + eccentricities) and T
    # (group uplift) are separate load envelopes - never simultaneous.
    # The critical tension demand is the ENVELOPE of the two states, not
    # their sum (summing double-counts states that never coexist):
    #   T_crit = max( max(0, -min(P_i)),  T/n )
    uplift_from_pm = max(0.0, -P_min)
    T_crit = max(uplift_from_pm, T / n)
    run_loads = {
        "vertical_kN": max(P_max, 0.0),
        "tension_kN": T_crit,
        "horizontal_kN": v_i,
    }

    # equilibrium identities (exact on centered coordinates; the collinear
    # mode honestly reports the unresisted perpendicular moment)
    sum_P = sum(p_vals)
    sum_Px = sum(p["P_i_kN"] * p["x_m"] for p in piles)
    sum_Py = sum(p["P_i_kN"] * p["y_m"] for p in piles)
    tol_p = 1e-9 * max(1.0, abs(P))
    tol_m = 1e-9 * max(1.0, abs(meta["M_y_kNm"]), abs(meta["M_x_kNm"]))
    moment_ok = (abs(sum_Px - meta["M_y_kNm"]) <= tol_m
                 and abs(sum_Py - meta["M_x_kNm"]) <= tol_m)

    s_min = min_spacing(pts)
    if n > 100:
        warnings.append(
            f"Large group ({n} piles) - the rigid-cap MVP is validated on "
            "typical pile group sizes; verify the layout before relying on it.")

    notes = [
        "Rigid-cap MVP: P_i = P/n + (P*e_x)*x_i/sum(x^2) + "
        "(P*e_y)*y_i/sum(y^2); V_i = H/n equal share (a real stiff cap "
        "transfers more shear to the leading row - lateral group "
        "p-multipliers arrive in a later task 3-d).",
        "The geotech/structural/lateral results in this response are the "
        "FULL single-pile analysis of the critical pile (max P_i = "
        f"{P_max:.1f} kN); group efficiency, block failure and group "
        "settlement arrive in tasks 3-b/3-c.",
        "Per-pile accidental out-of-plumb allowances (3%P / P/75 / 75 mm) "
        "are per-pile execution tolerances and stay unchanged, independent "
        "of the group eccentricity.",
    ]
    if T > 0.0:
        notes.append(
            "Group uplift T is a SEPARATE load envelope (never simultaneous "
            "with the vertical P): T_crit = max(max(0, -min(P_i)), T/n) = "
            f"{T_crit:.1f} kN - the envelope of the P+M tilting uplift "
            f"({uplift_from_pm:.1f} kN) and the equal-share uplift T/n "
            f"({T / n:.1f} kN); no double counting (peer-reviewed).")
    if P_min < 0.0:
        notes.append(
            "min(P_i) < 0: the tension pile runs through the existing "
            "uplift machinery (Phase 1-b) and the clean ULS pass "
            "(1.5*V_i, 0) when H > 0 (peer open point 8).")
    if meta["mode"] == "collinear":
        notes.append(
            "Collinear layout: the distribution falls back to the 1D "
            "projection along the row; the perpendicular moment component "
            "is unresisted by pile axial forces (see warnings).")

    return {
        "enabled": True,
        "task": "3-a (T1) rigid-cap distribution",
        "layout": clean["layout"],
        "n_piles": n,
        "nx": clean["nx"] if clean["layout"] == "grid" else None,
        "ny": clean["ny"] if clean["layout"] == "grid" else None,
        "sx_m": clean["sx_m"] if clean["layout"] == "grid" else None,
        "sy_m": clean["sy_m"] if clean["layout"] == "grid" else None,
        "cap_bx_m": clean["cap_bx_m"],
        "cap_by_m": clean["cap_by_m"],
        "ex_m": clean["ex_m"],
        "ey_m": clean["ey_m"],
        "P_group_kN": P,
        "H_group_kN": H,
        "T_group_kN": T,
        "I_x_m2": meta["I_x_m2"],
        "I_y_m2": meta["I_y_m2"],
        "I_xy_m2": meta["I_xy_m2"],
        "M_y_kNm": meta["M_y_kNm"],
        "M_x_kNm": meta["M_x_kNm"],
        "distribution_mode": meta["mode"],
        **({"unresisted_moment_kNm": meta["unresisted_moment_kNm"]}
           if "unresisted_moment_kNm" in meta else {}),
        "piles": piles,
        "P_max_kN": P_max,
        "P_min_kN": P_min,
        "uplift_from_pm_kN": uplift_from_pm,
        "T_crit_kN": T_crit,
        "i_max": i_max,
        "i_min": i_min,
        "run_loads": run_loads,
        "equilibrium": {
            "sum_P_kN": sum_P,
            "sum_Px_kNm": sum_Px,
            "sum_Py_kNm": sum_Py,
            "moment_ok": bool(moment_ok),
        },
        "s_min_m": s_min,
        "uplift_pile_active": bool(P_min < 0.0 or T_crit > 0.0),
        "cone_overlap": None,
        "warnings": warnings,
        "notes": notes,
    }


def critical_payload(payload, group_info):
    """Deep-copy the payload with the engine run REDIRECTED to the critical
    pile (max P_i / uplift pile / V_i = H/n) and the group switch disabled so
    the single-pile engine path below stays pristine."""
    run = group_info["run_loads"]
    p = json.loads(json.dumps(payload))
    loads = p.setdefault("loads", {})
    loads["vertical"] = run["vertical_kN"]
    loads["tension"] = run["tension_kN"]
    loads["horizontal"] = run["horizontal_kN"]
    p["group"] = {"enabled": False}
    return p


def attach_cone_overlap(group_info, uplift_detail):
    """Peer open point 8: warn when the rock uplift breakout cones of
    adjacent piles overlap (2*R_top > s_min).  Post-run call - the cone
    geometry only exists inside the redirected engine run's uplift_detail.
    No-op without an active uplift pile or without rock cone data."""
    if not isinstance(group_info, dict):
        return
    run = group_info.get("run_loads") or {}
    if float(run.get("tension_kN", 0.0)) <= 0.0:
        return          # no tension pile in the group -> no cone check
    if not uplift_detail:
        return
    r_top = uplift_detail.get("R_top")
    s_min = group_info.get("s_min_m")
    if not r_top or not s_min or s_min <= 0.0:
        return
    overlaps = 2.0 * float(r_top) > float(s_min)
    group_info["cone_overlap"] = {
        "checked": True,
        "R_top_m": float(r_top),
        "s_min_m": float(s_min),
        "overlaps": bool(overlaps),
        "note": (
            "Rock uplift breakout cones overlap (2*R_top = "
            f"{2.0 * float(r_top):.2f} m > s_min = {float(s_min):.2f} m): the "
            "single-pile cone resistance must NOT be summed per pile - verify "
            "the group uplift capacity with the overlapped cone geometry."
            if overlaps else
            "Rock uplift breakout cones do not overlap "
            f"(2*R_top = {2.0 * float(r_top):.2f} m <= s_min = "
            f"{float(s_min):.2f} m)."),
    }
    if overlaps:
        group_info["warnings"].append(group_info["cone_overlap"]["note"])


def rock_socket_length(layers, pile):
    """Length (m) of ROCK layers in contact with the pile shaft - the same
    segments the engine integrates for the uplift breakout cone
    (geotechnical_pro rock_tens).  Uses the ENGINE pile object, so the
    payload key contract (cut_off/ground/gwt) is honoured exactly."""
    top_depth = abs(pile.cut_off_level - pile.ground_level)
    toe_depth = abs(pile.toe_level - pile.ground_level)
    L_s = 0.0
    for lay in layers or []:
        if lay.soil_type != SoilType.ROCK:
            continue
        z1 = max(lay.depth_top, top_depth)
        z2 = min(lay.depth_bottom, toe_depth)
        if z2 > z1:
            L_s += z2 - z1
    return L_s


def attach_preventive_advisory(group_info, payload, layers, pile):
    """Peer review item 3 (post 3-a review): PREVENTIVE advisory only.

    When T_crit > 0 and the pile is socketed into a rock layer while the
    Phase 1-b uplift upgrades are OFF, the redirected run contains NO
    breakout cone (uplift_detail stays None), so attach_cone_overlap has
    nothing to check.  This helper estimates the Tomlinson frustum top
    radius  R_top = D/2 + L_s*tan(30 deg)  from the ENGINE pile geometry
    and the built layers (L_s = rock contact length the engine would
    integrate) purely to warn that adjacent cones may overlap.  It
    changes NO computed number.

    Skipped entirely when: T_crit <= 0, s_min is unknown (single pile),
    L_s <= 0 (no rock contact), or uplift_upgrades is ON (the REAL cone
    check then runs post-run and a duplicate advisory would be noise).

    Post-run call - sets group_info["cone_overlap_advisory"] and appends
    the warning to group_info["warnings"] when the cones overlap."""
    if not isinstance(group_info, dict):
        return
    T_crit = float(group_info.get("T_crit_kN", 0.0) or 0.0)
    if T_crit <= 0.0:
        return
    s_min = group_info.get("s_min_m")
    if not s_min or s_min <= 0.0:
        return
    settings = payload.get("settings", {}) or {}
    if bool(settings.get("uplift_upgrades", False)):
        return          # real cone check runs post-run instead
    D_m = pile.diameter / 1000.0
    if D_m <= 0.0:
        return
    L_s = rock_socket_length(layers, pile)
    if L_s <= 0.0:
        return
    r_top = D_m / 2.0 + L_s * math.tan(math.radians(30.0))
    overlaps = 2.0 * r_top > float(s_min)
    group_info["cone_overlap_advisory"] = {
        "checked": True,
        "advisory_only": True,
        "uplift_upgrades": False,
        "L_s_m": L_s,
        "R_top_est_m": r_top,
        "s_min_m": float(s_min),
        "overlaps_est": bool(overlaps),
        "note": (
            "Advisory (uplift upgrades OFF - no cone computed): the rock "
            "uplift breakout cones MAY overlap (2*R_top_est = "
            f"{2.0 * r_top:.2f} m > s_min = {float(s_min):.2f} m with "
            f"L_s = {L_s:.2f} m, theta = 30 deg). Enable the uplift "
            "upgrades (Phase 1-b) to check the group cone resistance."
            if overlaps else
            "Advisory (uplift upgrades OFF - no cone computed): estimated "
            "rock breakout cones do not overlap (2*R_top_est = "
            f"{2.0 * r_top:.2f} m <= s_min = {float(s_min):.2f} m with "
            f"L_s = {L_s:.2f} m, theta = 30 deg)."),
    }
    if overlaps:
        group_info["warnings"].append(
            group_info["cone_overlap_advisory"]["note"])
