import os
from pathlib import Path


STORAGE_ROOT = Path(
    os.getenv("STORAGE_ROOT")
    or os.getenv("PREFECT_STORAGE_ROOT")
    or "/opt/prefect/data/desktop/external"
)
