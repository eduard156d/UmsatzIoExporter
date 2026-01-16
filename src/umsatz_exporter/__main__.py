from pathlib import Path
import sys

if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from umsatz_exporter.client import UmsatzClient
from umsatz_exporter.config import Settings
from umsatz_exporter.export import export_deals


def main() -> None:
    settings = Settings.from_env()
    if not settings.api_key:
        raise SystemExit("UMSATZ_API_KEY is not set.")

    out_path = Path(settings.export_dir) / "deals.json"
    client = UmsatzClient(settings.api_url, settings.api_key)
    export_deals(client, out_path)


if __name__ == "__main__":
    main()
