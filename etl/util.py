import hashlib
from datetime import datetime
from zoneinfo import ZoneInfo
from .config import TIMEZONE


def now_local():
    """Naive wall-clock in WIB, so API watermarks share the PMS clock convention."""
    return datetime.now(ZoneInfo(TIMEZONE)).replace(tzinfo=None)


def sha256_file(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            h.update(block)
    return h.hexdigest()