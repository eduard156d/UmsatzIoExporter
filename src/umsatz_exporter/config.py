from dataclasses import dataclass
import json
import os

@dataclass(frozen=True)
class Settings:
    api_url: str
    api_key: str
    export_dir: str

    @staticmethod
    def from_env() -> "Settings":
        api_url = os.environ.get("UMSATZ_API_URL", "https://app.umsatz.io/graphql")
        api_key = os.environ.get("UMSATZ_API_KEY", "")
        export_dir = os.environ.get("UMSATZ_EXPORT_DIR", "exports")
        return Settings(
            api_url=api_url,
            api_key=api_key,
            export_dir=export_dir
        )
