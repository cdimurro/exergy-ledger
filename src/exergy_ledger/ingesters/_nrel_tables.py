"""Lookup tables for NREL thermal archive ingestion (FIPS, NAICS, temp bands)."""

from __future__ import annotations

_US_FIPS_STATE: dict[int, str] = {
    1: "AL",
    2: "AK",
    4: "AZ",
    5: "AR",
    6: "CA",
    8: "CO",
    9: "CT",
    10: "DE",
    11: "DC",
    12: "FL",
    13: "GA",
    15: "HI",
    16: "ID",
    17: "IL",
    18: "IN",
    19: "IA",
    20: "KS",
    21: "KY",
    22: "LA",
    23: "ME",
    24: "MD",
    25: "MA",
    26: "MI",
    27: "MN",
    28: "MS",
    29: "MO",
    30: "MT",
    31: "NE",
    32: "NV",
    33: "NH",
    34: "NJ",
    35: "NM",
    36: "NY",
    37: "NC",
    38: "ND",
    39: "OH",
    40: "OK",
    41: "OR",
    42: "PA",
    44: "RI",
    45: "SC",
    46: "SD",
    47: "TN",
    48: "TX",
    49: "UT",
    50: "VT",
    51: "VA",
    53: "WA",
    54: "WV",
    55: "WI",
    56: "WY",
}

_NAICS3_LABELS: dict[str, str] = {
    "311": "Food Manufacturing",
    "312": "Beverage and Tobacco Product Manufacturing",
    "313": "Textile Mills",
    "314": "Textile Product Mills",
    "315": "Apparel Manufacturing",
    "316": "Leather and Allied Product Manufacturing",
    "321": "Wood Product Manufacturing",
    "322": "Paper Manufacturing",
    "323": "Printing and Related Support Activities",
    "324": "Petroleum and Coal Products Manufacturing",
    "325": "Chemical Manufacturing",
    "326": "Plastics and Rubber Products Manufacturing",
    "327": "Nonmetallic Mineral Product Manufacturing",
    "331": "Primary Metal Manufacturing",
    "332": "Fabricated Metal Product Manufacturing",
    "333": "Machinery Manufacturing",
    "334": "Computer and Electronic Product Manufacturing",
    "335": "Electrical Equipment, Appliance, and Component Manufacturing",
    "336": "Transportation Equipment Manufacturing",
    "337": "Furniture and Related Product Manufacturing",
    "339": "Miscellaneous Manufacturing",
}

# Canonical 5-band temperature partition aligned with electrification.py tiers.
_TEMP_BANDS: tuple[tuple[str, str, float | None, float | None, bool], ...] = (
    ("<100 C", "lt100c", None, 100.0, True),
    ("100-200 C", "100-200c", 100.0, 200.0, False),
    ("200-400 C", "200-400c", 200.0, 400.0, False),
    ("400-1000 C", "400-1000c", 400.0, 1000.0, False),
    (">1000 C", "gt1000c", 1000.0, None, False),
)


def _classify_temp_band(
    temp_c: float,
) -> tuple[str, str, float | None, float | None, bool]:
    if temp_c < 100.0:
        return _TEMP_BANDS[0]
    if temp_c < 200.0:
        return _TEMP_BANDS[1]
    if temp_c < 400.0:
        return _TEMP_BANDS[2]
    if temp_c <= 1000.0:
        return _TEMP_BANDS[3]
    return _TEMP_BANDS[4]
