from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional

class SoilType(Enum):
    SAND = "رمل"
    CLAY = "طين"
    ROCK = "صخر"

class PileHeadType(Enum):
    FIXED = "رأس ثابت"
    FREE = "رأس حر"

class RockMethod(Enum):
    ADHESION = "التصاق بسيط (α)"
    WILLIAMS_PELLS = "Williams & Pells"
    ROSENBERG_JOURNEAUX = "Rosenberg & Journeaux"
    # v3.2: compute ALL published methods and adopt the MINIMUM socket
    # friction (worst case) - the procedure of the Excel methodology sheet
    # section 4.2.2 (0.361 / 0.300 / 0.375 N/mm2 -> adopted 0.300).
    COMPARATIVE_MIN = "مقارنة الطرق الثلاث (الأصغر)"

@dataclass
class Project:
    name: str = "مشروع جديد"
    job_number: str = "000"
    owner: str = ""
    consultant: str = ""
    contractor: str = ""
    location: str = ""

@dataclass
class SoilLayer:
    name: str = "طبقة"
    soil_type: SoilType = SoilType.SAND
    depth_top: float = 0.0      # m (Relative to ground level)
    depth_bottom: float = 5.0   # m
    # Parameters for Sand / Clay
    gamma: float = 18.0         # kN/m³
    phi: float = 30.0           # degree (for Sand)
    Cu: float = 50.0            # kPa (for Clay)
    Es: float = 25000.0         # kPa (Elastic Modulus)
    # Bearing coefficients
    Nq: float = 100.0           # for Sand
    Nc: float = 9.0             # for Clay
    # Adhesion / Lateral
    alpha: float = 0.5          # for Clay
    Ks: float = 1.0             # for Sand
    ignore_skin_friction: bool = False # For socket only analysis
    # Parameters for Rock
    # NOTE: 'quc' is stored internally in kg/cm2 (the geotech engine converts
    # x98.0665 to kPa). The app converts user units (kPa/MPa/kg-cm2) before
    # constructing this dataclass. (v2.5)
    quc: float = 10.0           # kg/cm2 internally
    rock_reduction_factor: float = 0.4 # alpha factor (e.g. 0.4 for Abu Dhabi)
    RQD: float = 0.5

    rock_method: RockMethod = RockMethod.ROSENBERG_JOURNEAUX

    # Phase 2 T3: optional nonlinear p-y / fd_linear per-layer overrides.
    # None = auto-derive in py_bridge (API RP 2A k table / eps50 bands /
    # cu 96 kPa model rule) - keeps saved v3.3.0 projects backward compatible.
    k_py: Optional[float] = None      # MN/m3 - sand initial subgrade modulus
    eps50: Optional[float] = None     # [-] - clay strain at 50% stress
    J: Optional[float] = None         # [-] - clay p-u slope factor (0.5/0.25)
    clay_model: str = "auto"          # auto | matlock | welch_reese

@dataclass
class PileGeometry:
    diameter: float = 700            # mm
    pile_length: float = 20.0        # m
    cut_off_level: float = 0.0       # m
    ground_level: float = 0.0        # m
    gwt_level: float = -5.0          # m
    cover: float = 75.0              # mm

    @property
    def toe_level(self):
        return self.cut_off_level - self.pile_length

@dataclass
class Reinforcement:
    bar_diameter: int = 16
    num_bars: int = 8
    stirrup_diameter: int = 8
    stirrup_spacing: int = 200

@dataclass
class Loads:
    working_vertical: float = 1000.0 # kN
    working_tension: float = 0.0     # kN service uplift load (v2.5)
    horizontal: float = 0.0          # kN
    moment_at_head: float = 0.0      # kN.m

@dataclass
class DesignOptions:
    fos_geotech: float = 3.0
    fos_structural: float = 1.5
    head_type: PileHeadType = PileHeadType.FIXED
    fcu: float = 40.0                # N/mm²
    fy: float = 460.0                # N/mm²
    E_concrete: float = 30000.0      # MN/m²
    nh: float = 5.0                  # MN/m³
    rho_min: float = 0.4             # min reinforcement ratio % (v2.5, BS 8110 Chart 14 guidance)
    out_of_position: float = 0.075   # m
    assumed_horizontal_pct: float = 0.03
    # v3.2.4: Gulf practice option for the lateral design moment - adds the
    # out-of-plumb P/75 lateral component to H_design (on top of the assumed
    # 3%P). Off by default; some municipalities/specifications require it.
    gulf_lateral: bool = False
    # v2.6: optional SEPARATE toe UCS used only for end bearing Qb, stored
    # internally in kg/cm2 like SoilLayer.quc (None = use the toe layer's UCS).
    # Excel methodology: shaft UCS 1500 kPa vs toe UCS 1590 kPa.
    quc_toe_override: Optional[float] = None
    # v3.2.6 Phase 1-b UPLIFT upgrades (peer-approved; master switch OFF by
    # default so the default run reproduces v3.2.5 exactly):
    uplift_upgrades: bool = False   # master switch (xi + cone + Kr + 0.9*W' + T*e)
    xi_sand: float = 0.75           # tension reduction factor, SAND layers (0.7-0.8)
    xi_clay: float = 1.0            # tension reduction factor, CLAY layers (default 1.0)
    tau_cone: float = 0.0           # optional adhesion on breakout cone surface (kPa);
                                    # 0 = cracked rock per Tomlinson (1994) - default
    gamma_concrete: float = 24.0    # kN/m3 for the net pile weight W' (submerged: -9.81)
