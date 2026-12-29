# pile_group_capacity.py
"""Phase 3 / T2 (3-b): pile group geotechnical capacity (Q_group).

ADDITIVE module (approved plan section 3-b + the peer engineering controls,
2026-12-28).  Wired post-run by api/index.py ONLY when payload.group.enabled
is true; attaches group_info["capacity"].  Payloads without the group key
(or enabled=false) never reach this module -> byte-identical responses.

NAMING DISCIPLINE (peer-locked):
  Q_group  = ULTIMATE geotechnical capacity of the group [kN]  (THIS task)
  P_group  = the actual SERVICE load on the group               (task 3-c)
  Nothing here computes or uses P_group.

Three candidate capacities are computed; Q_group = min(all):

  1) Q_single_sum = n * Qu(single pile)   - the baseline (engine Qu).

  2) Sand efficiency path (grid only):
       eta = 1.0                     when s_min >= 3D   (approved rule)
       eta = Converse-Labarre        when s_min <  3D   + loud warning
     Converse-Labarre (verified against the five plan reference values):
       eta_CL = 1 - theta*[(m-1)*n + (n-1)*m] / (90*m*n)
       theta = atan(D/s) in degrees, m x n = pile counts per direction.
       Plan checks: 3x3@3D=0.727, 2x2@3D=0.795, 4x4@3D=0.693,
                    2x3@3D=0.761, 3x3@2D=0.606.
     eta SCOPE (peer review 2026-12-29): Converse-Labarre is a SAND-group
     rule, so eta is scoped by the layer carrying the pile TOE:
       base CLAY/ROCK : Q_cl = eta*n*Qs_sand + n*(Qu - Qs_sand)
         (sand SHAFT only - the rock toe bearing is never reduced and the
          clay shaft/toe belong to the block-failure mechanism domain)
       base SAND      : Q_cl = eta*n*(Qs_sand + Qb) + n*(Qu - Qs_sand - Qb)
         (the SAND toe bearing is reduced TOO - the stress bulbs under
          adjacent toes overlap at s < 3D as well)
     (a clay-only profile therefore keeps Q_cl = Q_single_sum - block
     failure is the clay mechanism, not CL).
     FREE layouts: Converse-Labarre is DISABLED with an explicit note
     (peer control: non-grid layouts have no single spacing / row count);
     the block check below still runs on the bounding box.

  3) Layered block failure Q_blk - computed ALWAYS (even at s >= 3D,
     peer decision): the block shears along its outer perimeter and
     punches its base:
       Q_blk = sum_layers(f_s,i * O_B * dz_i)  +  q_b,base * A_B
     - Block plan size = outer pile centres + D:
         grid: B_B = (nx-1)*sx + D, L_B = (ny-1)*sy + D
         free: bounding box of the (centroid-shifted) coordinates + D
       O_B = 2*(B_B + L_B),  A_B = B_B * L_B.
     - f_s,i = the SAME per-layer ultimate shaft friction the single-pile
       engine used (geo.Segments fs_kpa, including the sand critical-depth
       cap and socket-mode zeros) - no re-derivation, zero divergence.
     - Base unit resistance q_b,base:
         CLAY base  : Cu_base * N_c   with Skempton (1951), PEER-CORRECTED
             canonical form (external review 2026-12-29, four independent
             sources; the previously implemented reading was INVERTED):
             N_c = 5 * (1 + 0.2*B_B/L_B) * min(1 + 0.2*D_B/B_B, 1.5)
             B_B = SHORTER side, L_B = LONGER side (B_B/L_B <= 1),
             D_B = depth of the block base below ground surface
             (= pile toe depth here).  The 1.5 cap sits on the DEPTH
             factor, NOT on the final N_c: deep strip -> 7.5,
             deep square -> 9.0, square D_B = B_B -> 7.2, deep 1:3
             rectangle (D_B/B_B = 3) -> 8.0, shallow square
             (D_B = 0.5*B_B) -> 6.6, surface square -> 6.0.
             HISTORY: the first implementation wrote the shape factor as
             (1 + 0.2*L_B/B_B) and capped the RESULT at 9.0 - a shallow
             1:10 strip returned 9.0 instead of ~5.1 (+76%,
             unconservative).  Caught by the external review; gates g3
             now pin the canonical boundary values.
         SAND/ROCK base : the engine's per-area toe resistance
             (geo.Qb / geo.Ab_m2) applied on A_B  (peer instruction).
     - Socket-mode note: layers above the first rock carry f_s = 0 on the
       block perimeter exactly like the single-pile path (same philosophy).

Governor:  governing = min of the candidates (label reported).
FoS:       Qall_group = Q_group / fos_geotech (engine setting).

All strings are English (the web layer stays 100% English).
"""
import math

