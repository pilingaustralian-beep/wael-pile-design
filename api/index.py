"""
Pile Design Suite - Vercel API bridge (web v3.0.0)
---------------------------------------------------
FastAPI endpoint that calls the UNCHANGED v2.7 calculation engine
(geotechnical_pro.calculate_layered_bearing + structural checks) with input
objects built EXACTLY like the Streamlit app builds them: same defaults,
same UCS unit conversions (kPa / MPa / kg/cm2 -> internal kg/cm2), same
socket-mode pre-rock friction-ignoring logic, same RQD normalization.

Golden parity case (verified design methodology):
    dia 600 mm, L = 8.0 m, shaft UCS 1500 kPa, toe UCS override 1590 kPa,
    P = 1800 kN  ->  Qu = 3606.39 kN, FoS = 2.004

Single entry point (action dispatch, avoids any rewrite ambiguity):
    GET  /            -> health / meta
    POST /api/index   -> {"action": "calculate" | "length_study" | "report", "payload": {...}}

The engine's internal enum values are Arabic; every engine-emitted string is
translated here so the web app stays 100% English.
"""
import math
import os
import sys

API_DIR = os.path.dirname(os.path.abspath(__file__))
if API_DIR not in sys.path:
    sys.path.insert(0, API_DIR)

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from inputs import (SoilLayer, PileGeometry, Loads, DesignOptions, SoilType,
                    RockMethod, PileHeadType)
from geotechnical_pro import calculate_layered_bearing, downdrag_fellenius
from structural import (
    concrete_stress_check,
    en1536_clear_spacing_check,
    get_concrete_modulus,
    reinforcement_area,
    ultimate_axial_capacity,
    min_reinforcement_check,
    tension_reinforcement_check,
    stirrup_spacing_check,
    generate_interaction_diagram,
    shear_check,
    nm_design_check,
    crack_width_check,
    slenderness_buckling_check,
)
from reese_matlock import moment_and_distribution, head_moment_coef
import py_bridge
import pile_group
import pile_group_capacity
import pile_group_settlement
import pile_group_lateral

ENGINE_VERSION = "v2.7"
WEB_VERSION = "v3.3.0"
KN_PER_TON = 9.80665

# ---- translations of engine-emitted strings (engine internals stay untouched) ----
SOIL_TYPE_EN = {"رمل": "Sand", "طين": "Clay", "صخر": "Rock"}
ROCK_METHOD_EN = {
    "التصاق بسيط (α)": "Simple Adhesion (alpha)",
    "Williams & Pells": "Williams & Pells",
    "Rosenberg & Journeaux": "Rosenberg & Journeaux",
    "مقارنة الطرق الثلاث (الأصغر)": "Comparative minimum (worst case)",
}

TYPE_MAP = {"sand": SoilType.SAND, "clay": SoilType.CLAY, "rock": SoilType.ROCK}
ROCK_METHOD_MAP = {
    "min_all": RockMethod.COMPARATIVE_MIN,
    "rosenberg": RockMethod.ROSENBERG_JOURNEAUX,
    "williams": RockMethod.WILLIAMS_PELLS,
    "adhesion": RockMethod.ADHESION,
}


# ---------------------------------------------------------------- helpers ----
def _f(value, default):
    """Float with fallback (mirrors the app's pd.notna handling)."""
    try:
        v = float(value)
        return v
    except (TypeError, ValueError):
        return float(default)


def _ucs_to_internal(value: float, unit: str) -> float:
    """User UCS value -> internal kg/cm2. Same constants as app.py v2.5/v2.6."""
    if unit == "kPa":
        return value / 98.0665
    if unit == "kg/cm2":
        return value
    return value * 10.1972  # MPa (default)


def _py(value):
    """Convert numpy scalars/arrays to plain python for JSON."""
    if hasattr(value, "tolist"):
        return value.tolist()
    if hasattr(value, "item"):
        return value.item()
    return value


def _clean_layer(raw: dict) -> dict:
    """Normalize one layer dict from JSON (accepts missing keys)."""
    return {
        "name": str(raw.get("name", "Layer")),
        "type": str(raw.get("type", "sand")).lower(),
        "top": _f(raw.get("top"), 0.0),
        "bottom": _f(raw.get("bottom"), 5.0),
        "gamma": _f(raw.get("gamma"), 18.0),
        "strength": raw.get("strength"),   # phi / Cu / UCS depending on type
        "coef": raw.get("coef"),           # Nq / alpha / Nc depending on type
        "es": _f(raw.get("es"), 25000.0),
        "alpha_rock": raw.get("alpha_rock"),
        "rqd": raw.get("rqd"),
        # v3.2.6 Phase 1-e: downdrag designation (per-layer)
        "compressible": bool(raw.get("compressible", False)),
        "beta_dnd": raw.get("beta_dnd"),
        # Phase 2 T3: optional nonlinear p-y / fd_linear per-layer overrides
        # (None = auto-derive in py_bridge - backward compatible with saved
        # v3.3.0 projects that do not carry these keys)
        "k_py": raw.get("k_py"),
        "eps50": raw.get("eps50"),
        "J": raw.get("J"),
        "clay_model": raw.get("clay_model"),
    }


