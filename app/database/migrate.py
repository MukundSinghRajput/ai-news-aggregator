"""Create database tables."""

from __future__ import annotations

import logging

from app.config import Settings
from app.database.base import Base, get_engine, init_engine
from app.database import models as _models  # noqa: F401 — register metadata

logger = logging.getLogger(__name__)


def migrate(settings: Settings) -> None:
    init_engine(settings)
    engine = get_engine()
    Base.metadata.create_all(bind=engine)
    logger.info("Database schema ensured (create_all)")
