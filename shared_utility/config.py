import os
from pathlib import Path


STORAGE_ROOT = Path(
    os.getenv("STORAGE_ROOT")
    or os.getenv("AIRFLOW_VAR_STORAGE_ROOT")
    or "/opt/airflow/data/desktop/external"
)