def validate(payload: dict):
    """Server-side validation mirroring app.py v2.4 checks. Returns (errors, warnings)."""
    errors, warnings = [], []
    g = payload.get("geometry", {})
    dia = _f(g.get("dia"), 500.0)
    length = _f(g.get("length"), 10.2)
    p_v = _f(payload.get("loads", {}).get("vertical"), 1000.0)
    p_t = _f(payload.get("loads", {}).get("tension"), 0.0)
    fcu = _f(payload.get("settings", {}).get("fcu"), 40.0)
    fy = _f(payload.get("settings", {}).get("fy"), 460.0)
    fos = _f(payload.get("settings", {}).get("fos_geotech"), 2.5)
    nh = _f(payload.get("settings", {}).get("nh"), 5.0)

    if dia <= 0:
        errors.append("Diameter must be > 0")
    elif dia < 300 or dia > 3000:
        warnings.append("Diameter outside typical range (300-3000 mm)")
    if length <= 0:
        errors.append("Pile length must be > 0")
    elif length < 3:
        warnings.append("Pile length is very short (< 3 m)")
    if p_v < 0:
        errors.append("Vertical load cannot be negative")
    elif p_v == 0:
        warnings.append("Vertical load is zero - capacities will show FoS as N/A")
    if p_t < 0:
        errors.append("Tension (uplift) load cannot be negative")
    if fcu <= 0:
        errors.append("Concrete grade fcu must be > 0")
    elif fcu < 20 or fcu > 100:
        warnings.append("Concrete grade outside common range (20-100 MPa)")
    if fy <= 0:
        errors.append("Steel grade fy must be > 0")
    if fos <= 0:
        errors.append("Geotech FoS must be > 0")
    if nh <= 0:
        errors.append("Subgrade modulus nh must be > 0")

    layers = payload.get("layers", [])
    if not layers:
        errors.append("No soil layers defined")
    else:
        for i, raw in enumerate(layers):
            lyr = _clean_layer(raw)
            label = f"Layer '{lyr['name']}' #{i + 1}"
            if lyr["bottom"] <= lyr["top"]:
                errors.append(f"{label}: Bottom depth must be > Top depth")
            if lyr["top"] < 0 or lyr["bottom"] < 0:
                errors.append(
                    f"{label}: Top/Bottom Depth must be positive depths measured "
                    "DOWNWARD from ground surface (0 at surface, increasing with depth)"
                )
            if lyr["gamma"] <= 0:
                warnings.append(f"{label}: unit weight gamma <= 0")
    return errors, warnings


# ----------------------------------------------------- input construction ----
def build_layers(payload: dict):
    """Build SoilLayer objects exactly like app.py (lines ~656-727 of v2.7)."""
    settings = payload.get("settings", {})
    socket_mode = bool(settings.get("socket_mode", True))
    quc_unit = settings.get("quc_unit", "MPa")
    rm_key = str(settings.get("rock_method", "rosenberg")).lower()
    rock_m = ROCK_METHOD_MAP.get(rm_key, RockMethod.ROSENBERG_JOURNEAUX)

    layers = []
    first_rock_found = False
    for raw in payload.get("layers", []):
        r = _clean_layer(raw)
        stype = TYPE_MAP.get(r["type"], SoilType.SAND)

        # Socket mode: ignore skin friction on every layer above the first rock
        ignore_friction = False
        if socket_mode:
            if stype == SoilType.ROCK:
                first_rock_found = True
            if not first_rock_found:
                ignore_friction = True

        # RQD normalization (0-1 internally; /100 when given as percent)
        rqd_raw = r["rqd"]
        if rqd_raw is None:
            rqd_final = 0.5
        else:
            try:
                rqd_val = float(rqd_raw)
                rqd_final = rqd_val / 100.0 if rqd_val > 1.0 else rqd_val
            except (TypeError, ValueError):
                rqd_final = 0.5

        # Rock UCS: user units -> internal kg/cm2 (default 10 kg/cm2 ~ 1 MPa)
        if stype == SoilType.ROCK and r["strength"] is not None:
            quc_val = _ucs_to_internal(_f(r["strength"], 10.0), quc_unit)
        else:
            quc_val = 10.0

        # Sand: Ks from phi (same formula as app)
        if stype == SoilType.SAND:
            phi_val = _f(r["strength"], 30.0) if r["strength"] is not None else 30.0
            ks_val = max(0.3, min(1.0, 1.0 - math.sin(math.radians(phi_val))))
        else:
            ks_val = 1.0

        layer = SoilLayer(
            name=r["name"],
            soil_type=stype,
            depth_top=r["top"],
            depth_bottom=r["bottom"],
            gamma=r["gamma"],
            phi=_f(r["strength"], 30.0) if stype == SoilType.SAND and r["strength"] is not None else 30.0,
            Cu=_f(r["strength"], 50.0) if stype == SoilType.CLAY and r["strength"] is not None else 50.0,
            quc=quc_val,
            Es=r["es"],
            rock_reduction_factor=_f(r["alpha_rock"], 0.4) if r["alpha_rock"] is not None else 0.4,
            RQD=rqd_final,
            ignore_skin_friction=ignore_friction,
            Nq=_f(r["coef"], 100.0) if stype == SoilType.SAND and r["coef"] is not None else 100.0,
            alpha=_f(r["coef"], 0.5) if stype == SoilType.CLAY and r["coef"] is not None else 0.5,
            Nc=_f(r["coef"], 9.0) if stype != SoilType.SAND and r["coef"] is not None else 9.0,
            Ks=ks_val,
            rock_method=rock_m,
            # Phase 2 T3: optional p-y / fd_linear overrides (None = auto)
            k_py=(float(r["k_py"]) if r["k_py"] is not None else None),
            eps50=(float(r["eps50"]) if r["eps50"] is not None else None),
            J=(float(r["J"]) if r["J"] is not None else None),
            clay_model=str(r["clay_model"] or "auto").strip().lower(),
        )
        layers.append(layer)
    return layers


