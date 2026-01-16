from pathlib import Path
import sys

if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from umsatz_exporter.client import UmsatzClient
from umsatz_exporter.config import Settings
from umsatz_exporter.export import export_deals, export_all_stages, export_pipelines, export_contacts, export_accounts


def main() -> None:
    settings = Settings.from_env()
    if not settings.api_key:
        raise SystemExit("UMSATZ_API_KEY is not set.")

    client = UmsatzClient(settings.api_url, settings.api_key)
    '''Export all data collections'''
    '''
    export_deals(client, Path(settings.export_dir) / "deals.json")
    export_pipelines(client, Path(settings.export_dir) / "pipelines.json")
    export_all_stages(client, Path(settings.export_dir) / "all-stages.json")
    export_contacts(client, Path(settings.export_dir) / "contacts.json")
    export_accounts(client, Path(settings.export_dir) / "accounts.json"))
    '''
    export_deals(client, Path(settings.export_dir) / "deals.json")


if __name__ == "__main__":
    main()
