# py_bridge.py
"""Bridge between the API payload/SoilLayer stack and the Phase-2 engine
modules (beam_1d.solve_beam_1d + py_curves) - T3-a, MVP-B wiring.

Peer-approved T3 plan + the three critical peer corrections baked in:

  CORRECTION 1 (dimensional): the beam needs p(z) in kN/m, so a LINEAR
  subgrade modulus k1 = p/y is kN/m2 (= kPa), NOT kN/m3.  The rock layer
  is a LINEAR ELASTIC spring using Vesic (1961) in the peer-approved form
      k1,rock [kN/m2] = (0.65/(1-nu_r^2)) * (E_m*D^4/(Ec*I))^(1/12) * E_m,
      nu_r = 0.25,  p_rock(y) = k1,rock * y  [kN/m]
  This reuses the exact (E_s*D^4/EI)^(1/12) core of the Phase 1-d
  slenderness check (api/structural.py, k_h = 0.65*(...)*(E_s/D) [kN/m3],
  k_1 = k_h*D) with the peer's extra 1/(1-nu_r^2) factor (x1.0667).
  Phase 1-d itself is left untouched (its results must stay byte-stable).
  Cap activation is DEFERRED (peer decision): rock stays linear in the
  MVP and only a post-solve TEXT warning fires when the reaction exceeds
  the Reese (1997) weak-rock estimate 5.2*alpha_r*q_uc*D.

  CORRECTION 2 (tension cleanliness): the MAIN ULS pass runs with
  H_design = max(H, 3%P) [+ P/75 Gulf] and 1.5*P*e - neither exists in an
  uplift case.  When T > 0 with a REAL horizontal load H_raw > 0, a
  SEPARATE clean ULS pass is run at (1.5*H_raw, 0.0) and Mu_tens is
  max(|M_u(z)|) over the full depth (works for FREE head where M(0)=0).
  When H_raw = 0 the 1.5*T*e check from Phase 1-b stays formula-based.

  CORRECTION 3 (fd_linear definition - pure linearity, no hidden y_ref):
      sand:  k1(z) = k_py * z  [kN/m2]  (z FROM THE GROUND SURFACE, the
             same logic as Reese-Matlock's n_h*z but per layer)
      clay/rock: k1 = Vesic(E_s, D, EI) from the existing per-layer es
      field.  fd_linear runs ONE linear solve and derives ULS by
      superposition exactly like the Reese-Matlock default.

Auto-derive tables (peer-approved, keep saved v3.3.0 projects loadable):
  k_py [kN/m3]: API RP 2A-WSD initial subgrade modulus - the standard
      defines it as a FIGURE (function of phi'); piecewise-linear
      interpolation between the loose/medium/dense anchors
      (submerged 5.4/16.3/34 MN/m3, above water 6.8/24.4/61 MN/m3 at
      phi' = 28/32/36 deg - ANCHOR PHIS ARE [peer-verify], values are the
      peer's approved gate reference), clamped outside [28, 36] deg.
  eps50: API/Matlock bands  <25: 0.020, 25-48: 0.010, 48-96: 0.007,
      96-192: 0.005, >=192: 0.004.
  clay model: cu <= 96 kPa (1 tsf) -> Matlock 1970, above -> Welch &
      Reese 1972; per-layer override auto/matlock/welch_reese.
  J default 0.5.  py_cyclic default False (static).

Units (match beam_1d/py_curves): z, y, D [m]; p [kN/m]; k1 [kN/m2];
k_py [kN/m3]; E_m/E_s [kPa]; EI [kN*m2]; H [kN]; M_t [kN*m]; sigma'_v
[kPa] accumulated with the engine GWT convention gamma' = gamma - 9.81
below the water table (api/geotechnical_pro.py).
"""
import math

import numpy as np

from beam_1d import solve_beam_1d
from py_curves import (api_sand_py, effective_overburden, matlock_py,
                       matlock_y50, solve_nonlinear, welch_reese_py)
from inputs import PileHeadType, SoilType

