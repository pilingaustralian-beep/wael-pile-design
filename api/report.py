# report.py
"""Professional printable calculation report builder (web v3.1).

Pure FORMATTING layer: takes the already-computed results (from the SAME
engine run that feeds the screen - no recalculation happens here, so the
report can never disagree with the on-screen numbers) and assembles an
English, A4-printable calculation report (calculations and code references
only - no external workbook references):

    1. Design data
    2. Soil profile
    3. Geotechnical capacity       (Qs / Qb / Qu / FoS, tension)
    4. Structural design           (stress, Eq 38, moment, reinforcement, links)
    5. Settlement                  (S1 + S2 + S3)
    6. Summary of checks + notes
    (client inserts the drawings section before the notes and renumbers)

Every block is a small dict; the web frontend renders it. HTML strings are
produced here (values are numbers or engine-emitted strings; user text is
escaped through _esc).
"""
import html
import math
from inputs import PileHeadType


def _esc(s):
    return html.escape(str(s), quote=True)


def _f(v, n=2):
    return f"{v:,.{n}f}"


def _pretty(formula):
    """Engine formula note -> display form (unicode math, no ASCII stars)."""
    s = _esc(formula)
    for a, b in (
        (" * ", " × "), ("sigma_v'", "σ′v"), ("alpha", "α"), ("beta_rqd", "β<sub>RQD</sub>"),
        ("quc", "q<sub>uc</sub>"), ("Ks", "K<sub>s</sub>"), ("Cu", "C<sub>u</sub>"),
    ):
        s = s.replace(a, b)
    return s


