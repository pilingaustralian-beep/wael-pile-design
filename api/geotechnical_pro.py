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


def _breakout_cone(rock_tens: list, D_m: float, toe_depth: float, gwt_depth: float,
                   tau_cone: float, theta_deg: float = 30.0):
    """Tomlinson (1994) breakout frustum for a SINGLE pile socketed in rock
    under uplift (peer-approved Phase 1-b, item 1-b).

    Apex at the pile toe; the radius grows upward: r(u) = D/2 + u*tan(theta).
    Cone weight integrates the layer unit weights with the submerged weight
    gamma' = gamma - 9.81 below the water table (reviewer note 2).
    tau_cone (kPa) on the lateral frustum surface defaults to 0 (cracked /
    jointed rock); leave > 0 only for intact massive rock.

    rock_tens entries: {"z_start" (shallower), "z_end" (deeper), "gamma", "es"}
    for the rock segments that carry tension skin friction.
    Returns dict with geometry and Q_cone (kN).
    """
    th = math.radians(theta_deg)
    tan_t, cos_t = math.tan(th), math.cos(th)
    r0 = D_m / 2.0
    W_cone = 0.0
    W_pile_vol = 0.0
    A_lat = 0.0
    h_top = 0.0
    es_sum = 0.0
    for seg in rock_tens:
        h_top = max(h_top, toe_depth - seg["z_start"])
        es_sum += (seg["z_end"] - seg["z_start"]) * (seg["es"] or 25000.0)
        # split the segment at the water table (deeper than GWT = submerged):
        # above the table -> dry gamma, below -> gamma' = gamma - 9.81
        zw = gwt_depth
        if seg["z_start"] >= zw:
            pieces = [(seg["z_start"], seg["z_end"], seg["gamma"] - 9.81)]
        elif seg["z_end"] <= zw:
            pieces = [(seg["z_start"], seg["z_end"], seg["gamma"])]
        else:
            pieces = [(seg["z_start"], zw, seg["gamma"]),
                      (zw, seg["z_end"], seg["gamma"] - 9.81)]
        for d1, d2, g_eff in pieces:      # d1 shallower, d2 deeper
            u1 = toe_depth - d2           # smaller u (near the toe)
            u2 = toe_depth - d1
            if u2 - u1 <= 1e-12:
                continue
            r1, r2 = r0 + u1 * tan_t, r0 + u2 * tan_t
            # frustum slice: V = integral of pi*r^2 du = pi*(r2^3 - r1^3)/(3 tan)
            W_cone += g_eff * math.pi * (r2**3 - r1**3) / (3.0 * tan_t)
            A_lat += math.pi * (r1 + r2) * (u2 - u1) / cos_t
            # peer-review fix 1: the pile's own concrete volume inside the
            # frustum must NOT count as ground mass (it is already in W')
            W_pile_vol += g_eff * math.pi * r0**2 * (u2 - u1)
    R_top = r0 + h_top * tan_t
    V_cone = math.pi * (R_top**3 - r0**3) / (3.0 * tan_t)
    V_pile_inside = math.pi * r0**2 * h_top
    tau_force = tau_cone * A_lat
    h_rock = sum(s["z_end"] - s["z_start"] for s in rock_tens)
    E_m_MN = (es_sum / h_rock) / 1000.0 if h_rock > 0 else 0.0
    return {
        "h_rock": h_rock, "theta_deg": theta_deg, "R_top": R_top,
        "V_cone": V_cone, "V_pile_inside": V_pile_inside,
        "V_cone_net": V_cone - V_pile_inside,
        "W_cone": W_cone, "W_pile_vol": W_pile_vol,
        "W_cone_net": W_cone - W_pile_vol,
        "A_lat": A_lat, "tau_force": tau_force, "E_m_MNm2": E_m_MN,
    }