__all__ = ["vesic_k1", "api_k_py_knm3", "auto_eps50", "clay_model_for",
           "build_py_model", "run_fd_linear", "run_py_nonlinear"]

GAMMA_W = 9.81                       # kN/m3 - engine convention (geotechnical_pro)
NU_ROCK = 0.25                       # peer-approved Poisson ratio for rock
J_DEFAULT = 0.5                      # peer-approved default clay J
CLAY_MODEL_THRESHOLD_KPA = 96.0      # 1 tsf - Matlock below, Welch & Reese above
KPA_PER_KGCM2 = 98.0665              # SoilLayer.quc is stored in kg/cm2

# API RP 2A-WSD k anchors (loose / medium / dense).  The standard defines
# k as a figure vs phi'; these anchor phis are the conventional mapping
# reproduced with these exact k values - marked [peer-verify] per the T3
# review (the VALUES are the peer-approved gate reference).
KPY_ANCHOR_PHI = (28.0, 32.0, 36.0)
KPY_ABOVE_MN = (6.8, 24.4, 61.0)     # MN/m3, above the water table
KPY_BELOW_MN = (5.4, 16.3, 34.0)     # MN/m3, below the water table


# ------------------------------------------------------- Vesic (1961) k1
def vesic_k1(e_kpa, d_m, ei_knm2, nu=NU_ROCK):
    """Linear subgrade modulus k1 [kN/m2 = kPa] - peer-approved Vesic form.

    k1 = (0.65/(1-nu^2)) * (E_s*D^4/EI)^(1/12) * E_s

    Same (E_s*D^4/EI)^(1/12) core as Phase 1-d (api/structural.py) where
    k_h = 0.65*(...)*(E_s/D) [kN/m3] and k_1 = k_h*D [kN/m2] - WITHOUT the
    1/(1-nu^2) factor; the peer's correction 1 adds nu_r = 0.25 (x1.0667).
    p = k1 * y is then kN/m - the beam's required dimension.
    """
    if e_kpa is None or e_kpa <= 0.0:
        raise ValueError("py_bridge.vesic_k1: E_s/E_m must be > 0 kPa")
    if d_m <= 0.0 or ei_knm2 <= 0.0:
        raise ValueError("py_bridge.vesic_k1: D and EI must be > 0")
    root = ((float(e_kpa) * float(d_m) ** 4) / float(ei_knm2)) ** (1.0 / 12.0)
    return (0.65 / (1.0 - float(nu) ** 2)) * root * float(e_kpa)


# ------------------------------------------------- API RP 2A sand k table
def api_k_py_knm3(phi_deg, below_gwt):
    """API RP 2A-WSD initial subgrade modulus k [kN/m3] (auto default when
    a sand layer has no explicit k_py).  Piecewise-linear in phi' between
    the loose/medium/dense anchors, clamped outside [28, 36] deg."""
    phi = float(phi_deg)
    ks = KPY_BELOW_MN if below_gwt else KPY_ABOVE_MN
    if phi <= KPY_ANCHOR_PHI[0]:
        k_mn = ks[0]
    elif phi >= KPY_ANCHOR_PHI[-1]:
        k_mn = ks[-1]
    else:
        k_mn = ks[-1]
        for i in range(len(KPY_ANCHOR_PHI) - 1):
            p0, p1 = KPY_ANCHOR_PHI[i], KPY_ANCHOR_PHI[i + 1]
            if p0 <= phi <= p1:
                f = (phi - p0) / (p1 - p0)
                k_mn = ks[i] + f * (ks[i + 1] - ks[i])
                break
    return k_mn * 1000.0          # MN/m3 -> kN/m3


# ------------------------------------------------------- clay auto tables
def auto_eps50(cu_kpa):
    """API/Matlock eps50 bands (peer-approved):
    <25 -> 0.020, 25-48 -> 0.010, 48-96 -> 0.007, 96-192 -> 0.005,
    >=192 -> 0.004."""
    cu = float(cu_kpa)
    if cu < 25.0:
        return 0.020
    if cu < 48.0:
        return 0.010
    if cu < 96.0:
        return 0.007
    if cu < 192.0:
        return 0.005
    return 0.004