def build_core_objects(payload: dict):
    """Build PileGeometry / Loads / DesignOptions exactly like app.py v2.6/v2.7."""
    g = payload.get("geometry", {})
    s = payload.get("settings", {})
    ld = payload.get("loads", {})

    dia = _f(g.get("dia"), 500.0)
    length = _f(g.get("length"), 10.2)
    cut_off = _f(g.get("cut_off"), -1.0)
    ground = _f(g.get("ground"), 0.0)
    gwt = _f(g.get("gwt"), -3.0)
    cover = _f(g.get("cover"), 75.0)

    pile = PileGeometry(
        diameter=dia,
        pile_length=length,
        cut_off_level=cut_off,
        ground_level=ground,
        gwt_level=gwt,
        cover=cover,
    )
    loads = Loads(
        working_vertical=_f(ld.get("vertical"), 1000.0),
        working_tension=_f(ld.get("tension"), 0.0),
        horizontal=_f(ld.get("horizontal"), 0.0),
    )

    fcu = _f(s.get("fcu"), 40.0)
    fy = _f(s.get("fy"), 460.0)

    quc_toe_override = None
    toe_raw = _f(s.get("quc_toe"), 0.0)
    if toe_raw > 0:
        quc_toe_override = _ucs_to_internal(toe_raw, s.get("quc_unit", "MPa"))

    # v3.2.6 (Phase 1-a): the pile-head condition is now selectable in the web
    # UI ("fixed" default keeps v3.2.5 behavior; "free" enables the FD-verified
    # Reese & Matlock free-head tables). Unknown values fall back to FIXED.
    head_type = (PileHeadType.FREE
                 if str(s.get("head_type", "fixed")).lower() == "free"
                 else PileHeadType.FIXED)

    options = DesignOptions(
        fcu=fcu,
        fy=fy,
        E_concrete=get_concrete_modulus(fcu),
        fos_geotech=_f(s.get("fos_geotech"), 2.5),
        nh=_f(s.get("nh"), 5.0),
        quc_toe_override=quc_toe_override,
        gulf_lateral=bool(s.get("gulf_lateral", False)),
        # v3.2.6 Phase 1-b uplift upgrades (master switch default OFF = v3.2.5)
        uplift_upgrades=bool(s.get("uplift_upgrades", False)),
        xi_sand=max(0.0, min(1.0, _f(s.get("xi_sand"), 0.75))),
        xi_clay=max(0.0, min(1.0, _f(s.get("xi_clay"), 1.0))),
        tau_cone=max(0.0, _f(s.get("tau_cone"), 0.0)),
        gamma_concrete=max(1.0, _f(s.get("gamma_concrete"), 24.0)),
        head_type=head_type,
    )
    return pile, loads, options, dia, fcu, fy


# ------------------------------------------------------------- geo actions ----
def _translate_segments(segments):
    out = []
    for seg in segments:
        d = dict(seg)
        d["Type"] = SOIL_TYPE_EN.get(d.get("Type", ""), d.get("Type", ""))
        out.append(d)
    return out


