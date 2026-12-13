"""Source ingesters for open datasets, deterministic physical references, and local adapters."""

from .doe_itac import ingest_doe_itac
from .egrid import ingest_egrid_2023
from .eia_seds import ingest_eia_seds
from .ember import ingest_ember_yearly
from .eurostat import ingest_eurostat_nrg_bal
from .industry_heat_eu import ingest_industry_heat_eu
from .local_telemetry import ingest_heapo_csv, ingest_xai4heat_csv, ingest_xai4heat_zip
from .nrel_thermal import ingest_nrel_thermal_archive, ingest_nrel_thermal_csv
from .reference_physics import build_reference_physics_records
from .restricted_adapters import ingest_energy_institute_csv, ingest_iea_balances_csv

__all__ = [
    "build_reference_physics_records",
    "ingest_doe_itac",
    "ingest_egrid_2023",
    "ingest_eia_seds",
    "ingest_ember_yearly",
    "ingest_energy_institute_csv",
    "ingest_eurostat_nrg_bal",
    "ingest_heapo_csv",
    "ingest_iea_balances_csv",
    "ingest_industry_heat_eu",
    "ingest_nrel_thermal_archive",
    "ingest_nrel_thermal_csv",
    "ingest_xai4heat_csv",
    "ingest_xai4heat_zip",
]
