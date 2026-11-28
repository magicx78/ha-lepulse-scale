"""Constants for the Lepulse Lescale F4 integration."""

from __future__ import annotations

import logging
from typing import Final

_LOGGER = logging.getLogger(__name__)

DOMAIN: Final = "lepulse_scale"
MANUFACTURER: Final = "Lepulse / ICOMON"
MODEL: Final = "Lescale F4 (FI2016LB)"

# BLE identifiers (16-bit UUIDs on the Bluetooth base UUID)
SERVICE_UUID: Final = "0000ffb0-0000-1000-8000-00805f9b34fb"
CHAR_WRITE_UUID: Final = "0000ffb1-0000-1000-8000-00805f9b34fb"
CHAR_LIVE_UUID: Final = "0000ffb2-0000-1000-8000-00805f9b34fb"
CHAR_RESULT_UUID: Final = "0000ffb3-0000-1000-8000-00805f9b34fb"
MANUFACTURER_ID: Final = 0x28AC

# Config entry / subentry keys
SUBENTRY_TYPE_PERSON: Final = "person"
CONF_HEIGHT: Final = "height"
CONF_BIRTH_YEAR: Final = "birth_year"
CONF_SEX: Final = "sex"
CONF_INITIAL_WEIGHT: Final = "initial_weight"
SEX_MALE: Final = "male"
SEX_FEMALE: Final = "female"

# Options
CONF_TOLERANCE: Final = "tolerance"
CONF_SEND_USER_DATA: Final = "send_user_data"
DEFAULT_TOLERANCE_KG: Final = 8.0
DEFAULT_SEND_USER_DATA: Final = True
MIN_TOLERANCE_KG: Final = 0.5
MAX_TOLERANCE_KG: Final = 20.0

# Connection heuristic (seconds); see README "Verbindungsstrategie"
RETRY_INTERVAL_MIN: Final = 30.0
RETRY_INTERVAL_MAX: Final = 600.0
WAKE_GAP: Final = 30.0
MIN_ATTEMPT_SPACING: Final = 10.0
COOLDOWN_AFTER_MEASUREMENT: Final = 120.0
POLICY_TICK: Final = 2.0  # presence poll; Home Assistant drops repeated identical packets
BURST_RETRY_SPACING: Final = 3.0  # pause before retrying a failed connect in the same burst
BURST_RETRIES: Final = 3
ADV_FRESH: Final = 15.0  # the scale advertises in ~13 s bursts; only connect inside one

# Session timing (seconds)
IDLE_TIMEOUT: Final = 20.0
SESSION_TIMEOUT: Final = 90.0
RESULT_GRACE: Final = 3.0
CONNECT_ATTEMPTS: Final = 4  # bleak-retry-connector default, used with one path
# Home Assistant re-ranks the proxies on every attempt and gives the next one a
# turn after two failures, so each extra connectable proxy needs two more attempts
CONNECT_ATTEMPTS_PER_EXTRA_PATH: Final = 2
CONNECT_ATTEMPTS_MAX: Final = 8
CONNECT_BUDGET: Final = 180.0  # hard cap on the whole connect phase
FAILURES_BEFORE_WARNING: Final = 3

# Plausibility gates
# Lighter weigh-ins (objects, pets) are ignored completely
MIN_PERSON_WEIGHT_KG: Final = 20.0
IMPEDANCE_MIN: Final = 200
IMPEDANCE_MAX: Final = 1200

STORAGE_VERSION: Final = 1
STORAGE_KEY: Final = f"{DOMAIN}.measurements"
