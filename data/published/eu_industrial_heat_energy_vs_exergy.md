# Verified EU27 Industrial Useful Heat: Energy vs. Accessible Exergy

Pure Layer 1-3 thermodynamic calculation from `SRC-IHEU` (IndustryHeat-EU v1.0.0, CC-BY-4.0) at `T0 = 20.0 C`. Zero COP or operating-hour assumptions.

- **Total useful industrial heat (`EU27`):** 1039.54 TWh_th across 53 sector-band streams
- **Missing-temperature (`F0`) steam & electric heat:** 549.25 TWh_th (**52.8%** of total useful heat lacks a published temperature band)
- **Temperature-banded useful heat:** 490.30 TWh_th; of this banded heat, **26.4%** (129.62 TWh_th, or **12.5%** of all useful heat) sits below `fx = 0.21` (`<= 100 C`)
- **Minimum accessible exergy across all bands:** >= 248.78 TWh_ex (open upper bound on `>1000 C` band)

| Temperature & Quality Band | Streams | Useful Heat (TWh_th) | Share (%) | Accessible Exergy (TWh_ex) |
| --- | ---: | ---: | ---: | ---: |
| `unspecified` | 23 | 549.25 | 52.8% | 0.00-0.00 |
| `>1000 C (fx >= 0.77)` | 7 | 251.89 | 24.2% | >= 193.89 |
| `20-100 C (fx = 0.00-0.21)` | 12 | 129.62 | 12.5% | 0.00-27.79 |
| `400-1000 C (fx = 0.56-0.77)` | 8 | 90.17 | 8.7% | 50.90-69.41 |
| `100-400 C (fx = 0.21-0.56)` | 3 | 18.62 | 1.8% | 3.99-10.51 |
