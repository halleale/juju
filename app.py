"""Hosted entrypoint. Import the FastAPI app as a package so relative backend imports resolve."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.api import app

__all__ = ['app']
