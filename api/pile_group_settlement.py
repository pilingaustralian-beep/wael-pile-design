# pile_group_settlement.py
"""Phase 3 / T3 (3-c): group settlement - equivalent raft on P_group.

ADDITIVE module (approved plan section 3-c, peer-approved 2026-12-29).
Wired post-run by api/index.py ONLY when payload.group.enabled is true;
attaches group_info["settlement"].  Payloads without the group key (or
enabled=false) never reach this module -> byte-identical responses.

NAMING DISCIPLINE (peer-locked):
  P_group = SERVICE load on the group (3-a) - THE ONLY LOAD HERE.
  Q_group = ULTIMATE capacity (task 3-b) - never used in this module.

METHOD (Tomlinson equivalent raft, peer-approved rules):
  Raft depth z_r (explicit rules, reported verbatim in z_raft_basis):
    friction piles in soil : z_r = pile-head depth + 2/3*L (2L/3 rule).
    end-bearing / socket   : z_r = rock-top depth + 2/3*L_socket (the
                             2/3 rule applied to the rock-contact
                             segment); a pile merely RESTING on rock
                             (L_socket = 0) puts the raft at the toe.
  Raft plan: the block footprint B_B x L_B (outer pile centres + D -
  the SAME geometry as the 3-b block, single source of truth).
  Stress BELOW the raft (z measured downward from the raft plane):
    default spread 2V:1H      : ds(z) = P_group/((B_B+z)*(L_B+z))
    optional 1H:4V (Tomlinson): the raft plan is expanded to
        (B_B + L/3) x (L_B + L/3) at z_r, then 2V:1H below
        (payload group.settlement.spread = "2v1h" | "1h4v").

  Integration stops at the FIRST of:
    - ds(z) <= 0.10 * sigma'_v(z)      (10 % decay criterion; the slice
      that first reaches it is fully included, then integration stops)
    - top of an INCOMPRESSIBLE rock layer: a ROCK layer whose RAW payload
      entry carries no usable es (missing / <= 0) is treated as
      incompressible - rock stiffness is NEVER defaulted (the engine's
      Es fallback exists for granular soils, not for fabricating rock
      settlement).  Rock WITH es > 0 is integrated elastically.
    - end of the layer profile -> LOUD warning: the result is then a
      LOWER BOUND (the 10 % criterion was never reached).

  Slices dz <= 1.0 m cut ALONG layer boundaries; ds and sigma'_0 are
  evaluated at slice MIDPOINTS.  sigma'_0 mirrors the engine's
  get_sigma_eff (gamma above the water table, gamma - 9.81 below; GWT
  depth from the ENGINE PileGeometry - not raw payload keys).

  Per-slice compression (evaluated on the layer containing the slice):
    CLAY : consolidation - mv*ds*dz when the RAW payload layer carries
           mv (units 1/kPa = m^2/kN); else
           [Cc/(1+e0)]*dz*log10((s0+ds)/s0) when it carries BOTH Cc and
           e0; else the layer is SKIPPED with a LOUD underestimation
           warning.  NO invented defaults (the engine SoilLayer dataclass
           has no mv/Cc/e0 fields, so these three keys are read from the
           raw payload layers BY INDEX - build_layers preserves order).
    SAND / ROCK with Es > 0 : elastic ds*dz/Es using the layer Es AS
           BUILT BY THE ENGINE; stated assumption: no E_oed correction.

All strings are English (the web layer stays 100% English).
"""
import math

from inputs import SoilType
from pile_group_capacity import block_geometry

SLICE_MAX_M = 1.0        # peer-approved slice cap (0.5-1.0 m band)
DECAY_RATIO = 0.10       # stop when dsigma <= 10% of sigma'_v
MAX_SLICES = 400         # defensive cap (profiles are decay-limited)


# ------------------------------------------------------- stress mirror ----
def sigma_eff(layers, gwt_depth, depth):
    """Mirror of the engine get_sigma_eff (geotechnical_pro.py): walks the
    SAME built SoilLayer objects, gamma above the water table and
    gamma - 9.81 below it.  Engine-consistent sigma'_v [kPa]."""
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


