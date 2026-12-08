"""Settings"""

import os

from breeze.core.paths import data_dir
from breeze.core.user_settings import UserSettings

_user_settings = UserSettings().user_settings

DEBUG = os.environ.get("BREEZE_DEBUG", "").lower() in {"1", "true", "yes"}
# MISC APP SETTINGS
# data_dir() moves the data of older installs to the Breeze folder on first use
DATA_DIR_PATH = data_dir()
LOG_DIR_PATH = os.path.join(DATA_DIR_PATH, "logs")
TELEMETRY_DIR_PATH = os.path.join(DATA_DIR_PATH, "telemetry")
TELEMETRY_API = "https://mcscreator.altervista.org/telemetry/receiver.php"
PACKAGE_NAME = "breeze"
GITHUB_REPO = "ryoxzdevz-byte/Breeze-Server-Manager"
GITHUB_API_LATEST_RELEASE = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
GITHUB_RELEASES_URL = f"https://github.com/{GITHUB_REPO}/releases"
UPDATE_SOURCE_URL = f"https://github.com/{GITHUB_REPO}/archive/refs/heads/main.zip"

# DB
BACKEND = "json"
USER_SETTINGS_FILENAME = "user_settings.json"
USER_SETTINGS_PATH = os.path.join(DATA_DIR_PATH, "config")
USER_SETTINGS_FILE_PATH = os.path.join(USER_SETTINGS_PATH, USER_SETTINGS_FILENAME)

# TRANSLATION SETTINGS
DEFAULT_LANGUAGE = _user_settings.get("language", "en")
AVAILABLE_LANGAGUES = ["en", "it"]

# SERVERS SETTINGS (server management is handled by the breeze_core library)
SERVER_DIR_PATH = os.path.join(DATA_DIR_PATH, "servers")
SERVERS_JSON_PATH = os.path.join(DATA_DIR_PATH, "config", "servers.json")
JAR_VERSIONS_FILTER = "stable"  # "stable", "none"
MAX_LOG_LINES = 300
SERVER_STOP_TIMEOUT = 60  # seconds before a server that doesn't stop gets killed

# BACKUPS (archives are created by breeze_core in BACKUPS_DIR_PATH/<server id>/)
BACKUPS_DIR_PATH = os.path.join(DATA_DIR_PATH, "backups")
# Per-server app preferences (automatic backup override), keyed by server id
SERVER_PREFS_PATH = os.path.join(DATA_DIR_PATH, "config", "server_prefs.json")
# History of the server stats (players, CPU, RAM) for the trend charts (SQLite)
STATS_DB_PATH = os.path.join(DATA_DIR_PATH, "stats.db")