from inputs import SoilType

THREE_D = 3.0          # s/D threshold of the approved efficiency rule
CL_MIN_ETA = 0.0       # never return a negative efficiency


# ------------------------------------------------------- closed forms ----
def converse_labarre(m, n, D_m, s_m):
    """Converse-Labarre group efficiency (-) for an m x n grid.
    theta = atan(D/s) in degrees; angles-in-degrees convention verified
    against the five plan reference values (gates g2)."""
    if m <= 0 or n <= 0 or s_m <= 0.0 or D_m <= 0.0:
        return 1.0
    theta = math.degrees(math.atan(D_m / s_m))
    eta = 1.0 - theta * ((m - 1) * n + (n - 1) * m) / (90.0 * m * n)
    return max(CL_MIN_ETA, eta)


def skempton_nc(B_B, L_B, D_B):
    """Skempton (1951) bearing capacity factor for the clay block base (-).
    PEER-CORRECTED canonical form (external review 2026-12-29, four
    independent sources - the first implementation had it INVERTED):
        N_c = 5 * (1 + 0.2*B/L) * min(1 + 0.2*D/B, 1.5)
    B = SHORTER side, L = LONGER side (B/L <= 1), D = block base depth
    below ground.  The 1.5 cap sits on the DEPTH factor, not on N_c:
    deep strip -> 7.5, deep square -> 9.0, square D=B -> 7.2,
    deep 1:3 rectangle (D/B = 3) -> 8.0, shallow square (D = 0.5B) -> 6.6
    (gates g3 pin all of these)."""
    b = min(B_B, L_B)
    l = max(B_B, L_B)
    if b <= 0.0 or l <= 0.0 or D_B <= 0.0:
        return None
    return 5.0 * (1.0 + 0.2 * b / l) * min(1.0 + 0.2 * D_B / b, 1.5)


# --------------------------------------------------------- block geo ----
def block_geometry(pts, D_m):
    """Block plan geometry from pile centre coordinates (m):
    outer centres bounding box + D.  Returns (B_B, L_B, O_B, A_B)."""
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    bx = (max(xs) - min(xs)) + D_m
    by = (max(ys) - min(ys)) + D_m
    B_B, L_B = min(bx, by), max(bx, by)
    return B_B, L_B, 2.0 * (B_B + L_B), B_B * L_B


# ------------------------------------------------------- main entry ----
def attach_capacity(payload, group_info, geo, layers, pile):
    """Compute the group capacity block and attach it to group_info.
    Post-run call (needs the engine geo result, built layers and the
    ENGINE pile object - depths/diameter come from it so the payload key
    contract is honoured exactly).  Never raises: on any internal problem
    a loud note is attached instead of a crash."""
    try:
        group_info["capacity"] = _capacity(payload, group_info, geo,
                                           layers, pile)
    except Exception as exc:                      # pragma: no cover
        group_info["capacity"] = {
            "task": "3-b (T2) group capacity",
            "error_note": f"group capacity could not be computed: {exc}",
        }


