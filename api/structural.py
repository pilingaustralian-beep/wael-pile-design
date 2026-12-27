# structural.py
import math
import numpy as np


def concrete_stress_check(Ac_mm2, Pw_kN, fcu):
    """Concrete stress check: fw = Pw/Ac <= 0.25 fcu"""
    fc = Pw_kN * 1000 / Ac_mm2  # N/mm²
    fa = 0.25 * fcu
    return fc, fa, fc <= fa


def get_concrete_modulus(fcu):
    """
    Ec calculation based on fcu (BS 8110 style)
    Returns Ec in MPa (N/mm2)
    """
    ec_gn = 20 + 0.2 * fcu
    return ec_gn * 1000


def reinforcement_area(bar_dia, num):
    """Total steel area calculation"""
    return math.pi * (bar_dia**2) / 4 * num


def ultimate_axial_capacity(Ac_mm2, Asc_mm2, fcu, fy):
    """N = 0.4 fcu Ac + 0.8 As fy   (Eq 38, BS 8110:1997)

    v3.1: matches the project Excel methodology sheet EXACTLY (rows 136-139):
    Ac is the NET concrete area (gross - steel) and the steel term uses 0.8 fy.
    Excel golden case (600 mm, 10 x 16 mm, fcu 40, fy 460):
        N = 0.4*40*280732.72 + 0.8*460*2010.62 = 5,231,631 N = 5231.63 kN
        Safe N = N / 1.5 = 3487.75 kN  (Excel: 348.78 tons, ton = 10 kN)
    """
    Ac_net = Ac_mm2 - Asc_mm2
    N_newton = 0.4 * fcu * Ac_net + 0.8 * fy * Asc_mm2
    return N_newton / 1000.0  # kN


def min_reinforcement_check(Ac_mm2, Asc_mm2, pile_dia_mm, axial_load_kN, moment_kNm, fcu, fy, rho_min_code=0.4):
    """Minimum longitudinal reinforcement check.

    Governing requirement = max(baseline, calculated):
      1. Baseline rho_min_code (default 0.4 % of gross area) - BS 8110-1:1997
         cl. 3.12.5.3 minimum longitudinal reinforcement, the value adopted as
         the default by the Streamlit app and the Excel methodology.
         User-editable: raise it if the project specification requires more
         (some specs quote 0.5 % or the 0.8 % ultimate-condition quote of
         BS 8110 Chart 14 for heavily loaded sections).
      2. Calculated requirement from the applied loads (Chart-14-type check):
         As_m = M_u / (0.87 fy 0.7h) for the bending moment, plus
         As_n = (1.5 N - 0.4 fcu Ac) / (0.8 fy) for any ULTIMATE axial load not
         carried by the concrete alone (0 when the concrete alone is
         sufficient). v3.2.4: the axial term now compares the FACTORED load
         1.5N against the concrete limit and uses 0.8 fy (BS 8110-1:1997
         Eq 38 steel coefficient), so heavily-loaded sections are no longer
         missed (e.g. P = 3300 kN: service P < N_safe but 1.5P > 0.4 fcu Ac).
    The uplift case is checked separately by tension_reinforcement_check
    (As = FoS x T / (0.85 fy), Excel methodology section 3.3).
    This lever-based estimate is PRELIMINARY; the governing verification of
    the bending + axial combination is the rigorous N-M interaction check
    (nm_design_check), enforced in the verdict chain since v3.2.4.
    """
    rho_prov = (Asc_mm2 / Ac_mm2) * 100
    h = pile_dia_mm
    rho_code_min = rho_min_code

    d_cage = 0.7 * h
    as_m = (abs(moment_kNm) * 10**6) / (0.87 * fy * d_cage) if fy > 0 and d_cage > 0 else 0
    as_n = (1.5 * (axial_load_kN * 1000) - (0.4 * fcu * Ac_mm2)) / (0.8 * fy) if fy > 0 else 0

    rho_calc = (max(as_m, 0) + max(as_n, 0)) / Ac_mm2 * 100 if Ac_mm2 > 0 else 0
    rho_req = max(rho_code_min, round(rho_calc, 2))
    return rho_prov, rho_req, rho_prov >= rho_req


def tension_reinforcement_check(T_service_kN, fy, fos_tension=2.0):
    """
    v2.5: Structural check of reinforcement under UPLIFT (tension).
    Methodology of the project Excel ('DESIGN rock with TENSION'):
      As_req = FOS * T / (0.85 * fy)   [mm2]
    with FOS = 2.0 on the service tension load and steel working at 0.85*fy.
    Returns As_req in mm2.
    """
    if fy <= 0 or T_service_kN <= 0:
        return 0.0
    return T_service_kN * 1000.0 * fos_tension / (0.85 * fy)


def stirrup_spacing_check(pile_dia_mm, bar_dia_mm, stirrup_sp_mm):
    limit = min(12 * bar_dia_mm, pile_dia_mm, 300)
    return stirrup_sp_mm, limit, stirrup_sp_mm <= limit


