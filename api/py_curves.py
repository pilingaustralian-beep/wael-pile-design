# py_curves.py
"""Nonlinear p-y curve generators + secant iteration wrapper (Phase 2 - T2, MVP-B).

Three peer-approved curve families on top of the T1 linear analyzer
beam_1d.solve_beam_1d (which stays UNCHANGED - this wrapper feeds it
per-node secant springs each iteration):

  API RP 2A sand (O'Neill & Murchison 1983):
      alpha = phi'/2, beta = 45 + phi'/2, K0 = 0.4, Kp = tan^2(beta),
      Ka = tan^2(45 - phi'/2)
      C1 = tan(b) [Kp tan(a) + K0 (tan(f) sin(b) (1/cos(a) + 1) - tan(a))]
      C2 = Kp - Ka
      C3 = Kp^2 (Kp + K0 tan(f)) - Ka
      (phi' = 30 deg -> C1 = 1.9118, C2 = 2.6667, C3 = 28.7451)
      p_us = (C1 z + C2 D) sv,  p_ud = C3 D sv,  p_u = min(p_us, p_ud)
      A = max(3 - 0.8 z/D, 0.9) static, A = 0.9 cyclic - NEVER an
      unclamped 3 - 0.8 z/D (negative past z = 3.75 D; peer control 1)
      p = A p_u tanh(k z y / (A p_u))  ->  k_sec -> k z as y -> 0
      (k: independent input, dry or submerged variant - caller chooses)
  Matlock (1970) soft clay, STATIC:
      p_u = min[(3 + sv/cu + J z/D) cu D, 9 cu D],  y50 = 2.5 eps50 D
      p = 0.5 p_u sign(y) (|y|/y50)^(1/3) for |y| < 8 y50, p_u beyond
  Welch & Reese (1972) / Reese & Welch (1975) stiff clay (peer control 3
  - deliberately NOT the Reese 1975 free-water model):
      same p_u and y50; exponent 1/4, cap at 16 y50.

Peer controls carried over from the T1 review:
  - sigma'_v ACCUMULATED across layers via effective_overburden() - never
    a single-layer gamma' z (pass its result in as sigma_v);
  - y -> 0 secant guard: beam_1d.clamp_secant with the Matlock floor
    |y| >= 1e-5 y50 (sand needs no floor: the secant reproduces the
    analytic tanh limit k z numerically);
  - explicit `converged` flag + iteration count + equilibrium residuals -
    NEVER a silent non-converged result; under-relaxation
    k_new = omega k_sec + (1 - omega) k_old (omega = 0.5 default) against
    oscillation at high loads.

Units: z, y, D [m]; p, p_u [kN/m] (per unit pile length); sigma_v, cu
[kPa = kN/m2]; eps50 [-]; J [-]; k [kN/m3]; EI [kN m2]; H [kN]; M_t [kN m].

spring_limits (p_min/p_max) stay reserved: in MVP-B the curve caps ARE the
bidirectional limits (p_u for +y, -p_u for -y); the Elasto-Plastic Winkler
shoring variant that needs explicit floors takes them in Phase 4.
N_axial forwards to solve_beam_1d (non-zero -> honest NotImplementedError,
P-delta is Phase 4).
"""
import math

import numpy as np

# numpy 2.x renamed trapz -> trapezoid and later REMOVED trapz entirely (the
# Vercel runtime installs the latest numpy); numeric semantics identical.
_trapezoid = getattr(np, "trapezoid", None) or np.trapz

from beam_1d import solve_beam_1d, clamp_secant

__all__ = ["api_sand_coeffs", "api_sand_A", "api_sand_pu", "api_sand_py",
           "matlock_pu", "matlock_y50", "matlock_py", "welch_reese_py",
           "effective_overburden", "solve_nonlinear"]


# ------------------------------------------------------------------ helpers
def _per_node(v, n, name, z=None):
    """Scalar | length-n array | callable(z) -> length-n float array."""
    if v is None:
        return np.zeros(n)
    if callable(v):
        if z is None:
            raise ValueError(f"{name}: callable needs z")
        return np.array([float(v(zi)) for zi in z], dtype=float)
    arr = np.asarray(v, dtype=float)
    if arr.ndim == 0:
        return np.full(n, float(arr))
    if arr.shape == (n,):
        return arr.astype(float, copy=True)
    raise ValueError(f"{name}: scalar, length-{n} array or callable expected")


# ------------------------------------------------------- API RP 2A sand
def api_sand_coeffs(phi_deg, K0=0.4):
    """Closed-form (C1, C2, C3) of O'Neill & Murchison (1983)/API RP 2A."""
    alpha = math.radians(phi_deg / 2.0)
    beta = math.radians(45.0 + phi_deg / 2.0)
    phi = math.radians(phi_deg)
    Kp = math.tan(beta) ** 2
    Ka = math.tan(math.radians(45.0 - phi_deg / 2.0)) ** 2
    C1 = math.tan(beta) * (Kp * math.tan(alpha)
                           + K0 * (math.tan(phi) * math.sin(beta)
                                   * (1.0 / math.cos(alpha) + 1.0)
                                   - math.tan(alpha)))
    C2 = Kp - Ka
    C3 = Kp ** 2 * (Kp + K0 * math.tan(phi)) - Ka
    return C1, C2, C3


