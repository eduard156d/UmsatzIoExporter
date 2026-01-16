import json
import time
import urllib.error
import urllib.request

class UmsatzClient:
    def __init__(self, api_url: str, api_key: str):
        self.api_url = api_url
        self.api_key = api_key

    def execute(
        self,
        query: str,
        variables: dict | None = None,
        timeout: float = 30.0,
        max_retries: int = 3,
        retry_backoff: float = 1.5,
    ) -> dict:
        payload = {"query": query, "variables": variables or {}}
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.api_url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Basic {self.api_key}",
            },
            method="POST",
        )
        attempt = 0
        while True:
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", errors="replace")
                attempt += 1
                if exc.code in (502, 503, 504) and attempt <= max_retries:
                    time.sleep(retry_backoff ** attempt)
                    continue
                raise ValueError(f"HTTP {exc.code} from API: {body}") from exc
            except urllib.error.URLError as exc:
                attempt += 1
                if attempt <= max_retries:
                    time.sleep(retry_backoff ** attempt)
                    continue
                raise ValueError(f"Network error from API: {exc}") from exc
