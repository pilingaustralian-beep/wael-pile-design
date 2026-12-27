# capture_golden_v330.py - T3 gate g1 prep: capture byte-stable golden
# response numbers from the PRE-EDIT v3.3.0 core (_compute_all) so the
# post-wiring default path ("reese_matlock") can be proven identical.
# Run from repo root:  python3 scripts/gates/capture_golden_v330.py
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.join(os.getcwd(), "api"))
import index  # noqa: E402  (api/index.py - pre-edit v3.3.0 engine)

GOLDEN_PAYLOADS = {
    # P1: the reference-style project (sand + clay + rock default stack)
    "P1": {
        "geometry": {"dia": 700, "length": 20.0, "cut_off_level": 0.0,
                     "ground_level": 0.0, "gwt_level": -2.0, "cover": 75},
        "loads": {"vertical": 3500, "tension": 0, "horizontal": 150, "moment": 0},
        "reinf": {"bar_dia": 20, "num_bars": 10, "stirrup_dia": 10, "stirrup_sp": 150},
        "settings": {"fcu": 40, "fy": 460, "fos_geotech": 2.5, "fos_structural": 1.5,
                     "nh": 5, "rho_min": 0.4, "socket_mode": True,
                     "gulf_lateral": False, "head_type": "fixed",
                     "quc_unit": "MPa", "rock_method": "rosenberg"},
        "layers": [
            {"name": "Sandy Fill", "type": "sand", "top": 0, "bottom": 2,
             "gamma": 17, "strength": 28, "coef": 50, "es": 15000},
            {"name": "Firm Clay", "type": "clay", "top": 2, "bottom": 5.2,
             "gamma": 18, "strength": 60, "coef": 0.65, "es": 18000},
            {"name": "Weak Rock", "type": "rock", "top": 5.2, "bottom": 22,
             "gamma": 24, "strength": 1.5, "coef": 30, "es": 200000,
             "alpha_rock": 0.4, "rqd": 0.9},
        ],
    },
    # P2: downdrag on + free head + gulf lateral + uplift with real H
    "P2": {
        "geometry": {"dia": 600, "length": 18.0, "cut_off_level": 0.0,
                     "ground_level": 0.0, "gwt_level": -1.5, "cover": 75},
        "loads": {"vertical": 1800, "tension": 500, "horizontal": 120, "moment": 0},
        "reinf": {"bar_dia": 16, "num_bars": 8, "stirrup_dia": 8, "stirrup_sp": 200},
        "settings": {"fcu": 40, "fy": 460, "fos_geotech": 2.5, "fos_structural": 1.5,
                     "nh": 5, "rho_min": 0.4, "socket_mode": True,
                     "gulf_lateral": True, "head_type": "free",
                     "downdrag_check": True, "downdrag_beta_method": False,
                     "quc_unit": "MPa", "rock_method": "rosenberg"},
        "layers": [
            {"name": "Loose Sand", "type": "sand", "top": 0, "bottom": 4,
             "gamma": 16, "strength": 26, "coef": 40, "es": 12000},
            {"name": "Soft Clay", "type": "clay", "top": 4, "bottom": 9,
             "gamma": 17, "strength": 30, "coef": 0.45, "es": 8000},
            {"name": "Dense Sand", "type": "sand", "top": 9, "bottom": 12,
             "gamma": 19, "strength": 36, "coef": 80, "es": 35000},
            {"name": "Rock", "type": "rock", "top": 12, "bottom": 20,
             "gamma": 24, "strength": 5, "coef": 30, "es": 200000,
             "alpha_rock": 0.4, "rqd": 0.75},
        ],
    },
}


def fingerprint(resp):
    """Compact numeric fingerprint of the response (full float repr)."""
    lat = resp["lateral"]
    st = resp["structural"]
    geo = resp["geo"]
    fp = {
        "geo_Qu_kN": geo.get("Qu"), "geo_FoS": geo.get("FoS"),
        "lat_method": lat.get("method"), "lat_T": lat.get("T_char"),
        "lat_Zmax": lat.get("Zmax"), "lat_Mmax": lat.get("Mmax"),
        "lat_curve_n": len(lat.get("curve", [])),
        "lat_curve_last": lat.get("curve", [])[-1] if lat.get("curve") else None,
        "st_Mmax_knm": st.get("Mmax_knm"),
        "st_shear_v_u": (st.get("shear") or {}).get("v_u"),
        "st_nm_ok": (st.get("nm_check") or {}).get("ok"),
        "st_crack_w": (st.get("crack") or {}).get("w_mm"),
        "st_rho_ok": st.get("rho_ok"),
        "N_drag": st.get("N_drag_kn"),
        "as_uplift": st.get("as_uplift_req_mm2"),
    }
    return fp


def main():
    out = {}
    for key, payload in GOLDEN_PAYLOADS.items():
        resp = index._compute_all(json.loads(json.dumps(payload)))
        blob = json.dumps(fingerprint(resp), sort_keys=True, allow_nan=False)
        out[key] = {"fingerprint": json.loads(blob),
                    "sha256": hashlib.sha256(blob.encode()).hexdigest()}
    dst = os.path.join(os.path.dirname(__file__), "golden_v330.json")
    with open(dst, "w") as fh:
        json.dump(out, fh, indent=2, sort_keys=True)
    print(json.dumps(out, indent=2, sort_keys=True))
    print("saved ->", dst)


if __name__ == "__main__":
    main()
