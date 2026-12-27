# beam_1d.py
"""Shared 1D finite-difference lateral pile analyzer (Phase 2 - T1, MVP-A).

ONE general FD beam-on-Winkler-foundation solver that everything in Phase 2
and Phase 4 reuses (peer-approved plan):

    E*I * d4y/dz4 + k(z) * y = w(z)      (+ sign: y in the load direction)

  - MVP-A (this file): LINEAR multi-layer Winkler, any L/T, head
    FIXED / FREE / partially restrained (rotational spring k_rot), applied
    head shear H and moment M_t, distributed transverse load w(z),
    toe free / pinned.
  - MVP-B (T2): nonlinear p-y curves via secant iteration ON THIS SOLVER
    (per-node secant k_i = p_i/y_i, see "T2 hooks" below).
  - Phase 4 (shoring): Elasto-Plastic Winkler / staged excavation - the
    signature already carries EI[], w[] (active + water pressures), the
    limited bidirectional spring slot (p_min/p_max) and N_axial[] (peer
    control 4), so the shoring solver reuses this file unmodified.

Peer controls baked in from the Phase-2 plan review:
  1. (T2) API RP 2A sand coefficient A = max(3.0 - 0.8*z/D, 0.9) static,
     A = 0.9 cyclic - NEVER an unclamped 3.0 - 0.8 z/D (negative past
     z = 3.75 D); sigma'_v ACCUMULATED across layers (never single-layer
     gamma'*z) for both sand and clay curve generators.
  2. (T2, guard shipped here) secant stiffness diverges as y -> 0: the
     deflection used in k_sec = p/y is floored (|y| >= 1e-5*y50 for
     Matlock soft clay; for sand the analytic k*z tanh limit as y -> 0) -
     clamp_secant() below; EVERY solve returns an explicit `converged`
     flag plus residuals - never a silent non-converged result.
  3. (T2) stiff clay model: Welch & Reese (1972) / Reese & Welch (1975),
     monotonic smooth, exponent 1/4 (NOT the Reese 1975 free-water model
     with its sharp post-peak softening).
  4. (shipped here) Phase-4-ready signature: EI[], w[], N_axial[],
     spring_limits (validated, reserved - honest NotImplementedError).

Conventions (verified against the Hetenyi 1946 closed forms and the
approved Reese & Matlock FD tables - see scripts/test_beam_1d_gates.py):
  z measured DOWNWARD from the pile head (node 0 = head); y, H, w in the
  load direction (+); M(z) = EI*y'';  V(z) = EI*y'''  with V(0) = +H;
  M_t > 0 drives the head in +y;  p(z) = k(z)*y(z) is the soil reaction
  intensity (kN/m) OPPOSING the deflection.
  Units: z [m], EI [kN*m2], k [kN/m2] (= kN per m of pile length per m of
  deflection), n_h [kN/m3] -> k(z) = n_h*z, w [kN/m], H [kN], M_t [kN*m],
  k_rot [kN*m/rad].  T (sand) = (EI/n_h)^(1/5); beta (constant k) =
  (k/(4EI))^(1/4) - both computed by the CALLER for coefficient work.

FD scheme (all stencils from the same O(h**2) family, exact on cubics):
  y4  = ( y[i-2] - 4y[i-1] + 6y[i] - 4y[i+1] + y[i+2]) / h**4
  y2  = ( y[i-1] - 2y[i] + y[i+1]) / h**2
  y3  = (-y[i-2] + 2y[i-1] - 2y[i+1] + y[i+2]) / (2*h**3)
Boundary conditions are written as TWO EXTRA EQUATIONS per end on virtual
nodes y[-2], y[-1], y[n], y[n+1] (square (n+4) x (n+4) system - no manual
elimination, the virtual node values come back from the solve and are used
directly for M/V at the two end nodes):
  head free:    y[-1] - 2y[0] + y[1] = M_t*h^2/EI          (M(0) = M_t)
  head fixed:   y[-1] - y[1] = 0                            (theta(0) = 0)
  head partial: 2EI*(y[-1] - 2y[0] + y[1]) + k_rot*h*(y[1] - y[-1])
                 = 2*M_t*h**2        (M(0) = M_t - k_rot*theta(0))
  all heads:   -y[-2] + 2y[-1] - 2y[1] + y[2] = 2*H*h^3/EI  (V(0) = +H)
  toe free:     y[n] - 2y[n-1] + y[n-2] = 0                 (M(L) = 0)
               -y[n-3] + 2y[n-2] - 2y[n] + y[n+1] = 0      (V(L) = 0)
  toe pinned:   y[n-1] = 0  and M(L) = 0 (tip support + moment release).

T2 hooks (NOT in this commit - structure only, peer plan):
  solve_nonlinear(py_curve, ...) iterates solve_beam_1d with per-node
  secant springs: k_i = clamp_secant(p_i, y_i, y_floor_i) where py_curve
  returns p_i for the trial y_i; p_min/p_max limits come from
  spring_limits; convergence declared only when max|dy| < tol with the
  `converged` flag + iteration count returned (control 2 - no silent
  non-converged output).  Curve generators (Matlock 1970 soft clay,
  Welch & Reese 1972 stiff clay, API/O'Neill & Murchison 1983 sand with
  the clamped A and accumulated sigma'_v) are T2 deliverables.
"""
import math