def en1536_clear_spacing_check(dia_mm, cover_mm, link_dia_mm, bar_dia_mm,
                               n_bars, d_agg_mm=20.0):
    """v3.2.6 Phase 1-w: EN 1536:2010+A1:2015 cl. 7.5.2.6 / 7.5.2.7 minimum
    CLEAR HORIZONTAL spacing between the longitudinal bars of the tremie
    cage (always-on detailing check; d_agg optional, default 20 mm).

      D_ring  = D - 2*cover - 2*link_dia - bar_dia   (actual cage ring dia)
      s_clear = pi*D_ring/n - bar_dia                (true bar-to-bar clear gap)
      limit   = max(100 mm, 4*d_agg)
      cl. 7.5.2.7 allows 80 mm ONLY inside the splice/overlap region and
      only when d_agg <= 20 mm (surfaced as a note, not applied).

    Reference cage (Ø600, cover 75, Ø8 links, 10xØ16):
      D_ring = 600 - 150 - 16 - 16 = 418 mm -> s_clear = 115.3 mm  PASS.
    Dense cage (12xØ20): D_ring = 414 -> s_clear = 88.4 mm          FAIL.
    """
    n = max(int(n_bars), 1)
    d_ring = dia_mm - 2.0 * cover_mm - 2.0 * link_dia_mm - bar_dia_mm
    s_clear = (math.pi * d_ring / n) - bar_dia_mm if d_ring > 0 else 0.0
    limit = max(100.0, 4.0 * d_agg_mm)
    ok = s_clear >= limit
    return {"D_ring_mm": d_ring, "s_clear_mm": s_clear, "limit_mm": limit,
            "d_agg_mm": d_agg_mm, "ok": bool(ok),
            "note_80mm": ("cl. 7.5.2.7 allows 80 mm ONLY inside the "
                          "splice/overlap region and only when d_agg <= 20 mm")}


def shear_check(dia_mm, Ac_mm2, Asc_mm2, V_max_kN, fcu, fos_load=1.5,
                stirrup_dia_mm=8, stirrup_legs=2, stirrup_sp_mm=150, fyv=460.0):
    """v3.2.4: concrete shear check ALIGNED to BS 8110-1:1997 Table 3.8 and
    ACTIVATED as a formal verdict-chain check (previously dead code with a
    simplified 0.45-based form).

      V_u    = fos_load x V_max(service)            (factored shear)
      v      = V_u / A_v,eff  with A_v,eff = 0.8 Ac  (effective shear area,
               ~80% of the gross circle - standard practice for round sections)
      v_c    = (0.79/1.25)·(fcu/25)^(1/3)·(100 As,t/(b_v d))^(1/3)·(400/d)^(1/4)
               b_v = d = 0.8 D;  As,t = 0.4 As,total (bars in the tension half
               of a uniformly spaced circular cage);
               (100 As,t/(b_v d)) capped at 3 -> k_rho cap = 3^(1/3) = 1.442.
      v_s    = 0.87 fyv Asv/(b_v sv) provided-links contribution (added to v_c
               when v > v_c, per cl. 3.4.5).
      v_max  = min(0.8·sqrt(fcu), 5.0) MPa absolute limit (cl. 3.4.5.2).

    OK when: v <= v_c + v_s  AND  v <= v_max.
    Returns a detail dict for report/UI.
    """
    d = 0.8 * dia_mm
    b_v = 0.8 * dia_mm
    a_eff = 0.8 * Ac_mm2
    v_u = fos_load * V_max_kN
    v = v_u * 1000.0 / a_eff if a_eff > 0 else 0.0

    as_t = 0.4 * Asc_mm2  # effective tension-side steel (circular cage)
    rho_100 = 100.0 * as_t / (b_v * d) if b_v * d > 0 else 0.0
    k_rho = min(rho_100, 3.0) ** (1.0 / 3.0) if rho_100 > 0 else 0.0
    depth_f = (400.0 / d) ** 0.25 if d > 0 else 1.0
    # Table 3.8 note: values of fcu greater than 40 N/mm² shall not be used
    # in the v_c calculation (v3.2.5).
    fcu_vc = min(fcu, 40.0)
    v_c = 0.632 * (fcu_vc / 25.0) ** (1.0 / 3.0) * k_rho * depth_f if rho_100 > 0 else 0.0

    asv_legs = math.pi * (stirrup_dia_mm ** 2) / 4.0 * stirrup_legs
    v_s = 0.87 * fyv * asv_legs / (b_v * stirrup_sp_mm) if b_v * stirrup_sp_mm > 0 else 0.0

    # v3.2.6 Phase 1-w: BS 8110-1 cl. 3.4.7.2 minimum links with the
    # INDEPENDENT link yield f_yv (default = f_y preserves v3.2.5). The
    # requirement spans the FULL section width (peer hand-check:
    # 0.4*D*sv/(0.95*fyv) = 151.6 mm2 for Ø8@150 R250 -> FAIL, Ø10 = 157.1
    # OK), while v_s keeps the effective web b_v = 0.8 D (peer-confirmed
    # 0.559 -> 0.304 MPa for R250).
    asv_min_req = 0.4 * dia_mm * stirrup_sp_mm / (0.95 * fyv) if fyv > 0 else 0.0
    min_links_ok = asv_legs >= asv_min_req
    recommendation = None
    if not min_links_ok:
        for d_std in (10.0, 12.0, 16.0, 20.0, 25.0, 32.0, 40.0):
            if d_std <= stirrup_dia_mm:
                continue
            a_std = math.pi * d_std ** 2 / 4.0 * stirrup_legs
            if a_std >= asv_min_req:
                recommendation = (f"upgrade links to Ø{int(d_std)} "
                                  f"({a_std:.1f} mm² ≥ {asv_min_req:.1f} mm²)")
                break

    v_max_abs = min(0.8 * math.sqrt(fcu), 5.0)
    ok = (v <= v_c + v_s) and (v <= v_max_abs) and min_links_ok
    return {
        "V_service_kn": V_max_kN,
        "V_u_kn": v_u,
        "v_applied_mpa": v,
        "vc_mpa": v_c,
        "k_rho": k_rho,
        "depth_factor": depth_f,
        "vs_links_mpa": v_s,
        "v_allow_mpa": v_c + v_s,
        "v_max_mpa": v_max_abs,
        "fyv_mpa": fyv,
        "asv_min_req_mm2": asv_min_req,
        "asv_provided_mm2": asv_legs,
        "min_links_ok": bool(min_links_ok),
        "recommendation": recommendation,
        "ok": bool(ok),
    }