def clay_model_for(cu_kpa, override="auto"):
    """auto rule: cu <= 96 kPa -> Matlock (soft/medium), above -> Welch &
    Reese (stiff).  Explicit per-layer override wins (validated)."""
    model = str(override or "auto").strip().lower()
    if model in ("matlock", "welch_reese"):
        return model
    if model not in ("auto", "", "none"):
        model = "auto"
    return "matlock" if float(cu_kpa) <= CLAY_MODEL_THRESHOLD_KPA else "welch_reese"


# --------------------------------------------------------- layer helpers
def _sorted_embedded(layers):
    """Layers clipped to the ground surface (depth 0), sorted by top."""
    out = []
    for lyr in sorted(layers, key=lambda l: l.depth_top):
        top = max(0.0, float(lyr.depth_top))
        bot = max(0.0, float(lyr.depth_bottom))
        if bot <= top:
            continue
        out.append((top, bot, lyr))
    if not out:
        raise ValueError("py_bridge: no embedded layers below ground level")
    # gap before the first layer (exposed stickup): extend it to surface
    if out[0][0] > 0.0:
        t, b, lyr = out[0]
        out[0] = (0.0, b, lyr)
    return out


def _split_gwt_pieces(layers, gwt_depth):
    """[(thickness, gamma_eff)] from the surface down, layers split at the
    water table (gamma above, gamma-9.81 below) - the geotech engine
    convention - ready for py_curves.effective_overburden()."""
    pieces = []
    for top, bot, lyr in _sorted_embedded(layers):
        segs = [(top, bot)]
        if top < gwt_depth < bot:
            segs = [(top, gwt_depth), (gwt_depth, bot)]
        for s0, s1 in segs:
            g = float(lyr.gamma)
            if s0 >= gwt_depth:
                g -= GAMMA_W
            pieces.append((s1 - s0, max(g, 0.1)))
    return pieces


def _layer_at(z, layers):
    """Layer (top, bottom, SoilLayer) containing depth z (first match;
    beyond the last bottom -> last layer - never a gap, peer control)."""
    for top, bot, lyr in layers:
        if top <= z < bot:
            return (top, bot, lyr)
    return layers[-1]


def _z_grid(pile, dz_target=0.1):
    """Uniform node grid from the pile head (ground surface) down to the
    toe, ~0.1 m spacing capped at 401 nodes."""
    length = max(float(pile.pile_length), 1.0)
    n = int(round(length / dz_target)) + 1
    n = max(201, min(401, n))
    return np.linspace(0.0, length, n)


def _ei_knm2(options, d_m):
    """Gross uncracked EI [kN*m2] - same as Phase 1-d (structural.py):
    E_c [MN/m2] * 1000 -> kPa, times I = pi*D^4/64."""
    return float(options.E_concrete) * 1000.0 * math.pi * d_m ** 4 / 64.0


def _head_mode(options):
    return "fixed" if options.head_type == PileHeadType.FIXED else "free"


def _design_loads(loads, options):
    """H_design service (EXACT mirror of api/reese_matlock.py):
    H if H > 0 else 3%P, plus P/75 when the Gulf option is on; the
    accidental out-of-position moments (service and ULS)."""
    h = float(loads.horizontal)
    if h <= 0.0:
        h = float(options.assumed_horizontal_pct) * float(loads.working_vertical)
    if bool(getattr(options, "gulf_lateral", False)):
        h += float(loads.working_vertical) / 75.0
    mt_s = float(loads.working_vertical) * float(options.out_of_position)
    fos = float(options.fos_structural)
    return h, mt_s, fos * mt_s, fos * h


