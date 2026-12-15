# geotechnical_pro.py
import math
from inputs import SoilType, RockMethod, SoilLayer, PileGeometry, Loads, DesignOptions
from utils import deg2rad


def _rock_skin_friction(layer: SoilLayer, quc_kpa: float, beta_q: float):
    """
    Rock socket side friction according to selected method.
    Returns (fs_kPa, note_string)
    """
    method = getattr(layer, "rock_method", RockMethod.ROSENBERG_JOURNEAUX)
    alpha = layer.rock_reduction_factor

    if method == RockMethod.ADHESION:
        # Simple adhesion: fs = alpha * quc (with RQD reduction)
        fs = alpha * quc_kpa * beta_q
        note = f"fs (Adhesion) = alpha({alpha}) * quc * beta_rqd({beta_q}) = {fs:.2f} kPa"
        return fs, note

    if method == RockMethod.WILLIAMS_PELLS:
        # Williams & Pells (1980): fs = alpha_f * quc * beta_rqd
        # alpha_f is the user-input chart factor (from W&P design chart),
        # beta_rqd is the RQD reduction factor. (v2.5: removed the wrong 0.1 constant)
        fs = alpha * quc_kpa * beta_q
        note = f"fs (Williams&Pells) = alpha_chart({alpha}) * quc({quc_kpa:.0f} kPa) * beta_rqd({beta_q}) = {fs:.2f} kPa"
        return fs, note

    if method == RockMethod.COMPARATIVE_MIN:
        # v3.2 - Excel methodology sheet section 4.2.2: ALL published methods
        # are computed and the MINIMUM socket friction is adopted (worst case).
        # Candidates (each x beta_rqd):
        #   1. Williams & Pells form:  alpha_chart * quc       (alpha = user chart factor)
        #   2. Terzaghi adhesion:      0.4 * C,  C = quc / 2   (Excel: 0.4 x 0.75 = 0.300 N/mm2)
        #   3. Rosenberg & Journeaux:  0.25 * quc (a=0.25, b=1.00, as in the Excel sheet)
        #   4. Engine Rosenberg form:  alpha*0.5*quc (weak) / 0.05*quc (hard) - keeps the
        #      comparative result never less conservative than any single-method run.
        f_wp = alpha * quc_kpa * beta_q
        f_terz = 0.4 * 0.5 * quc_kpa * beta_q
        f_rj = 0.25 * quc_kpa * beta_q
        f_eng = (alpha * 0.5 * quc_kpa * beta_q) if quc_kpa < 5000 else (0.05 * quc_kpa * beta_q)
        fs = min(f_wp, f_terz, f_rj, f_eng)
        note = (f"Comparative (all published methods, x beta_rqd({beta_q})): "
                f"W&P alpha({alpha})*quc = {f_wp:.1f} | Terzaghi 0.4*(quc/2) = {f_terz:.1f} | "
                f"R&J 0.25*quc = {f_rj:.1f} | Engine Rosenberg = {f_eng:.1f} "
                f"-> min = {fs:.2f} kPa")
        return fs, note

    # Default: Rosenberg & Journeaux / weak vs hard split
    if quc_kpa < 5000:
        fs = alpha * 0.5 * quc_kpa * beta_q
        note = f"fs (Rosenberg weak) = alpha({alpha}) * 0.5 * quc * beta_rqd({beta_q}) = {fs:.2f} kPa"
    else:
        fs = 0.05 * quc_kpa * beta_q
        note = f"fs (Rosenberg hard) = 0.05 * quc * beta_rqd({beta_q}) = {fs:.2f} kPa"
    return fs, note