def capacity_moment_at(N_pts, M_pts, N_level_kN):
    """Max moment capacity on the N-M envelope at a given axial load level
    (interpolates every branch crossing and takes the largest)."""
    caps = []
    for i in range(len(N_pts) - 1):
        n1, n2 = N_pts[i], N_pts[i + 1]
        if (n1 - N_level_kN) * (n2 - N_level_kN) <= 0 and n1 != n2:
            t = (N_level_kN - n1) / (n2 - n1)
            caps.append(M_pts[i] + t * (M_pts[i + 1] - M_pts[i]))
    return max(caps) if caps else None


def nm_design_check(N_pts, M_pts, Mu_comp_kNm, N_comp_kN, N_ult_eq38_kN,
                    Mu_tens_kNm=0.0, N_tens_kN=None):
    """v3.2.4: formal ULS combined check against the rigorous N-M interaction
    envelope (decision item 2 of the design review).

      Compression case: point (M_u, 1.5P) must lie inside the envelope, with
      1.5P also capped by the Eq 38 column capacity (minimum eccentricity).
      Tension case (only when a REAL horizontal load H is entered together
      with uplift): point (M_u,tension, -1.5T) inside the envelope. The
      accidental 3%P / P-e allowances belong to the bearing case and are not
      combined with uplift (no eccentric compression there).

    Returns a detail dict; ok = both applicable cases pass.
    """
    m_cap_c = capacity_moment_at(N_pts, M_pts, N_comp_kN)
    ok_comp = (m_cap_c is not None and Mu_comp_kNm <= m_cap_c
               and N_comp_kN <= N_ult_eq38_kN and N_comp_kN <= max(N_pts))
    tens_applicable = N_tens_kN is not None
    m_cap_t = None
    ok_tens = True
    if tens_applicable:
        m_cap_t = capacity_moment_at(N_pts, M_pts, N_tens_kN)
        ok_tens = (m_cap_t is not None and Mu_tens_kNm <= m_cap_t
                   and N_tens_kN >= min(N_pts))
    return {
        "applicable": True,
        "Mu_comp_knm": Mu_comp_kNm,
        "N_comp_kn": N_comp_kN,
        "M_cap_comp_knm": m_cap_c,
        "comp_ok": bool(ok_comp),
        "tension_applicable": tens_applicable,
        "Mu_tens_knm": Mu_tens_kNm if tens_applicable else None,
        "N_tens_kn": N_tens_kN,
        "M_cap_tens_knm": m_cap_t,
        "tens_ok": bool(ok_tens),
        "ok": bool(ok_comp and ok_tens),
    }


def crack_width_check(n_bars, bar_dia_mm, pile_dia_mm, cover_mm, moment_kNm=0.0, fcu=40.0, fy=460.0):
    """
    Improved crack control check (v2.3.2).
    1. Clear spacing between bars (code limit ~300 mm)
    2. Approximate crack width estimate based on BS 8110 / simplified approach.
    Returns: clear_spacing, spacing_limit, spacing_ok, estimated_w_mm, w_limit, crack_ok
    """
    # 1. Clear spacing check
    perimeter_cage = math.pi * (pile_dia_mm - 2 * cover_mm)
    spacing_center = perimeter_cage / max(n_bars, 1)
    clear_spacing = spacing_center - bar_dia_mm
    spacing_limit = 300.0
    spacing_ok = clear_spacing <= spacing_limit and clear_spacing > 0
    
    # 2. Approximate crack width (simplified)
    # w ≈ 3 * a_cr * ε_m   (very simplified BS-style)
    # a_cr ≈ distance from crack point to nearest bar
    a_cr = cover_mm + bar_dia_mm / 2.0
    # Approximate tensile strain under service moment
    # Use a conservative estimate of steel stress under service load
    # Assume service moment ≈ 0.7 * ultimate for estimation if moment given
    if moment_kNm > 0 and n_bars > 0 and bar_dia_mm > 0:
        As = n_bars * math.pi * (bar_dia_mm**2) / 4.0
        # lever arm approx 0.7*d
        d = pile_dia_mm - cover_mm - bar_dia_mm / 2.0
        z = 0.7 * d
        fs_service = (moment_kNm * 1e6) / (As * z) if As * z > 0 else 0  # N/mm2
        fs_service = min(fs_service, 0.8 * fy)  # cap
        eps_m = max(fs_service / 200000.0 - 0.0002, 0)  # simplified average strain
        w_est = 3.0 * a_cr * eps_m  # mm (very approximate)
    else:
        w_est = 0.0
    
    w_limit = 0.3  # mm typical for severe exposure / water retaining
    crack_ok = w_est <= w_limit if moment_kNm > 0 else True
    
    return clear_spacing, spacing_limit, spacing_ok, w_est, w_limit, crack_ok


