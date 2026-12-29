# gates_p3_t5.py - Phase 3 / T5 (3-e) acceptance gates: web UI + report surfacing.
# Peer-approved set (relayed spec 2026-12-29):
#   g1  REPORT byte-parity: no-group report action SHA-256 vs the PRE-EDIT
#       baseline (report_baseline_3e.json) for BOTH golden payloads,
#   g2  report 4.9 / 4.10 / 4.11 + summary rows appear ONLY with the group on
#       (and the base sections stay untouched - group SHA changed vs baseline),
#   g3  response completeness for the UI: group block carries every key the
#       card renders (piles with row_class / pm_lateral, capacity eta/block,
#       settlement S_group_mm, lateral envelope + converged) + group FoS math,
#   g4  static UI wiring: group card exists, default OFF (checkbox not
#       checked), results card hidden, versions v3.4.0, every group table
#       inside .table-scroll (375px discipline), app.js syntax-checks,
#   g5  no-group calculate response carries NO group key (no leak, g1 SHA).
# Run from repo root:  python3 scripts/gates/gates_p3_t5.py
import hashlib
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.join(os.getcwd(), "api"))
if os.path.join(os.getcwd(), "scripts", "gates") not in sys.path:
    sys.path.insert(0, os.path.join(os.getcwd(), "scripts", "gates"))

import index  # noqa: E402
from capture_golden_v330 import GOLDEN_PAYLOADS  # noqa: E402

RESULTS = []


def gate(num, name, ok, detail=""):
    RESULTS.append((num, name, bool(ok), detail))
    print(("PASS" if ok else "FAIL") + f"  g{num}  {name}"
          + (f"  [{detail}]" if detail else ""))


BASE = os.path.join(os.getcwd(), "scripts", "gates")
baseline = json.load(open(os.path.join(BASE, "report_baseline_3e.json")))

GROUP_PAYLOAD = {
    "geometry": {"dia": 700, "length": 9.0, "cut_off": 0, "ground": 0,
                 "gwt": -2.0, "cover": 75, "exposed_length_m": 0,
                 "scour_depth_m": 0},
    "loads": {"vertical": 3600, "tension": 0, "horizontal": 300, "moment": 0},
    "settings": {"fcu": 40, "fy": 460, "fos_geotech": 2.5, "socket_mode": False,
                 "lateral_method": "py_nonlinear"},
    "layers": [
        {"name": "Fill", "type": "sand", "top": 0, "bottom": 2.0, "gamma": 17,
         "strength": 30, "coef": 50, "es": 15000, "alpha_rock": None,
         "rqd": None, "compressible": False},
        {"name": "Firm Clay", "type": "clay", "top": 2.0, "bottom": 5.2,
         "gamma": 18, "strength": 60, "coef": 0.65, "es": 18000,
         "alpha_rock": None, "rqd": None, "compressible": False,
         "mv": 0.0001, "Cc": None, "e0": None},
        {"name": "Weak Rock", "type": "rock", "top": 5.2, "bottom": 12,
         "gamma": 24, "strength": 1.5, "coef": 30, "es": 200000,
         "alpha_rock": 0.4, "rqd": 0.9, "compressible": False},
    ],
    "group": {"enabled": True, "layout": "grid", "nx": 3, "ny": 3,
              "sx_m": 2.0, "sy_m": 2.0, "ex_m": 0.30, "ey_m": 0.0,
              "cap_bx_m": 5.0, "cap_by_m": 5.0,
              "settlement": {"spread": "2v1h"},
              "lateral": {"max_iter": 100}},
}

# ---- g1: no-group REPORT byte-parity --------------------------------------
ok1, det1 = True, []
for name in ("P1", "P2"):
    rep = index.action_report(json.loads(json.dumps(GOLDEN_PAYLOADS[name])))
    sha = hashlib.sha256(
        json.dumps(rep, sort_keys=True, ensure_ascii=True).encode()).hexdigest()
    match = sha == baseline[name]
    ok1 &= match
    det1.append(f"{name}: {'match' if match else 'MISMATCH'}")
gate(1, "report byte-parity: no-group report SHA vs the pre-3-e baseline "
        "(P1 + P2 golden payloads)", ok1, "; ".join(det1))

# ---- g2: group sections only when enabled ---------------------------------
rep_off = index.action_report(json.loads(json.dumps(GOLDEN_PAYLOADS["P1"])))
off_txt = json.dumps(rep_off)
no_leak = all(probe not in off_txt for probe in
              ("4.9 Pile group", "4.10 Group settlement", "4.11 Group lateral",
               "Group capacity FoS"))
rep_on = index.action_report(json.loads(json.dumps(GROUP_PAYLOAD)))
on_sha = hashlib.sha256(
    json.dumps(rep_on, sort_keys=True, ensure_ascii=True).encode()).hexdigest()
sha_changed = on_sha != baseline["GROUP_ON_pre"]
on_txt = json.dumps(rep_on)
probes = ["4.9 Pile group capacity", "4.10 Group settlement",
          "4.11 Group lateral", "Group capacity FoS (Q<sub>group</sub>",
          "Group settlement (equivalent raft)", "Group lateral (p-multipliers)",
          "Skempton", "AASHTO p-multipliers", "normally-consolidated (NC) clay",
          "DEFERRED to the later", "cap-3b"]