def calculate_layered_bearing(layers: list[SoilLayer], pile: PileGeometry, loads: Loads, options: DesignOptions):
    """
    Calculates bearing capacity by iterating through soil layers.
    Includes GWT effects, Critical Depth, multi rock-socket methods, improved settlement.
    """
    total_Qs_comp = 0.0
    total_Qs_tens = 0.0
    Qb = 0.0
    segments_summary = []
    toe_note = "Toe bearing not calculated (check depths)"
    toe_Es = None  # v2.5: Es of the layer containing the toe (for settlement s2)
    D_m = pile.diameter / 1000.0
    Ab = math.pi * D_m**2 / 4.0

    toe_depth = abs(pile.toe_level - pile.ground_level)
    pile_top_depth = abs(pile.cut_off_level - pile.ground_level)
    gwt_depth = abs(pile.gwt_level - pile.ground_level)

    critical_depth = 15.0 * D_m
    current_sigma_v_eff = 0.0

    # v2.5.1 FIX: get_sigma_eff was previously defined INSIDE the "if z_end > z_start"
    # block, so any first layer that does not overlap the pile segment range
    # (e.g. cut-off deeper than the first layer bottom) left the name unbound
    # when called below -> UnboundLocalError. It only uses `layers` and
    # `gwt_depth`, so it is safe (and required) to define it once, here.
    def get_sigma_eff(depth):
        s = 0.0
        for l in layers:
            l_t = l.depth_top
            l_b = min(l.depth_bottom, depth)
            if l_b > l_t:
                z_w = gwt_depth
                if l_b <= z_w:
                    s += (l_b - l_t) * l.gamma
                elif l_t >= z_w:
                    s += (l_b - l_t) * (l.gamma - 9.81)
                else:
                    s += (z_w - l_t) * l.gamma
                    s += (l_b - z_w) * (l.gamma - 9.81)
            if l.depth_bottom >= depth:
                break
        return s

    for layer in layers:
        L_top = layer.depth_top
        L_bottom = layer.depth_bottom

        z_start = max(L_top, pile_top_depth)
        z_end = min(L_bottom, toe_depth)

        if z_end > z_start:
            seg_length = z_end - z_start
            As_seg = math.pi * D_m * seg_length
            z_mid = (z_start + z_end) / 2.0

            sigma_mid_raw = get_sigma_eff(z_mid)
            # Critical-depth capping is a SAND phenomenon only (v2.5: was wrongly
            # applied to clay and rock layers where sigma_v is not even used)
            if layer.soil_type == SoilType.SAND:
                sigma_mid = min(sigma_mid_raw, get_sigma_eff(critical_depth))
            else:
                sigma_mid = sigma_mid_raw

            f_s = 0.0
            calc_note = ""

            if layer.ignore_skin_friction:
                f_s = 0.0
                calc_note = "Skin friction ignored (Socket Mode)"
            elif layer.soil_type == SoilType.SAND:
                delta = 0.9 * layer.phi
                f_s = layer.Ks * sigma_mid * math.tan(deg2rad(delta))
                calc_note = f"fs = Ks({layer.Ks:.2f}) * sigma_v'({sigma_mid:.1f}) * tan({delta:.1f}) = {f_s:.2f} kPa"
                if z_mid > critical_depth:
                    calc_note += f" (Capped at z_c={critical_depth:.1f}m)"
            elif layer.soil_type == SoilType.CLAY:
                f_s = layer.alpha * layer.Cu
                calc_note = f"fs = alpha({layer.alpha}) * Cu({layer.Cu}) = {f_s:.2f} kPa"
            elif layer.soil_type == SoilType.ROCK:
                quc_kpa = layer.quc * 98.0665
                if layer.RQD >= 0.75:
                    beta_q = 1.0
                elif layer.RQD >= 0.50:
                    beta_q = 0.7
                else:
                    beta_q = 0.3
                f_s, calc_note = _rock_skin_friction(layer, quc_kpa, beta_q)

            qs_layer = f_s * As_seg
            total_Qs_comp += qs_layer
            total_Qs_tens += qs_layer

            segments_summary.append({
                "Layer": layer.name,
                "Type": layer.soil_type.value,
                "L (m)": f"{seg_length:.2f}",
                "Area (m²)": f"{As_seg:.2f}",
                "Formula": calc_note,
                "Qs (kN)": round(qs_layer, 2)
            })

        current_sigma_v_eff = get_sigma_eff(L_bottom)

        if L_top <= toe_depth <= L_bottom:
            sigma_toe_raw = get_sigma_eff(toe_depth)
            # v2.5: critical-depth cap for SAND toe only
            if layer.soil_type == SoilType.SAND:
                sigma_toe = min(sigma_toe_raw, get_sigma_eff(critical_depth))
            else:
                sigma_toe = sigma_toe_raw

            if layer.soil_type == SoilType.SAND:
                Qb = sigma_toe * layer.Nq * Ab
                toe_note = f"Qb = sigma_v'({sigma_toe:.1f}) * Nq({layer.Nq}) * Ab({Ab:.3f})"
                if toe_depth > critical_depth:
                    toe_note += f" (Capped at z_c={critical_depth:.1f}m)"
            elif layer.soil_type == SoilType.CLAY:
                Qb = layer.Nc * layer.Cu * Ab
                toe_note = f"Qb = Nc({layer.Nc}) * Cu({layer.Cu}) * Ab({Ab:.3f})"
            elif layer.soil_type == SoilType.ROCK:
                if layer.RQD >= 0.75:
                    ncr = 4.5
                elif layer.RQD >= 0.50:
                    ncr = 3.0
                else:
                    ncr = 1.0
                quc_toe_kpa = layer.quc * 98.0665
                quc_toe_src = f"{layer.name} layer UCS"
                # v2.6: optional SEPARATE toe UCS for end bearing (e.g. Excel sheets
                # adopt a toe UCS different from the shaft UCS: 1500 kPa shaft vs
                # 1590 kPa toe). Falls back to the layer UCS when not set.
                toe_override = getattr(options, "quc_toe_override", None)
                if toe_override is not None and float(toe_override) > 0:
                    quc_toe_kpa = float(toe_override) * 98.0665
                    quc_toe_src = "toe UCS override"
                Qb = ncr * quc_toe_kpa * Ab
                method_name = getattr(layer, "rock_method", RockMethod.ROSENBERG_JOURNEAUX).value
                toe_note = f"Qb = Ncr({ncr}) [RQD {layer.RQD:.2f}, {method_name}] * quc_toe({quc_toe_kpa:.1f} kPa, {quc_toe_src}) * Ab({Ab:.3f})"
            # v2.5: remember the modulus of the layer containing the toe (for s2)
            toe_Es = getattr(layer, 'Es', None)

    # Settlement
    avg_Es = 0.0
    total_L = 0.0
    for layer in layers:
        l_t = max(layer.depth_top, pile_top_depth)
        l_b = min(layer.depth_bottom, toe_depth)
        if l_b > l_t:
            es_layer = getattr(layer, 'Es', 25000.0) or 25000.0
            avg_Es += es_layer * (l_b - l_t)
            total_L += (l_b - l_t)
    avg_Es = avg_Es / total_L if total_L > 0 else 25000.0

    # v2.5: settlement moduli per physical zone (was a single weighted average
    # dominated by soft overburden - made socketed piles look far too soft)
    #   Es_tip      : modulus of the layer containing the toe  -> governs s2
    #   Es_friction : length-weighted modulus of layers that actually carry
    #                 skin friction (socket-ignored layers excluded) -> governs s3
    Es_friction_sum = 0.0
    Es_friction_L = 0.0
    L_fric = 0.0   # v3.2.3: length of the layers that actually carry shaft friction
    for layer in layers:
        if getattr(layer, 'ignore_skin_friction', False):
            continue
        l_t = max(layer.depth_top, pile_top_depth)
        l_b = min(layer.depth_bottom, toe_depth)
        if l_b > l_t:
            es_layer = getattr(layer, 'Es', 25000.0) or 25000.0
            Es_friction_sum += es_layer * (l_b - l_t)
            Es_friction_L += (l_b - l_t)
            L_fric += (l_b - l_t)
    Es_friction = Es_friction_sum / Es_friction_L if Es_friction_L > 0 else avg_Es
    Es_tip = toe_Es if toe_Es else Es_friction

    Ep = options.E_concrete * 1000.0
    P_service = loads.working_vertical if loads.working_vertical > 0 else 1.0
    Qu_temp = total_Qs_comp + Qb
    tip_ratio = Qb / Qu_temp if Qu_temp > 0 else 0.3
    tip_ratio = max(0.1, min(0.7, tip_ratio))

    Qb_service = P_service * tip_ratio
    Qs_service = P_service * (1.0 - tip_ratio)

    # v3.2.3: shaft shortening must follow the REAL axial force diagram. In
    # socket mode the friction-ignored overburden carries the full service load
    # P_service (constant), and the force ramps P_service -> Qb_service over the
    # friction-carrying length only:
    #   s1 = [P_service·(L−L_fric) + (Qb_service + 0.5·Qs_service)·L_fric] / (Ab·Ep)
    # With no socket mode L_fric = L and this reduces to the classic linear form.
    L_fric_eff = L_fric if L_fric > 0 else total_L
    s1 = (P_service * (total_L - L_fric_eff) + (Qb_service + 0.5 * Qs_service) * L_fric_eff) \
        / (Ab * Ep) * 1000.0 if Ab * Ep > 0 else 0.0
    qb = Qb_service / Ab if Ab > 0 else 0.0
    s2 = (qb * D_m / Es_tip) * 0.55 * 1000.0 if Es_tip > 0 else 0.0
    # v3.2.4: shaft-friction settlement (Vesic 1977 / Poulos-type elastic form)
    #   S3 = (1 - ν_s²) · I_ws · τ_s · D / E_s,fric      [m]  ->  x1000 = mm
    #   I_ws = 2 + 0.35·√(L_active/D)   (shaft-settlement influence factor)
    #   τ_s  = Q_ws / (π·D·L_active)    (mobilised shaft friction over the
    #          ACTIVE length only - in socket mode the friction-ignored
    #          overburden carries no shaft friction, so Q_ws acts over L_fric)
    #   ν_s = 0.25 (common soil default; (1-ν²) = 0.9375)
    # Reference socket case: I_ws = 2+0.35·√(2.8/0.6) = 2.756, (1-ν²)·I_ws = 2.58;
    # long friction piles (L/D ≈ 33) give I_ws·(1-ν²) ≈ 3.8. (v3.2.3 had used a
    # constant 3.0 on a τ_s averaged over the FULL length; both slips fixed.)
    SOIL_NU = 0.25
    L_active = L_fric_eff if L_fric_eff > 0 else total_L
    tau_s = Qs_service / (math.pi * D_m * L_active) if L_active > 0 else 0.0
    i_ws = 2.0 + 0.35 * math.sqrt(L_active / D_m) if (L_active > 0 and D_m > 0) else 2.0
    s3 = (1.0 - SOIL_NU**2) * i_ws * tau_s * D_m / Es_friction * 1000.0 if Es_friction > 0 else 0.0
    total_settlement = s1 + s2 + s3

    Qu_comp = total_Qs_comp + Qb
    Qall_comp = Qu_comp / options.fos_geotech if options.fos_geotech > 0 else 0.0
    Qu_tens = total_Qs_tens
    Qall_tens = Qu_tens / (options.fos_geotech * 1.5) if options.fos_geotech > 0 else 0.0
    fos_actual = Qu_comp / loads.working_vertical if loads.working_vertical > 0 else 0.0
    # v2.5: actual tension FoS against the applied uplift load
    fos_tension_actual = Qu_tens / loads.working_tension if getattr(loads, "working_tension", 0.0) > 0 else 0.0

    l_eff = sum(float(seg["L (m)"]) for seg in segments_summary if "ignored" not in seg["Formula"].lower())
    as_eff = sum(float(seg["Area (m²)"]) for seg in segments_summary if "ignored" not in seg["Formula"].lower())

    return {
        "Qs": total_Qs_comp,
        "Qb": Qb,
        "Qu": Qu_comp,
        "Qall": Qall_comp,
        "Qu_tens": Qu_tens,
        "Qall_tens": Qall_tens,
        "Settlement": total_settlement,
        "Settlement_s1": s1,
        "Settlement_s2": s2,
        "Settlement_s3": s3,
        # v3.1: settlement intermediate values (report only - no calculation change)
        "tip_ratio": tip_ratio,
        "Qb_service": Qb_service,
        "Qs_service": Qs_service,
        "Ep_mpa": options.E_concrete,
        "total_L": total_L,
        "D_m": D_m,
        "Ab_m2": Ab,
        "FoS": fos_actual,
        "FoS_tension": fos_tension_actual,
        "L_eff": l_eff,
        "As_eff": as_eff,
        "L_fric": L_fric_eff,
        "Segments": segments_summary,
        "ToeNote": toe_note,
        "avg_Es": Es_friction,
        "Es_tip": Es_tip,
        "avg_Es_all": avg_Es
    }