def _design_loads_max(loads, options):
    """Peer T3 decision 4 (the two NEW modes only - fd_linear / py_nonlinear):
    H_design = max(H_raw, 3%P) - NOT the reese_matlock 'H if H>0 else 3%P'
    rule, whose jump lets a small real H (e.g. H = 10 kN wind) cut the
    design shear from 54 kN (3% of 1800) down to 10 kN (5.4x reduction).
    The guide already states max(H, 3%·P) for these modes.  Reese-Matlock
    keeps its legacy rule for now (g1 byte-parity; unification is a later
    one-line commit).  Gulf +P/75 unchanged.  The uplift clean ULS pass
    (CORRECTION 2) stays on H_raw only - handled by the caller."""
    h = max(float(loads.horizontal),
            float(options.assumed_horizontal_pct) * float(loads.working_vertical))
    if bool(getattr(options, "gulf_lateral", False)):
        h += float(loads.working_vertical) / 75.0
    mt_s = float(loads.working_vertical) * float(options.out_of_position)
    fos = float(options.fos_structural)
    return h, mt_s, fos * mt_s, fos * h


# ------------------------------------------------- nonlinear p-y builder
def build_py_model(layers, d_m, ei_knm2, z, gwt_depth, cyclic=False, k0=0.4):
    """Precompute the static per-node p-y model for a fixed node grid z
    (from the pile geometry - head at ground surface, downward).

    Returns dict with:
      py_fn(z, y)  -> p [kN/m] multi-layer dispatch (API sand / Matlock /
                     Welch & Reese / LINEAR Vesic rock spring)
      y_floor      per-node clamp_secant floor (clay: 1e-5*y50, else 0)
      sv           accumulated sigma'_v per node [kPa]
      info         per-layer derived values (for diagnostics/gates)
    """
    lyr_sorted = _sorted_embedded(layers)
    pieces = _split_gwt_pieces(layers, gwt_depth)
    sv = effective_overburden(pieces, z)

    n = z.size
    sand_mask = np.zeros(n, dtype=bool)
    clay_mask = np.zeros(n, dtype=bool)
    rock_mask = np.zeros(n, dtype=bool)
    phi_n = np.zeros(n)
    kpy_n = np.zeros(n)            # kN/m3 (sand)
    cu_n = np.zeros(n)
    eps50_n = np.zeros(n)
    j_n = np.zeros(n)
    model_n = np.empty(n, dtype=object)
    k1_rock_n = np.zeros(n)        # kN/m2 (rock)
    y50_n = np.zeros(n)
    floor_n = np.zeros(n)
    info_layers = []

    for li, (top, bot, lyr) in enumerate(lyr_sorted):
        mask = (z >= top) & (z < bot) if li < len(lyr_sorted) - 1 else (z >= top)
        if not np.any(mask):
            continue
        info = {"name": lyr.name, "top": top, "bottom": bot}
        if lyr.soil_type == SoilType.SAND:
            sand_mask |= mask
            phi = float(lyr.phi)
            if lyr.k_py is not None:
                kpy = float(lyr.k_py) * 1000.0        # MN/m3 -> kN/m3
                info["k_py_source"] = "layer"
            else:
                below = (top >= gwt_depth)            # layer starts below GWT
                kpy = api_k_py_knm3(phi, below)
                info["k_py_source"] = "api_table"
            phi_n[mask] = phi
            kpy_n[mask] = kpy
            info.update(phi=phi, k_py_knm3=kpy)
        elif lyr.soil_type == SoilType.CLAY:
            clay_mask |= mask
            cu = float(lyr.Cu)
            eps50 = float(lyr.eps50) if lyr.eps50 is not None else auto_eps50(cu)
            jj = float(lyr.J) if lyr.J is not None else J_DEFAULT
            model = clay_model_for(cu, lyr.clay_model)
            cu_n[mask] = cu
            eps50_n[mask] = eps50
            j_n[mask] = jj
            model_n[mask] = model
            y50 = matlock_y50(d_m, eps50)
            y50_n[mask] = y50
            floor_n[mask] = 1e-5 * y50                # peer control 2 (T2)
            info.update(cu=cu, eps50=eps50, J=jj, model=model, y50_m=y50)
        else:                                          # rock - Vesic spring
            rock_mask |= mask
            k1 = vesic_k1(float(lyr.Es), d_m, ei_knm2, NU_ROCK)
            k1_rock_n[mask] = k1
            info.update(E_m_kpa=float(lyr.Es), k1_rock_knm2=k1)
        info_layers.append(info)

    def py_fn(z_arr, y_arr):
        p = np.zeros_like(np.asarray(y_arr, dtype=float))
        if np.any(sand_mask):
            # group sand nodes by unique (phi, k_py) - per-layer curves
            for (phi, kpy) in dict.fromkeys(zip(phi_n[sand_mask].tolist(),
                                                kpy_n[sand_mask].tolist())):
                m = sand_mask & (phi_n == phi) & (kpy_n == kpy)
                p[m] = api_sand_py(z[m], y_arr[m], d_m, phi, sv[m], kpy,
                                   cyclic=cyclic, K0=k0)
        if np.any(clay_mask):
            for key in dict.fromkeys(zip(cu_n[clay_mask].tolist(),
                                         eps50_n[clay_mask].tolist(),
                                         j_n[clay_mask].tolist(),
                                         [str(x) for x in model_n[clay_mask]])):
                cu, e50, jj, mdl = key
                m = clay_mask & (cu_n == cu) & (eps50_n == e50) & (j_n == jj) \
                    & np.array([str(x) == mdl for x in model_n])
                fn = matlock_py if mdl == "matlock" else welch_reese_py
                p[m] = fn(z[m], y_arr[m], d_m, cu, sv[m], e50, J=jj)
        if np.any(rock_mask):
            # CORRECTION 1: LINEAR spring, p = k1*y [kN/m] (k1 in kN/m2)
            p[rock_mask] = k1_rock_n[rock_mask] * y_arr[rock_mask]
        return p

    return {"z": z, "py_fn": py_fn, "y_floor": floor_n, "sv": sv,
            "sand_mask": sand_mask, "clay_mask": clay_mask,
            "rock_mask": rock_mask, "k1_rock_n": k1_rock_n,
            "info_layers": info_layers, "pieces": pieces,
            "d_m": d_m, "ei": ei_knm2}