def _compute_all(payload: dict) -> dict:
    """Single engine run feeding BOTH the on-screen result and the printable
    report, so the two can never disagree."""
    # Phase 3 / T1 (additive, api/pile_group.py): when payload.group.enabled
    # is true the engine run below is REDIRECTED to the CRITICAL pile of the
    # rigid-cap distribution (max P_i, per-pile V_i = H/n, uplift-pile
    # tension via the existing Phase 1-b + g9 machinery) and the distribution
    # itself is attached to the context under "group".  Payloads WITHOUT the
    # group key - or with enabled=false - take exactly the v3.3.0 path
    # (byte-identical responses, golden SHA parity gates).
    group_info = None
    payload_root = payload          # ORIGINAL payload (the redirect below
    # replaces `payload` with a copy whose group is stripped to
    # {"enabled": False} - post-run group modules that need raw group
    # keys (3-c settlement options) must receive payload_root).
    if pile_group.is_enabled(payload.get("group")):
        group_info = pile_group.analyze_group(payload["group"], payload)
        payload = pile_group.critical_payload(payload, group_info)

    layers = build_layers(payload)
    pile, loads, options, dia, fcu, fy = build_core_objects(payload)
    geo = calculate_layered_bearing(layers, pile, loads, options)

    # v3.2.6 Phase 1-e: negative skin friction / downdrag (Fellenius) -
    # DISABLED by default; when OFF nothing is computed (byte-stable).
    dnd = None
    N_drag = 0.0
    if bool(payload.get("settings", {}).get("downdrag_check", False)):
        _pile_top = abs(pile.cut_off_level - pile.ground_level)
        dnd = downdrag_fellenius(
            geo.get("Segments", []), payload.get("layers", []), dia / 1000.0,
            _pile_top, _pile_top + pile.pile_length,
            beta_method=bool(payload.get("settings", {}).get("downdrag_beta_method", False)))
        if dnd.get("active") and dnd.get("Q_drag_kn", 0.0) > 0:
            N_drag = dnd["Q_drag_kn"]
            # The settlement terms are linear in the service axial load, so the
            # engine re-runs with P + Q_drag. The FoS uses the raw load and is
            # NEVER reduced by the dragload (peer critical rule).
            geo = calculate_layered_bearing(layers, pile, loads, options,
                                            extra_axial_kn=N_drag)

    reinf = payload.get("reinf", {})
    bar_dia = int(_f(reinf.get("bar_dia"), 16))
    bar_num = int(_f(reinf.get("num_bars"), 6))
    stirrup_dia = int(_f(reinf.get("stirrup_dia"), 8))
    stirrup_sp = int(_f(reinf.get("stirrup_sp"), 150))

    Ac = math.pi * dia ** 2 / 4.0
    Asc = reinforcement_area(bar_dia, bar_num)
    # v3.2.6 Phase 1-e: the dragload joins the SECTION check (peer "Eq 38"):
    # working stress uses P + Q_drag when downdrag is active.
    fc, fa, conc_ok = concrete_stress_check(Ac, loads.working_vertical + N_drag, fcu)
    N_ult = ultimate_axial_capacity(Ac, Asc, fcu, fy)

    # Lateral: method switch (Phase 2 T3). The DEFAULT "reese_matlock" path
    # below is the untouched v3.3.0 engine (g1: byte-identical results and
    # response shape when settings.lateral_method is absent).
    lateral_method = str(payload.get("settings", {}).get("lateral_method",
                                                        "reese_matlock")
                         or "reese_matlock").strip().lower()
    py_mode = False
    T_val = 0.0
    if lateral_method not in ("reese_matlock", "fd_linear", "py_nonlinear"):
        lateral_method = "reese_matlock"
        lateral = {"method": "unavailable", "Mmax": 0.0, "curve": [],
                   "error": "unknown lateral_method - fell back to reese_matlock"}
        Mmax = 0.0  # unknown-mode crash fix: Mmax was never assigned here ->
                    # UnboundLocalError -> HTTP 500 (caught by the live
                    # production check, same class as the numpy-trapz catch)
    elif lateral_method == "fd_linear":
        try:
            lateral = py_bridge.run_fd_linear(layers, pile, loads, options)
            Mmax = lateral["Mmax"]
        except Exception as exc:  # lateral is auxiliary - never block axial results
            lateral = {"method": "unavailable", "Mmax": 0.0, "curve": [],
                       "error": str(exc)}
            Mmax = 0.0
    elif lateral_method == "py_nonlinear":
        py_mode = True
        cyclic = bool(payload.get("settings", {}).get("py_cyclic", False))
        # CORRECTION 2 (peer): clean ULS pass (1.5*H_raw, 0.0) when a REAL
        # horizontal load acts with uplift - 3%P and P*e do NOT exist there.
        clean = None
        if loads.working_tension > 0 and loads.horizontal > 0:
            clean = (options.fos_structural * loads.horizontal, 0.0)
        try:
            lateral = py_bridge.run_py_nonlinear(layers, pile, loads, options,
                                                 n_drag=N_drag, cyclic=cyclic,
                                                 clean_pass=clean)
            Mmax = lateral["Mmax"]
        except Exception as exc:  # lateral is auxiliary - never block axial results
            lateral = {"method": "unavailable", "Mmax": 0.0, "curve": [],
                       "error": str(exc)}
            Mmax = 0.0
    else:
        try:
            T_val, Zmax, curve, Mmax = moment_and_distribution(pile, loads, options)
            lateral = {
                "method": "Simplified (Reese-Matlock)",
                "T_char": _py(T_val),
                "Zmax": _py(Zmax),
                "Mmax": _py(Mmax),
                "curve": [[float(x[0]), float(x[1]), float(x[2]), float(x[3])] for x in curve],
            }
        except Exception as exc:  # lateral is auxiliary - never block axial results
            lateral = {"method": "unavailable", "Mmax": 0.0, "curve": [], "error": str(exc)}
            Mmax = 0.0

    rho_min_ui = _f(payload.get("settings", {}).get("rho_min"), 0.4)
    rho_prov, rho_req, rho_prelim_ok = min_reinforcement_check(
        Ac, Asc, dia, loads.working_vertical, Mmax, fcu, fy, rho_min_code=rho_min_ui
    )
    req_t_fos = options.fos_geotech * 1.5
    as_uplift = tension_reinforcement_check(loads.working_tension, fy, fos_tension=2.0)
    sp, sp_limit, sp_ok = stirrup_spacing_check(dia, bar_dia, stirrup_sp)
    N_pts, M_pts = generate_interaction_diagram(dia, fcu, fy, bar_num, bar_dia, pile.cover)

    # v3.2.4: activated BS 8110 Table 3.8 shear check. Linear modes: service
    # shear from the lateral distribution, factored INSIDE shear_check
    # (fos_load = fos_structural). py_nonlinear (g5 anti-double-factoring):
    # V_u comes from the ULS pass at factored loads -> fos_load MUST be 1.0.
    v_service = max((abs(row[3]) for row in lateral.get("curve", [])), default=0.0)
    # v3.2.6 Phase 1-w: independent link yield f_yv (default = f_y preserves
    # v3.2.5) and the always-on EN 1536 clear-spacing check.
    _fyv_raw = reinf.get("fyv")
    fyv = float(_fyv_raw) if _fyv_raw not in (None, "", 0, "0") else fy
    d_agg = _f(payload.get("settings", {}).get("d_agg_mm"), 20.0)
    spacing_en = en1536_clear_spacing_check(dia, pile.cover, stirrup_dia, bar_dia,
                                            bar_num, d_agg)
    # g5 anti-double-factoring: in py_nonlinear the ULS pass already ran at
    # factored loads, so V_u enters shear_check with fos_load = 1.0.
    if py_mode and lateral.get("method") != "unavailable":
        v_for_shear = _f(lateral.get("Vu_max_kN"), 0.0)
        shear = shear_check(dia, Ac, Asc, v_for_shear, fcu, fos_load=1.0,
                            stirrup_dia_mm=stirrup_dia, stirrup_legs=2,
                            stirrup_sp_mm=stirrup_sp, fyv=fyv)
    else:
        shear = shear_check(dia, Ac, Asc, v_service, fcu, fos_load=options.fos_structural,
                            stirrup_dia_mm=stirrup_dia, stirrup_legs=2, stirrup_sp_mm=stirrup_sp, fyv=fyv)

    # v3.2.4: formal ULS combined check on the N-M envelope.
    #   Compression: (M_u, 1.5P) - M_u is already the factored design envelope.
    #   Tension: only when a REAL horizontal load H is entered with uplift
    #   (the accidental 3%P / P-e allowances belong to the bearing case), or -
    #   v3.2.6 Phase 1-b - when the pile is UPLIFT-ONLY (P = 0) with the
    #   uplift upgrades active: the eccentricity of the tension load itself
    #   (M_u,t = 1.5 * T * e) acts on the section.
    # v3.2.6 Phase 1-e: the N-M compression case carries the dragload too:
    # N = 1.5 * (P + Q_drag) (factored like the permanent load - conservative).
    N_comp = options.fos_structural * (loads.working_vertical + N_drag)
    uplift_only = loads.working_tension > 0 and loads.working_vertical == 0
    horiz_tens = loads.working_tension > 0 and loads.horizontal > 0
    if py_mode:
        # CORRECTION 2 (peer): the clean ULS pass (1.5*H_raw, 0.0) ran inside
        # run_py_nonlinear - Mu_tens = max(|M_u(z)|) over the FULL depth
        # (works for FREE head where M(0) = 0) and is free of 3%P and P*e.
        if horiz_tens:
            Mu_tens = _f(lateral.get("Mu_tens_clean_kNm"), 0.0)
            N_tens = -options.fos_structural * loads.working_tension
        elif options.uplift_upgrades and uplift_only:
            Mu_tens = options.fos_structural * loads.working_tension * options.out_of_position
            N_tens = -options.fos_structural * loads.working_tension
        else:
            Mu_tens, N_tens = 0.0, None
    elif horiz_tens:
        Mu_tens = options.fos_structural * head_moment_coef(options) * loads.horizontal * T_val
        N_tens = -options.fos_structural * loads.working_tension
    elif options.uplift_upgrades and uplift_only:
        Mu_tens = options.fos_structural * loads.working_tension * options.out_of_position
        N_tens = -options.fos_structural * loads.working_tension
    else:
        Mu_tens, N_tens = 0.0, None
    # v3.2.6 Phase 1-d: slenderness & buckling of the free-standing portion
    # (peer-approved scope; DISABLED by default - when OFF nothing is computed
    # and v3.2.5 results are byte-stable). The additional moment M_add joins
    # the ULS N-M check below (NOT the service crack check).
    slender = None
    M_design = Mmax
    if bool(payload.get("settings", {}).get("slenderness_check", False)):
        g_geom = payload.get("geometry", {})
        L_exp = max(0.0, _f(g_geom.get("exposed_length_m"), 0.0))
        L_sc = max(0.0, _f(g_geom.get("scour_depth_m"), 0.0))
        # very soft top clay (C_u < 15 kPa) triggers the check (peer scope)
        soft_m = 0.0
        for rl in payload.get("layers", []):
            if str(rl.get("type", "")).lower() == "clay" and _f(rl.get("strength"), 0.0) < 15.0:
                soft_m += max(0.0, _f(rl.get("bottom"), 0.0) - _f(rl.get("top"), 0.0))
        # peer-corrected (1-d): the Davisson modulus comes from the FIRST
        # GOVERNING LAYER BELOW the free region (ground surface / scour line)
        # - the soil that actually resists the lateral buckling movement of
        # the free-standing length. The deep toe layer does NOT fix it (soft
        # clay over deep rock must not be treated as fixed near the surface).
        L_free_tmp = L_exp + L_sc
        gov_layer = None
        for rl in payload.get("layers", []):
            if _f(rl.get("top"), 0.0) <= L_free_tmp < _f(rl.get("bottom"), 0.0):
                gov_layer = rl
                break
        if gov_layer is None and payload.get("layers"):
            for rl in payload.get("layers", []):
                if L_free_tmp < _f(rl.get("bottom"), 0.0):
                    gov_layer = rl
                    break
        if gov_layer is None and payload.get("layers"):
            gov_layer = payload["layers"][-1]
        soil_gov = str(gov_layer.get("type", "clay")).lower() if gov_layer else "clay"
        es_gov = _f(gov_layer.get("es"), 0.0) if gov_layer else 0.0
        # balance point of the N-M envelope (N at max M) for K_red; the
        # 0.25*fcu*Ac fallback is the peer-approved alternative
        try:
            N_bal = N_pts[M_pts.index(max(M_pts))] if M_pts else 0.0
        except (ValueError, IndexError):
            N_bal = 0.0
        if N_bal <= 0:
            N_bal = 0.25 * fcu * Ac / 1000.0
        slender = slenderness_buckling_check(
            dia / 1000.0, options.E_concrete, options.nh, es_gov, soil_gov,
            L_exp, L_sc, soft_m, max(dia / 1000.0, pile.pile_length - L_exp - L_sc),
            braced=(options.head_type == PileHeadType.FIXED),
            fcu=fcu, fy=fy, Ac_mm2=Ac, Asc_mm2=Asc, N_uls_kN=N_comp, N_bal_kN=N_bal,
            enabled=True,
        )
        if slender is not None and slender.get("M_add_knm", 0.0) > 0:
            M_design = Mmax + slender["M_add_knm"]

    nm = nm_design_check([_py(x) for x in N_pts], [_py(x) for x in M_pts],
                         M_design, N_comp, N_ult, Mu_tens_kNm=Mu_tens, N_tens_kN=N_tens)

    # v3.2.6 Phase 1-c: BS 8110-2:1985 cl. 3.8.3 crack width - SERVICE loads
    # only (M_service = M_u/1.5; the factored moment never enters Eq 12/13).
    # A standalone uplift pile (P = 0 with T > 0) is direct-tension dominant:
    # the function returns the literal BS warning instead of a number.
    # Phase 2 T3 (py_nonlinear): p-y softening makes M(1.5H) >= 1.5*M(H),
    # so Mmax/fos is NOT the service moment - the SLS pass reports it
    # directly (lateral["M_service_kNm"]).
    if py_mode and lateral.get("method") != "unavailable":
        M_service_crack = _f(lateral.get("M_service_kNm"),
                             Mmax / options.fos_structural)
    else:
        M_service_crack = Mmax / options.fos_structural
    crack = crack_width_check(
        dia, pile.cover, stirrup_dia, bar_dia, bar_num, fcu, fy,
        M_service_kNm=M_service_crack,
        N_service_kN=loads.working_vertical,
        tension_load_kN=loads.working_tension,
        crack_limit_mm=_f(payload.get("settings", {}).get("crack_limit_mm"), 0.30),
    )

    # Reinforcement verdict: code-minimum ratio (user-editable baseline) +
    # the RIGOROUS factored N-M verification. The lever-based moment estimate
    # is preliminary only - when the envelope check passes it governs instead.
    reinf_ok = (rho_prov >= rho_min_ui) and nm["ok"]

    toe_note = geo.get("ToeNote", "")
    for ar, en in ROCK_METHOD_EN.items():
        toe_note = toe_note.replace(ar, en)

    structural = {
        "Ac_mm2": Ac,
        "Asc_mm2": Asc,
        "rho_prov_pct": rho_prov,
        "rho_req_pct": rho_req,
        "rho_prelim_ok": bool(rho_prelim_ok),
        "rho_ok": bool(reinf_ok),
        "working_stress_mpa": fc,
        "allowable_stress_mpa": fa,
        "concrete_stress_ok": bool(conc_ok),
        "N_ult_kn": N_ult,
        "N_safe_kn": N_ult / 1.5,
        "N_drag_kn": _py(N_drag) if dnd is not None else None,
        "utilization_vs_safe": (loads.working_vertical + N_drag) / (N_ult / 1.5) if N_ult > 0 else None,
        "Mmax_knm": _py(Mmax),
        "shear": shear,
        "spacing_en1536": spacing_en,
        "nm_check": nm,
        "crack": crack,
        "as_uplift_req_mm2": as_uplift,
        **({"slender": slender, "M_design_knm": _py(M_design)} if slender is not None else {}),
        **({"downdrag": dnd} if dnd is not None else {}),
        "uplift_ok": Asc >= as_uplift if as_uplift > 0 else True,
        "stirrup": {"spacing_mm": sp, "limit_mm": sp_limit, "ok": bool(sp_ok)},
        "nm_diagram": {"N": [_py(x) for x in N_pts], "M": [_py(x) for x in M_pts]},
    }

    ctx = {
        "layers_obj": layers,
        "layers_clean": [_clean_layer(raw) for raw in payload.get("layers", [])],
        "ignored_flags": [bool(l.ignore_skin_friction) for l in layers],
        "pile": pile, "loads": loads, "options": options,
        "dia": dia, "fcu": fcu, "fy": fy, "fyv": fyv,
        "bar_dia": bar_dia, "bar_num": bar_num,
        "stirrup_dia": stirrup_dia, "stirrup_sp": stirrup_sp,
        "socket_mode": bool(payload.get("settings", {}).get("socket_mode", True)),
        "rho_min_ui": rho_min_ui,
        "engine": ENGINE_VERSION,
        "geo": geo, "structural": structural, "lateral": lateral,
        "required_tension_fos": req_t_fos,
        "toe_note": toe_note,
    }
    if group_info is not None:
        # Peer open point 8: rock uplift cone-overlap warning - post-run,
        # the cone geometry (R_top) only exists inside the run's uplift_detail.
        try:
            pile_group.attach_cone_overlap(group_info, geo.get("uplift_detail"))
        except Exception:  # auxiliary warning - never block the run
            pass
        # Peer review item 3: PREVENTIVE cone-overlap advisory when the
        # uplift upgrades are OFF (no cone exists in the run).  Post-run,
        # engine pile geometry + built layers - no payload re-parsing.
        try:
            pile_group.attach_preventive_advisory(group_info, payload,
                                                  layers, pile)
        except Exception:  # auxiliary warning - never block the run
            pass
        # Phase 3 / T2 (3-b): group capacity (Q_group) - additive block.
        try:
            pile_group_capacity.attach_capacity(payload, group_info, geo,
                                                layers, pile)
        except Exception:  # auxiliary analysis - never block the run
            pass
        # Phase 3 / T3 (3-c): group settlement (equivalent raft on the
        # SERVICE P_group) - additive block.  Receives the ORIGINAL
        # payload (payload_root): the redirected copy strips payload.group
        # so the group.settlement options would be lost.
        try:
            pile_group_settlement.attach_settlement(payload_root,
                                                    group_info,
                                                    layers, pile)
        except Exception:  # auxiliary analysis - never block the run
            pass
        # Phase 3 / T4 (3-d): lateral group (AASHTO p-multipliers) -
        # additive block.  payload_root again (group.lateral options),
        # plus the engine options and the critical-pile lateral dict for
        # the unreduced modes.
        try:
            pile_group_lateral.attach_lateral(payload_root, group_info,
                                              layers, pile, options,
                                              lateral)
        except Exception:  # auxiliary analysis - never block the run
            pass
        ctx["group"] = group_info
    return ctx