# ------------------------------------------------------------ raft depth ----
def raft_depth(layers, pile):
    """Equivalent-raft depth below ground (m) per the peer-approved rules.
    Returns (z_raft, path, basis_note, L_socket_or_None)."""
    top_depth = abs(pile.cut_off_level - pile.ground_level)
    toe_depth = abs(pile.toe_level - pile.ground_level)
    # first rock layer overlapping the pile shaft range [head, toe]
    for lay in layers or []:
        if (lay.soil_type == SoilType.ROCK
                and lay.depth_top <= toe_depth
                and lay.depth_bottom > top_depth):
            socket_top = max(lay.depth_top, top_depth)
            l_socket = toe_depth - socket_top
            if l_socket > 0.0:
                z_r = socket_top + (2.0 / 3.0) * l_socket
                note = (
                    "End-bearing/socket path: the equivalent raft sits at "
                    f"the rock-top depth ({socket_top:.2f} m) + "
                    f"2/3*L_socket ({l_socket:.2f} m) = {z_r:.2f} m below "
                    "ground - the 2L/3 rule applied to the rock-contact "
                    "segment (peer-approved rule).")
            else:
                z_r = toe_depth
                note = (
                    "End-bearing path: the pile rests ON rock "
                    "(L_socket = 0) - the equivalent raft sits at the pile "
                    f"toe depth ({z_r:.2f} m, peer-approved rule).")
            return z_r, "end_bearing_socket", note, l_socket
    # friction path
    l_pile = toe_depth - top_depth
    if l_pile <= 0.0:
        # cut-off at/above ground: the engine abs() depth convention
        # degenerates - fall back to the nominal pile length
        l_pile = float(pile.pile_length)
    z_r = top_depth + (2.0 / 3.0) * l_pile
    note = ("Friction path: the equivalent raft sits at the pile-head "
            f"depth ({top_depth:.2f} m) + 2/3*L ({l_pile:.2f} m) = "
            f"{z_r:.2f} m below ground (Tomlinson 2L/3 rule).")
    return z_r, "friction", note, None


# -------------------------------------------------------------- slicing ----
def _subdivide(z1, z2):
    """Split [z1, z2] into CONSECUTIVE slices of length SLICE_MAX_M (a
    shorter closing slice when the range is not an exact multiple)."""
    length = z2 - z1
    if length <= 0.0:
        return []
    k = int(math.floor(length / SLICE_MAX_M - 1e-12))
    bounds = [z1 + i * SLICE_MAX_M for i in range(k + 1)]
    if bounds[-1] < z2 - 1e-12:
        bounds.append(z2)
    else:
        bounds[-1] = z2
    return [(bounds[i], bounds[i + 1], bounds[i + 1] - bounds[i])
            for i in range(len(bounds) - 1)]


def _raw_param(raw, key):
    """Optional raw payload numeric (None when absent/invalid)."""
    if not isinstance(raw, dict):
        return None
    v = raw.get(key)
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# -------------------------------------------------------------- attach ----
def attach_settlement(payload, group_info, layers, pile):
    """Compute the group settlement block and attach it to group_info.
    Post-run call (needs the ENGINE pile object for depths/GWT and the
    built layers for sigma'_v - the payload raw layers are read ONLY for
    the optional mv/Cc/e0 keys the engine dataclass does not carry).
    Never raises: on any internal problem a loud note is attached."""
    try:
        group_info["settlement"] = _settlement(payload, group_info,
                                               layers, pile)
    except Exception as exc:                      # pragma: no cover
        group_info["settlement"] = {
            "task": "3-c (T3) group settlement",
            "error_note": f"group settlement could not be computed: {exc}",
        }