# ------------------------------------------------- Reese (1997) rock note
def rock_ult_estimate(lyr, d_m, z_r):
    """Reese (1997) weak-rock ultimate estimate [kN/m] - USED ONLY for the
    deferred-cap TEXT warning (peer decision; no cutoff in the MVP):
        p_ur = min(a_r*q_uc*D*(1 + 1.4*z_r/D), 5.2*a_r*q_uc*D)
        a_r = 1 - (2/3)*RQD/100   (peer formula; RQD stored 0-1)
    """
    rqd = float(lyr.RQD) if lyr.RQD <= 1.0 else float(lyr.RQD) / 100.0
    a_r = 1.0 - (2.0 / 3.0) * rqd
    quc_kpa = float(lyr.quc) * KPA_PER_KGCM2
    if quc_kpa <= 0.0:
        return None, a_r
    p_ur = np.minimum(a_r * quc_kpa * d_m * (1.0 + 1.4 * z_r / d_m),
                      5.2 * a_r * quc_kpa * d_m)
    return p_ur, a_r


# ------------------------------------------------------- fd_linear runner
def run_fd_linear(layers, pile, loads, options):
    """fd_linear mode (CORRECTION 3): ONE/TWO linear FD solves on
    solve_beam_1d with per-layer springs; ULS by superposition exactly
    like the Reese-Matlock default (g1-style semantics preserved)."""
    d_m = float(pile.diameter) / 1000.0
    ei = _ei_knm2(options, d_m)
    z = _z_grid(pile)
    head = _head_mode(options)
    h_s, mt_s, mt_u, _ = _design_loads_max(loads, options)
    fos = float(options.fos_structural)
    gwt = abs(float(pile.gwt_level) - float(pile.ground_level))

    lyr_sorted = _sorted_embedded(layers)
    k_n = np.zeros_like(z)
    for li, (top, bot, lyr) in enumerate(lyr_sorted):
        mask = (z >= top) & (z < bot) if li < len(lyr_sorted) - 1 else (z >= top)
        if not np.any(mask):
            continue
        if lyr.soil_type == SoilType.SAND:
            if lyr.k_py is not None:
                kpy = float(lyr.k_py) * 1000.0
            else:
                kpy = api_k_py_knm3(float(lyr.phi), top >= gwt)
            k_n[mask] = kpy * z[mask]           # k1 = k_py * z [kN/m2]
        else:
            k_n[mask] = vesic_k1(float(lyr.Es), d_m, ei, NU_ROCK)

    # H-only run for the signed M_H(z) (envelope base), service Y/V:
    r_h = solve_beam_1d(z, ei, k_n, H=h_s, M_t=0.0, head=head)
    m_h = r_h["M"]
    y_s = r_h["y"]
    v_s = r_h["V"]
    if head == "free":
        # mirror the v3.2.6 convention: FREE-head service curves include the
        # UNFACTORED accidental moment Mt_s
        r_e = solve_beam_1d(z, ei, k_n, H=0.0, M_t=mt_s, head=head)
        y_s = y_s + r_e["y"]
        v_s = v_s + r_e["V"]
    m_u = fos * np.abs(m_h) + mt_u             # envelope: fos*|M_H| + 1.5*P*e
    mmax = float(np.max(np.abs(m_u)))

    curve = [[float(z[i]), float(m_u[i]), float(y_s[i]) * 1000.0, float(v_s[i])]
             for i in range(z.size)]
    return {
        "method": "Linear multi-layer FD (k_py*z sand / Vesic clay-rock)",
        "T_char": None, "Zmax": None,
        "Mmax": mmax,
        "curve": curve,
        "y0_mm": float(y_s[0]) * 1000.0,
        "M_service_kNm": mmax / fos,           # linear convention (Mmax/fos)
        "converged_sls": True, "iterations_sls": 1, "max_rel_sls": 0.0,
        "converged_uls": True, "iterations_uls": 1, "max_rel_uls": 0.0,
        "H_design_kN": h_s, "H_uls_kN": fos * h_s,
        "Mt_service_kNm": mt_s, "Mt_uls_kNm": mt_u,
        "nodes": int(z.size),
        "rock_warning": None,
    }