def action_calculate(payload: dict):
    c = _compute_all(payload)
    geo, structural, lateral = c["geo"], c["structural"], c["lateral"]
    fos_req = c["options"].fos_geotech
    resp = {
        "ok": True,
        "action": "calculate",
        "engine": ENGINE_VERSION,
        "web": WEB_VERSION,
        "geotech": {
            "Qs": geo["Qs"],
            "Qb": geo["Qb"],
            "Qu": geo["Qu"],
            "Qall": geo["Qall"],
            "Qu_tens": geo["Qu_tens"],
            "Qall_tens": geo["Qall_tens"],
            "FoS": geo["FoS"],
            "FoS_required": fos_req,
            "FoS_pass": geo["FoS"] >= fos_req,
            "FoS_tension": geo["FoS_tension"],
            "FoS_tension_soil": geo.get("FoS_tension_soil"),
            "required_tension_fos": c["required_tension_fos"],
            "settlement_mm": geo["Settlement"],
            "settlement_s1": geo["Settlement_s1"],
            "settlement_s2": geo["Settlement_s2"],
            "settlement_s3": geo["Settlement_s3"],
            "L_eff": geo["L_eff"],
            "As_eff": geo["As_eff"],
            "avg_Es_friction": geo["avg_Es"],
            "Es_tip": geo["Es_tip"],
            "segments": _translate_segments(geo["Segments"]),
            "toe_note": c["toe_note"],
            "uplift_detail": geo.get("uplift_detail"),
        },
        "structural": structural,
        "lateral": lateral,
    }
    # Phase 3 / T1: additive group block - absent ENTIRELY without the group
    # key, so non-group responses stay byte-identical (golden parity gates).
    if c.get("group") is not None:
        resp["group"] = c["group"]
    return resp


