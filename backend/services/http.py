"""HTTP ra ngoài: timeout + thử lại khi lỗi tạm thời, không để lộ khoá trong thông báo lỗi."""
import time

import httpx

from services.errors import ServiceError

RETRY_STATUS = {408, 429, 500, 502, 503, 504}


def request(settings, method: str, url: str, *, service: str, attempts: int = 3, timeout: float = 120,
            **kwargs) -> httpx.Response:
    last = "không rõ"
    for attempt in range(attempts):
        try:
            response = httpx.request(method, url, timeout=httpx.Timeout(timeout, connect=20),
                                     follow_redirects=True, **kwargs)
        except httpx.ConnectError:
            last = "không kết nối được"
        except httpx.TimeoutException:
            last = "quá thời gian chờ"
            if method == "POST":  # không gửi lại vì có thể bị tính phí hai lần
                break
        except httpx.HTTPError as exc:
            last = type(exc).__name__
        else:
            if response.status_code < 400:
                return response
            last = f"HTTP {response.status_code}: {settings.scrub(response.text)[:300]}"
            if response.status_code not in RETRY_STATUS:
                break
        if attempt + 1 < attempts:
            time.sleep(1.5 * (attempt + 1))
    raise ServiceError("provider_error", f"{service}: {last}", 502)
