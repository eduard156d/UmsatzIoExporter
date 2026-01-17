from pathlib import Path
import json
import sys

if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from umsatz_exporter.client import UmsatzClient
from umsatz_exporter.config import Settings
from umsatz_exporter.export import (
    export_accounts,
    export_all_stages,
    export_contacts,
    export_phone_call_activity_types,
    export_deal_phone_call_activities,
    export_deal_email_activities,
    export_deal_notes,
    export_contact_phone_call_activities,
    export_contact_email_activities,
    export_contact_notes,
    export_deals,
    export_pipelines,
)


def main() -> None:
    settings = Settings.from_env()
    if not settings.api_key:
        raise SystemExit(
            "UMSATZ_API_KEY is not set. Beispiel (PowerShell): "
            "$env:UMSATZ_API_KEY = \"DEIN_API_KEY\""
        )

    client = UmsatzClient(settings.api_url, settings.api_key)

    deals = None
    contacts = None
    '''Export all data collections'''
    
    deals = export_deals(client, Path(settings.export_dir) / "deals.json")
    export_pipelines(client, Path(settings.export_dir) / "pipelines.json")
    export_all_stages(client, Path(settings.export_dir) / "all-stages.json")
    contacts = export_contacts(client, Path(settings.export_dir) / "contacts.json")
    export_accounts(client, Path(settings.export_dir) / "accounts.json")
    export_phone_call_activity_types(client, Path(settings.export_dir) / "phone-call-activity-types.json")
    

    if deals is None:
        deals_path = Path(settings.export_dir) / "deals.json"
        if not deals_path.exists():
            raise SystemExit("deals.json not found. Run export_deals first.")

        with deals_path.open("r", encoding="utf-8") as f:
            deals_payload = json.load(f)

        deals = deals_payload.get("deals") or []

    deal_ids = [d.get("id") or d.get("_id") for d in deals if isinstance(d, dict)]
    deal_ids = [deal_id for deal_id in deal_ids if deal_id]
    # deal_ids = deal_ids[:500]
    # deal_ids = deal_ids[-100:]
    # deal_ids = ['b5b7b0d0-81df-4c04-b1f6-78c9807b45f8']
    

    export_deal_phone_call_activities(
        client,
        deal_ids,
        Path(settings.export_dir) / "deal-phone-call-activities.json",
    )
    
    export_deal_email_activities(
        client,
        deal_ids,
        Path(settings.export_dir) / "deal-email-activities.json",
    )

    export_deal_notes(
        client,
        deal_ids,
        Path(settings.export_dir) / "deal-notes.json",
    )

    if contacts is None:
        contacts_path = Path(settings.export_dir) / "contacts.json"
        if not contacts_path.exists():
            raise SystemExit("contacts.json not found. Run contacts first.")

        with contacts_path.open("r", encoding="utf-8") as f:
            contacts_payload = json.load(f)

        contacts = contacts_payload.get("contacts") or []

    contact_ids = [c.get("id") or c.get("_id") for c in contacts if isinstance(c, dict)]
    contact_ids = [contact_id for contact_id in contact_ids if contact_id]
    #contact_ids = contact_ids[:500]
    #contact_ids = contact_ids[-50:]
    # contact_ids = ['66aa3646-5ac4-4415-9422-802b8b029728']

    export_contact_phone_call_activities(
        client,
        contact_ids,
        Path(settings.export_dir) / "contact-phone-call-activities.json",
    )


    export_contact_email_activities(
        client,
        contact_ids,
        Path(settings.export_dir) / "contact-email-activities.json",
    )

    # Export contact notes eigentlich nicht notwendig, da alle Notizen in deal notes enthalten sind
    export_contact_notes(
        client,
        contact_ids,
        Path(settings.export_dir) / "contact-notes.json",
    )
    

if __name__ == "__main__":
    main()
