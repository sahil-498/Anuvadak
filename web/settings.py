"""Development settings; production uses ``web.settings_production``."""
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from web.settings_common import *  # noqa: F403