def generate_interaction_diagram(D_mm, fcu, fy, n_bars, bar_dia_mm, cover_mm):
    """
    Generates points for N-M Interaction Diagram for a circular section.
    Improved accuracy (v2.3.2): better concrete segment CG and more points.
    Returns (N_kN, M_kNm) points.
    """
    radius = D_mm / 2.0
    d_bar = radius - cover_mm - bar_dia_mm / 2.0
    As_bar = math.pi * (bar_dia_mm**2) / 4.0
    
    angles = [2 * math.pi * i / n_bars for i in range(n_bars)]
    
    n_points = 80  # more points for smoother curve
    N_list = []
    M_list = []
    
    for x in np.linspace(0.01, D_mm * 1.25, n_points):
        # Concrete compression block (0.45 fcu, depth 0.9x)
        a = min(0.9 * x, D_mm)
        h = a
        r = radius
        
        if h <= 0:
            area_conc = 0.0
            y_conc = 0.0
        elif h >= 2 * r:
            area_conc = math.pi * r**2
            y_conc = 0.0
        elif h <= r:
            # Circular segment from top
            alpha = math.acos((r - h) / r)
            area_conc = r**2 * alpha - (r - h) * math.sqrt(2 * r * h - h**2)
            # v3.2.3 BUG FIX: CG of a circular segment measured from the section
            # centre TOWARD the compression (top) face is
            #   y_c = 4r·sin³α / (3·(2α − sin2α))
            # The old code computed this correctly and then OVERWROTE it with
            # (r²·(4/3)·sin³α)/area - a dimensionally-plausible but wrong
            # expression (~0.9 mm for a half section instead of ~127 mm), which
            # crushed the concrete moment contribution ~5x (max envelope M was
            # ~102 kN·m instead of ~400+ for the reference section).
            y_conc = (4 * r * math.sin(alpha)**3) / (3 * (2 * alpha - math.sin(2 * alpha))) \
                if area_conc > 1e-6 else 0.0
        else:
            # More than half: compression region = full circle minus the
            # tension-side bottom segment of height h_t = 2r - h.
            # CG by first moments about the centre (positive toward top):
            #   0·A_total = A_conc·y_conc + A_small·(−y_small)  ->  y_conc = A_small·y_small/A_conc
            h_t = 2 * r - h  # remaining tension-side height
            alpha_t = math.acos((r - h_t) / r) if 0 < h_t < 2 * r else 0.0
            area_small = r**2 * alpha_t - (r - h_t) * math.sqrt(max(2 * r * h_t - h_t**2, 0))
            area_conc = math.pi * r**2 - area_small
            y_small = (4 * r * math.sin(alpha_t)**3) / (3 * (2 * alpha_t - math.sin(2 * alpha_t))) \
                if area_small > 1e-6 else 0.0
            # y_conc (positive toward top) = +A_small·y_small / A_conc
            y_conc = (area_small * y_small) / area_conc if area_conc > 1e-6 else 0.0
            
        Fc = 0.45 * fcu * area_conc
        Mc = Fc * y_conc  # moment about center

        # Steel forces
        Fs_total = 0.0
        Ms_total = 0.0
        eps_cu = 0.0035
        Es = 200000.0  # MPa
        
        for angle in angles:
            # Position: top is angle=0 direction in our convention (cos)
            y_bar = d_bar * math.cos(angle)  # positive toward top
            d_i = radius - y_bar  # depth from top fiber
            
            if x > 1e-6:
                eps_i = eps_cu * (x - d_i) / x
            else:
                eps_i = 0.0
            
            stress_i = np.clip(eps_i * Es, -fy / 1.15, fy / 1.15)
            Fi = stress_i * As_bar
            Fs_total += Fi
            Ms_total += Fi * y_bar  # moment about center

        N_list.append((Fc + Fs_total) / 1000.0)  # kN
        M_list.append(abs(Mc + Ms_total) / 1e6)  # kNm

    return N_list, M_list


def _crack_segment_props(x, R, n_simpson=120):
    """Stress-weighted properties of the circular-segment compression zone
    (depth x from the top face, radius R) for a LINEAR (elastic) stress block:
      c1 = integral (1 - z/x) dA          [mm2]  -> C = sigma_c * c1
      c2 = integral (1 - z/x)(x - z) dA   [mm3]  -> M about NA = sigma_c * c2
    Simpson integration over the slice width w(z) = 2*sqrt(R^2-(z-R)^2).
    """
    if x <= 1e-9:
        return 0.0, 0.0
    x = min(x, 2.0 * R)
    h_step = x / n_simpson
    c1 = 0.0
    c2 = 0.0
    for i in range(n_simpson + 1):
        z = i * h_step
        w_z = 2.0 * math.sqrt(max(R * R - (z - R) ** 2, 0.0))
        f1 = w_z * (1.0 - z / x)
        f2 = f1 * (x - z)
        weight = 1.0 if i in (0, n_simpson) else (4.0 if i % 2 == 1 else 2.0)
        c1 += weight * f1
        c2 += weight * f2
    c1 *= h_step / 3.0
    c2 *= h_step / 3.0
    return c1, c2


