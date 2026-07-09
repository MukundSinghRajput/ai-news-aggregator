"""Load user profile from JSON file or defaults."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from app.config import Settings
from app.profile.models import Interest, Profile

logger = logging.getLogger(__name__)


def load_profile(settings: Settings) -> Profile:
    path = Path(settings.profile_path)
    if not path.exists():
        logger.warning("Profile file %s not found; using defaults", path)
        return Profile()

    raw = path.read_text(encoding="utf-8")
    data = json.loads(raw)
    profile = Profile.model_validate(data)
    logger.info("Loaded profile %r from %s", profile.name, path)
    return profile


def default_profile() -> Profile:
    return Profile(interests=Interest(keywords=[]))
