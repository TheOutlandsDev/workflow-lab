"""Entry point for the disposable PostgreSQL-backed synthetic preview only."""
from __future__ import annotations

import os

from .main import create_app
from .postgres_repository import PostgresSyntheticRepository

socket_dir = os.getenv("TMO_SYNTHETIC_DB_SOCKET")
if not socket_dir:
    raise RuntimeError("a disposable private PostgreSQL socket is required")

app = create_app(store=PostgresSyntheticRepository(socket_dir))
