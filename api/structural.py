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

    v_max_abs = min(0.8 * math.sqrt(fcu), 5.0)
    ok = (v <= v_c + v_s) and (v <= v_max_abs)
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