def action_report(payload: dict):
    """Consultant-ready printable calculation report (web v3.1).

    Built from the SAME engine run as action_calculate - numbers on the
    report are guaranteed identical to the on-screen results. Structure and
    equations follow the approved Excel methodology sheet:
    design data -> soil profile -> geotech (Qs/Qb/Qu/FoS + tension) ->
    structural (stress, Eq 38, Reese-Matlock moment, reinforcement, links) ->
    settlement -> summary & conclusion -> references + signatures.
    """
    from report import build_report
    c = _compute_all(payload)
    g, st = c["geo"], c["structural"]
    rep = build_report(c, payload, study=payload.get("study"))
    return {
        "ok": True,
        "action": "report",
        "engine": ENGINE_VERSION,
        "web": WEB_VERSION,
        "results": {
            "Qs": g["Qs"], "Qb": g["Qb"], "Qu": g["Qu"], "Qall": g["Qall"],
            "FoS": g["FoS"], "FoS_required": c["options"].fos_geotech,
            "FoS_tension": g["FoS_tension"], "settlement_mm": g["Settlement"],
            "N_ult_kn": st["N_ult_kn"], "N_safe_kn": st["N_safe_kn"],
            "rho_prov_pct": st["rho_prov_pct"], "rho_req_pct": st["rho_req_pct"],
            "overall_pass": rep["overall_pass"],
        },
        "report": rep,
    }