def calculate_layered_bearing(layers: list[SoilLayer], pile: PileGeometry, loads: Loads, options: DesignOptions,
                              extra_axial_kn: float = 0.0):
    """
    Calculates bearing capacity by iterating through soil layers.
    Includes GWT effects, Critical Depth, multi rock-socket methods, improved settlement.
    v3.2.6 Phase 1-e: extra_axial_kn adds the Fellenius dragload to the SERVICE
    load that drives the settlement terms (S1-S3 are linear in it). The FoS
    below uses loads.working_vertical UNTOUCHED - the dragload is never
    deducted from Q_u.
    """
    total_Qs_comp = 0.0
    total_Qs_tens = 0.0
    Qb = 0.0
    # v3.2.6 Phase 1-b: uplift upgrades (master switch OFF -> v3.2.5 path)
    uplift_on = bool(getattr(options, "uplift_upgrades", False))
    xi_sand = max(0.0, min(1.0, float(getattr(options, "xi_sand", 0.75))))
    xi_clay = max(0.0, min(1.0, float(getattr(options, "xi_clay", 1.0))))
    tau_cone = max(0.0, float(getattr(options, "tau_cone", 0.0)))
    gamma_c = max(1.0, float(getattr(options, "gamma_concrete", 24.0)))
    rock_tens = []          # rock segments in tension contact (breakout cone)
    rock_skin_tens = 0.0    # tension skin of the rock socket (pre-cone)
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
            # v3.2.6 Phase 1-b: tension skin may differ from compression skin
            # (xi reduction on granular/cohesive layers; the rock socket is
            # governed by the breakout cone + Kr below). The COMPRESSION path
            # is untouched in every case.
            qs_tens_layer = qs_layer
            if uplift_on and layer.soil_type == SoilType.SAND:
                qs_tens_layer *= xi_sand
            elif uplift_on and layer.soil_type == SoilType.CLAY:
                qs_tens_layer *= xi_clay
            elif uplift_on and layer.soil_type == SoilType.ROCK:
                rock_tens.append({"z_start": z_start, "z_end": z_end,
                                  "gamma": layer.gamma, "es": layer.Es})
                rock_skin_tens += qs_tens_layer
            total_Qs_tens += qs_tens_layer

            segments_summary.append({
                "Layer": layer.name,
                "Type": layer.soil_type.value,
                "L (m)": f"{seg_length:.2f}",
                "Area (m²)": f"{As_seg:.2f}",
                "Formula": calc_note,
                "Qs (kN)": round(qs_layer, 2),
                # v3.2.6 Phase 1-e numeric mirrors for the downdrag module
                "fs_kpa": round(f_s, 2),
                "sigma_mid_kpa": round(sigma_mid, 1),
                "seg_len_m": round(seg_length, 4),
                "z_top_m": z_start,
                "z_bot_m": z_end,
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
    # v3.2.6 Phase 1-e: the settlement terms see the dragged service load
    # (P + Q_drag) when downdrag is active; the FoS below uses the raw load.
    P_service = (loads.working_vertical + extra_axial_kn
                 if (loads.working_vertical + extra_axial_kn) > 0 else 1.0)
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

    # v3.2.6 Phase 1-b: uplift resistance with the peer-approved upgrades
    # (item 1-b). OFF (default): byte-identical to the v3.2.5 formulas.
    uplift_detail = None
    W_prime = 0.0
    fos_t_req = options.fos_geotech * 1.5
    if uplift_on:
        # Net pile weight W': gamma_c above the water table, gamma_c - 9.81
        # below (peer-approved default gamma_c = 24 kN/m3, editable).
        sub_len = max(0.0, toe_depth - max(gwt_depth, pile_top_depth))
        dry_len = max(0.0, (toe_depth - pile_top_depth) - sub_len)
        W_prime = Ab * (dry_len * gamma_c + sub_len * (gamma_c - 9.81))
        Qu_tens = total_Qs_tens
        if rock_tens:
            cone = _breakout_cone(rock_tens, D_m, toe_depth, gwt_depth, tau_cone)
            z_cone_top = min(s["z_start"] for s in rock_tens)
            # peer-review fix 1: overburden column over the frustum top ANNULUS
            # pi*(R_top^2 - r0^2) - the pile cross-section is already in W';
            # get_sigma_eff integrates gamma / gamma - 9.81 (submerged).
            A_ov = math.pi * (cone["R_top"] ** 2 - (D_m / 2.0) ** 2)
            W_ov = A_ov * get_sigma_eff(z_cone_top)
            Q_cone = cone["W_cone_net"] + W_ov + cone["tau_force"]
            E_m = cone["E_m_MNm2"]
            # Kulhawy & Carter (1992b) socket stiffness under tension:
            # K_r = (E_c/E_m) * (D_s/L_s)^2 - dimensionless; >= 4 -> 1.0x,
            # else 0.7x. Reference case: (28000/200)*(0.6/2.8)^2 = 6.43.
            K_r = (options.E_concrete / E_m) * (D_m / cone["h_rock"]) ** 2 if E_m > 0 else 0.0
            kappa = 1.0 if K_r >= 4.0 else 0.7
            # peer-review fix 2: kappa acts on the SIDE FRICTION resistance
            # only; the breakout cone is a self-weight mechanism, not stiffened
            # by the socket: Qu_t,rock = min(kappa*Q_s,t, Q_cone).
            rock_gov = min(kappa * rock_skin_tens, Q_cone)
            Qu_tens = total_Qs_tens - rock_skin_tens + rock_gov
            uplift_detail = {
                "xi_sand": xi_sand, "xi_clay": xi_clay,
                "rock_skin_tens": rock_skin_tens,
                "h_rock": cone["h_rock"], "theta_deg": cone["theta_deg"],
                "R_top": cone["R_top"], "V_cone": cone["V_cone"],
                "V_pile_inside": cone["V_pile_inside"],
                "V_cone_net": cone["V_cone_net"],
                "W_cone": cone["W_cone_net"], "W_cone_gross": cone["W_cone"],
                "W_pile_vol": cone["W_pile_vol"], "A_ov": A_ov, "W_ov": W_ov,
                "tau_cone": tau_cone, "A_lat": cone["A_lat"],
                "tau_force": cone["tau_force"], "Q_cone": Q_cone,
                "E_m_MNm2": E_m, "K_r": K_r, "kappa": kappa,
                "rock_governing": rock_gov,
                "gamma_concrete": gamma_c, "dry_len": dry_len,
                "sub_len": sub_len, "W_prime": W_prime,
            }
        Qall_tens = Qu_tens / fos_t_req + 0.9 * W_prime if fos_t_req > 0 else 0.0
    else:
        Qu_tens = total_Qs_tens
        Qall_tens = Qu_tens / (options.fos_geotech * 1.5) if options.fos_geotech > 0 else 0.0
    fos_actual = Qu_comp / loads.working_vertical if loads.working_vertical > 0 else 0.0
    # v2.5: actual tension FoS against the applied uplift load.
    # peer-review fix 3: with the upgrades ON the GOVERNING FoS must be
    # consistent with Q_all,t = Qu_t/FoS_req + 0.9*W', i.e. judged against
    # T_net = T - 0.9*W'; the soil/rock-only ratio stays as information.
    if getattr(loads, "working_tension", 0.0) > 0:
        if uplift_on:
            T_net = max(loads.working_tension - 0.9 * W_prime, 1e-6)
            fos_tension_actual = Qu_tens / T_net
            fos_tension_soil = Qu_tens / loads.working_tension
        else:
            fos_tension_actual = Qu_tens / loads.working_tension
            fos_tension_soil = fos_tension_actual
    else:
        fos_tension_actual = 0.0
        fos_tension_soil = 0.0

    l_eff = sum(float(seg["L (m)"]) for seg in segments_summary if "ignored" not in seg["Formula"].lower())
    as_eff = sum(float(seg["Area (m²)"]) for seg in segments_summary if "ignored" not in seg["Formula"].lower())

    return {
        "Qs": total_Qs_comp,
        "Qb": Qb,
        "Qu": Qu_comp,
        "Qall": Qall_comp,
        "Qu_tens": Qu_tens,
        "Qall_tens": Qall_tens,
        "uplift_detail": uplift_detail,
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
        "FoS_tension_soil": fos_tension_soil,
        "L_eff": l_eff,
        "As_eff": as_eff,
        "L_fric": L_fric_eff,
        "Segments": segments_summary,
        "ToeNote": toe_note,
        "avg_Es": Es_friction,
        "Es_tip": Es_tip,
        "avg_Es_all": avg_Es
    }


def downdrag_fellenius(segments, raw_layers, D_m, pile_top_m, toe_depth_m,
                       beta_method=False):
    """v3.2.6 Phase 1-e: negative skin friction / downdrag (Fellenius method).

    Peer-approved scope:
    - Payload layers flagged "compressible" reverse their skin friction as a
      DOWNWARD drag load on the pile shaft.
    - f_n = f_s (the engine's own unit friction for that segment, including
      the critical-depth cap) by default; or the beta method
      f_n = beta * sigma'_v(mid) with peer defaults by soil type
      (clay 0.25, SILT-EQUIVALENT 0.30, sand/fill 0.40) and an optional
      per-layer beta_dnd override. Sound rock is not normally compressible;
      a rock layer marked compressible takes the 0.30 silt-equivalent.
      sigma'_v follows the engine convention
      gamma' = gamma - 9.81 below the water table (the segment's own
      sigma_mid value is reused, so both methods see identical stresses).
    - Neutral plane (clearly-stated conservative Phase-1 rule): the bottom of
      the DEEPEST compressible layer; the full dragload acts above it.
    - THE CRITICAL RULE (peer-specified): the dragload is NOT deducted from
      the geotechnical Q_u (the FoS is untouched). It is added ONLY to the
      structural section check (working stress with P + Q_drag and the N-M
      check with 1.5*(P + Q_drag)) and to the settlement, which re-runs with
      P + Q_drag (all settlement terms are linear in the service axial load).
    Segments and raw_layers are consumed in the SAME order with the SAME
    clipping rule (z_start = max(top, pile_top), z_end = min(bottom, toe)).
    """
    segs = list(segments or [])
    out = {"active": False, "method": ("beta" if beta_method else "fs"),
           "layers": [], "Q_drag_kn": 0.0, "NP_depth_m": None,
           "perimeter_m": math.pi * D_m, "note": ""}
    if not segs:
        out["note"] = "no bearing segments available"
        return out
    si = 0
    deepest = None
    for li, rl in enumerate(raw_layers or []):
        top = float(rl.get("top") or 0.0)
        bottom = float(rl.get("bottom") or 0.0)
        z_start = max(top, pile_top_m)
        z_end = min(bottom, toe_depth_m)
        if z_end <= z_start:
            continue
        if si >= len(segs):
            break
        seg = segs[si]
        si += 1
        if not rl.get("compressible"):
            continue
        beta_used = None
        if beta_method:
            beta_used = rl.get("beta_dnd")
            if beta_used is None:
                beta_used = {"clay": 0.25, "sand": 0.40, "rock": 0.30}.get(
                    str(rl.get("type", "clay")).lower(), 0.30)
            f_n = beta_used * (seg.get("sigma_mid_kpa") or 0.0)
        else:
            f_n = seg.get("fs_kpa") or 0.0
        thickness = seg.get("seg_len_m") or (z_end - z_start)
        q_dnd = f_n * math.pi * D_m * thickness
        ignored = "ignored" in str(seg.get("Formula", "")).lower()
        out["layers"].append({
            "name": rl.get("name", f"Layer {li + 1}"),
            "type": str(rl.get("type", "")).lower(),
            "z_top_m": z_start, "z_bot_m": z_end, "thickness_m": thickness,
            "f_n_kpa": f_n, "beta": beta_used,
            "sigma_mid_kpa": seg.get("sigma_mid_kpa"),
            "engine_fs_kpa": seg.get("fs_kpa"),
            "Q_dnd_kn": q_dnd, "socket_ignored": ignored,
        })
        out["Q_drag_kn"] += q_dnd
        if deepest is None or z_end > deepest:
            deepest = z_end
    if not out["layers"]:
        out["note"] = ("no compressible layer designated - mark layers as "
                       "compressible in the soil profile to activate downdrag")
        return out
    out["active"] = True
    out["NP_depth_m"] = deepest
    warned = [e["name"] for e in out["layers"] if e["socket_ignored"] and e["f_n_kpa"] == 0.0]
    if warned:
        out["note"] = ("socket-ignored layers carry engine f_s = 0 - their "
                       "downdrag is not assessed in the f_n = f_s method "
                       "(peer note): " + ", ".join(str(w) for w in warned))
    return out