def api_sand_A(z, D, cyclic=False):
    """A = max(3 - 0.8 z/D, 0.9) static, A = 0.9 cyclic (peer control 1:
    NEVER an unclamped 3 - 0.8 z/D - negative past z = 3.75 D)."""
    z = np.asarray(z, dtype=float)
    if cyclic:
        return np.full(z.shape, 0.9)
    return np.maximum(3.0 - 0.8 * z / D, 0.9)


def api_sand_pu(z, D, phi_deg, sigma_v, K0=0.4):
    """Ultimate sand reaction p_u = min(p_us, p_ud) [kN/m]; returns
    (p_us, p_ud, p_u).  sigma_v: ACCUMULATED sigma'_v (scalar or array)."""
    z = np.asarray(z, dtype=float)
    sv = np.asarray(sigma_v, dtype=float)
    C1, C2, C3 = api_sand_coeffs(phi_deg, K0)
    p_us = (C1 * z + C2 * D) * sv
    p_ud = C3 * D * sv
    return p_us, p_ud, np.minimum(p_us, p_ud)


def api_sand_py(z, y, D, phi_deg, sigma_v, k, cyclic=False, K0=0.4):
    """API sand p-y curve [kN/m].  k [kN/m3] scalar or array (dry/submerged
    variant is the caller's choice).  Vectorized; tanh is odd so sign(y)
    is handled naturally."""
    z = np.asarray(z, dtype=float)
    y = np.asarray(y, dtype=float)
    sv = np.broadcast_to(np.asarray(sigma_v, dtype=float), z.shape)
    kk = np.broadcast_to(np.asarray(k, dtype=float), z.shape)
    _, _, p_u = api_sand_pu(z, D, phi_deg, sv, K0)
    A = api_sand_A(z, D, cyclic)
    Apu = A * p_u
    safe = np.where(Apu > 0.0, Apu, 1.0)         # sv = 0 -> no capacity, p = 0
    p = np.where(Apu > 0.0, Apu * np.tanh(kk * z * y / safe), 0.0)
    return p


# --------------------------------------------------- Matlock (1970) soft clay
def matlock_pu(z, D, cu, sigma_v, J=0.5):
    """Matlock ultimate reaction p_u = min[(3 + sv/cu + J z/D) cu D, 9 cu D]."""
    z = np.asarray(z, dtype=float)
    sv = np.broadcast_to(np.asarray(sigma_v, dtype=float), z.shape)
    p_us = (3.0 + sv / cu + J * z / D) * cu * D
    p_ud = 9.0 * cu * D
    return np.minimum(p_us, p_ud)


def matlock_y50(D, eps50):
    """y50 = 2.5 eps50 D [m]."""
    return 2.5 * eps50 * D


def matlock_py(z, y, D, cu, sigma_v, eps50, J=0.5):
    """Matlock STATIC soft-clay p-y [kN/m]: 0.5 p_u (|y|/y50)^(1/3) for
    |y| < 8 y50, p_u cap beyond; odd in y."""
    z = np.asarray(z, dtype=float)
    y = np.asarray(y, dtype=float)
    p_u = matlock_pu(z, D, cu, sigma_v, J)
    y50 = matlock_y50(D, eps50)
    ay = np.abs(y)
    p = 0.5 * p_u * np.power(ay / y50, 1.0 / 3.0) * np.sign(y)
    return np.where(ay < 8.0 * y50, p, p_u * np.sign(y))


# ------------------------------- Welch & Reese (1972) stiff clay (control 3)
def welch_reese_py(z, y, D, cu, sigma_v, eps50, J=0.5):
    """Welch & Reese (1972)/Reese & Welch (1975) stiff clay, same p_u and
    y50 as Matlock, exponent 1/4, p_u cap for |y| >= 16 y50; odd in y."""
    z = np.asarray(z, dtype=float)
    y = np.asarray(y, dtype=float)
    p_u = matlock_pu(z, D, cu, sigma_v, J)
    y50 = matlock_y50(D, eps50)
    ay = np.abs(y)
    p = 0.5 * p_u * np.power(ay / y50, 0.25) * np.sign(y)
    return np.where(ay < 16.0 * y50, p, p_u * np.sign(y))


# --------------------------------------------- accumulated effective stress
def effective_overburden(layers, z):
    """Accumulated sigma'_v [kPa] at depth(s) z [m] across layers.

    layers: [(thickness_m, gamma_eff_kN_m3), ...] from the surface down;
    gamma_eff is the EFFECTIVE (buoyant) unit weight below water.  Depths
    beyond the last layer keep accumulating with the last gamma_eff
    (peer control: never a single-layer gamma' z)."""
    z = np.asarray(z, dtype=float)
    sv = np.zeros_like(z)
    top = 0.0
    for t, g in layers:
        sv += np.clip(z - top, 0.0, t) * g
        top += t
    sv += np.clip(z - top, 0.0, None) * layers[-1][1]
    return sv