def action_length_study(payload: dict):
    """Replicates app.py length_study_table (v2.7) with raw numbers (no formatting)."""
    if _f(payload.get("loads", {}).get("vertical"), 0.0) <= 0:
        raise ValueError("Enter a working vertical load > 0 to run the length optimization study.")

    layers = build_layers(payload)
    pile, loads, options, dia, fcu, fy = build_core_objects(payload)

    max_extra, step = 3.0, 0.5
    pile_top = abs(pile.cut_off_level - pile.ground_level)
    rock_top = None
    for layer in layers:
        if layer.soil_type == SoilType.ROCK and layer.depth_bottom > pile_top + 1e-9:
            rock_top = max(layer.depth_top, pile_top)
            break

    L_now = float(pile.pile_length)
    L_lo = max(L_now - max_extra, 1.0)
    if rock_top is not None:
        L_lo = max(L_lo, rock_top + 0.5)
    L_hi = L_now + max_extra

    lengths = []
    n = 0
    while True:
        L = round(L_lo + n * step, 2)
        if L > L_hi + 1e-9:
            break
        lengths.append(L)
        n += 1
    if all(abs(L - L_now) > 1e-9 for L in lengths):
        lengths.append(round(L_now, 2))
        lengths.sort()

    rows = []
    prev = None
    min_pass = None
    fos_now = None
    for L in lengths:
        p = PileGeometry(
            diameter=pile.diameter, pile_length=L,
            cut_off_level=pile.cut_off_level,
            ground_level=pile.ground_level, gwt_level=pile.gwt_level,
        )
        r = calculate_layered_bearing(layers, p, loads, options)
        fos = float(r["FoS"])
        ok = fos >= options.fos_geotech
        is_current = abs(L - L_now) < 1e-9
        if is_current:
            fos_now = fos
        if ok and min_pass is None:
            if prev is not None and prev[1] < options.fos_geotech < fos:
                min_pass = prev[0] + (options.fos_geotech - prev[1]) * (L - prev[0]) / (fos - prev[1])
            else:
                min_pass = L
        rows.append({
            "length_m": round(L, 2),
            "socket_m": round(max(L - rock_top, 0.0), 2) if rock_top is not None else None,
            "Qs": r["Qs"],
            "Qb": r["Qb"],
            "Qu": r["Qu"],
            "FoS": round(fos, 3),
            "status": "PASS" if ok else "FAIL",
            "FoS_tension": round(float(r["FoS_tension"]), 2),
            "is_current": is_current,
        })
        prev = (L, fos)

    socket_min = ""
    if min_pass is not None and rock_top is not None:
        socket_min = f" (socket ~{min_pass - rock_top:.2f} m)"
    if min_pass is None:
        note = (
            f"No length in the scanned range {L_lo:.1f}-{L_hi:.1f} m achieves the required "
            f"FoS >= {options.fos_geotech:.2f}. Deepen the socket, verify the ground data, or "
            f"justify a lower required FoS (BS 8004:1986 works with 2.0-3.0; 2.0 is acceptable "
            f"with load tests or well-documented ground)."
        )
    elif min_pass <= L_lo + 1e-9:
        note = (
            f"All scanned lengths ({L_lo:.1f}-{L_hi:.1f} m) achieve FoS >= "
            f"{options.fos_geotech:.2f}; minimum within the scanned range <= "
            f"{min_pass:.2f} m{socket_min}."
        )
    else:
        cur = ""
        if fos_now is not None:
            cur = (
                f" Current design {L_now:.2f} m gives FoS = {fos_now:.3f} "
                f"({'PASS' if fos_now >= options.fos_geotech else 'FAIL'})."
            )
        note = (
            f"Minimum pile length for FoS >= {options.fos_geotech:.2f} = {min_pass:.2f} m"
            f"{socket_min}.{cur}"
        )

    return {
        "ok": True,
        "action": "length_study",
        "engine": ENGINE_VERSION,
        "web": WEB_VERSION,
        "rows": rows,
        "min_length_m": round(min_pass, 2) if min_pass is not None else None,
        "min_socket_m": round(min_pass - rock_top, 2) if (min_pass is not None and rock_top is not None) else None,
        "fos_current": round(fos_now, 3) if fos_now is not None else None,
        "scan_range": {"from": round(L_lo, 2), "to": round(L_hi, 2)},
        "required_fos": options.fos_geotech,
        "note": note,
    }


