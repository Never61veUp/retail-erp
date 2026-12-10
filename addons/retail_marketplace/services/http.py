import logging
import time

import requests
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class MarketplaceHTTPError(UserError):
    def __init__(self, message, status_code=None, retry_after=None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


class MarketplaceTransport:
    def __init__(
        self,
        base_url,
        timeout=30,
        max_attempts=4,
        backoff=2.0,
        sleep=time.sleep,
    ):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.backoff = backoff
        self._sleep = sleep
        self.session = requests.Session()

    def _retry_after(self, response):
        for header in ("Retry-After", "X-RateLimit-Reset", "x-ratelimit-reset"):
            value = response.headers.get(header)
            if not value:
                continue
            try:
                return float(value)
            except (TypeError, ValueError):
                continue
        return None

    def request(self, method, path, **kwargs):
        url = f"{self.base_url}{path}"
        last_error = None
        for attempt in range(1, self.max_attempts + 1):
            retry_after = None
            try:
                response = self.session.request(
                    method, url, timeout=self.timeout, **kwargs
                )
            except requests.RequestException as error:
                last_error = MarketplaceHTTPError(str(error))
            else:
                status = response.status_code
                if status == 429 or status >= 500:
                    retry_after = self._retry_after(response)
                    last_error = MarketplaceHTTPError(
                        f"HTTP {status} from marketplace API",
                        status_code=status,
                        retry_after=retry_after,
                    )
                elif status >= 400:
                    raise MarketplaceHTTPError(
                        f"HTTP {status} from marketplace API: {response.text[:500]}",
                        status_code=status,
                    )
                else:
                    try:
                        return response.json()
                    except ValueError:
                        raise MarketplaceHTTPError(
                            "Marketplace API returned a non-JSON response"
                        )
            if attempt >= self.max_attempts:
                break
            delay = retry_after if retry_after is not None else self.backoff ** (attempt - 1)
            self._sleep(delay)
        raise last_error