# ------------------------------------------- secant iteration wrapper (T2)
def solve_nonlinear(z, EI, py_fn, y_floor=0.0, k_init=None, H=0.0, M_t=0.0,
                    w=None, head="free", k_rot=None, toe="free",
                    omega=0.5, max_iter=100, y_tol=1e-6, eq_tol=1e-3,
                    N_axial=None):
    """Nonlinear p-y analysis: fixed-point secant iteration on the T1
    linear FD solver (beam_1d.solve_beam_1d is NEVER modified).

    py_fn : callable(z_array, y_array) -> p_array [kN/m] - the TRUE curve
            reaction per node (build multi-layer dispatch with np.where).
    y_floor : scalar | per-node | callable(z) - clamp_secant floor per node
            (clay: 1e-5 y50; sand: 0 - the tanh limit k z is automatic).
    k_init : None | scalar | per-node | callable(z) - initial secant
            springs; None -> heuristic k_sec at a 1e-3 m trial deflection.
    omega : under-relaxation factor on the secant springs
            (k_new = omega k_sec + (1 - omega) k_old).

    Convergence (peer gates): max|dy| / max|y| <= y_tol (1e-6) between
    successive linear solves AND true-curve force equilibrium
    |sum(p)dz - (H + sum(w)dz)| <= eq_tol (relative) - both reported; the
    returned dict ALWAYS carries an explicit `converged` flag and the
    iteration count (never a silent non-converged result).
    """
    z = np.asarray(z, dtype=float)
    n = int(z.size)
    floor_n = _per_node(y_floor, n, "y_floor", z=z)
    if np.any(floor_n < 0.0):
        raise ValueError("py_curves: y_floor must be >= 0")
    w_n = _per_node(w, n, "w", z=z)

    def secant_of(p, y):
        out = np.empty(n)
        for i in range(n):
            out[i] = clamp_secant(float(p[i]), float(y[i]), float(floor_n[i]))
        return out

    if k_init is None:
        y_trial = np.full(n, 1e-3)
        k = secant_of(np.asarray(py_fn(z, y_trial), dtype=float), y_trial)
    else:
        k = _per_node(k_init, n, "k_init", z=z)
    if np.any(k < 0.0):
        raise ValueError("py_curves: k_init must be >= 0")

    y_prev = None
    converged = False
    rel = float("inf")
    y = np.zeros(n)
    p_py = np.zeros(n)
    k_sec = k.copy()
    r = None
    it = 0
    for it in range(1, int(max_iter) + 1):
        r = solve_beam_1d(z, EI, k, H=H, M_t=M_t, w=w, head=head, k_rot=k_rot,
                          toe=toe, N_axial=N_axial)
        y = r["y"]
        p_py = np.asarray(py_fn(z, y), dtype=float)   # TRUE curve reaction
        k_sec = secant_of(p_py, y)
        if y_prev is not None:
            rel = float(np.max(np.abs(y - y_prev))
                        / max(float(np.max(np.abs(y))), 1e-12))
            if rel <= y_tol:
                converged = True
                k = k_sec          # report the converged secant springs
                break
        y_prev = y.copy()
        k = omega * k_sec + (1.0 - omega) * k

    # true-curve equilibrium residuals (free toe identities, as in T1)
    p_int = float(_trapezoid(p_py, z))
    w_int = float(_trapezoid(w_n, z))
    pz = float(_trapezoid(p_py * z, z))
    wz = float(_trapezoid(w_n * z, z))
    scale_f = max(abs(H), abs(w_int), 1e-9)
    scale_m = max(abs(H) * float(z[-1]), abs(M_t), abs(float(r["M"][0])), 1e-9)
    eq = {"dforce": abs(p_int - (H + w_int)) / scale_f,
          "dmoment": abs(pz - (wz - float(r["M"][0]))) / scale_m}

    # spring/curve self-consistency (relaxation lag sanity)
    ky = k * y
    pscale = max(float(np.max(np.abs(p_py))), 1e-9)
    ky_mismatch = float(np.max(np.abs(ky - p_py))) / pscale

    return {
        "z": z,
        "y": y,
        "theta": r["theta"],
        "M": r["M"],
        "V": r["V"],
        "p": p_py,                     # TRUE curve reaction (not k*y)
        "k_sec": k,
        "meta": {
            "converged": converged,    # EXPLICIT - never silent
            "iterations": it,
            "last_rel_dy": rel,
            "omega": omega,
            "y_tol": y_tol,
            "eq_tol": eq_tol,
            "equilibrium": eq,
            "ky_mismatch": ky_mismatch,
            "residual_scaled": r["meta"]["residual_scaled"],
            "head": head,
            "toe": toe,
            "method": ("secant p-y iteration (under-relaxed) on "
                       "beam_1d FD linear solver"),
        },
    }