# ---------------------------------------------------------------- routing ----
ACTIONS = {
    "calculate": action_calculate,
    "length_study": action_length_study,
    "report": action_report,
}


def dispatch(action: str, payload: dict):
    if action not in ACTIONS:
        raise ValueError(f"Unknown action '{action}'. Supported: {sorted(ACTIONS)}")
    return ACTIONS[action](payload)


app = FastAPI(title="Pile Design Suite API", version=WEB_VERSION)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
@app.get("/api")
@app.get("/api/index")
@app.get("/health")
def health():
    return {"ok": True, "service": "Pile Design Suite API", "web": WEB_VERSION, "engine": ENGINE_VERSION}


@app.post("/")
@app.post("/api")
@app.post("/api/index")
@app.post("/{path:path}")
async def entry(path: str = "", request: Request = None):
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Request body must be valid JSON"})

    action = body.get("action", "calculate")
    payload = body.get("payload", {}) or {}

    errors, warnings = validate(payload)
    if errors:
        return JSONResponse(status_code=400, content={
            "ok": False,
            "error": "Input validation failed",
            "validation": {"errors": errors, "warnings": warnings},
        })

    try:
        result = dispatch(action, payload)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"ok": False, "error": str(exc), "validation": {"warnings": warnings}})
    except Exception as exc:  # noqa: BLE001 - surfaced to client + Vercel logs
        import traceback
        traceback.print_exc()
        return JSONResponse(status_code=500, content={"ok": False, "error": f"Engine failure: {exc}"})

    result["warnings"] = warnings
    return JSONResponse(content=result)