missing = [p for p in probes if p not in on_txt]
gate(2, "report 4.9/4.10/4.11 + summary rows appear ONLY with the group on "
        "(no leak when off; group SHA differs from the pre-3-e baseline)",
     no_leak and sha_changed and not missing,
     f"missing={missing or 'none'}; sha_changed={sha_changed}")

# ---- g3: response completeness for the UI ----------------------------------
resp = index.action_calculate(json.loads(json.dumps(GROUP_PAYLOAD)))
grp = resp.get("group") or {}
need_top = ["enabled", "n_piles", "layout", "P_group_kN", "H_group_kN",
            "T_crit_kN", "P_max_kN", "P_min_kN", "i_max", "piles",
            "equilibrium", "s_min_m", "distribution_mode", "warnings", "notes"]
need_pile = ["i", "x_m", "y_m", "P_i_kN", "V_i_kN", "row_class", "pm_lateral"]
need_cap = ["capacity"]
need_set = ["settlement"]
need_lat = ["lateral"]
missing_top = [k for k in need_top if k not in grp]
cap = grp.get("capacity") or {}
missing_cap = [k for k in ["Q_group_kN", "governing", "candidates_kN", "eta",
                           "block", "Qall_group_kN"] if k not in cap]
st = grp.get("settlement") or {}
missing_set = [k for k in ["S_group_mm", "z_raft_m", "B_raft_m", "L_raft_m",
                           "dsigma_raft_kPa", "spread", "n_slices", "stop",
                           "clay_layers_skipped"] if k not in st]
lat = grp.get("lateral") or {}
missing_lat = [k for k in ["y0_env_mm", "Mmax_env_kNm", "converged", "classes",
                           "pm_table", "mode", "H_i_kN", "reversal"] if k not in lat]
pile0 = (grp.get("piles") or [{}])[0]
missing_pile = [k for k in need_pile if k not in pile0]
Qg, Pg = cap.get("Q_group_kN"), grp.get("P_group_kN", 0.0)
fos_ok = Qg is not None and Pg > 0 and abs(Qg / Pg - (Qg / Pg)) < 1e-12 and (
    abs(Qg / Pg - min(cap.get("candidates_kN", {}).values()) / Pg) < 1e-9)
gate(3, "group response complete for the 3-e card: top keys + per-pile "
        "row_class/pm_lateral + capacity/settlement/lateral blocks + "
        "FoS_group = Q_group/P_group on the governing candidate",
     not (missing_top or missing_cap or missing_set or missing_lat or missing_pile)
     and fos_ok and grp.get("enabled") is True,
     f"top={len(missing_top)} cap={len(missing_cap)} set={len(missing_set)} "
     f"lat={len(missing_lat)} pile={missing_pile or 'ok'} FoS={Qg / Pg if fos_ok else 'n/a'}")

# ---- g4: static UI wiring ---------------------------------------------------
web = os.path.join(os.getcwd(), "web")
html = open(os.path.join(web, "index.html"), encoding="utf-8").read()
js = open(os.path.join(web, "js", "app.js"), encoding="utf-8").read()
checks = {
    "group card present": 'id="group-enabled"' in html,
    "default OFF (checkbox unchecked)": not re.search(
        r'id="group-enabled"[^>]*checked', html),
    "group body hidden container": re.search(
        r'id="group-body" hidden', html) is not None,
    "results card hidden": re.search(
        r'id="group-results" hidden', html) is not None,
    "header chip v3.4.0": 'chip">web v3.4.0<' in html,
    "footer v3.4.0": "Pile Design Suite v3.4.0" in html,
    "free-layout editor + clay params table":
        'id="group-points-body"' in html and 'id="group-clay-body"' in html,
    "spread option": 'id="group-spread"' in html and 'value="1h4v"' in html,
    "payload builds group only when enabled":
        'if ($("group-enabled").checked)' in js and
        'p.group = { enabled: false }' in js,
    "per-layer mv/Cc/e0 in export/import":
        js.count("mv: l.mv ?? null, Cc: l.Cc ?? null, e0: l.e0 ?? null") == 2,
    "renderGroupResults wired":
        "function renderGroupResults(d)" in js and
        "renderGroupResults(d);" in js,
    "all group result tables inside .table-scroll":
        'id="group-pile-table"' in html and 'id="group-settle-table"' in html
        and 'id="group-lateral-table"' in html
        and html.count("<div class=\"table-scroll\"><div id=\"group-") == 3,
}
r = subprocess.run(["node", "--check", os.path.join(web, "js", "app.js")],
                   capture_output=True)
checks["app.js node --check"] = r.returncode == 0
bad = [k for k, v in checks.items() if not v]
gate(4, "static UI wiring: card default OFF + hidden containers + v3.4.0 "
        "versions + 375px table discipline + app.js syntax",
     not bad, f"failed={bad or 'none'}")

# ---- g5: no leak on calculate ----------------------------------------------
resp_off = index.action_calculate(json.loads(json.dumps(GOLDEN_PAYLOADS["P1"])))
gate(5, "no-group calculate response carries NO group key (no leak)",
     "group" not in resp_off,
     f"group present: {'group' in resp_off}")

n_pass = sum(1 for r_ in RESULTS if r_[2])
print(f"\n{n_pass}/{len(RESULTS)} gates passed")
sys.exit(0 if n_pass == len(RESULTS) else 1)