# --------------------------------------------------- py_nonlinear runner
def run_py_nonlinear(layers, pile, loads, options, n_drag=0.0,
                     cyclic=False, k0=0.4, clean_pass=None, max_iter=100):
    """Nonlinear p-y mode: SLS pass at (H_design, P*e) + ULS pass at
    (1.5*H_design, 1.5*P*e) - the peer-approved SLS/ULS separation (p-y
    softening makes M(1.5H) >= 1.5*M(H), so M_u is NOT 1.5*M_service).

    clean_pass: optional (H, M_t) tuple - CORRECTION 2: the clean ULS pass
    (1.5*H_raw, 0.0) for the uplift-with-real-H tension case; its
    max(|M|) feeds Mu_tens free of 3%P and P*e.

    NOTE (peer-approved single-pass envelope): the ULS pass applies H_u
    and 1.5*P*e SIMULTANEOUSLY (the +/- accidental-direction combo of the
    linear modes is not separately enveloped in the MVP).
    """
    d_m = float(pile.diameter) / 1000.0
    ei = _ei_knm2(options, d_m)
    gwt = abs(float(pile.gwt_level) - float(pile.ground_level))
    z = _z_grid(pile)
    model = build_py_model(layers, d_m, ei, z, gwt, cyclic=cyclic, k0=k0)
    head = _head_mode(options)
    h_s, mt_s, mt_u, _ = _design_loads_max(loads, options)
    fos = float(options.fos_structural)

    res_s = solve_nonlinear(z, ei, model["py_fn"], y_floor=model["y_floor"],
                            H=h_s, M_t=(mt_s if head == "free" else 0.0),
                            head=head, max_iter=max_iter)
    res_u = solve_nonlinear(z, ei, model["py_fn"], y_floor=model["y_floor"],
                            H=fos * h_s, M_t=(mt_u if head == "free" else 0.0),
                            head=head, max_iter=max_iter)

    m_u = res_u["M"]
    y_s_mm = res_s["y"] * 1000.0
    mu_max = float(np.max(np.abs(m_u)))
    vu_max = float(np.max(np.abs(res_u["V"])))

    curve = [[float(z[i]), float(m_u[i]), float(y_s_mm[i]), float(res_s["V"][i])]
             for i in range(z.size)]
    curve_sls = [[float(z[i]), float(y_s_mm[i]), float(res_s["M"][i]),
                  float(res_s["V"][i]), float(res_s["p"][i])] for i in range(z.size)]
    curve_uls = [[float(z[i]), float(res_u["y"][i] * 1000.0), float(m_u[i]),
                  float(res_u["V"][i]), float(res_u["p"][i])] for i in range(z.size)]

    out = {
        "method": ("Nonlinear p-y (API sand / Matlock / Welch & Reese / "
                   "Vesic rock spring)"),
        "T_char": None, "Zmax": None,
        "Mmax": mu_max,                        # legacy semantics: ULS envelope
        "curve": curve,
        # T3 new keys:
        "y0_mm": float(y_s_mm[0]),
        "M_service_kNm": float(np.max(np.abs(res_s["M"]))),
        "Mu_max_kNm": mu_max, "Vu_max_kN": vu_max,
        "H_design_kN": h_s, "H_uls_kN": fos * h_s,
        "Mt_service_kNm": mt_s, "Mt_uls_kNm": mt_u,
        "converged_sls": bool(res_s["meta"]["converged"]),
        "iterations_sls": int(res_s["meta"]["iterations"]),
        "max_rel_sls": float(res_s["meta"]["last_rel_dy"]),
        "converged_uls": bool(res_u["meta"]["converged"]),
        "iterations_uls": int(res_u["meta"]["iterations"]),
        "max_rel_uls": float(res_u["meta"]["last_rel_dy"]),
        "equilibrium_sls": res_s["meta"]["equilibrium"],
        "equilibrium_uls": res_u["meta"]["equilibrium"],
        "curve_sls": curve_sls, "curve_uls": curve_uls,
        "nodes": int(z.size),
        "layers_py": model["info_layers"],
        "cyclic": bool(cyclic),
        "rock_warning": None,
    }

    if clean_pass is not None:
        res_c = solve_nonlinear(z, ei, model["py_fn"], y_floor=model["y_floor"],
                                H=float(clean_pass[0]),
                                M_t=float(clean_pass[1]),
                                head=head, max_iter=max_iter)
        out["Mu_tens_clean_kNm"] = float(np.max(np.abs(res_c["M"])))
        out["converged_clean"] = bool(res_c["meta"]["converged"])
        out["iterations_clean"] = int(res_c["meta"]["iterations"])
        out["H_tens_uls_kN"] = float(clean_pass[0])

    # deferred-cap TEXT warning (peer decision - no cutoff): compare the
    # ULS rock reaction against the Reese (1997) weak-rock estimate
    rock_nodes = np.where(model["rock_mask"])[0]
    if rock_nodes.size:
        worst = None
        for li, (top, bot, lyr) in enumerate(_sorted_embedded(layers)):
            if lyr.soil_type == SoilType.ROCK:
                mask = model["rock_mask"] & (z >= top)
                z_r = np.maximum(z[mask] - top, 0.0)
                p_ur, a_r = rock_ult_estimate(lyr, d_m, z_r)
                if p_ur is None:
                    continue
                ratio = np.max(np.abs(res_u["p"][mask])
                               / np.maximum(p_ur, 1e-9))
                if worst is None or ratio > worst[0]:
                    worst = (ratio, a_r, lyr.name)
        if worst is not None and worst[0] > 1.0:
            out["rock_warning"] = (
                "Rock reaction exceeds the Reese (1997) weak-rock ultimate "
                "estimate (max p/p_ur = %.2f, alpha_r = %.3f, layer '%s') - "
                "the MVP keeps the rock spring LINEAR (cap activation "
                "deferred); consider a refined rock p-y model."
                % (worst[0], worst[1], worst[2]))
    return out