def crack_width_check(dia_mm, cover_mm, stirrup_dia_mm, bar_dia, num_bars,
                      fcu, fy, M_service_kNm, N_service_kN,
                      tension_load_kN=0.0, crack_limit_mm=0.30):
    """BS 8110-2:1985 cl. 3.8.3 crack width (Eq. 12 & 13) - SERVICE inputs.

    M_service_kNm  : SERVICE moment (M_u / 1.5). The factored moment must
                     never enter a crack-width calculation.
    N_service_kN   : service axial, compression positive.
    tension_load_kN: service uplift. A standalone tension pile (N <= 0 with
                     uplift present) is outside the scope of the FLEXURAL
                     crack equations -> the literal BS cl. 3.8.3 warning is
                     returned instead of a number.

    Method (peer-specified parameters):
      alpha_e = E_s / E_c,eff, E_c,eff = 0.5 x (0.2 fcu + 20) GPa - long-term
      (creep) value, alpha_e ~ 14.3 for fcu 40 (BS guidance ~ 15).
      Cracked elastic NA x from circular-segment equilibrium (compression
      steel ignored):  sigma_c*[c1 - alpha_e(d_t - x)A_st/x] = N
      and the moment balance about the section centroid gives sigma_c.
      a_cr = sqrt((s_cc/2)^2 + (c + O/2)^2) - O/2,  s_cc = chord spacing
      2*r_ring*sin(pi/n);  A_s in Eq 13 = TENSION bars only (below NA);
      b_t = chord width at the tension steel CG;  a' = h = D.
      fs = alpha_e*sigma_c*(d_t - x)/x, checked <= 0.8 fy.
      eps1 = sigma_c (a' - x)/(E_c,eff x);  eps2 = b_t(h-x)(a'-x)/(3 Es As (h-x));
      eps_m = eps1 - eps2 (<= 0 -> uncracked, w = 0);
      w = 3 a_cr eps_m / (1 + 2 (a_cr - c_min)/(h - x)).
    """
    E_s = 200000.0
    E_c_short = (0.2 * fcu + 20.0) * 1000.0       # N/mm2 (BS 8110 short-term)
    E_c_eff = 0.5 * E_c_short                     # long-term (creep)
    alpha_e = E_s / E_c_eff
    base = {
        "M_service_knm": M_service_kNm, "N_service_kn": N_service_kN,
        "Ec_short_mpa": E_c_short, "Ec_eff_mpa": E_c_eff, "alpha_e": alpha_e,
        "limit_mm": crack_limit_mm,
    }
    R = dia_mm / 2.0
    h = dia_mm

    # direct-tension dominance (standalone uplift or negative axial):
    if N_service_kN < -1e-9 or (N_service_kN <= 1e-9 and tension_load_kN > 1e-9):
        out = dict(base)
        out.update({
            "applicable": False, "tension_dominant": True,
            "warning": ("BS 8110-2:1985 cl. 3.8.3: the crack-width equations (12)/(13) "
                        "were derived for FLEXURAL cracking (a compression zone exists). "
                        "This member is dominated by direct tension (standalone uplift) - "
                        "the equations are NOT reliable and the check is not assessed here; "
                        "cracking must be assessed by first principles or testing per the clause."),
            "x_mm": None, "sigma_c_mpa": None, "fs_mpa": None, "fs_ok": None,
            "A_st_mm2": None, "n_t_bars": 0, "d_t_mm": None, "b_t_mm": None,
            "r_ring_mm": None, "s_cc_mm": None, "a_cr_mm": None,
            "eps1": None, "eps2": None, "eps_m": None,
            "w_mm": None, "ok": None, "note": "direct tension - not assessed",
        })
        return out

    A_bar = math.pi * bar_dia ** 2 / 4.0
    r_ring = R - cover_mm - stirrup_dia_mm - bar_dia / 2.0
    s_cc = 2.0 * r_ring * math.sin(math.pi / num_bars)
    # peer-review fix: ONE cover definition - c_main = cover + link diameter
    # is the cover to the SURFACE of the main bars; it enters a_cr (via
    # c_main + O/2, matching the r_ring inset) and Eq 12 (c_min = c_main).
    c_main = cover_mm + stirrup_dia_mm
    a_cr = math.sqrt((s_cc / 2.0) ** 2 + (c_main + bar_dia / 2.0) ** 2) - bar_dia / 2.0
    # bar depths from the top face, symmetric about the vertical axis
    depths = [R + r_ring * math.cos(math.pi / num_bars + 2.0 * math.pi * k / num_bars)
              for k in range(num_bars)]
    out = dict(base)
    out.update({
        "applicable": True, "tension_dominant": False, "warning": None,
        "r_ring_mm": r_ring, "s_cc_mm": s_cc, "a_cr_mm": a_cr, "c_main_mm": c_main,
    })

    def steel_below(x):
        zb = [z for z in depths if z > x]
        if not zb:
            return 0.0, 0.0
        a_st = len(zb) * A_bar
        d_t = sum(zb) / len(zb)
        return a_st, d_t

    M_Nmm = max(M_service_kNm, 0.0) * 1e6
    N_N = N_service_kN * 1000.0

    def residual(x):
        """moment equilibrium residual at trial NA depth x (N>0 branch)."""
        c1, c2 = _crack_segment_props(x, R)
        a_st, d_t = steel_below(x)
        if c1 <= 1e-9:
            return None, None, None, None
        bracket = c1 - alpha_e * (d_t - x) * a_st / x
        if bracket <= 1e-9:
            return None, None, None, None
        sigma_c = N_N / bracket
        if sigma_c <= 0:
            return None, None, None, None
        m_int = sigma_c * (c1 * (h / 2.0 - x) + c2
                           + alpha_e * (d_t - x) * a_st * (d_t - h / 2.0) / x)
        return m_int - M_Nmm, sigma_c, a_st, d_t

    def residual_pure_bend(x):
        """N ~ 0: NA from the axial equation bracket(x) = 0."""
        c1, c2 = _crack_segment_props(x, R)
        a_st, d_t = steel_below(x)
        if c1 <= 1e-9:
            return None, None, None, None
        bracket = c1 - alpha_e * (d_t - x) * a_st / x
        return bracket, None, a_st, d_t

    x = None
    sigma_c = None
    a_st = 0.0
    d_t = 0.0
    lo, hi = 1.0, h - 1.0
    n_scan = 240
    if abs(N_N) > 1e-9:
        prev = None
        for i in range(n_scan + 1):
            xt = lo + (hi - lo) * i / n_scan
            res = residual(xt)[0]
            if res is None:
                prev = None
                continue
            if prev is not None and res * prev < 0:
                a_lo, a_hi = xt - (hi - lo) / n_scan, xt
                for _ in range(60):
                    xm = 0.5 * (a_lo + a_hi)
                    rm = residual(xm)[0]
                    if residual(a_lo)[0] * rm <= 0:
                        a_hi = xm
                    else:
                        a_lo = xm
                x = 0.5 * (a_lo + a_hi)
                _, sigma_c, a_st, d_t = residual(x)
                break
            prev = res
        if x is None:
            # no cracked equilibrium found -> treat as uncracked
            out.update({"x_mm": None, "sigma_c_mpa": None, "fs_mpa": None,
                        "fs_ok": None, "A_st_mm2": None, "n_t_bars": 0,
                        "d_t_mm": None, "b_t_mm": None, "eps1": None,
                        "eps2": None, "eps_m": None, "w_mm": 0.0,
                        "ok": True, "note": "uncracked (no cracked-section equilibrium)"})
            return out
    else:
        # pure bending: find bracket(x) = 0 (negative at small x, positive at large x)
        prev = None
        prev_x = None
        for i in range(n_scan + 1):
            xt = lo + (hi - lo) * i / n_scan
            br = residual_pure_bend(xt)[0]
            if br is None:
                prev = None
                continue
            if prev is not None and prev * br < 0:
                a_lo, a_hi = prev_x, xt
                for _ in range(60):
                    xm = 0.5 * (a_lo + a_hi)
                    bm = residual_pure_bend(xm)[0]
                    if residual_pure_bend(a_lo)[0] * bm <= 0:
                        a_hi = xm
                    else:
                        a_lo = xm
                x = 0.5 * (a_lo + a_hi)
                c1, c2 = _crack_segment_props(x, R)
                a_st, d_t = steel_below(x)
                m_int = c1 * (h / 2.0 - x) + c2 \
                    + alpha_e * (d_t - x) * a_st * (d_t - h / 2.0) / x
                sigma_c = M_Nmm / m_int if m_int > 1e-9 else None
                break
            prev, prev_x = br, xt
        if x is None or sigma_c is None or sigma_c <= 0:
            out.update({"x_mm": None, "sigma_c_mpa": None, "fs_mpa": None,
                        "fs_ok": None, "A_st_mm2": None, "n_t_bars": 0,
                        "d_t_mm": None, "b_t_mm": None, "eps1": None,
                        "eps2": None, "eps_m": None, "w_mm": 0.0,
                        "ok": True, "note": "uncracked (no tension zone)"})
            return out

    fs = alpha_e * sigma_c * (d_t - x) / x
    eps1 = sigma_c * (h - x) / (E_c_eff * x)          # a' = h = D
    # BS 8110-2:1985 Eq 13 AS PRINTED (peer-verified against the code text):
    #   eps2 = b_t (h-x)(a'-x) / (3 Es As (d-x))  - the denominator is the
    # depth to the TENSION STEEL (d - x), NOT (h - x) (which would cancel).
    # With a' = h = D: eps2 = b_t (h-x)^2 / (3 Es A_st (d_t - x)).
    # x >= d_t (steel at or above the NA) -> no tension steel -> uncracked.
    eps2 = 0.0
    if a_st > 0 and (d_t - x) > 1e-9:
        eps2 = _crack_b_t(d_t, R) * (h - x) ** 2 / (3.0 * E_s * a_st * (d_t - x))
    eps_m = eps1 - eps2
    b_t = _crack_b_t(d_t, R)
    w = 3.0 * a_cr * eps_m / (1.0 + 2.0 * (a_cr - c_main) / (h - x)) \
        if eps_m > 0 else 0.0
    w = max(w, 0.0)
    out.update({
        "x_mm": x, "sigma_c_mpa": sigma_c, "fs_mpa": fs,
        "fs_ok": bool(fs <= 0.8 * fy),
        "A_st_mm2": a_st, "n_t_bars": int(round(a_st / A_bar)) if A_bar > 0 else 0,
        "d_t_mm": d_t, "b_t_mm": b_t,
        "eps1": eps1, "eps2": eps2, "eps_m": eps_m,
        "w_mm": w, "ok": bool(w <= crack_limit_mm),
        "note": ("uncracked (x >= d_t)" if (a_st > 0 and (d_t - x) <= 1e-9)
                 else "uncracked (eps_m <= 0)" if eps_m <= 0
                 else "cracked - w computed"),
    })
    return out


