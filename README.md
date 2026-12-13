# Pile Design Suite Pro

Interactive geotechnical + structural design tool for **bored piles**, built with Streamlit.
Developed by **Eng. Wael Radwan** (v2.5).

## Features

- **Geotechnical capacity** (layered soil: sand / clay / rock)
  - Shaft friction: sand (Ks x sigma_v' x tan(delta), critical-depth cap), clay (alpha x Cu),
    rock sockets via **Rosenberg & Journeaux**, **Williams & Pells**, or simple adhesion,
    with RQD reduction.
  - Toe bearing: Nq (sand), Nc x Cu (clay), Ncr x quc scaled by RQD (rock).
  - Groundwater table effects on effective stress.
  - **Compression AND uplift (tension)** capacity, with actual FoS against applied loads.
- **Settlement** (serviceability): elastic shortening + tip + shaft contributions,
  using per-zone Es (socket-aware).
- **Lateral analysis**: Simplified (Reese-Matlock coefficients) or Numerical
  (Finite Difference with P-Delta), moment / shear / deflection diagrams.
- **Structural checks (BS 8110 style)**: working stress, ultimate axial capacity,
  N-M interaction diagram, min/max reinforcement, stirrup spacing, shear, crack width,
  and **uplift reinforcement (As_req = T x 2.0 / (0.85 fy))**.
- **Borehole import wizard** (Excel), soil library, socket analysis mode,
  project save/load as JSON, printable report.

## Run locally

```bash
pip install -r requirements.txt
streamlit run app.py
```

(or use `Run_App.bat` on Windows)

## Input notes

- Rock UCS (`Phi/Cu/quc` column for rock layers) units are selected in the sidebar
  (**MPa** default — matches the built-in library; kPa or kg/cm² also supported).
- Minimum reinforcement ratio is user-settable (BS 8110 absolute minimum 0.4%;
  Abu Dhabi practice for Ø600 piles with fy = 460 commonly requires 0.8%).
- Uplift load: enter the service tension load (kN); required geotech FoS on tension
  = FoS_geo x 1.5. Leave 0 if the pile carries no uplift.

## Version history

- **v2.5** — uplift load input + tension FoS / uplift-steel checks in analysis and report;
  rock UCS unit selector (MPa / kPa / kg/cm²); configurable min reinforcement ratio;
  per-zone settlement moduli; settlement s3 unit-bug fix; Williams & Pells method fix;
  actual FoS against applied tension load.
- **v2.4** — multi rock-socket methods (Adhesion / Williams-Pells / Rosenberg-Journeaux).
- **v2.3.x** — P-Delta lateral analysis, crack-width check, settlement improvements.

## Disclaimer

This tool is for preliminary design assistance by qualified engineers.
Always verify results against the applicable codes and project specifications.