import numpy as np

# numpy 2.x renamed trapz -> trapezoid and later REMOVED trapz entirely (the
# Vercel runtime installs the latest numpy); numeric semantics identical.
_trapezoid = getattr(np, "trapezoid", None) or np.trapz

__all__ = ["solve_beam_1d", "clamp_secant", "HEAD_MODES", "TOE_MODES"]

HEAD_MODES = ("free", "fixed", "partial")
TOE_MODES = ("free", "pinned")


def clamp_secant(p, y, y_floor):
    """Secant spring stiffness k_sec = p/y with the peer's y->0 guard.

    k_sec = p/y diverges as y -> 0 and would wreck the T2 iteration
    matrix.  The deflection used in the denominator is floored at
    y_floor (caller passes e.g. 1e-5*y50 for Matlock clay, or the
    analytic k*z tanh limit equivalent for sand).  Sign is preserved so
    two-sided (loading/unloading) springs behave symmetrically.
    """
    ay = abs(y)
    if ay == 0.0:
        return 0.0
    if ay <= y_floor:
        return p / math.copysign(y_floor, y)
    return p / y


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


def solve_beam_1d(z, EI, k, H=0.0, M_t=0.0, w=None, head="free", k_rot=None,
                  toe="free", N_axial=None, spring_limits=None):
    """Linear multi-layer Winkler lateral pile analysis (MVP-A core).

    Parameters
    ----------
    z : node coordinates from the pile head DOWNWARD [m], uniform spacing.
    EI : scalar or per-node flexural stiffness [kN*m2] (stepped sections
         allowed - Phase 4 composite walls).
    k : scalar | per-node | callable(z) subgrade reaction modulus [kN/m2].
    H : lateral shear applied at the head [kN] (V(0) = H).
    M_t : applied head moment [kN*m] (M(0) = M_t, free/partial heads; a
          fixed head absorbs it - pass H only, per the approved tables).
    w : None | scalar | per-node | callable(z) distributed transverse load
        [kN/m], +y direction (Phase 4 active/water pressures).
    head : "free" | "fixed" | "partial" (partial needs k_rot > 0 [kN*m/rad];
            k_rot = 0 is exactly "free", k_rot -> inf is "fixed").
    toe : "free" (M(L)=V(L)=0, standard pile) | "pinned" (y(L)=0, M(L)=0).
    N_axial : RESERVED for Phase 4 P-delta - must be None or all zeros in
              MVP-A (honest NotImplementedError otherwise, no silent ignore).
    spring_limits : RESERVED for MVP-B/Phase 4 limited bidirectional springs
              (p_min, p_max) - NotImplementedError if provided.

    Returns a dict: z, y, theta, M, V, p (per-node arrays), plus meta with
    `converged` (always True for the direct linear solve - the flag exists
    so T2/Phase 4 callers can rely on a uniform contract), the scaled
    linear-system residual and the global equilibrium residuals
    (free toe: sum(p)*dz = H + sum(w)*dz and sum(p*z)*dz = sum(w*z)*dz - M(0),
    both from M'' = w - p integrated over the free-tipped beam).
    """
    # ---------------- validation (no silent nonsense) ----------------
    z = np.asarray(z, dtype=float)
    n = int(z.size)
    if n < 6:
        raise ValueError("beam_1d: need at least 6 nodes")
    h = float(z[1] - z[0])
    if not np.all(np.diff(z) > 0):
        raise ValueError("beam_1d: z must be strictly increasing")
    if h <= 0.0:
        raise ValueError("beam_1d: z must be increasing")
    if n > 1 and np.max(np.abs(np.diff(z) - h)) > 1e-9 * max(h, 1.0):
        raise ValueError("beam_1d: z must be uniformly spaced (MVP-A)")
    if head not in HEAD_MODES:
        raise ValueError(f"beam_1d: head must be one of {HEAD_MODES}")
    if toe not in TOE_MODES:
        raise ValueError(f"beam_1d: toe must be one of {TOE_MODES}")
    if head == "partial":
        if k_rot is None or not np.isfinite(k_rot) or k_rot < 0.0:
            raise ValueError("beam_1d: head='partial' needs finite k_rot >= 0")
    elif k_rot is not None:
        raise ValueError("beam_1d: k_rot is only used with head='partial'")

    EI_n = _per_node(EI, n, "EI")
    if np.any(EI_n <= 0.0):
        raise ValueError("beam_1d: EI must be positive everywhere")
    k_n = _per_node(k, n, "k", z=z)
    if np.any(k_n < 0.0):
        raise ValueError("beam_1d: k must be >= 0 everywhere")
    w_n = _per_node(w, n, "w", z=z)

    if N_axial is not None:
        na = _per_node(N_axial, n, "N_axial")
        if np.any(np.abs(na) > 0.0):
            raise NotImplementedError(
                "beam_1d: non-zero N_axial (P-delta effects) arrives with "
                "Phase 4 - MVP-A accepts None/0 only")
    if spring_limits is not None:
        raise NotImplementedError(
            "beam_1d: limited bidirectional springs (p_min/p_max) arrive "
            "with MVP-B (T2) / Phase 4 shoring - MVP-A springs are linear "
            "and unbounded")

    # ---------------- assemble the square (n+4) system ----------------
    # unknown vector: y[-2], y[-1], y[0..n-1], y[n], y[n+1]  (column = j + 2)
    m = n + 4
    A = np.zeros((m, m))
    b = np.zeros(m)

    def col(j):
        return j + 2

    for i in range(n):
        c = EI_n[i] / h ** 4
        for j, cf in ((i - 2, 1.0), (i - 1, -4.0), (i, 6.0), (i + 1, -4.0),
                      (i + 2, 1.0)):
            A[i, col(j)] += c * cf
        A[i, col(i)] += k_n[i]
        b[i] = w_n[i]

    # head row 1 - moment / rotation
    r = n
    EI0 = EI_n[0]
    if head == "free":
        A[r, col(-1)] = 1.0
        A[r, col(0)] = -2.0
        A[r, col(1)] = 1.0
        b[r] = M_t * h * h / EI0
    elif head == "fixed":
        A[r, col(-1)] = 1.0
        A[r, col(1)] = -1.0
    else:  # partial: 2EI*(y[-1]-2y[0]+y[1]) + k_rot*h*(y[1]-y[-1]) = 2*M_t*h^2
        A[r, col(-1)] = 2.0 * EI0 + k_rot * h
        A[r, col(0)] = -4.0 * EI0
        A[r, col(1)] = 2.0 * EI0 - k_rot * h
        b[r] = 2.0 * M_t * h * h
    # head row 2 - shear: -y[-2] + 2y[-1] - 2y[1] + y[2] = 2*H*h^3/EI
    r = n + 1
    A[r, col(-2)] = -1.0
    A[r, col(-1)] = 2.0
    A[r, col(1)] = -2.0
    A[r, col(2)] = 1.0
    b[r] = 2.0 * H * h ** 3 / EI0
    # toe rows
    if toe == "free":
        r = n + 2  # M(L) = 0
        A[r, col(n)] = 1.0
        A[r, col(n - 1)] = -2.0
        A[r, col(n - 2)] = 1.0
        r = n + 3  # V(L) = 0
        A[r, col(n - 3)] = -1.0
        A[r, col(n - 2)] = 2.0
        A[r, col(n)] = -2.0
        A[r, col(n + 1)] = 1.0
    else:  # pinned: y(L) = 0 with M(L) = 0
        r = n + 2
        A[r, col(n - 1)] = 1.0
        r = n + 3
        A[r, col(n)] = 1.0
        A[r, col(n - 1)] = -2.0
        A[r, col(n - 2)] = 1.0

    # row scaling (BC rows carry O(1) coefficients vs EI/h^4 ~ 1e11 interior)
    row_scale = np.max(np.abs(A), axis=1)
    row_scale[row_scale == 0.0] = 1.0
    A_s = A / row_scale[:, None]
    b_s = b / row_scale

    yv = np.linalg.solve(A_s, b_s)
    residual = float(np.max(np.abs(A_s @ yv - b_s)))

    # ---------------- post-processing (virtuals included) ----------------
    y = yv[2:n + 2]
    theta = (yv[3:n + 3] - yv[1:n + 1]) / (2.0 * h)
    M = EI_n * (yv[1:n + 1] - 2.0 * yv[2:n + 2] + yv[3:n + 3]) / h ** 2
    V = EI_n * (-yv[0:n] + 2.0 * yv[1:n + 1] - 2.0 * yv[3:n + 3]
                + yv[4:n + 4]) / (2.0 * h ** 3)
    p = k_n * y

    # global equilibrium residuals (exact identities for the free toe)
    if toe == "free":
        p_int = float(_trapezoid(p, z))
        w_int = float(_trapezoid(w_n, z))
        pz = float(_trapezoid(p * z, z))
        wz = float(_trapezoid(w_n * z, z))
        scale_f = max(abs(H), abs(w_int), 1e-9)
        scale_m = max(abs(H) * float(z[-1]), abs(M_t), abs(float(M[0])), 1e-9)
        eq = {"dforce": abs(p_int - (H + w_int)) / scale_f,
              "dmoment": abs(pz - (wz - float(M[0]))) / scale_m}
    else:
        eq = {"dforce": None, "dmoment": None}  # tip reactions not modelled

    return {
        "z": z,
        "y": y,
        "theta": theta,
        "M": M,
        "V": V,
        "p": p,
        "meta": {
            "converged": True,           # direct linear solve (uniform contract)
            "method": "FD 5-point linear, direct solve",
            "n": n,
            "h_m": h,
            "head": head,
            "k_rot": k_rot,
            "toe": toe,
            "residual_scaled": residual,
            "equilibrium": eq,
        },
    }