def _crack_b_t(d_t, R):
    """Chord width of the circular section at depth d_t (tension steel CG)."""
    half = math.sqrt(max(R * R - (d_t - R) ** 2, 0.0))
    return 2.0 * half



def slenderness_buckling_check(D_m, E_c_mpa, nh_MN_m3, es_gov_kpa, soil_gov,
                               L_exposed_m, L_scour_m, soft_clay_m, L_embed_m,
                               braced, fcu, fy, Ac_mm2, Asc_mm2, N_uls_kN,
                               N_bal_kN, enabled):
    """Slenderness & additional moment of the FREE-STANDING pile portion
    (BS 8110-1:1997 cl. 3.8.1.3, cl. 3.8.1.7, cl. 3.8.3.1 & 3.8.3.7 with
    Table 3.21) - peer-approved item 1-d scope. DISABLED by default; when
    enabled=False this returns None and v3.2.5 behavior is preserved byte-safe.

    Activation (peer scope): only when L_exposed > 0, or scour > 0, or a very
    soft top clay (C_u < 15 kPa) exists. The soft clay TRIGGERS the check but
    does NOT add to the free length (peer-specified l_e = K(L_exposed + L_s)).

    Davisson & Robinson (1965) equivalent fixity depth, computed in the
    GOVERNING LAYER below the free region (ground surface / scour line) - the
    soil that actually resists the lateral buckling movement of the
    free-standing length (peer-corrected: the deep toe layer does NOT fix it -
    soft clay over deep rock must not be treated as fixed near the surface):
      linear-kh soil (sand):        T = (E_p I_p / n_h)^(1/5);  L_s = 1.8 T
      constant-kh soil (clay/rock): Vesic (1961) k_h = 0.65 ((E_s D^4)/(E_p I_p))
                                    ^(1/12) (E_s/D) [kN/m3]; the beam equation
                                    needs k per unit pile length, so
                                    k_1 = k_h * D [kN/m2]; R = (E_p I_p/k_1)^(1/4);
                                    L_s = 1.4 R
      validity: the embedded length below the free region should be >= 4T
      (or 4R); when it is shorter the pile is rigid (Davisson short-pile
      class) and the FULL embedded length is conservatively taken as the
      equivalent fixed depth (peer-flagged interpretation).
    Effective length: l_e = K (L_free + L_s), K = 2.0 free head (cantilever),
    K = 1.2 fixed/braced head (peer range 1.0-1.2).
    Classification (cl. 3.8.1.3): SHORT if l_e/D < 15 (braced) or < 10
    (unbraced), else SLENDER. Hard cap (cl. 3.8.1.7): l_e > 60 D -> FAIL.
    Additional moment (cl. 3.8.3.1 & 3.8.3.7, Table 3.21 source formula):
      beta_a = (l_e/D)^2 / 2000
      N_uz = 0.45 fcu Ac + 0.95 fy Asc            (peer-verified formula)
      K_red = min((N_uz - N)/(N_uz - N_bal), 1.0), N = 1.5 P (ULS)
      a_u = beta_a * K_red * D;  M_add = N * a_u  -> joins the N-M check
      (NOT the service crack check of Phase 1-c).
    """
    if not enabled:
        return None
    E_p_I_p = E_c_mpa * 1000.0 * math.pi * D_m ** 4 / 64.0      # kN.m2 (gross, uncracked)
    E_p_I_p_MN = E_p_I_p / 1000.0                               # MN.m2
    triggered_by = []
    if L_exposed_m > 0:
        triggered_by.append(f"exposed length {L_exposed_m:.2f} m")
    if L_scour_m > 0:
        triggered_by.append(f"scour depth {L_scour_m:.2f} m")
    if soft_clay_m > 0:
        triggered_by.append(f"very soft top clay C_u < 15 kPa ({soft_clay_m:.2f} m)")
    active = len(triggered_by) > 0
    L_free = max(0.0, L_exposed_m) + max(0.0, L_scour_m)
    braced = bool(braced)
    out = {
        "active": active, "triggered_by": triggered_by,
        "L_exposed_m": L_exposed_m, "L_scour_m": L_scour_m, "soft_clay_m": soft_clay_m,
        "L_free_m": L_free, "EI_knm2": E_p_I_p, "K": (1.2 if braced else 2.0),
        "braced": braced, "soil_gov": soil_gov, "es_gov_kpa": es_gov_kpa,
        "nh_MN_m3": nh_MN_m3, "T_m": None, "k_h_knm3": None, "k_1_knm2": None,
        "R_m": None, "L_s_m": None, "L_embed_m": L_embed_m, "validity": None,
        "l_e_m": None, "le_over_D": None, "limit_le_over_D": (15 if braced else 10),
        "category": None, "over_60D": None, "beta_a": None, "N_uz_kn": None,
        "N_bal_kn": N_bal_kN, "N_uls_kn": N_uls_kN, "K_red": None,
        "a_u_mm": None, "M_add_knm": 0.0, "ok": True, "note": "",
    }
    if not active:
        out["note"] = ("check enabled but not triggered - no free-standing length "
                       "and no very soft top clay (C_u < 15 kPa)")
        return out

    # Davisson & Robinson equivalent fixity depth in the governing layer
    if soil_gov == "sand" and nh_MN_m3 > 0:
        T = (E_p_I_p_MN / nh_MN_m3) ** 0.2                      # m (E [MN/m2], nh [MN/m3])
        L_s = (1.8 * T) if L_embed_m >= 4.0 * T else L_embed_m
        out["T_m"] = T
        out["validity"] = ("embedded %.2f m >= 4T = %.2f m - long-pile formula applies"
                           % (L_embed_m, 4.0 * T)) if L_embed_m >= 4.0 * T else \
                          ("embedded %.2f m < 4T = %.2f m - rigid (short) pile: full "
                           "embedded length conservatively taken as L_s" % (L_embed_m, 4.0 * T))
    else:
        T = None
        if es_gov_kpa > 0:
            k_h = 0.65 * ((es_gov_kpa * D_m ** 4) / E_p_I_p) ** (1.0 / 12.0) \
                * (es_gov_kpa / D_m)                            # kN/m3
            k_1 = k_h * D_m                                     # kN/m2 (per unit length)
            R = (E_p_I_p / k_1) ** 0.25                         # m
            L_s = (1.4 * R) if L_embed_m >= 4.0 * R else L_embed_m
            out["k_h_knm3"] = k_h
            out["k_1_knm2"] = k_1
            out["R_m"] = R
            out["validity"] = ("embedded %.2f m >= 4R = %.2f m - long-pile formula applies"
                               % (L_embed_m, 4.0 * R)) if L_embed_m >= 4.0 * R else \
                              ("embedded %.2f m < 4R = %.2f m - rigid (short) pile: full "
                               "embedded length conservatively taken as L_s" % (L_embed_m, 4.0 * R))
        else:
            L_s = L_embed_m
            out["validity"] = "no toe Es available - L_s taken as the full embedded length"
        out["T_m"] = None
    out["L_s_m"] = L_s
    l_e = out["K"] * (L_free + L_s)
    ratio = l_e / D_m if D_m > 0 else 0.0
    out["l_e_m"] = l_e
    out["le_over_D"] = ratio
    over_60 = l_e > 60.0 * D_m
    out["over_60D"] = bool(over_60)
    if over_60:
        # BS 8110-1 cl. 3.8.1.7: columns with l_0 > 60 b are not permitted
        out["category"] = "excessive"
        out["ok"] = False
        out["note"] = (f"l_e = {l_e:.2f} m > 60*D = {60.0 * D_m:.2f} m - "
                       "slenderness beyond the code cap (cl. 3.8.1.7) - NOT PERMITTED")
        return out
    if ratio < out["limit_le_over_D"]:
        out["category"] = "short"
        out["ok"] = True
        out["note"] = (f"l_e/D = {ratio:.2f} < {out['limit_le_over_D']} ({'braced' if braced else 'unbraced'}) "
                       "- SHORT: no additional moment required (cl. 3.8.1.3)")
        return out
    # SLENDER: additional moment (cl. 3.8.3.1 & 3.8.3.7, Table 3.21)
    beta_a = ratio ** 2 / 2000.0
    N_uz = (0.45 * fcu * Ac_mm2 + 0.95 * fy * Asc_mm2) / 1000.0   # kN
    denom = N_uz - N_bal_kN
    if denom > 1e-9:
        K_red = min((N_uz - N_uls_kN) / denom, 1.0)
    else:
        K_red = 1.0
    K_red = max(K_red, 0.0)
    a_u_mm = beta_a * K_red * (D_m * 1000.0)
    M_add = N_uls_kN * a_u_mm / 1000.0                            # kN.m
    out["category"] = "slender"
    out["beta_a"] = beta_a
    out["N_uz_kn"] = N_uz
    out["K_red"] = K_red
    out["a_u_mm"] = a_u_mm
    out["M_add_knm"] = M_add
    out["ok"] = True   # the verdict comes from the N-M check with M + M_add
    out["note"] = (f"SLENDER (l_e/D = {ratio:.2f} >= {out['limit_le_over_D']}): additional moment "
                   f"M_add = {M_add:.1f} kN.m added to the ULS N-M check (cl. 3.8.3.1 & 3.8.3.7)")
    return out
