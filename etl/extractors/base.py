import time
from abc import ABC, abstractmethod
from datetime import timedelta
import requests
from ..config import API_RETRY_MAX, API_RETRY_BACKOFF_SEC
from ..util import now_local


class BaseExtractor(ABC):
    name = "base"

    def __init__(self, writer, logger):
        self.writer = writer
        self.logger = logger
        self.run_id = logger.run_id

    @abstractmethod
    def extract(self) -> int:
        """Return number of rows written to staging."""


class ApiExtractor(BaseExtractor):
    """Still abstract: subclasses must implement extract()."""

    min_interval_min = 60

    def _throttled(self, key):
        last = self.logger.get_watermark(key)
        return last is not None and now_local() - last < timedelta(minutes=self.min_interval_min)

    def _touch(self, key):
        self.logger.propose_watermark(key, now_local())

    def _get_json(self, url, params=None, timeout=30):
        for attempt in range(1, API_RETRY_MAX + 1):
            try:
                resp = requests.get(url, params=params, timeout=timeout)
                resp.raise_for_status()
                return resp.json()
            except Exception:
                if attempt == API_RETRY_MAX:
                    raise
                time.sleep(API_RETRY_BACKOFF_SEC * 2 ** (attempt - 1))