def _capacity(payload, group_info, geo, layers, pile):
    piles = group_info.get("piles") or []
    n = len(piles)
    pts = [(p["x_m"], p["y_m"]) for p in piles]
    layout = group_info.get("layout", "grid")

    D_m = pile.diameter / 1000.0
    top_depth = abs(pile.cut_off_level - pile.ground_level)
    toe_depth = abs(pile.toe_level - pile.ground_level)
    s_min = group_info.get("s_min_m")

    settings = payload.get("settings", {}) or {}
    fos = float(settings.get("fos_geotech", 2.5) or 2.5)

    warnings, notes = [], []
    out = {
        "task": "3-b (T2) group capacity",
        "n_piles": n,
        "D_m": D_m,
        "s_min_m": s_min,
        "s_over_D": (s_min / D_m) if (s_min and D_m > 0) else None,
        "fos_geotech": fos,
        "warnings": warnings,
        "notes": notes,
    }

    if n < 2 or not s_min or D_m <= 0.0:
        qu = float(geo.get("Qu", 0.0))
        out.update({
            "eta": {"value": 1.0, "basis": "single_pile",
                    "note": "Group of a single pile - no efficiency, no "
                            "block failure."},
            "Q_group_kN": qu,
            "governing": "single_sum",
            "Qall_group_kN": qu / fos if fos > 0 else 0.0,
        })
        return out

    # ---- 1) baseline: sum of single-pile capacities -------------------
    Qu = float(geo.get("Qu", 0.0))
    Qb_single = float(geo.get("Qb", 0.0))
    Ab_single = float(geo.get("Ab_m2", 0.0)) or (math.pi * D_m**2 / 4.0)
    q_single_sum = n * Qu

    # per-layer shaft split from the ENGINE segments (no re-derivation)
    segs = geo.get("Segments") or []
    Qs_total = float(geo.get("Qs", 0.0))
    Qs_sand = 0.0
    Qs_non_sand = 0.0
    for seg in segs:
        try:
            fs = float(seg.get("fs_kpa", 0.0))
            dz = float(seg.get("seg_len_m", 0.0))
        except (TypeError, ValueError):
            continue
        qs_seg = fs * dz * math.pi * D_m
        if str(seg.get("Type", "")) == SoilType.SAND.value:
            Qs_sand += qs_seg
        else:
            Qs_non_sand += qs_seg

    # base layer = the layer containing the pile toe (built layers passed
    # in from the engine call site - same objects the engine iterated).
    # Located BEFORE the eta path because the eta SCOPE depends on it.
    base_layer = None
    for lay in layers:
        if lay.depth_top <= toe_depth <= lay.depth_bottom:
            base_layer = lay
    base_type = (base_layer.soil_type.value
                 if base_layer is not None else None)

    # eta scope (peer review 2026-12-29): CL reduces the SAND shaft always;
    # it additionally reduces the SAND toe bearing when the toe sits in a
    # sand layer (overlapping stress bulbs under adjacent toes at s < 3D);
    # the ROCK toe bearing and the clay components (block-mechanism domain)
    # are NEVER reduced.
    eta_scope = "sand_shaft"
    if base_type == SoilType.SAND.value:
        eta_scope = "sand_shaft+sand_toe"

    # ---- 2) sand efficiency path --------------------------------------
    s_ratio = s_min / D_m
    eta_val, eta_basis = 1.0, "unity_3d"
    cl_would = None
    eta_note = (f"s_min/D = {s_ratio:.2f} >= 3: no sand efficiency "
                "reduction (approved rule).")
    if layout == "free":
        eta_basis = "free_no_cl"
        eta_note = ("Free layout: Converse-Labarre is DISABLED (non-grid "
                    "layout - no row/column counts); the block failure "
                    "check on the bounding box still applies.")
        notes.append(eta_note)
    elif s_ratio < THREE_D:
        nx = int(group_info.get("nx") or 0)
        ny = int(group_info.get("ny") or 0)
        if nx >= 1 and ny >= 1 and nx * ny == n:
            eta_val = converse_labarre(nx, ny, D_m, s_min)
            eta_basis = "cl_sand"
            scope_txt = (
                "the SAND shaft AND the SAND toe bearing (overlapping "
                "stress bulbs under adjacent toes at s < 3D)"
                if eta_scope == "sand_shaft+sand_toe" else
                "the SAND shaft component only (toe not in sand - the rock "
                "toe bearing is never reduced)")
            eta_note = (f"Converse-Labarre on {nx}x{ny} at s/D = "
                        f"{s_ratio:.2f} < 3: eta = {eta_val:.4f} applied "
                        f"to {scope_txt}.")
            warnings.append(
                f"Group spacing s_min/D = {s_ratio:.2f} is BELOW 3D: the "
                f"Converse-Labarre efficiency eta = {eta_val:.3f} was "
                f"applied to {scope_txt} - verify with a specialised group "
                "analysis for critical projects.")
        else:
            eta_basis = "free_no_cl"
            eta_note = ("Non-rectangular group at s < 3D: Converse-Labarre "
                        "needs row/column counts - disabled; block failure "
                        "still applies.")
    else:
        cl_would = converse_labarre(
            int(group_info.get("nx") or 1), int(group_info.get("ny") or 1),
            D_m, s_min) if layout == "grid" else None
        if cl_would is not None:
            eta_note = (f"s_min/D = {s_ratio:.2f} >= 3: eta = 1.0 per the "
                        f"approved rule (Converse-Labarre would give "
                        f"{cl_would:.3f} - not applied).")
    out["eta"] = {"value": eta_val, "basis": eta_basis, "scope": eta_scope,
                  **({"cl_would_be": cl_would} if cl_would is not None
                     and eta_basis == "unity_3d" else {}),
                  "note": eta_note}

    if eta_scope == "sand_shaft+sand_toe":
        q_cl = (eta_val * n * (Qs_sand + Qb_single)
                + n * (Qu - Qs_sand - Qb_single))
    else:
        q_cl = eta_val * n * Qs_sand + n * (Qu - Qs_sand)
    if abs(q_cl - q_single_sum) <= 1e-9 * max(1.0, abs(q_single_sum)):
        q_cl = q_single_sum           # no sand component -> CL has no effect

    # ---- 3) layered block failure (ALWAYS, peer decision) -------------
    B_B, L_B, O_B, A_B = block_geometry(pts, D_m)
    D_B = toe_depth
    nc = skempton_nc(B_B, L_B, D_B)

    Qs_blk = 0.0
    for seg in segs:
        try:
            fs = float(seg.get("fs_kpa", 0.0))
            dz = float(seg.get("seg_len_m", 0.0))
        except (TypeError, ValueError):
            continue
        Qs_blk += fs * O_B * dz

    # base layer/type were located BEFORE the eta path (eta scope); the
    # base unit resistance q_b is computed here (needs N_c from above).
    q_b_base = 0.0
    base_note = ""
    if base_layer is not None:
        base_type = base_layer.soil_type.value
        if base_layer.soil_type == SoilType.CLAY:
            if nc is not None and base_layer.Cu > 0:
                q_b_base = base_layer.Cu * nc
                base_note = (f"CLAY base: q_b = Cu({base_layer.Cu:.1f} kPa) "
                             f"* N_c(Skempton) = {nc:.3f}")
        else:
            # SAND / ROCK base: engine per-area toe resistance on A_B
            if Qb_single > 0.0 and Ab_single > 0.0:
                q_b_base = Qb_single / Ab_single
                base_note = (f"{base_type} base: q_b = engine Qb/Ab = "
                             f"{q_b_base:.1f} kPa applied on A_B "
                             "(peer instruction).")
            else:
                base_note = ("Toe bearing not computed by the engine "
                             "(ToeNote) - block base resistance set to 0.")
        notes.append(base_note)
    Qb_blk = q_b_base * A_B
    q_blk = Qs_blk + Qb_blk
    if base_layer is None:
        warnings.append(
            f"Block base at {D_B:.2f} m lies OUTSIDE the defined soil layer "
            "profile (toe below the deepest layer bottom): the block base "
            "resistance was set to 0 - define the layer profile down to the "
            "pile toe for a meaningful block failure check.")

    out["block"] = {
        "B_B_m": B_B, "L_B_m": L_B, "O_B_m": O_B, "A_B_m2": A_B,
        "D_B_m": D_B,
        "N_c": nc,
        "base_type": base_type,
        "base_layer": base_layer.name if base_layer is not None else None,
        "q_b_base_kPa": q_b_base,
        "Qs_block_kN": Qs_blk,
        "Qb_block_kN": Qb_blk,
    }
    notes.append(
        "Layered block failure is computed ALWAYS (even at s >= 3D, peer "
        "decision): perimeter shearing uses the same per-layer f_s the "
        "single-pile engine used; the base uses Skempton N_c on the clay "
        "base or the engine per-area toe resistance on a sand/rock base.")

    # ---- governor ------------------------------------------------------
    candidates = {"single_sum": q_single_sum, "cl_sand": q_cl,
                  "block": q_blk}
    governing = min(candidates, key=candidates.get)
    q_group = candidates[governing]
    out.update({
        "candidates_kN": candidates,
        "Q_group_kN": q_group,
        "governing": governing,
        "Qall_group_kN": q_group / fos if fos > 0 else 0.0,
        "Qs_sand_kN": Qs_sand,
        "Qs_non_sand_kN": Qs_non_sand,
    })
    notes.append(
        "Q_group is the ULTIMATE group capacity (min of the candidates); "
        "the service load comparison arrives in task 3-c (P_group).")
    return out