def build_report(c, payload, study=None):
    """c = computed bundle from index._compute_all(payload); payload = raw input;
    study = optional length_study result (client passes it so the report
    includes the optimization table that the user actually ran)."""
    g, st, lat = c["geo"], c["structural"], c["lateral"]
    pile, loads, options = c["pile"], c["loads"], c["options"]
    dia, fcu, fy = c["dia"], c["fcu"], c["fy"]
    bar_dia, bar_num = c["bar_dia"], c["bar_num"]
    stirrup_dia, stirrup_sp = c["stirrup_dia"], c["stirrup_sp"]
    fyv = c.get("fyv", fy)
    set_ = payload.get("settings", {})
    proj = payload.get("project", {})
    from datetime import date
    today = date.today().strftime("%d %B %Y")

    D_m = dia / 1000.0
    Ab = math.pi * D_m ** 2 / 4.0
    Ac, Asc = st["Ac_mm2"], st["Asc_mm2"]
    P = loads.working_vertical
    T = loads.working_tension
    fos_req = options.fos_geotech
    fos_t_req = fos_req * 1.5
    gwt_depth = abs(pile.gwt_level - pile.ground_level)
    toe_depth = abs(pile.toe_level - pile.ground_level)
    rock_top = next((l.depth_top for l in c["layers_obj"] if l.soil_type.value == "صخر"
                     and l.depth_bottom > abs(pile.cut_off_level - pile.ground_level) + 1e-9), None)
    socket_len = max(toe_depth - rock_top, 0.0) if rock_top is not None else None
    As_socket = math.pi * D_m * socket_len if socket_len else None
    rho_min_ui = c["rho_min_ui"]

    S = []          # sections
    _n = [0]
    def sec(title, blocks):
        _n[0] += 1
        S.append({"num": _n[0], "title": title, "blocks": blocks})

    def p(html_):   return {"t": "p", "html": html_}
    def eq(html_):  return {"t": "eq", "html": html_}
    def note(html_): return {"t": "note", "html": html_}
    def verdict(ok, text): return {"t": "verdict", "pass": bool(ok), "text": text}
    def table(head, rows): return {"t": "table", "head": head, "rows": rows}

    quc_unit = set_.get("quc_unit", "MPa")
    toe_raw = set_.get("quc_toe", 0) or 0
    method_name = {"min_all": "Comparative minimum — all published methods computed, smallest adopted (worst case)",
                   "rosenberg": "Rosenberg & Journeaux", "williams": "Williams & Pells",
                   "adhesion": "Simple Adhesion (α × q<sub>uc</sub>)"}.get(
                      str(set_.get("rock_method", "min_all")).lower(), "Comparative minimum (worst case)")

    # ================================================== 1. design data ====
    b = [table(["Parameter", "Value", "Parameter", "Value"], [
        ["Pile diameter", f"{_f(dia, 0)} mm", "Concrete f<sub>cu</sub>", f"{_f(fcu, 0)} MPa (cube)"],
        ["Pile length", f"{_f(pile.pile_length)} m", "Steel f<sub>y</sub>", f"{_f(fy, 0)} MPa"],
        ["Cut-off level", f"{_f(pile.cut_off_level)} m", "E<sub>c</sub> = 0.2f<sub>cu</sub>+20 (BS 8110)", f"{_f(options.E_concrete/1000, 0)} GPa"],
        ["Ground level", f"{_f(pile.ground_level)} m", "Main bars", f"{bar_num} × Ø{_f(bar_dia, 0)} mm (A<sub>sc</sub> = {_f(Asc, 1)} mm²)"],
        ["Toe level", f"{_f(pile.toe_level)} m", "Links (stirrups)", f"Ø{_f(stirrup_dia, 0)} @ {_f(stirrup_sp, 0)} mm"],
        ["Water table", f"{_f(pile.gwt_level)} m ({_f(gwt_depth)} m b.g.l.)", "Concrete cover", f"{_f(pile.cover, 0)} mm"],
        ["Working vertical load P", f"{_f(P, 1)} kN ({_f(P/9.80665, 1)} t)", "Required geotech FoS (comp.)", f"{_f(fos_req)}"],
        ["Working tension T", f"{_f(T, 1)} kN ({_f(T/9.80665, 1)} t)", "Required FoS (tension)", f"{_f(fos_t_req)}  ({_f(fos_req)} × 1.5)"],
        ["Horizontal load H", f"{_f(loads.horizontal, 1)} kN", "Min. reinf. baseline ρ", f"{_f(rho_min_ui)}% (BS 8110 cl. 3.12.5.3)"],
    ]),
        note(f"Socket analysis mode: {'ON' if c['socket_mode'] else 'OFF'} - skin friction of layers above the first rock is "
             f"{'ignored' if c['socket_mode'] else 'included'} (in socket mode only the rock socket contributes shaft resistance). "
             f"Rock socket friction method: <b>{method_name}</b>. Lateral analysis: simplified Reese–Matlock, "
             f"n<sub>h</sub> = {_f(options.nh, 1)} MN/m³, pile head {'FIXED (restrained by pile cap & tie beams)' if options.head_type == PileHeadType.FIXED else 'FREE'}. "
             f"Toe UCS override: {_f(toe_raw, 2)} {quc_unit}" + ("" if toe_raw > 0 else " (not used - toe layer UCS governs)") +
             f". Uplift upgrades (Phase 1-b): <b>{'ON' if getattr(options, 'uplift_upgrades', False) else 'OFF (v3.2.5 basis)'}</b>."),
    ]
    sec("Design Data", b)

    # ================================================== 2. soil profile ===
    rows = []
    for i, l in enumerate(payload.get("layers", [])):
        r = c["layers_clean"][i]
        ign = c["ignored_flags"][i]
        typ = {"sand": "Sand", "clay": "Clay", "rock": "Rock"}.get(r["type"], r["type"])
        strength = "—" if r["strength"] is None else _f(float(r["strength"]), r["type"] == "rock" and 2 or 1)
        rows.append([_esc(r["name"]), typ, _f(r["top"]), _f(r["bottom"]),
                     _f(r["bottom"] - r["top"]), _f(r["gamma"], 1), strength,
                     _f(r["es"], 0), ("—" if r["rqd"] is None else _f(float(r["rqd"]), 2)),
                     "Ignored (socket)" if ign else "Used"])
    sec("Soil Profile (from ground surface, depths positive downward)", [
        table(["Layer", "Type", "Top (m)", "Bottom (m)", "Thk. (m)", "γ (kN/m³)",
               "φ° / C<sub>u</sub> / q<sub>uc</sub>", "E<sub>s</sub> (kPa)", "RQD", "Shaft friction"], rows),
        note("Strength values are used as reported (worst-case / minimum reported values, adopted for design). "
             "UCS entered in " + quc_unit + " and converted internally (1 MPa = 10.197 kg/cm²)."),
    ])

    # ============================================ 3. geotechnical =========
    b = [
        eq(f"A<sub>b</sub> = π·D²/4 = π × {_f(D_m, 3)}² = <b>{_f(Ab*1e6, 0)} mm²</b> ({_f(Ab, 4)} m²)"),
    ]
    if socket_len is not None:
        b.append(eq(f"Socket length L<sub>s</sub> = {_f(toe_depth)} − {_f(rock_top)} = <b>{_f(socket_len)} m</b>;  "
                    f"A<sub>s</sub> = π·D·L<sub>s</sub> = π × {_f(D_m, 3)} × {_f(socket_len)} = <b>{_f(As_socket*1e6, 0)} mm²</b>"))
    if c["socket_mode"]:
        b.append(note("Overburden shaft friction above the rock is ignored (socket analysis mode): "
                      "Q<sub>s</sub> = A<sub>s</sub>·q<sub>s</sub> uses the rock-socket area only."))
    seg_rows = []
    type_en = {"رمل": "Sand", "طين": "Clay", "صخر": "Rock"}
    for seg in g["Segments"]:
        seg_rows.append([_esc(seg["Layer"]), type_en.get(seg["Type"], _esc(seg["Type"])),
                         seg["L (m)"], seg["Area (m²)"],
                         _pretty(seg["Formula"]), _f(seg["Qs (kN)"], 1)])
    seg_rows.append(["<b>Total</b>", "", "", "", "", f"<b>{_f(g['Qs'], 1)}</b>"])
    b.append(table(["Layer", "Type", "L<sub>s</sub> (m)", "A<sub>s</sub> (m²)", "Design equation", "Q<sub>s</sub> (kN)"], seg_rows))
    b.append(eq(f"<b>Q<sub>s</sub> = Σ Q<sub>s,i</sub> = {_f(g['Qs'], 2)} kN</b>  ({_f(g['Qs']/9.80665, 1)} t)"))

    # v3.2: comparative-minimum mode - show the method comparison
    comp = [seg for seg in g["Segments"] if "Comparative" in seg["Formula"]]
    if comp:
        for seg in comp:
            raw = seg["Formula"]
            body = raw.split("): ", 1)[1] if "): " in raw else raw
            adopted_raw = raw.split("-> min = ", 1)[1].replace(" kPa", "") if "-> min = " in raw else ""
            try:
                adopted_v = float(adopted_raw)
            except ValueError:
                adopted_v = None
            rows = []
            labels = {
                "W&P": "Williams &amp; Pells — α·q<sub>uc</sub>·β (α = chart factor input)",
                "Terzaghi": "Terzaghi adhesion — 0.4·(q<sub>uc</sub>/2)·β",
                "R&amp;J 0.25": "Rosenberg &amp; Journeaux — 0.25·q<sub>uc</sub>·β (a=0.25, b=1.00)",
                "R&J 0.25": "Rosenberg &amp; Journeaux — 0.25·q<sub>uc</sub>·β (a=0.25, b=1.00)",
                "Engine Rosenberg": "Engine Rosenberg form — α·0.5·q<sub>uc</sub>·β (weak) / 0.05·q<sub>uc</sub>·β (hard)",
            }
            for part in body.split("->")[0].split("|"):
                part = part.strip()
                if "=" not in part:
                    continue
                name, val = [x.strip() for x in part.rsplit("=", 1)]
                lbl = next((v for k, v in labels.items() if name.startswith(k)), _esc(name))
                is_min = adopted_v is not None and abs(float(val) - adopted_v) < 0.05
                rows.append([lbl, _esc(val), "← <b>adopted (minimum)</b>" if is_min else ""])
            b.append(table([f"Socket friction comparison — layer '{_esc(seg['Layer'])}' (each candidate × β<sub>RQD</sub>)",
                            "q<sub>s</sub> (kPa)", ""], rows))
        b.append(note("Comparative procedure: ALL published socket-friction methods are computed for each rock layer "
                      "and the <b>minimum</b> value is adopted (worst case). End bearing is independent of this "
                      "comparison (N<sub>cr</sub> from RQD)."))

    b.append(eq(_pretty(c["toe_note"]) + f" = <b>{_f(g['Qb'], 2)} kN</b>"))
    b.append(note("N<sub>cr</sub> is read from the RQD (Rosenberg &amp; Journeaux) table adopted by the engine: "
                  "RQD ≥ 75% → 4.5; 50–75% → 3.0; &lt; 50% → 1.0. For RQD ≥ 75% this is numerically identical to the "
                  "Terzaghi form of the weak-rock end bearing, q<sub>b</sub> = C·N<sub>c</sub> = (q<sub>uc</sub>/2)·9 "
                  "(0.5 × 9 = 4.5). "
                  + (f"The toe uses a separate UCS override of {_f(toe_raw, 2)} {quc_unit} (shaft and toe UCS may differ "
                     f"when the borehole shows stronger material at the toe)."
                     if toe_raw > 0 else "The toe q<sub>uc</sub> is the UCS of the layer containing the pile toe.")))
    b.append(eq(f"<b>Q<sub>u</sub> = Q<sub>s</sub> + Q<sub>b</sub> = {_f(g['Qs'], 2)} + {_f(g['Qb'], 2)} = "
                f"{_f(g['Qu'], 2)} kN</b>  ({_f(g['Qu']/9.80665, 1)} t)"))
    b.append(eq(f"FoS = Q<sub>u</sub> / P = {_f(g['Qu'], 2)} / {_f(P, 1)} = <b>{g['FoS']:.3f}</b>  "
                f"(required ≥ {_f(fos_req)})"))
    b.append(verdict(g["FoS"] >= fos_req,
                     (f"Factor of safety {g['FoS']:.3f} ≥ {_f(fos_req)} - geotechnical capacity ADEQUATE."
                      if g["FoS"] >= fos_req else
                      f"Factor of safety {g['FoS']:.3f} &lt; {_f(fos_req)} required - INCREASE pile length / diameter, "
                      f"or justify a lower FoS per BS 8004:1986 (works with 2.0–3.0; 2.0 is acceptable when justified "
                      f"by preliminary load tests).")))
    b.append(eq(f"Allowable (safe) working load: Q<sub>all</sub> = Q<sub>u</sub> / {_f(fos_req)} = <b>{_f(g['Qall'], 1)} kN</b> "
                f"vs applied P = {_f(P, 1)} kN"))

    # tension
    if g.get("uplift_detail") is not None and T > 0:
        # v3.2.6 peer-review fix 3: governing FoS consistent with Q_all,t
        # (judged against T - 0.9*W'); the soil/rock-only ratio is information.
        b.append(eq(f"Tension (uplift) resistance: Q<sub>u,t</sub> = <b>{_f(g['Qu_tens'], 2)} kN</b>;  "
                    f"FoS<sub>t</sub> (soil/rock only) = {_f(g['Qu_tens'], 2)} / {_f(T, 1)} = {_f(g['FoS_tension_soil'], 2)};  "
                    f"FoS<sub>t,net</sub> = Q<sub>u,t</sub> / (T − 0.9·W′) = {_f(g['Qu_tens'], 2)} / {_f(T - 0.9 * g['uplift_detail']['W_prime'], 1)} = "
                    f"<b>{g['FoS_tension']:.2f}</b> (governs, required ≥ {_f(fos_t_req)})"))
    else:
        b.append(eq(f"Tension (uplift) resistance: Q<sub>u,t</sub> = Q<sub>s</sub> = <b>{_f(g['Qu_tens'], 2)} kN</b>;  "
                    f"FoS<sub>t</sub> = Q<sub>u,t</sub> / T = {_f(g['Qu_tens'], 2)} / {_f(T, 1)} = <b>{g['FoS_tension']:.2f}</b> "
                    f"(required ≥ {_f(fos_t_req)})"))
    b.append(verdict(g["FoS_tension"] >= fos_t_req if T > 0 else True,
                     (f"Tension FoS {g['FoS_tension']:.2f} ≥ {_f(fos_t_req)} - uplift resistance ADEQUATE."
                      if T > 0 and g["FoS_tension"] >= fos_t_req else
                      ("No tension load applied - check not governing." if T <= 0 else
                       f"Tension FoS {g['FoS_tension']:.2f} &lt; {_f(fos_t_req)} - INCREASE socket length."))))

    # v3.2.6 Phase 1-b: uplift upgrades detail (only when the switch is ON)
    ud = g.get("uplift_detail")
    if ud:
        b.append(p("<b>3.1 Uplift upgrades (Phase 1-b, peer-approved):</b>"))
        b.append(eq(f"Tension skin reduction ξ: sand × {_f(ud['xi_sand'])}, clay × {_f(ud['xi_clay'])}, "
                    f"rock socket 1.00 (governed by the breakout cone + K<sub>r</sub>)"))
        b.append(table(["Rock breakout cone (Tomlinson 1994, θ = 30°)", "Value"], [
            ["Socket (rock) height h<sub>rock</sub>", f"{_f(ud['h_rock'])} m"],
            ["Frustum top radius R<sub>top</sub> = D/2 + h·tanθ", f"{_f(ud['R_top'], 3)} m"],
            ["Frustum volume V = π·(R<sub>top</sub>³ − (D/2)³)/(3·tanθ)", f"{_f(ud['V_cone'], 3)} m³"],
            ["less pile concrete inside the socket π·(D/2)²·h = ", f"{_f(ud['V_pile_inside'], 3)} m³"],
            ["<b>Net ground volume in the frustum</b>", f"<b>{_f(ud['V_cone_net'], 3)} m³</b>"],
            ["Ground mass W<sub>cone</sub> = γ′<sub>r</sub>·V<sub>net</sub> (γ′ = γ − 9.81 below GWT)",
             f"{_f(ud['W_cone'], 1)} kN"],
            ["Overburden on the annulus π·(R<sub>top</sub>² − (D/2)²)·σ′<sub>v,eff</sub> above the cone top",
             f"{_f(ud['W_ov'], 1)} kN"],
            [f"Cone surface adhesion τ·A<sub>lat</sub> (τ = {_f(ud['tau_cone'], 1)} kPa; 0 = cracked rock)",
             f"{_f(ud['tau_force'], 1)} kN"],
            ["<b>Q<sub>cone</sub> = W<sub>cone,net</sub> + W<sub>ov</sub> + τ·A<sub>lat</sub></b>",
             f"<b>{_f(ud['Q_cone'], 1)} kN</b>"],
            ["Socket tension skin Q<sub>s,t,rock</sub>", f"{_f(ud['rock_skin_tens'], 1)} kN"],
            ["E<sub>m</sub> (rock mass modulus, thickness-weighted)", f"{_f(ud['E_m_MNm2'], 1)} MN/m²"],
            ["K<sub>r</sub> = (E<sub>c</sub>/E<sub>m</sub>)·(D<sub>s</sub>/L<sub>s</sub>)² (Kulhawy &amp; Carter 1992b)",
             f"{ud['K_r']:.2f} → side-friction resistance ×{_f(ud['kappa'], 2)}"],
            ["<b>Governing rock uplift = min(κ<sub>r</sub>·Q<sub>s,t</sub>, Q<sub>cone</sub>)</b>",
             f"<b>{_f(ud['rock_governing'], 1)} kN</b>"],
        ]))
        b.append(note("Pile concrete is counted once only: the ground masses above exclude the pile volume "
                      "(peer-review fix), which is carried by W′ in the allowable-uplift equation. "
                      "The breakout-cone mechanism applies to a <b>single isolated pile</b>: in closely-spaced groups "
                      "the cones overlap and the uplift resistance must be re-assessed for the group. K<sub>r</sub> ≥ 4 "
                      "keeps the full side friction; a flexible socket (K<sub>r</sub> &lt; 4) reduces the FRICTION "
                      "resistance to 0.7× (Kulhawy &amp; Carter 1992b) - the cone weight is a self-weight mechanism "
                      "and is not stiffness-reduced."))
        b.append(eq(f"Net pile weight W′ = A<sub>b</sub>·({ud['gamma_concrete']:.0f} kN/m³ × {_f(ud['dry_len'])} m dry + "
                    f"({ud['gamma_concrete']:.0f} − 9.81) kN/m³ × {_f(ud['sub_len'])} m submerged) = "
                    f"<b>{_f(ud['W_prime'], 1)} kN</b>"))
        b.append(eq(f"<b>Allowable uplift: Q<sub>all,t</sub> = Q<sub>u,t</sub> / {_f(fos_t_req)} + 0.9·W′ = "
                    f"{_f(g['Qu_tens'], 1)} / {_f(fos_t_req)} + {_f(0.9 * ud['W_prime'], 1)} = "
                    f"<b>{_f(g['Qall_tens'], 1)} kN</b></b> vs applied T = {_f(T, 1)} kN"))
    sec("Geotechnical Capacity (Ultimate)", b)

    # ============================================= 4. structural ==========
    b = [
        eq(f"Working stress: f<sub>w</sub> = P / A<sub>c</sub> = {_f(P, 0)} × 10³ / {_f(Ac, 0)} = "
           f"<b>{st['working_stress_mpa']:.3f} N/mm²</b> ≤ 0.25 f<sub>cu</sub> = 0.25 × {_f(fcu, 0)} = {_f(st['allowable_stress_mpa'], 1)} N/mm²"),
        verdict(st["concrete_stress_ok"], "Concrete working stress within the 0.25·f<sub>cu</sub> working-stress limit "
                "adopted for bored piles (BS 8004:1986 practice)."
                if st["concrete_stress_ok"] else "Concrete working stress EXCEEDS 0.25 fcu - increase diameter or concrete grade."),

        p("<b>4.1 Ultimate axial capacity - BS 8110:1997 Eq. 38</b> (net concrete area):"),
        eq(f"N = 0.4 f<sub>cu</sub>·A<sub>c</sub> + 0.8 f<sub>y</sub>·A<sub>s</sub>   (Eq 38, BS 8110:1997)"),
        eq(f"A<sub>c</sub> = A<sub>gross</sub> − A<sub>s</sub> = {_f(Ac, 1)} − {_f(Asc, 1)} = <b>{_f(Ac - Asc, 1)} mm²</b> (Net Area)"),
        eq(f"N = 0.4 × {_f(fcu, 0)} × {_f(Ac - Asc, 1)} + 0.8 × {_f(fy, 0)} × {_f(Asc, 1)} = "
           f"{_f(0.4*fcu*(Ac-Asc), 0)} + {_f(0.8*fy*Asc, 0)} = <b>{_f(st['N_ult_kn']*1000, 0)} N = {_f(st['N_ult_kn'], 1)} kN</b> "
           f"({_f(st['N_ult_kn']/10000, 2)} t)"),
        eq(f"Safe N = N / 1.5 = <b>{_f(st['N_safe_kn'], 1)} kN</b> vs applied P = {_f(P, 1)} kN "
           f"→ utilization {_f(100*st['utilization_vs_safe'], 1)}%"),
        verdict(st["utilization_vs_safe"] <= 1.0,
                "The pile is structurally safe to carry the applied working load."
                if st["utilization_vs_safe"] <= 1.0 else
                "Applied load EXCEEDS the safe axial capacity - increase section or reinforcement."),
    ]

    # lateral / bending
    H_used = max(loads.horizontal, options.assumed_horizontal_pct * loads.working_vertical)
    if getattr(options, "gulf_lateral", False):
        H_used += loads.working_vertical / 75.0
    Mt = loads.working_vertical * options.out_of_position * options.fos_structural
    b.append(p("<b>4.2 Bending moment - Reese &amp; Matlock lateral analysis</b> (Tomlinson, "
               "\"Pile Design and Construction Practice\", 3rd ed. 1987, pp. 219-223):"))
    b.append(eq(f"T = (E·I / n<sub>h</sub>)<sup>1/5</sup> = ({_f(options.E_concrete/1000, 0)} GPa × {_f(math.pi*D_m**4/64, 6)} m⁴ / "
                f"{_f(options.nh, 1)} MN/m³)<sup>1/5</sup> = <b>{_f(lat.get('T_char') or 0)} m</b>;  Z<sub>max</sub> = L/T = {_f(lat.get('Zmax') or 0)}"))
    b.append(eq(f"Design horizontal load H = max(H, 3%·P)" + (" + P/75 (Gulf practice)" if getattr(options, "gulf_lateral", False) else "")
                + f" = <b>{_f(H_used, 1)} kN</b>;  "
                f"P·e = {_f(P, 0)} × {_f(options.out_of_position*1000, 0)} mm = <b>{_f(Mt/options.fos_structural, 1)} kN·m</b> "
                f"(accidental allowances per BS 8004:1986 piling tolerances - bored piles 1 in 75 from vertical / 75 mm positional)"))
    b.append(note(f"Design envelope (v3.2.4, unified factoring): the accidental out-of-position moment may act in "
                  f"<b>either</b> direction, and BOTH contributions carry the same load factor ({options.fos_structural:.2f}): "
                  f"M<sub>u</sub>(z) = {options.fos_structural:.2f}·(|F<sub>m</sub>|·H·T + P·e). Worst case at the pile head "
                  f"(F<sub>m</sub>(0) = −0.93). Shear coefficients are the published fixed-head values "
                  f"F<sub>s</sub> = A<sub>v</sub> − 0.93·B<sub>v</sub> (Reese &amp; Matlock), consistent with V = dM/dz. "
                  f"Deflection and shear curves remain service-level (elastic SLS quantities)."))
    lat_rows = []
    for row in lat.get("curve", []):
        lat_rows.append([_f(row[0], 2), _f(row[1], 1), _f(row[2], 2), _f(row[3], 1)])
    if lat_rows:
        b.append(table(["Depth x (m)", "M<sub>u</sub> (kN·m)", "Deflection y (mm)", "Shear V (kN)"], lat_rows))
    b.append(eq(f"<b>M<sub>u,max</sub> = {_f(st['Mmax_knm'], 1)} kN·m</b>"))

    # reinforcement
    as_m = abs(st["Mmax_knm"]) * 1e6 / (0.87 * fy * 0.7 * dia) if fy > 0 else 0
    as_n = max(0.0, (1.5 * P * 1000 - 0.4 * fcu * Ac) / (0.8 * fy)) if fy > 0 else 0
    d_cage = 0.7 * dia
    b.append(p("<b>4.3 Reinforcement check</b> (baseline + calculated requirement, Chart-14-type):"))
    b.append(eq(f"Provided: {bar_num} × Ø{_f(bar_dia, 0)} → A<sub>s</sub> = {_f(Asc, 1)} mm² → ρ = A<sub>s</sub>/A<sub>c</sub> × 100 = "
                f"<b>{st['rho_prov_pct']:.3f} %</b>"))
    b.append(eq(f"Baseline minimum: ρ<sub>min</sub> = {_f(rho_min_ui)} % of gross area (BS 8110-1:1997 cl. 3.12.5.3)"))
    b.append(eq(f"From moment: A<sub>s,m</sub> = M<sub>u,max</sub>×10⁶ / (0.87·f<sub>y</sub>·0.7h) = {_f(abs(st['Mmax_knm']), 1)}×10⁶ / "
                f"(0.87 × {_f(fy, 0)} × {_f(d_cage, 0)}) = <b>{_f(as_m, 1)} mm²</b> ({_f(100*as_m/Ac, 3)} %) "
                f"(preliminary 0.7h lever)"))
    b.append(eq(f"From axial: A<sub>s,n</sub> = (1.5·P − 0.4f<sub>cu</sub>·A<sub>c</sub>)/(0.8f<sub>y</sub>) = "
                f"(1.5×{_f(P, 0)} − 0.4×{_f(fcu, 0)}×{_f(Ac, 0)}) / (0.8×{_f(fy, 0)}) = "
                f"<b>{_f(as_n, 1)} mm²</b> " + ("(concrete alone carries 1.5·P)" if as_n <= 0 else "")))
    b.append(eq(f"Required ρ = max({_f(rho_min_ui)}, calculated {_f(100*(as_m+as_n)/Ac, 2)}) = <b>{st['rho_req_pct']:.2f} %</b> "
                f"vs provided {st['rho_prov_pct']:.3f} %"))
    if not st["rho_prelim_ok"] and st["rho_ok"]:
        b.append(note("The lever-based preliminary estimate (0.7h) requires more steel than provided. The GOVERNING "
                      "verification is the rigorous factored N–M interaction check (§4.4): the provided section carries "
                      "the ULS combination (M<sub>u</sub>, 1.5·P) inside the section envelope, and the provided ratio "
                      f"exceeds the {_f(rho_min_ui)} % code minimum - so the design is ADEQUATE by the rigorous check. "
                      "If a project specification mandates the preliminary lever estimate, increase the bars."))
    b.append(verdict(st["rho_ok"], "Longitudinal reinforcement ADEQUATE (code minimum + rigorous N–M verification)."
                     if st["rho_ok"] else "Reinforcement INSUFFICIENT - add bars or increase bar diameter."))
    if T > 0:
        b.append(eq(f"Uplift steel (working-stress method): A<sub>s,req</sub> = 2.0 × T / (0.85·f<sub>y</sub>) = 2 × {_f(T*1000, 0)} / "
                    f"(0.85 × {_f(fy, 0)}) = <b>{_f(st['as_uplift_req_mm2'], 1)} mm²</b> ≤ provided {_f(Asc, 1)} mm²"))
        b.append(verdict(st["uplift_ok"], "Uplift reinforcement ADEQUATE." if st["uplift_ok"] else
                         "Uplift reinforcement INSUFFICIENT."))

    clear_cc = math.pi * (dia - 2 * pile.cover) / max(bar_num, 1)
    clear_sp = clear_cc - bar_dia
    ok_sp = 0 < clear_sp <= 300
    b.append(eq(f"Clear spacing (code limit 300 mm): s<sub>c.c</sub> = π(D−2·cover)/n = π × ({_f(dia, 0)} − {_f(2*pile.cover, 0)}) / {bar_num} = "
                f"{_f(clear_cc, 1)} mm → clear = {_f(clear_sp, 1)} mm ≤ 300 mm (BS 8110 Art. 3.12.11.2.4) "
                + ("<b>OK</b>" if ok_sp else "- <b>EXCEEDS</b>")))
    b.append(eq(f"Anchorage into pile cap (BS 8110 Table 3.27): 50 × Ø = 50 × {_f(bar_dia, 0)} = "
                f"<b>{_f(50*bar_dia, 0)} mm</b>"))
    sp_lim = min(12 * bar_dia, dia, 300)
    b.append(eq(f"Links (transverse reinforcement): Ø{_f(stirrup_dia, 0)} @ {_f(stirrup_sp, 0)} mm ≤ limit min(12Ø, D, 300) = {_f(sp_lim, 0)} mm"))
    b.append(verdict(st["stirrup"]["ok"], "Link spacing within the code limit." if st["stirrup"]["ok"] else
                     "Link spacing EXCEEDS the code limit - tighten links."))
    # v3.2.6 Phase 1-w: the minimum-links requirement now uses the INDEPENDENT
    # link yield f_yv (defaults to f_y - preserves v3.2.5); verdict dynamic.
    asv_req = 0.4 * dia * stirrup_sp / (0.95 * fyv)
    asv_prov = 2 * math.pi * stirrup_dia ** 2 / 4
    _ml = st["shear"]
    b.append(eq(f"Shear reinforcement: A<sub>sv,min</sub> = 0.4·D·s<sub>v</sub>/(0.95·f<sub>yv</sub>) = "
                f"0.4 × {_f(dia, 0)} × {_f(stirrup_sp, 0)} / (0.95 × <b>{_f(fyv, 0)} MPa</b>) = <b>{_f(asv_req, 1)} mm²</b> vs "
                f"2-leg Ø{_f(stirrup_dia, 0)} = {_f(asv_prov, 1)} mm² → <b>{'OK' if _ml['min_links_ok'] else 'FAIL'}</b> (nominal links govern)"
                + ("" if _ml.get("recommendation") is None else f" → {_esc(_ml['recommendation'])}")))

    # v3.2.6 Phase 1-w: EN 1536 minimum clear spacing of the cage
    spc = st.get("spacing_en1536")
    if spc is not None:
        b.append(p("<b>4.3.1 Minimum clear spacing of the cage - EN 1536:2010+A1:2015 cl. 7.5.2.6 / 7.5.2.7</b>"))
        b.append(eq(f"D<sub>ring</sub> = D − 2·cover − 2·Ø<sub>link</sub> − Ø<sub>bar</sub> = {_f(dia, 0)} − {_f(2 * pile.cover, 0)} − "
                    f"{_f(2 * stirrup_dia, 0)} − {_f(bar_dia, 0)} = <b>{_f(spc['D_ring_mm'], 1)} mm</b>;  "
                    f"s<sub>clear</sub> = π·D<sub>ring</sub>/n − Ø<sub>bar</sub> = <b>{_f(spc['s_clear_mm'], 1)} mm</b> vs "
                    f"min = max(100 mm, 4·d<sub>agg</sub>) = <b>{_f(spc['limit_mm'], 0)} mm</b> (d<sub>agg</sub> = {_f(spc['d_agg_mm'], 0)} mm)"))
        b.append(note(_esc(spc["note_80mm"]) + "."))
        b.append(verdict(spc["ok"], "Cage clear spacing ADEQUATE for tremie concreting." if spc["ok"] else
                     "Clear spacing BELOW the EN 1536 minimum - reduce the number of bars or increase the pile diameter."))

    # v3.2.4: activated BS 8110 Table 3.8 shear check + formal N-M ULS check
    sh = st["shear"]
    b.append(p("<b>4.4 Concrete shear - BS 8110-1:1997 Table 3.8</b> (activated formal check, v3.2.4):"))
    b.append(eq(f"V<sub>u</sub> = {options.fos_structural:.2f} × V<sub>max,service</sub> = {options.fos_structural:.2f} × "
                f"{_f(sh['V_service_kn'], 1)} = <b>{_f(sh['V_u_kn'], 1)} kN</b>;  "
                f"v = V<sub>u</sub> / (0.8·A<sub>c</sub>) = {_f(sh['V_u_kn'], 1)}×10³ / {_f(0.8*Ac, 0)} = <b>{sh['v_applied_mpa']:.3f} N/mm²</b>"))
    b.append(eq(f"v<sub>c</sub> = 0.632·(f<sub>cu</sub>/25)<sup>1/3</sup>·(100·A<sub>s,t</sub>/(b<sub>v</sub>·d))<sup>1/3</sup>·(400/d)<sup>1/4</sup> = "
                f"0.632 × {(fcu/25)**(1/3):.3f} × {sh['k_rho']:.3f} × {sh['depth_factor']:.3f} = <b>{sh['vc_mpa']:.3f} N/mm²</b> "
                f"(b<sub>v</sub> = d = 0.8·D; A<sub>s,t</sub> = 0.4·A<sub>s</sub> tension-half bars; k cap 3<sup>1/3</sup>)"))
    b.append(eq(f"Links contribution v<sub>s</sub> = 0.87·f<sub>yv</sub>·A<sub>sv</sub>/(b<sub>v</sub>·s<sub>v</sub>) = {sh['vs_links_mpa']:.3f} N/mm²;  "
                f"v ≤ v<sub>c</sub> + v<sub>s</sub> = <b>{sh['v_allow_mpa']:.3f}</b> and v ≤ v<sub>max</sub> = "
                f"min(0.8√f<sub>cu</sub>, 5) = {_f(sh['v_max_mpa'], 2)} N/mm²"))
    b.append(eq(f"f<sub>yv</sub> = <b>{_f(sh['fyv_mpa'], 0)} MPa</b> ({'= f<sub>y</sub> (default)' if abs(sh['fyv_mpa'] - fy) < 1e-9 else 'independent link steel'});  "
                f"minimum links A<sub>sv,min</sub> = {_f(sh['asv_min_req_mm2'], 1)} mm² vs A<sub>sv</sub> provided = "
                f"{_f(sh['asv_provided_mm2'], 1)} mm² → <b>{'OK' if sh['min_links_ok'] else 'FAIL'}</b>"))
    if sh["ok"]:
        _sh_txt = ("Concrete shear capacity ADEQUATE without relying on links." if sh["v_applied_mpa"] <= sh["vc_mpa"]
                   else "Concrete shear ADEQUATE (with links contribution).")
    elif not sh["min_links_ok"]:
        _sh_txt = ("Minimum links FAIL - A<sub>sv</sub> provided is below the cl. 3.4.7.2 requirement"
                   + (f"; {_esc(sh['recommendation'])}" if sh.get("recommendation") else "") + ".")
    else:
        _sh_txt = "Shear stress EXCEEDS capacity - reduce spacing / increase link diameter or section."
    b.append(verdict(sh["ok"], _sh_txt))

    nm = st["nm_check"]
    b.append(p("<b>4.5 Combined ULS check - N–M interaction envelope</b> (formal check, v3.2.4):"))
    tens_txt = ""
    if nm["tension_applicable"]:
        tens_txt = (f";  Tension case: (M<sub>u,t</sub> = {_f(nm['Mu_tens_knm'], 1)}, −1.5·T = {_f(nm['N_tens_kn'], 0)} kN) "
                    f"vs capacity M = {_f(nm['M_cap_tens_knm'], 1) if nm['M_cap_tens_knm'] is not None else '—'} kN·m")
    b.append(eq(f"Compression case: (M<sub>u</sub> = {_f(nm['Mu_comp_knm'], 1)} kN·m, 1.5·P = {_f(nm['N_comp_kn'], 0)} kN) "
                f"vs envelope capacity M = {_f(nm['M_cap_comp_knm'], 1) if nm['M_cap_comp_knm'] is not None else '—'} kN·m "
                f"and 1.5·P ≤ Eq 38 N = {_f(st['N_ult_kn'], 1)} kN{tens_txt}"))
    b.append(note("Point (M<sub>u</sub>, 1.5·P) must lie inside the rigorous section envelope (0.45·f<sub>cu</sub> rectangular "
                  "block + bilinear steel, exact circular-segment geometry). This protects heavily-axially-loaded piles "
                  "above the balanced point that the separate axial and moment checks cannot reveal. The tension case is "
                  "checked when a real horizontal load H is entered together with uplift (the accidental 3%·P and "
                  "P·e allowances belong to the bearing case), or - with the Phase 1-b uplift upgrades active - "
                  "when the pile is uplift-only (P = 0): the tension eccentricity M = 1.5·T·e then acts on the section."))
    b.append(verdict(nm["ok"], "Combined ULS (M, N) verified inside the section envelope."
                     if nm["ok"] else "ULS combination (M, 1.5·P) EXCEEDS the section envelope - increase section or reinforcement."))

    # v3.2.6 Phase 1-c: crack width - BS 8110-2:1985 cl. 3.8.3 (SLS)
    cr = st["crack"]
    b.append(p("<b>4.6 Crack width - BS 8110-2:1985 cl. 3.8.3, Eq. 12 &amp; 13</b> (serviceability, SLS loads only):"))
    if cr["tension_dominant"]:
        b.append(note("<b>Not assessed - BS 8110-2:1985 cl. 3.8.3 warning:</b> " + _esc(cr["warning"])))
    else:
        b.append(eq(f"SLS actions: M<sub>service</sub> = M<sub>u</sub>/1.5 = {_f(cr['M_service_knm'], 1)} kN·m "
                    f"(the factored M<sub>u</sub> is NEVER entered in the crack equations);  "
                    f"P<sub>service</sub> = {_f(cr['N_service_kn'], 0)} kN;  "
                    f"α<sub>e</sub> = E<sub>s</sub>/E<sub>c,eff</sub> = 200000/{_f(cr['Ec_eff_mpa'], 0)} = <b>{cr['alpha_e']:.2f}</b> "
                    f"(long-term creep: E<sub>c,eff</sub> = 0.5 × E<sub>c,short</sub> = 0.5 × (0.2f<sub>cu</sub>+20) GPa; "
                    f"BS 8110-2 long-term guidance ≈ 15)"))
        # Phase 2 T3 crash-safety: two "uncracked" flavors exist in
        # structural.crack_width_check - (a) cracked NA found but eps_m <= 0,
        # (b) NO cracked-section equilibrium at all (x_mm = None, w = 0).
        # Branch (b) previously crashed this f-string on {cr['x_mm']:.1f}.
        if cr.get("x_mm") is None:
            b.append(note(f"<b>Uncracked at SLS</b> - no cracked-section equilibrium exists for "
                          f"M<sub>service</sub> = {_f(cr['M_service_knm'], 1)} kN·m with P = "
                          f"{_f(cr['N_service_kn'], 0)} kN: the concrete alone resists the "
                          f"service actions and the crack width is taken as <b>w = 0</b>."))
        else:
            b.append(eq(f"Cracked elastic NA (circular-segment equilibrium, compression steel ignored): x = <b>{cr['x_mm']:.1f} mm</b>;  "
                        f"σ<sub>c</sub> = {_f(cr['sigma_c_mpa'], 2)} N/mm²;  "
                        f"f<sub>s</sub> = α<sub>e</sub>·σ<sub>c</sub>·(d<sub>t</sub>−x)/x = <b>{cr['fs_mpa']:.1f} N/mm²</b> "
                        + (f"≤ 0.8·f<sub>y</sub> = {_f(0.8*fy, 0)} N/mm² ✓"
                           if cr["fs_ok"] else f"&gt; 0.8·f<sub>y</sub> = {_f(0.8*fy, 0)} N/mm² - section not elastic, VERIFY")))
            b.append(eq(f"s<sub>cc</sub> = 2·r<sub>ring</sub>·sin(π/n) = {_f(cr['s_cc_mm'], 1)} mm "
                        f"(chord between adjacent bars; r<sub>ring</sub> = D/2 − c<sub>main</sub> − Ø/2 = {_f(cr['r_ring_mm'], 0)} mm);  "
                        f"c<sub>main</sub> = cover + link = {_f(cr['c_main_mm'], 0)} mm (one cover definition: cover to the "
                        f"surface of the main bars, used in a<sub>cr</sub> and in Eq 12);  "
                        f"a<sub>cr</sub> = √((s<sub>cc</sub>/2)² + (c<sub>main</sub>+Ø/2)²) − Ø/2 = <b>{cr['a_cr_mm']:.1f} mm</b>;  "
                        f"A<sub>s,t</sub> = tension bars below NA only (n = {cr['n_t_bars']}) = {_f(cr['A_st_mm2'], 0)} mm²;  "
                        f"b<sub>t</sub> = chord at steel CG = {_f(cr['b_t_mm'], 1)} mm"))
            b.append(eq(f"ε<sub>m</sub> = ε<sub>1</sub> − ε<sub>2</sub> = {cr['eps1']:.2e} − {cr['eps2']:.2e} = <b>{cr['eps_m']:.2e}</b>  "
                        f"(ε<sub>1</sub> = σ<sub>c</sub>·(a′−x)/(E<sub>c,eff</sub>·x) at a′ = h = D = {_f(dia, 0)} mm (extreme tension face);  "
                        f"ε<sub>2</sub> = b<sub>t</sub>(h−x)(a′−x)/(3E<sub>s</sub>A<sub>s,t</sub>(d<sub>t</sub>−x)) as printed in Eq 13 "
                        f"(denominator to the tension steel, not (h−x)); ε<sub>m</sub> ≤ 0 or x ≥ d<sub>t</sub> → w = 0)"))
            b.append(eq(f"<b>w = 3·a<sub>cr</sub>·ε<sub>m</sub> / (1 + 2·(a<sub>cr</sub> − c<sub>main</sub>)/(h−x)) = "
                        f"{cr['w_mm']:.3f} mm</b> vs adopted limit {_f(cr['limit_mm'], 2)} mm"
                        + (" (uncracked)" if cr.get("note", "").startswith("uncracked") else "")))
        b.append(note("Eq. 13 was derived for a rectangular tension zone of width b<sub>t</sub>; for the circular "
                      "section b<sub>t</sub> is taken as the chord at the tension steel centroid (peer-specified)."))
        b.append(verdict(bool(cr["ok"]),
                         "Section uncracked at SLS (ε<sub>m</sub> ≤ 0) - crack width w = 0."
                         if cr["ok"] and cr.get("note", "").startswith("uncracked") else
                         "Calculated surface crack width within the adopted limit."
                         if cr["ok"] else
                         "Calculated crack width EXCEEDS the adopted limit - increase reinforcement / section, "
                         "or review the limit for the exposure condition."))

    # v3.2.6 Phase 1-d: slenderness & buckling of the free-standing portion
    sl = st.get("slender")
    if sl is not None:
        b.append(p("<b>4.7 Slenderness &amp; buckling of the free-standing pile - BS 8110-1:1997 "
                   "cl. 3.8.1.3 / 3.8.1.7 / 3.8.3.1 &amp; 3.8.3.7 (Table 3.21)</b>"))
        if not sl["active"]:
            b.append(note("Check enabled but <b>not triggered</b> - " + _esc(sl["note"]) + "."))
        else:
            b.append(eq(f"Triggered by: {'; '.join(_esc(t) for t in sl['triggered_by'])}.  "
                        f"L<sub>free</sub> = exposed + scour = {_f(sl['L_free_m'], 2)} m;  "
                        f"L<sub>embed</sub> = {_f(sl['L_embed_m'], 2)} m;  "
                        f"E<sub>p</sub>I<sub>p</sub> (gross) = {_f(sl['EI_knm2'] / 1000.0, 1)} MN·m²;  "
                        f"governing layer below the ground/scour line: {_esc(sl['soil_gov'])} (E<sub>s</sub> = {_f(sl['es_gov_kpa'], 0)} kPa)"))
            if sl["soil_gov"] == "sand":
                b.append(eq(f"Davisson &amp; Robinson (1965), linear n<sub>h</sub> = {_f(sl['nh_MN_m3'], 2)} MN/m³:  "
                            f"T = (E<sub>p</sub>I<sub>p</sub>/n<sub>h</sub>)^(1/5) = {_f(sl['T_m'], 3)} m → "
                            f"L<sub>s</sub> = 1.8·T = {_f(sl['L_s_m'], 3)} m  ({_esc(sl['validity'])})"))
            else:
                b.append(eq(f"Davisson &amp; Robinson (1965), constant k<sub>h</sub> - Vesic (1961): "
                            f"k<sub>h</sub> = 0.65·(E<sub>s</sub>·D⁴/E<sub>p</sub>I<sub>p</sub>)^(1/12)·(E<sub>s</sub>/D) = "
                            f"{_f(sl['k_h_knm3'], 0)} kN/m³;  k<sub>1</sub> = k<sub>h</sub>·D = {_f(sl['k_1_knm2'], 0)} kN/m²;  "
                            f"R = (E<sub>p</sub>I<sub>p</sub>/k<sub>1</sub>)^(1/4) = {_f(sl['R_m'], 3)} m → "
                            f"L<sub>s</sub> = 1.4·R = {_f(sl['L_s_m'], 3)} m  ({_esc(sl['validity'])})"))
            b.append(eq(f"l<sub>e</sub> = K·(L<sub>free</sub> + L<sub>s</sub>) = {_f(sl['K'], 1)} × ({_f(sl['L_free_m'], 2)} + {_f(sl['L_s_m'], 3)}) = "
                        f"<b>{_f(sl['l_e_m'], 2)} m</b>  (K = 2.0 free head / 1.2 braced);  "
                        f"l<sub>e</sub>/D = <b>{sl['le_over_D']:.2f}</b> vs {_f(sl['limit_le_over_D'], 0)} "
                        f"({'braced' if sl['braced'] else 'unbraced'});  cap 60·D = {_f(60.0 * dia / 1000.0, 1)} m"))
            if sl["over_60D"]:
                b.append(verdict(False, _esc(sl["note"])))
            elif sl["category"] == "short":
                b.append(verdict(True, _esc(sl["note"])))
            else:
                b.append(eq(f"β<sub>a</sub> = (l<sub>e</sub>/D)²/2000 = {sl['beta_a']:.4f} (Table 3.21 source formula: "
                            f"12→0.072, 15→0.113, 20→0.20, 30→0.45);  "
                            f"N<sub>uz</sub> = 0.45·f<sub>cu</sub>·A<sub>c</sub> + 0.95·f<sub>y</sub>·A<sub>sc</sub> = {_f(sl['N_uz_kn'], 0)} kN;  "
                            f"N<sub>bal</sub> = {_f(sl['N_bal_kn'], 0)} kN (balance point of the §4.5 N–M envelope);  "
                            f"N = 1.5·P = {_f(sl['N_uls_kn'], 0)} kN → K<sub>red</sub> = min((N<sub>uz</sub>−N)/(N<sub>uz</sub>−N<sub>bal</sub>), 1) = "
                            f"{sl['K_red']:.3f}"))
                b.append(eq(f"a<sub>u</sub> = β<sub>a</sub>·K<sub>red</sub>·D = {_f(sl['a_u_mm'], 1)} mm → "
                            f"<b>M<sub>add</sub> = N·a<sub>u</sub> = {_f(sl['M_add_knm'], 1)} kN·m</b>, added to the ULS compression case: "
                            f"M<sub>u</sub> = {_f(st['Mmax_knm'], 1)} + {_f(sl['M_add_knm'], 1)} = {_f(st.get('M_design_knm'), 1)} kN·m checked in §4.5. "
                            f"M<sub>add</sub> does NOT enter the service crack check (§4.6)."))
                b.append(verdict(True, _esc(sl["note"]) + " - see the §4.5 verdict with the amplified moment."))

    # v3.2.6 Phase 1-e: downdrag / negative skin friction (Fellenius)
    dn = st.get("downdrag")
    if dn is not None:
        b.append(p("<b>4.8 Negative skin friction / downdrag - Fellenius method</b>"))
        if not dn["active"]:
            b.append(note("Downdrag enabled but <b>no compressible layer is designated</b> - " + _esc(dn["note"]) + "."))
        else:
            for e in dn["layers"]:
                if dn["method"] == "beta":
                    b.append(eq(f"{_esc(e['name'])} ({_esc(e['type'])}) {_f(e['z_top_m'], 2)}–{_f(e['z_bot_m'], 2)} m:  "
                                f"f<sub>n</sub> = β·σ′<sub>v</sub>(mid) = {_f(e['beta'], 2)} × {_f(e['sigma_mid_kpa'], 1)} kPa = "
                                f"<b>{_f(e['f_n_kpa'], 2)} kPa</b> → Q<sub>dnd</sub> = f<sub>n</sub>·π·D·Δz = "
                                f"{_f(e['f_n_kpa'], 2)}×{_f(dn['perimeter_m'], 3)}×{_f(e['thickness_m'], 2)} = "
                                f"<b>{_f(e['Q_dnd_kn'], 1)} kN</b>"))
                else:
                    b.append(eq(f"{_esc(e['name'])} ({_esc(e['type'])}) {_f(e['z_top_m'], 2)}–{_f(e['z_bot_m'], 2)} m:  "
                                f"f<sub>n</sub> = f<sub>s</sub> (engine) = <b>{_f(e['f_n_kpa'], 2)} kPa</b> → Q<sub>dnd</sub> = "
                                f"f<sub>n</sub>·π·D·Δz = {_f(e['f_n_kpa'], 2)}×{_f(dn['perimeter_m'], 3)}×{_f(e['thickness_m'], 2)} = "
                                f"<b>{_f(e['Q_dnd_kn'], 1)} kN</b>"))
            b.append(eq(f"Neutral plane (conservative Phase-1 rule) = bottom of the deepest compressible layer = "
                        f"<b>{_f(dn['NP_depth_m'], 2)} m</b>;  <b>Q<sub>drag</sub> = Σ Q<sub>dnd</sub> = {_f(dn['Q_drag_kn'], 1)} kN</b> "
                        f"(perimeter π·D = {_f(dn['perimeter_m'], 3)} m)"))
            if any(e["type"] == "rock" for e in dn["layers"]):
                b.append(note("A <b>sound rock</b> layer is marked compressible: rock is not normally subject to "
                              "downdrag - β = 0.30 is applied as the SILT-EQUIVALENT default (peer note); "
                              "override per layer via <code>beta_dnd</code> if needed."))
            b.append(eq(f"Applied ONLY to the structural side:  §4.1 working stress uses N = P + Q<sub>drag</sub> = "
                        f"{_f(P + dn['Q_drag_kn'], 0)} kN (σ<sub>c</sub> = {st['working_stress_mpa']:.2f} MPa vs "
                        f"{_f(st['allowable_stress_mpa'], 1)} MPa allowable);  §4.5 N–M uses N = 1.5·(P + Q<sub>drag</sub>) = "
                        f"{_f(1.5 * (P + dn['Q_drag_kn']), 0)} kN;  §5 settlement runs with P + Q<sub>drag</sub> "
                        f"(all three settlement terms are linear in the service axial load)."))
            b.append(note("<b>The critical rule (peer-specified):</b> the dragload is <b>NOT deducted</b> from the "
                          "geotechnical Q<sub>u</sub> - the FoS in §3 is unchanged - and it does <b>NOT</b> enter the "
                          "service crack check (§4.6)." + ((" " + _esc(dn["note"])) if dn.get("note") else "")))
            b.append(verdict(True, f"Dragload Q<sub>drag</sub> = {_f(dn['Q_drag_kn'], 1)} kN acts at the neutral plane; "
                             "the structural checks above already include it."))
    # Phase 3 (3-e): pile group subsections 4.9 / 4.10 / 4.11 - appended ONLY
    # when payload.group.enabled is true (c["group"] exists from the engine
    # run).  Without the group key NOTHING is appended and the report is
    # byte-identical to the pre-3-e output (baseline SHA parity gates).
    grp = c.get("group")
    if grp is not None:
        cap = grp.get("capacity") or {}
        grp_set = grp.get("settlement") or {}
        grp_lat = grp.get("lateral") or {}
        eta = cap.get("eta") or {}
        blk = cap.get("block") or {}
        P_group = grp.get("P_group_kN", 0.0)
        Q_group = cap.get("Q_group_kN")
        fos_group = (Q_group / P_group) if (Q_group is not None and P_group > 0) else None
        GOV_EN = {"single_sum": "sum of the single-pile capacities (s ≥ 3D, no reduction applies)",
                  "cl_sand": "Converse–Labarre sand reduction",
                  "block": "layered block failure"}
        b.append(p("<b>4.9 Pile group capacity, efficiency &amp; block failure (Phase 3, peer-approved)</b>"))
        b.append(eq(f"Rigid cap ({grp.get('distribution_mode')} mode): P<sub>i</sub> = P/n + "
                    f"(P·e<sub>x</sub>)·x<sub>i</sub>/Σx² + (P·e<sub>y</sub>)·y<sub>i</sub>/Σy²,  "
                    f"V<sub>i</sub> = H/n;  n = {grp.get('n_piles')} piles, "
                    f"P<sub>group</sub> = {_f(P_group, 1)} kN, e<sub>x</sub> = {_f(grp.get('ex_m', 0), 2)} m, "
                    f"e<sub>y</sub> = {_f(grp.get('ey_m', 0), 2)} m;  "
                    f"T<sub>crit</sub> = max(max(0, −min P<sub>i</sub>), T/n) = {_f(grp.get('T_crit_kN', 0), 1)} kN "
                    "(separate uplift envelope, peer-reviewed - never summed with P)"))
        eqd = grp.get("equilibrium") or {}
        b.append(eq(f"Equilibrium identities (exact on centered coordinates): Σ P<sub>i</sub> = "
                    f"{_f(eqd.get('sum_P_kN', 0), 1)} kN = P;  Σ P<sub>i</sub>·x<sub>i</sub> = "
                    f"{_f(eqd.get('sum_Px_kNm', 0), 1)} kN·m = M<sub>y</sub>;  Σ P<sub>i</sub>·y<sub>i</sub> = "
                    f"{_f(eqd.get('sum_Py_kNm', 0), 1)} kN·m = M<sub>x</sub>"))
        _pile_rows = []
        for _pi in grp.get("piles") or []:
            _flag = {"max": "MAX P", "tension": "UPLIFT", "max+tension": "MAX P + UPLIFT"}.get(
                _pi.get("flag"), "")
            _pile_rows.append([str((_pi.get("i", 0)) + 1), _f(_pi.get("x_m", 0), 2), _f(_pi.get("y_m", 0), 2),
                               _f(_pi.get("P_i_kN", 0), 1), _f(_pi.get("V_i_kN", 0), 1),
                               _esc(_pi.get("row_class") or "—"),
                               _f(_pi["pm_lateral"], 2) if _pi.get("pm_lateral") is not None else "—",
                               _flag])
        b.append(table(["Pile #", "x (m)", "y (m)", "P<sub>i</sub> (kN)", "V<sub>i</sub> (kN)",
                        "Row class (3-d)", "p<sub>m</sub>", "Flag"], _pile_rows))
        b.append(note(f"The geotech/structural results of sections 3–4 are the FULL single-pile analysis of the "
                      f"CRITICAL pile (max P<sub>i</sub> = {_f(grp.get('P_max_kN', 0), 1)} kN, "
                      f"P<sub>i</sub> # {(grp.get('i_max', 0)) + 1}) with the per-pile share "
                      f"V<sub>i</sub> = H/n."))
        b.append(eq(f"Efficiency: η = <b>{_f(eta.get('value', 1.0), 4)}</b> "
                    f"(basis: {_esc(eta.get('basis', '—'))}, scope: {_esc(eta.get('scope') or 'n/a')})"))
        if eta.get("note"):
            b.append(note(_esc(eta["note"])))
        _cand = cap.get("candidates_kN") or {}
        if _cand:
            b.append(table(["Group capacity candidate", "Q (kN)", "Governing?"], [
                ["Sum of single-pile capacities Σ Q<sub>u,i</sub>", _f(_cand.get("single_sum", 0), 1),
                 "← <b>governing (minimum)</b>" if cap.get("governing") == "single_sum" else ""],
                ["Converse–Labarre sand-reduced group", _f(_cand.get("cl_sand", 0), 1),
                 "← <b>governing (minimum)</b>" if cap.get("governing") == "cl_sand" else ""],
                ["Layered block failure", _f(_cand.get("block", 0), 1),
                 "← <b>governing (minimum)</b>" if cap.get("governing") == "block" else ""],
            ]))
        if blk:
            b.append(eq(f"Block geometry: B<sub>B</sub> × L<sub>B</sub> = {_f(blk.get('B_B_m', 0), 2)} × "
                        f"{_f(blk.get('L_B_m', 0), 2)} m, perimeter O<sub>B</sub> = {_f(blk.get('O_B_m', 0), 2)} m, "
                        f"A<sub>B</sub> = {_f(blk.get('A_B_m2', 0), 2)} m², base depth D<sub>B</sub> = "
                        f"{_f(blk.get('D_B_m', 0), 2)} m ({_esc(blk.get('base_type') or '—')} layer "
                        f"'{_esc(blk.get('base_layer') or '—')}');  "
                        f"Skempton N<sub>c</sub> = {_f(blk['N_c'], 3)}" if blk.get("N_c") is not None else
                        f"Block geometry: B<sub>B</sub> × L<sub>B</sub> = {_f(blk.get('B_B_m', 0), 2)} × "
                        f"{_f(blk.get('L_B_m', 0), 2)} m, O<sub>B</sub> = {_f(blk.get('O_B_m', 0), 2)} m, "
                        f"A<sub>B</sub> = {_f(blk.get('A_B_m2', 0), 2)} m²"))
            b.append(eq(f"<b>Q<sub>blk</sub> = Σ f<sub>s,i</sub>·O<sub>B</sub>·Δz + q<sub>b,base</sub>·A<sub>B</sub> = "
                        f"{_f(blk.get('Qs_block_kN', 0), 1)} + {_f(blk.get('Qb_block_kN', 0), 1)} = "
                        f"{_f(blk.get('Qs_block_kN', 0) + blk.get('Qb_block_kN', 0), 1)} kN</b> "
                        f"(q<sub>b,base</sub> = {_f(blk.get('q_b_base_kPa', 0), 1)} kPa on the block area)"))
        if Q_group is not None:
            b.append(eq(f"<b>Q<sub>group</sub> = min(candidates) = {_f(Q_group, 1)} kN "
                        f"({GOV_EN.get(cap.get('governing'), cap.get('governing'))})</b>"))
            if fos_group is not None:
                b.append(eq(f"Group FoS = Q<sub>group</sub> / P<sub>group</sub> = {_f(Q_group, 1)} / "
                            f"{_f(P_group, 1)} = <b>{fos_group:.3f}</b> (required ≥ {_f(fos_req)})"))
                b.append(verdict(fos_group >= fos_req,
                                 (f"Group geotechnical FoS {fos_group:.3f} ≥ {_f(fos_req)} - group capacity ADEQUATE."
                                  if fos_group >= fos_req else
                                  f"Group geotechnical FoS {fos_group:.3f} &lt; {_f(fos_req)} required - INCREASE the "
                                  "number/spacing/length of the piles.")))

        b.append(p("<b>4.10 Group settlement - equivalent raft on the SERVICE P<sub>group</sub> (Phase 3, peer-approved)</b>"))
        b.append(eq(f"Equivalent raft at z<sub>raft</sub> = {_f(grp_set.get('z_raft_m', 0), 2)} m "
                    f"({_esc(grp_set.get('z_raft_basis') or '')});  spread rule: "
                    f"{_esc(grp_set.get('spread') or '—')};  "
                    f"B<sub>raft</sub> × L<sub>raft</sub> = {_f(grp_set.get('B_raft_m', 0), 2)} × "
                    f"{_f(grp_set.get('L_raft_m', 0), 2)} m (A = {_f(grp_set.get('A_raft_m2', 0), 2)} m²)"))
        b.append(eq(f"Stress increment below the raft: Δσ(z) = P<sub>group</sub> / [(B<sub>raft</sub>+z)·(L<sub>raft</sub>+z)] "
                    f"= {_f(P_group, 1)} / ({_f(grp_set.get('B_raft_m', 0), 2)}+z)·({_f(grp_set.get('L_raft_m', 0), 2)}+z);  "
                    f"Δσ(z<sub>raft</sub>) = {_f(grp_set.get('dsigma_raft_kPa', 0), 2)} kPa;  "
                    f"integration stops at Δσ ≤ 0.10·σ′<sub>v</sub>, at an incompressible rock top (no usable "
                    f"e<sub>s</sub>) or at the profile end"))
        _stp = grp_set.get("stop") or {}
        b.append(eq(f"Slices integrated: {grp_set.get('n_slices', 0)} (Δz ≤ {_f(grp_set.get('dz_max_m', 1), 1)} m);  "
                    f"stop: {_esc(_stp.get('reason', '—'))} at z = {_f(_stp.get('z_stop_m', 0), 2)} m"))
        b.append(eq(f"<b>S<sub>group</sub> = Σ slices = {_f(grp_set.get('S_group_mm', 0), 2)} mm</b> "
                    f"(P<sub>group</sub> is the SERVICE load - never Q<sub>group</sub>)"))
        _skip_clay = grp_set.get("clay_layers_skipped") or []
        if _skip_clay:
            b.append(note("<b>UNDERESTIMATE warning:</b> clay layer(s) " + _esc(", ".join(_skip_clay)) +
                          " carry no mv and no C<sub>c</sub>/e<sub>0</sub> in the payload - their consolidation "
                          "settlement was SKIPPED (no invented defaults). Enter mv (1/kPa) or C<sub>c</sub>+e<sub>0</sub> "
                          "per layer for a complete integration."))
        if _stp.get("reason") == "profile_end":
            b.append(note("The layer profile ends before the stress increment decayed to 10% of σ′<sub>v</sub>: "
                          "the reported S<sub>group</sub> is a LOWER BOUND - extend the layer profile for a "
                          "complete integration."))
        b.append(note("C<sub>c</sub>/e<sub>0</sub> path assumes a normally-consolidated (NC) clay; for "
                      "over-consolidated clays enter mv instead. Sand/granular slices use the layer E<sub>s</sub> "
                      "elastically."))

        b.append(p("<b>4.11 Group lateral response - AASHTO p-multipliers on the FULL p–y curve (Phase 3, peer-approved)</b>"))
        b.append(eq(f"Per-pile lateral share H<sub>i</sub> = H/n = {_f(grp.get('H_group_kN', 0), 1)} / "
                    f"{grp.get('n_piles')} = {_f(grp_lat.get('H_i_kN', 0), 2)} kN (NET share);  "
                    f"the accidental out-of-plumb (e = 75 mm) and the 3%·P / P/75 lateral checks stay in the "
                    "3-a critical-pile run"))
        _pmt = grp_lat.get("pm_table")
        if _pmt:
            b.append(eq(f"AASHTO p-multipliers at s<sub>min</sub>/D = "
                        f"{_f(grp_lat.get('s_over_D') or 0, 2)}: row 1 = {_f(_pmt.get('row1', 1), 2)}, "
                        f"row 2 = {_f(_pmt.get('row2', 1), 2)}, rows 3+ = {_f(_pmt.get('row3plus', 1), 2)} "
                        f"({_esc(_pmt.get('regime', ''))})"))
        if grp_lat.get("mode") == "unreduced":
            b.append(note(f"lateral_method = '{_esc(grp_lat.get('lateral_method', ''))}': the p-multipliers apply to "
                          "py_nonlinear ONLY - this mode is NOT reduced by p<sub>m</sub>; the reported envelope is "
                          "the critical-pile result, unreduced. The row classes and p<sub>m</sub> values are "
                          "reported for information."))
        else:
            b.append(note("p<sub>group</sub>(y) = p<sub>m</sub> · p<sub>single</sub>(y) on the FULL p–y curve "
                          "(secant stiffness k<sub>sec</sub> scales by the same p<sub>m</sub>: initial slope "
                          "k·z and p<sub>u</sub> reduce together); ROCK nodes are never reduced."))
        _cls_rows = []
        for _cl in grp_lat.get("classes") or []:
            _cls_rows.append([_f(_cl.get("pm", 1.0), 2), _esc(", ".join(_cl.get("classes") or [])),
                              _f(_cl.get("y0_mm"), 2) if _cl.get("y0_mm") is not None else "—",
                              _f(_cl.get("Mmax_kNm"), 1) if _cl.get("Mmax_kNm") is not None else "—",
                              ("PASS" if _cl.get("converged") else "FAIL") if _cl.get("solved") else "—",
                              _esc(", ".join(str(_k + 1) for _k in (_cl.get("piles") or [])))])
        if _cls_rows:
            b.append(table(["p<sub>m</sub>", "Row class(es)", "y<sub>0</sub> (mm)", "M<sub>max</sub> (kN·m)",
                            "Converged", "Pile #"], _cls_rows))
        b.append(eq(f"Envelope: y<sub>0,env</sub> = {_f(grp_lat.get('y0_env_mm'), 2)} mm, "
                    f"M<sub>max,env</sub> = {_f(grp_lat.get('Mmax_env_kNm'), 1)} kN·m"
                    + (f" (governing p<sub>m</sub> = {_f(grp_lat.get('governing_pm'), 2)}, class "
                       f"'{_esc(grp_lat.get('governing_class') or '—')}')" if grp_lat.get("governing_pm") is not None else "")
                    + f";  converged = {'YES' if grp_lat.get('converged') else 'NO - results indicative only'}"))
        _rev = grp_lat.get("reversal") or {}
        if _rev.get("note"):
            b.append(note(_esc(_rev["note"])))
        for _w in (grp_lat.get("warnings") or []):
            b.append(note("<b>Warning:</b> " + _esc(_w)))
        b.append(note("Pile-cap structural design (cap bending/shear/punching) is DEFERRED to the later "
                      "cap-3b task - this report covers the geotechnical group behavior and the per-pile "
                      "structural checks only."))
    sec("Structural Design", b)

    # ============================================= 5. settlement ==========
    qb_s = g["Qb_service"] / g["Ab_m2"] if g["Ab_m2"] > 0 else 0
    tau_s = g["Qs_service"] / (math.pi * g["D_m"] * g["L_fric"]) if g["L_fric"] > 0 else 0
    i_ws = 2.0 + 0.35 * math.sqrt(g["L_fric"] / g["D_m"]) if g["L_fric"] > 0 and g["D_m"] > 0 else 2.0
    nu2 = 0.9375  # (1 - 0.25²), soil Poisson ratio 0.25
    b = [
        p("Elastic estimate; load split between tip and shaft follows the computed capacity ratio "
          "(Vesic-type distribution):"),
        eq(f"Q<sub>wp</sub> = P × (Q<sub>b</sub>/Q<sub>u</sub>) = {_f(P, 0)} × {_f(g['tip_ratio'], 3)} = <b>{_f(g['Qb_service'], 1)} kN</b>;  "
           f"Q<sub>ws</sub> = P − Q<sub>wp</sub> = <b>{_f(g['Qs_service'], 1)} kN</b>"),
        eq(f"S<sub>1</sub> (shaft shortening, real axial-force diagram) = [P·L<sub>ign</sub> + (Q<sub>wp</sub> + 0.5·Q<sub>ws</sub>)·L<sub>fric</sub>] / (A<sub>p</sub>·E<sub>p</sub>) = "
           f"({_f(P, 0)}×{_f(g['total_L'] - g['L_fric'], 1)} + ({_f(g['Qb_service'], 1)} + 0.5×{_f(g['Qs_service'], 1)}) × {_f(g['L_fric'], 1)}) / "
           f"({_f(g['Ab_m2'], 4)} × {_f(g['Ep_mpa']*1000, 0)} kPa) × 1000 = <b>{g['Settlement_s1']:.2f} mm</b>"),
        eq(f"S<sub>2</sub> (tip, Poulos) = 0.55 × q<sub>wp</sub>·D / E<sub>s,tip</sub> = 0.55 × {_f(qb_s, 0)} × {_f(g['D_m'], 2)} / "
           f"{_f(g['Es_tip'], 0)} × 1000 = <b>{g['Settlement_s2']:.2f} mm</b>"),
        eq(f"S<sub>3</sub> (shaft friction, Vesic/Poulos elastic) = (1−ν<sub>s</sub>²)·I<sub>ws</sub>·τ<sub>s</sub>·D / E<sub>s,fric</sub> = "
           f"{nu2:.3f} × {i_ws:.3f} × {_f(tau_s, 1)} × {_f(g['D_m'], 2)} / {_f(g['avg_Es'], 0)} × 1000 = <b>{g['Settlement_s3']:.2f} mm</b> "
           f"(I<sub>ws</sub> = 2 + 0.35·√(L<sub>active</sub>/D); τ<sub>s</sub> = Q<sub>ws</sub>/(π·D·L<sub>active</sub>), L<sub>active</sub> = {_f(g['L_fric'], 1)} m)"),
        eq(f"<b>Total anticipated settlement S = S<sub>1</sub> + S<sub>2</sub> + S<sub>3</sub> = {g['Settlement']:.2f} mm</b>"),
        note("These figures are calculated using the data available from the soil report; the actual conditions may vary "
             "with the practical aspects and limitations of the piling operation. Residual settlement is best confirmed "
             "by the preliminary/working pile load tests."),
    ]
    sec("Settlement Estimate", b)

    # ============================================= 6. summary =============
    def vrow(name, req, act, ok):
        return [name, req, act, "PASS" if ok else "FAIL"]
    checks = [
        vrow("Geotech FoS (compression)", f"≥ {_f(fos_req)}", f"{g['FoS']:.3f}", g["FoS"] >= fos_req),
        vrow("Tension FoS (uplift)", f"≥ {_f(fos_t_req)}" if T > 0 else "—",
             f"{g['FoS_tension']:.2f}" if T > 0 else "—", (g["FoS_tension"] >= fos_t_req) if T > 0 else True),
        vrow("Concrete working stress", f"≤ {_f(st['allowable_stress_mpa'], 1)} MPa", f"{st['working_stress_mpa']:.2f} MPa", st["concrete_stress_ok"]),
        vrow("Axial utilization vs safe N", "≤ 100 %", f"{_f(100*st['utilization_vs_safe'], 1)} %", st["utilization_vs_safe"] <= 1.0),
        vrow("Min. reinforcement ratio", f"≥ {rho_min_ui:.2f} % (N–M verified)", f"{st['rho_prov_pct']:.3f} %", st["rho_ok"]),
        vrow("Concrete shear (Table 3.8)", f"≤ {st['shear']['v_allow_mpa']:.2f} MPa", f"{st['shear']['v_applied_mpa']:.2f} MPa", st["shear"]["ok"]),
        vrow("EN 1536 clear spacing", f"≥ {_f(st['spacing_en1536']['limit_mm'], 0)} mm",
             f"{_f(st['spacing_en1536']['s_clear_mm'], 1)} mm (d<sub>agg</sub> {_f(st['spacing_en1536']['d_agg_mm'], 0)} mm)",
             st["spacing_en1536"]["ok"]),
        vrow("N–M interaction (ULS)", "inside envelope", f"M_u = {_f(st['nm_check']['Mu_comp_knm'], 0)} kN·m / cap "
             + (_f(st['nm_check']['M_cap_comp_knm'], 0) if st['nm_check']['M_cap_comp_knm'] is not None else "—") + " kN·m", st["nm_check"]["ok"]),
        vrow("Uplift steel", f"≥ {_f(st['as_uplift_req_mm2'], 0)} mm²" if T > 0 else "—",
             f"{_f(Asc, 0)} mm²", st["uplift_ok"] if T > 0 else True),
        vrow("Crack width (BS 8110-2)", f"≤ {_f(st['crack']['limit_mm'], 2)} mm",
             (f"{st['crack']['w_mm']:.3f} mm" if st['crack'].get('w_mm') is not None else "not assessed (direct tension)"),
             st["crack"]["ok"] if st["crack"].get("ok") is not None else True),
        *([vrow("Downdrag (Fellenius)", "not deducted from Q<sub>u</sub>",
                (f"Q<sub>drag</sub> = {_f(st['downdrag']['Q_drag_kn'], 0)} kN @ NP {_f(st['downdrag']['NP_depth_m'], 1)} m"
                 if st['downdrag']['active'] else "no compressible layer designated"),
                True)] if st.get("downdrag") is not None else []),
        *([vrow("Slenderness (BS 8110-1)",
                f"l<sub>e</sub>/D &lt; {_f(st['slender']['limit_le_over_D'], 0)}; cap 60·D = {_f(60.0 * dia / 1000.0, 1)} m",
                ((f"l<sub>e</sub>/D = {st['slender']['le_over_D']:.1f} ({st['slender']['category']})"
                  + (f", M<sub>add</sub> = {_f(st['slender']['M_add_knm'], 1)} kN·m" if st['slender']['M_add_knm'] > 0 else ""))
                 if st['slender']['active']
                 else "not triggered (no exposed length / scour / C_u < 15 kPa)"),
                st["slender"]["ok"])] if st.get("slender") is not None else []),
        vrow("Link spacing", f"≤ {_f(sp_lim, 0)} mm", f"{_f(stirrup_sp, 0)} mm", st["stirrup"]["ok"]),
    ]
    # Phase 3 (3-e): group summary rows - appended ONLY with the group enabled
    # (informational, same pattern as the downdrag / slenderness rows).
    if c.get("group") is not None:
        _cap = c["group"].get("capacity") or {}
        _Qg = _cap.get("Q_group_kN")
        _Pg = c["group"].get("P_group_kN", 0.0)
        _fsg = (_Qg / _Pg) if (_Qg is not None and _Pg > 0) else None
        _latg = c["group"].get("lateral") or {}
        checks.append(vrow(
            "Group capacity FoS (Q<sub>group</sub>/P<sub>group</sub>)",
            f"≥ {_f(fos_req)}" if _fsg is not None else "—",
            (f"{_fsg:.3f} ({_f(_Qg, 0)} / {_f(_Pg, 0)} kN, governing: "
             f"{_esc(_cap.get('governing') or '—')})" if _fsg is not None else "—"),
            (_fsg >= fos_req) if _fsg is not None else True))
        checks.append(vrow(
            "Group settlement (equivalent raft)",
            "report / judge",
            (f"S<sub>group</sub> = {_f(c['group'].get('settlement', {}).get('S_group_mm', 0), 2)} mm"
             + (f" (LOWER BOUND)" if c["group"].get("settlement", {}).get("stop", {}).get("reason") == "profile_end" else "")),
            True))
        checks.append(vrow(
            "Group lateral (p-multipliers)",
            "converged" if _latg.get("converged") is not None else "—",
            (f"y<sub>0,env</sub> = {_f(_latg.get('y0_env_mm'), 2)} mm · M<sub>max,env</sub> = "
             f"{_f(_latg.get('Mmax_env_kNm'), 1)} kN·m" if _latg.get("y0_env_mm") is not None else "—"),
            (_latg.get("converged") is not False) if _latg.get("converged") is not None else True))
    all_ok = g["FoS"] >= fos_req and (T <= 0 or g["FoS_tension"] >= fos_t_req) and st["concrete_stress_ok"] \
        and st["utilization_vs_safe"] <= 1.0 and st["rho_ok"] and st["stirrup"]["ok"] \
        and st["shear"]["ok"] and st["nm_check"]["ok"] and (T <= 0 or st["uplift_ok"]) \
        and st["spacing_en1536"]["ok"] \
        and st["crack"].get("ok") is not False \
        and (st.get("slender") is None or st["slender"].get("ok") is not False)
    overall = ("ADEQUATE" if all_ok else "NOT ADEQUATE - see failed checks")
    concl = (f"The proposed bored pile Ø{_f(dia, 0)} mm × {_f(pile.pile_length)} m "
             f"({bar_num}×Ø{_f(bar_dia, 0)}, links Ø{_f(stirrup_dia, 0)}@{_f(stirrup_sp, 0)}) under "
             f"P = {_f(P, 0)} kN / T = {_f(T, 0)} kN achieves an ultimate capacity Q<sub>u</sub> = {_f(g['Qu'], 1)} kN "
             f"(FoS = {g['FoS']:.3f}) and satisfies all structural checks. "
             if all_ok else
             f"The proposed bored pile Ø{_f(dia, 0)} mm × {_f(pile.pile_length)} m does NOT satisfy all checks. "
             f"Increase the pile length or diameter, or justify a lower required FoS per BS 8004:1986 "
             f"(2.0 acceptable when supported by preliminary load tests). ")
    b = [table(["Check", "Requirement", "Actual", "Verdict"], checks),
         verdict(all_ok, f"OVERALL DESIGN VERDICT: <b>{overall}</b>. " + concl)]
    sec("Summary of Checks & Conclusion", b)

    # ============================================= length study (if run) ==
    if study and study.get("rows"):
        rows = []
        for r in study["rows"]:
            rows.append([
                f"{_f(r['length_m'])}" + (" (current)" if r.get("is_current") else ""),
                "—" if r.get("socket_m") is None else _f(r["socket_m"]),
                _f(r["Qs"], 0), _f(r["Qb"], 0), _f(r["Qu"], 0),
                f"{r['FoS']:.3f}", "PASS" if r["status"] == "PASS" else "FAIL",
                f"{r['FoS_tension']:.2f}",
            ])
        minl = study.get("min_length_m")
        b = [table(["Length (m)", "Socket (m)", "Q<sub>s</sub> (kN)", "Q<sub>b</sub> (kN)",
                    "Q<sub>u</sub> (kN)", "FoS", f"Status (req ≥ {_f(study.get('required_fos', 0))})", "Tension FoS"], rows),
             note(_esc(study.get("note", ""))),
             eq(f"Minimum length satisfying FoS ≥ {_f(study.get('required_fos', 0))}: "
                + (f"<b>{_f(minl)} m</b>" + (f" (socket ≈ {_f(study.get('min_socket_m'))} m)" if study.get("min_socket_m") else "")
                   if minl else "not reached within the scanned range"))]
        sec("Length Optimization Study (full engine re-run per length)", b)

    # ============================================= notes + signatures ==
    sec("Notes, References & Certification", [
        p("<b>References:</b> BS 8004:1986 (Code of practice for foundations — piling tolerances 1 in 75 from vertical "
          "/ 75 mm positional; FoS 2.0–3.0 with load-test justification); BS 8110-1:1997 (Structural use of concrete) "
          "Eq. 38, cl. 3.12.5.3, Table 3.8 (concrete shear), Table 3.27, Chart 14 (circular column charts); "
          "BS 8110-2:1985 cl. 3.8.3 Eq. 12 &amp; 13 (crack width, service loads); Tomlinson, "
          "\"Pile Design and Construction Practice\", 3rd ed. 1987 (Reese &amp; Matlock coefficients, fixed-head "
          "F<sub>s</sub> = A<sub>v</sub> − 0.93·B<sub>v</sub>); Rosenberg &amp; Journeaux (1976) / "
          "Williams &amp; Pells (1980) rock-socket design methods; Vesic (1977) / Poulos &amp; Davis (1980) "
          "shaft-settlement influence factors; Tomlinson (1994, 4th ed.) rock-socket uplift breakout cone "
          "(θ = 30°, τ = 0 in cracked rock) with Kulhawy &amp; Carter (1992b) socket stiffness K<sub>r</sub>; IBC 2009."),

        p("<b>Method statement:</b> Shaft friction and end bearing are computed per layer. In the comparative "
          "socket mode ALL published methods (Williams &amp; Pells, Terzaghi adhesion, Rosenberg &amp; Journeaux) are "
          "computed and the <b>minimum</b> resulting capacity is adopted (worst case). The α factor and RQD "
          "reduction β<sub>RQD</sub> follow the values entered from the borehole data."),

        p("<b>Units:</b> kN throughout; 1 t = 9.80665 kN (exact SI conversion)."),
    ])

    return {"project": _esc(proj.get("name", "—")), "job": _esc(proj.get("job_number", "—")),
            "date": today, "sections": S, "overall_pass": all_ok}