def _settlement(payload, group_info, layers, pile):
    piles = group_info.get("piles") or []
    pts = [(p["x_m"], p["y_m"]) for p in piles]
    if not pts:
        raise ValueError("no pile coordinates in the group block")

    D_m = pile.diameter / 1000.0
    top_depth = abs(pile.cut_off_level - pile.ground_level)
    toe_depth = abs(pile.toe_level - pile.ground_level)
    gwt_depth = abs(pile.gwt_level - pile.ground_level)
    P_group = float(group_info.get("P_group_kN", 0.0) or 0.0)

    # spread option (payload group.settlement.spread; default 2V:1H)
    graw = payload.get("group", {}) or {}
    sg = graw.get("settlement", {}) or {}
    spread = str(sg.get("spread", "2v1h") or "2v1h").strip().lower()
    if spread not in ("2v1h", "1h4v"):
        spread_opt = spread
        spread = "2v1h"
    else:
        spread_opt = None
    raw_layers = payload.get("layers", []) or []

    warnings, notes = [], []
    out = {
        "task": "3-c (T3) group settlement",
        "method": "equivalent_raft",
        "P_group_kN": P_group,
        "D_m": D_m,
        "pile_head_depth_m": top_depth,
        "pile_toe_depth_m": toe_depth,
        "gwt_depth_m": gwt_depth,
        "spread": "2V:1H" if spread == "2v1h" else
                  "1H:4V raft expansion + 2V:1H below (Tomlinson)",
        "dz_max_m": SLICE_MAX_M,
        "decay_ratio": DECAY_RATIO,
        "warnings": warnings,
        "notes": notes,
    }
    if spread_opt is not None:
        warnings.append(
            f"Unknown group.settlement.spread '{spread_opt}' - using the "
            "default 2V:1H (valid: '2v1h', '1h4v').")
    notes.append(
        "P_group is the SERVICE load from task 3-a (never Q_group); the "
        "equivalent-raft stress increment below the raft is "
        "ds(z) = P_group/((B_raft+z)*(L_raft+z)).")
    notes.append(
        "Clay consolidation parameters are optional RAW payload keys per "
        "layer: mv in 1/kPa (m^2/kN), or Cc AND e0 (dimensionless); "
        "missing clay parameters SKIP the layer with a loud warning - no "
        "invented defaults.  Sand/granular slices use the layer Es "
        "(elastic, no E_oed correction).")
    if P_group <= 0.0:
        notes.append(
            "P_group = 0: the group stress increment is zero and the "
            "equivalent-raft settlement is 0 by definition.")
    if len(pts) == 1:
        notes.append(
            "Group of a single pile: the equivalent raft reduces to "
            "D x D at 2L/3 - the single-pile settlement S1-S3 block (on "
            "P_i) remains the reference for a single pile.")

    # ---- geometry ------------------------------------------------------
    z_raft, path, raft_note, l_socket = raft_depth(layers, pile)
    notes.append(raft_note)
    B_B, L_B, O_B, A_B = block_geometry(pts, D_m)
    B_raft, L_raft = B_B, L_B
    if spread == "1h4v":
        l_pile = toe_depth - top_depth
        if l_pile <= 0.0:
            l_pile = float(pile.pile_length)
        B_raft = B_B + l_pile / 3.0
        L_raft = L_B + l_pile / 3.0
    out.update({
        "path": path,
        "z_raft_m": round(z_raft, 4),
        "z_raft_basis": raft_note,
        **({"L_socket_m": round(l_socket, 4)} if l_socket is not None
           else {}),
        "B_raft_m": round(B_raft, 4),
        "L_raft_m": round(L_raft, 4),
        "A_raft_m2": round(B_raft * L_raft, 4),
        "dsigma_raft_kPa": round(P_group / (B_raft * L_raft), 4),
        "n_piles": len(pts),
    })

    profile_bottom = max((l.depth_bottom for l in layers), default=0.0)
    if z_raft >= profile_bottom:
        out.update({
            "slices": [], "n_slices": 0, "S_group_mm": 0.0,
            "clay_layers_skipped": [],
            "stop": {"reason": "profile_end",
                     "z_stop_m": round(profile_bottom, 4),
                     "note": (f"The equivalent raft ({z_raft:.2f} m) sits "
                              "at/below the deepest layer bottom "
                              f"({profile_bottom:.2f} m) - nothing to "
                              "integrate; S_group set to 0.")},
        })
        warnings.append(
            f"The equivalent raft ({z_raft:.2f} m) sits at/below the "
            f"deepest layer bottom ({profile_bottom:.2f} m): no "
            "compressible material below the raft - S_group set to 0.")
        return out

    # ---- slice integration ---------------------------------------------
    slices = []
    skipped_clay = []
    invalid_es = []
    total_mm = 0.0
    stop_reason = "profile_end"
    z_stop = profile_bottom
    stop_note = ""
    truncated = False

    for li, lay in enumerate(layers or []):
        z1 = max(lay.depth_top, z_raft)
        z2 = min(lay.depth_bottom, profile_bottom)
        if z2 <= z1:
            continue
        # Incompressible rock: a ROCK layer whose RAW payload entry has no
        # usable es (missing / <= 0) is treated as INCOMPRESSIBLE - rock
        # stiffness is NEVER defaulted (peer stop rule).  Note the engine
        # build_layers silently defaults Es to 25 MPa when es is absent,
        # so the decision MUST read the RAW key, not the built layer.
        if lay.soil_type == SoilType.ROCK:
            raw_es = _raw_param(
                raw_layers[li] if li < len(raw_layers) else None, "es")
            if not (raw_es and raw_es > 0):
                stop_reason = "incompressible_rock"
                z_stop = z1
                stop_note = (
                    f"Integration stopped at the top of incompressible "
                    f"rock layer '{lay.name}' ({z1:.2f} m): no usable es "
                    "supplied for the rock - rock stiffness is never "
                    "defaulted (peer-approved stop rule); the rock "
                    "contributes no settlement.")
                notes.append(stop_note)
                break
            if not (lay.Es and lay.Es > 0):   # defensive, raw ok but built bad
                stop_reason = "incompressible_rock"
                z_stop = z1
                stop_note = (
                    f"Integration stopped at the top of rock layer "
                    f"'{lay.name}' ({z1:.2f} m): unusable built Es "
                    "despite a supplied raw es - treated as incompressible.")
                notes.append(stop_note)
                break
        raw = raw_layers[li] if li < len(raw_layers) else None
        mv_v = _raw_param(raw, "mv")
        cc_v = _raw_param(raw, "Cc")
        e0_v = _raw_param(raw, "e0")
        layer_skipped = False
        if lay.soil_type == SoilType.CLAY:
            if not (mv_v and mv_v > 0) and not (
                    cc_v and cc_v > 0 and e0_v is not None and e0_v >= 0):
                layer_skipped = True
                skipped_clay.append(lay.name)
        elif lay.soil_type != SoilType.ROCK and not (lay.Es and lay.Es > 0):
            layer_skipped = True
            invalid_es.append(lay.name)

        for z1s, z2s, dz in _subdivide(z1, z2):
            if len(slices) >= MAX_SLICES:
                truncated = True
                break
            z_mid = 0.5 * (z1s + z2s)
            z_below = z_mid - z_raft
            ds = P_group / ((B_raft + z_below) * (L_raft + z_below))
            s0 = sigma_eff(layers, gwt_depth, z_mid)
            if lay.soil_type == SoilType.CLAY and not layer_skipped:
                if mv_v and mv_v > 0:
                    model = "consolidation_mv"
                    d_mm = mv_v * ds * dz * 1000.0
                else:
                    model = "consolidation_Cc_e0"
                    if s0 > 0.0 and (s0 + ds) > 0.0:
                        d_mm = ((cc_v / (1.0 + e0_v)) * dz
                                * math.log10((s0 + ds) / s0) * 1000.0)
                    else:
                        model = "skipped_zero_overburden"
                        d_mm = 0.0
            elif layer_skipped:
                model = ("skipped_no_mv_Cc_e0"
                         if lay.soil_type == SoilType.CLAY
                         else "skipped_no_usable_Es")
                d_mm = 0.0
            else:
                model = ("elastic_Es" if lay.soil_type == SoilType.SAND
                         else "rock_elastic_Es")
                d_mm = ds * dz / lay.Es * 1000.0
            total_mm += d_mm
            slices.append({
                "z_top_m": round(z1s, 4), "z_bot_m": round(z2s, 4),
                "z_mid_m": round(z_mid, 4), "dz_m": round(dz, 4),
                "layer": lay.name, "model": model,
                "sigma_v0_kPa": round(s0, 2),
                "dsigma_kPa": round(ds, 2),
                "dsigma_ratio": (round(ds / s0, 4) if s0 > 0 else None),
                "dS_mm": round(d_mm, 4),
            })
            # stop check at the slice BOTTOM (the slice that first reaches
            # the 10 % criterion is fully included, then we stop)
            ds_bot = P_group / ((B_raft + (z2s - z_raft))
                                * (L_raft + (z2s - z_raft)))
            s0_bot = sigma_eff(layers, gwt_depth, z2s)
            if ds_bot <= DECAY_RATIO * s0_bot:
                stop_reason = "10pct"
                z_stop = z2s
                stop_note = (
                    f"Stop criterion met: dsigma({z2s:.2f} m) = "
                    f"{ds_bot:.2f} kPa <= 0.10*sigma'_v = "
                    f"{DECAY_RATIO * s0_bot:.2f} kPa - integration "
                    "stopped after including this slice.")
                break
        if truncated or stop_reason != "profile_end":
            break

    if truncated:
        warnings.append(
            f"Slice cap ({MAX_SLICES}) reached - integration truncated; "
            "the reported S_group is a LOWER BOUND.")
        stop_reason = "slice_cap"
        z_stop = slices[-1]["z_bot_m"] if slices else profile_bottom
        stop_note = f"Defensive slice cap ({MAX_SLICES}) reached."

    if stop_reason == "profile_end":
        if slices:
            last = slices[-1]
            stop_note = (
                f"The layer profile ENDS at {profile_bottom:.2f} m before "
                "the stress increment decayed to 10% of sigma'_v "
                f"({last['dsigma_kPa']:.1f} kPa > "
                f"{DECAY_RATIO * last['sigma_v0_kPa']:.1f} kPa at the last "
                "slice bottom): the computed group settlement is a LOWER "
                "BOUND - extend the layer profile for a complete "
                "integration.")
            z_stop = last["z_bot_m"]
        else:
            stop_note = ("No compressible slice below the raft inside the "
                         "defined profile.")
        warnings.append(
            "The layer profile ends before the stress increment decayed "
            "to 10% of sigma'_v: the reported group settlement is a "
            "LOWER BOUND - extend the layer profile.")
    if skipped_clay:
        warnings.append(
            "Clay layer(s) " + ", ".join(f"'{nm}'" for nm in skipped_clay)
            + " carry NO mv and NO Cc/e0 in the payload: their "
              "consolidation settlement was SKIPPED - the reported group "
              "settlement UNDERESTIMATES the real settlement (no invented "
              "defaults).")
    if invalid_es:
        warnings.append(
            "Layer(s) " + ", ".join(f"'{nm}'" for nm in invalid_es)
            + " carry no usable Es: their elastic settlement was SKIPPED "
              "- the reported group settlement UNDERESTIMATES the real "
              "settlement (no invented defaults).")

    out.update({
        "slices": slices,
        "n_slices": len(slices),
        "S_group_mm": round(total_mm, 3),
        "clay_layers_skipped": skipped_clay,
        **({"layers_skipped_invalid_Es": invalid_es} if invalid_es else {}),
        "stop": {"reason": stop_reason,
                 "z_stop_m": round(z_stop, 4),
                 "note": stop_note},
    })
    return out
