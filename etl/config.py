import os
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()


def _req(key):
    val = os.getenv(key)
    if not val:
        raise RuntimeError(f"Missing required environment variable: {key}")
    return val


def _i(key, default):
    return int(os.getenv(key, str(default)))


TIMEZONE = os.getenv("TZ", "Asia/Jakarta")

PMS_DB = dict(host=os.getenv("PMS_DB_HOST", "localhost"),
              port=int(os.getenv("PMS_DB_PORT", "5432")),
              dbname=os.getenv("PMS_DB_NAME", "pms_db"),
              user=_req("PMS_DB_USER"), password=_req("PMS_DB_PASS"))

DW_DB = dict(host=os.getenv("DW_DB_HOST", "localhost"),
             port=int(os.getenv("DW_DB_PORT", "5432")),
             dbname=os.getenv("DW_DB_NAME", "dw_db"),
             user=_req("DW_DB_USER"), password=_req("DW_DB_PASS"))

PMS_SCHEMAS = [s.strip() for s in
               os.getenv("PMS_SCHEMA_LIST", "pms_p1,pms_p2,pms_p3,pms_p4,pms_p5").split(",")
               if s.strip()]

INITIAL_LOAD_FROM = datetime.fromisoformat(os.getenv("INITIAL_LOAD_FROM", "2013-01-01"))
WATERMARK_OVERLAP_MIN = _i("WATERMARK_OVERLAP_MIN", 5)
COPY_BATCH_ROWS = _i("COPY_BATCH_ROWS", 50000)
GUEST_HASH_SALT = _req("GUEST_HASH_SALT")

API_RETRY_MAX = _i("API_RETRY_MAX", 3)
API_RETRY_BACKOFF_SEC = _i("API_RETRY_BACKOFF_SEC", 2)
WEATHER_MIN_INTERVAL_MIN = _i("WEATHER_MIN_INTERVAL_MIN", 60)
FX_MIN_INTERVAL_MIN = _i("FX_MIN_INTERVAL_MIN", 1440)

OTA_INBOX_DIR = os.getenv("OTA_INBOX_DIR", "data/ota_inbox")
OTA_ARCHIVE_DIR = os.getenv("OTA_ARCHIVE_DIR", "data/ota_archive")
STATIC_DIR = os.getenv("STATIC_DIR", "data/static")

WEATHER_API_URL = os.getenv("WEATHER_API_URL", "https://api.open-meteo.com/v1/forecast")
WEATHER_ARCHIVE_URL = os.getenv("WEATHER_ARCHIVE_URL", "https://archive-api.open-meteo.com/v1/archive")
FX_API_URL = os.getenv("FX_API_URL", "https://api.frankfurter.app")

SMTP_HOST = os.getenv("SMTP_HOST", "localhost")
SMTP_PORT = _i("SMTP_PORT", 1025)
SMTP_USER = os.getenv("SMTP_USER") or None
SMTP_PASS = os.getenv("SMTP_PASS") or None
ALERT_EMAIL_TO = os.getenv("ALERT_EMAIL_TO", "admin@nusantarastay.id")
ALERT_EMAIL_FROM = os.getenv("ALERT_EMAIL_FROM", "etl-alerts@nusantarastay.id")
ALERT_THROTTLE_MIN = _i("ALERT_THROTTLE_MIN", 60)