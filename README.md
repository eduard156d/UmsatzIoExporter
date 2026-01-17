# Umsatz.io Exporter

Werkzeug zum Export von Umsatz.io-Daten über die GraphQL API als JSON-Dateien. Enthält Sammel-Exporte (Deals, Pipelines, Stages, Contacts, Accounts ...) sowie Aktivitäten-/Notiz-Exporte pro Deal/Contact. Fehlerhafte IDs werden protokolliert.

## Anforderungen
- Python 3.10+
- Zugriff auf die Umsatz.io GraphQL API (API-Key)

## Installation
```powershell
python -m pip install -e .
```

## Konfiguration (ENV)
- `UMSATZ_API_KEY` (erforderlich): API-Key aus den Umsatz.io-Account-Settings  
  Beispiel (PowerShell, nur für die aktuelle Session):
  ```powershell
  $env:UMSATZ_API_KEY = "DEIN_API_KEY"
  ```
- `UMSATZ_API_URL` (optional): Standard `https://app.umsatz.io/graphql`
- `UMSATZ_EXPORT_DIR` (optional): Zielordner für Exporte, Standard `exports`

## Nutzung
Direkt:
```powershell
python src\umsatz_exporter\__main__.py
```

Oder (nach editable install):
```powershell
python -m umsatz_exporter
```

### Standard-Output-Dateien
(je nachdem, was in `src/umsatz_exporter/__main__.py` aktiviert ist)

- Basis
  - `exports/deals.json`
  - `exports/pipelines.json`
  - `exports/all-stages.json`
  - `exports/contacts.json`
  - `exports/accounts.json`
  - `exports/phone-call-activity-types.json`
- Deal-bezogen
  - `exports/deal-phone-call-activities.json`
  - `exports/deal-email-activities.json`
  - `exports/deal-notes.json`
- Contact-bezogen
  - `exports/contact-phone-call-activities.json`
  - `exports/contact-email-activities.json`
  - `exports/contact-notes.json`

### Ablauf-Empfehlung
1. Basis-Exporte erzeugen (Deals, Contacts, Pipelines, Stages, Accounts).
2. Aktivitäten/Notizen exportieren: diese Funktionen lesen die IDs aus `deals.json` bzw. `contacts.json`.

### Fehler-Logging
- Fehlgeschlagene Requests werden nach `exports/error.log` geschrieben (`<timestamp>\t<endpoint>\t<id>\t<error>`).

### Performance/Parallelität
- Per-ID Exporte nutzen `ThreadPoolExecutor` (`max_workers` ist parametrisierbar).
- GraphQL-Introspection wird gecacht, um Schema-Overhead zu minimieren.
- HTTP-Client nutzt Timeout/Retry-Logik (siehe `src/umsatz_exporter/client.py`).

## Wichtige Export-Funktionen (Python-API)
- `export_deals(...)`
- `export_pipelines(...)`
- `export_all_stages(...)`
- `export_contacts(...)`
- `export_accounts(...)` (inkl. `profile`)
- `export_phone_call_activity_types(...)`
- `export_deal_phone_call_activities(...)`
- `export_deal_email_activities(...)`
- `export_deal_notes(...)`
- `export_contact_phone_call_activities(...)`
- `export_contact_email_activities(...)`
- `export_contact_notes(...)`

## JSON-Daten-Schema (Export-Dateien)
Die Feldnamen orientieren sich an der API-Dokumentation (https://app.theneo.io/umsatz/umsatz-io-api) und am aktuell per GraphQL-Introspection verfügbaren Schema. Die Aufzählungen unten sind bewusst nicht abschließend: der Exporter schreibt automatisch alle Scalar/Enum-Felder des jeweiligen Typs (zusätzliche Felder können je nach API-Version/Tenant erscheinen).

### Allgemeine Regeln
- Jede Export-Datei ist ein JSON-Objekt mit genau einem Root-Key: dem GraphQL Query-Feld (z. B. `deals`, `dealNotes`).
- Der GraphQL Root-Wrapper `data` wird nicht exportiert (die Datei enthält direkt den Inhalt von `data.<query>`).
- Exportiert werden Felder, deren Leaf-Type `SCALAR` oder `ENUM` ist. Das schließt Custom-Scalars wie `JSONObject`/`JSON` ein (werden als beliebige JSON-Werte geschrieben).
- Nested Objects werden nicht rekursiv exportiert, um die Dateien flach zu halten. Ausnahmen:
  - `accounts.profile`
  - `EmailActivity.attachments` (falls im Schema vorhanden)
- Zeitstempel (`createdAt`, `updatedAt`, `activityTime`, ...) sind ISO-8601 Strings (UTC).
- IDs (`id`, `dealId`, `contactId`, `pipelineId`, ...) sind Strings (typischerweise UUIDs).
- Per-ID Exporte schreiben nur Einträge mit mindestens einem `item` in die Datei.

### Basis-Exporte

#### `exports/pipelines.json` (Query: `pipelines`)
Root (Shape):
```text
{ "pipelines": [ Pipeline, ... ] }
```

Pipeline (Auszug):
| Feld | Typ | Beschreibung | Verweise |
|---|---|---|---|
| `id` | string | Eindeutige Pipeline-ID | `deals.pipelineId`, `allStages.pipelineId` |
| `name` | string | Anzeigename der Pipeline | - |
| `dealsTotal` | number | Anzahl Deals in der Pipeline | - |

#### `exports/all-stages.json` (Query: `allStages`)
Root (Shape):
```text
{ "allStages": [ Stage, ... ] }
```

Stage (Auszug):
| Feld | Typ | Beschreibung | Verweise |
|---|---|---|---|
| `id` | string | Eindeutige Stage-ID | `deals.stageId` |
| `pipelineId` | string | Zugehörige Pipeline | `pipelines.id` |
| `name` | string | Anzeigename | - |
| `color` | string | Hex-Farbe (z. B. `#FF6900`) | - |
| `order` | number | Reihenfolge innerhalb der Pipeline | - |

#### `exports/deals.json` (Query: `deals`)
Root (Shape):
```text
{ "deals": [ Deal, ... ] }
```

Deal (Auszug):
| Feld | Typ | Beschreibung | Verweise |
|---|---|---|---|
| `id` | string | Eindeutige Deal-ID | wird in per-Deal Exporten als `dealId` verwendet |
| `name` | string | Deal-Name | - |
| `pipelineId` | string | Zugehörige Pipeline | `pipelines.id` |
| `stageId` | string | Aktuelle Stage | `allStages.id` |
| `contactId` | string/null | Verknüpfter Kontakt | `contacts.id` |
| `authorId` | string | Autor/Owner (Account) | `accounts.id` |
| `data` | object/any | Custom-Felder (`JSONObject`) | tenant-spezifisch, frei strukturiert |
| `isArchived` | boolean | Archiviert-Flag | - |
| `createdAt` | string | Erstellzeitpunkt | - |
| `updatedAt` | string | Letzte Änderung | - |

#### `exports/contacts.json` (Query: `contacts`)
Root (Shape):
```text
{ "contacts": [ Contact, ... ] }
```

Contact (Auszug):
| Feld | Typ | Beschreibung | Verweise |
|---|---|---|---|
| `id` | string | Eindeutige Contact-ID | wird in per-Contact Exporten als `contactId` verwendet |
| `authorId` | string | Autor/Owner (Account) | `accounts.id` |
| `data` | object/any | Custom-Felder (`JSONObject`) | tenant-spezifisch, frei strukturiert |
| `isArchived` | boolean | Archiviert-Flag | - |
| `createdAt` | string | Erstellzeitpunkt | - |
| `updatedAt` | string | Letzte Änderung | - |

#### `exports/accounts.json` (Query: `accounts`)
Root (Shape):
```text
{ "accounts": [ Account, ... ] }
```

Account (Auszug):
| Feld | Typ | Beschreibung | Verweise |
|---|---|---|---|
| `id` | string | Eindeutige Account-ID | wird als `authorId` referenziert |
| `role` | string | Rolle (z. B. `TenantAdmin`) | - |
| `createdAt` | string | Erstellzeitpunkt | - |
| `deletedAt` | string/null | Löschzeitpunkt | - |
| `profile` | object | Benutzerprofil (exportierte Ausnahme) | - |

Profile (Auszug):
| Feld | Typ | Beschreibung |
|---|---|---|
| `id` | string | Profil-ID |
| `firstName` | string | Vorname |
| `lastName` | string | Nachname |
| `email` | string | E-Mail-Adresse |
| `preferredLanguage` | string | Sprache (z. B. `de`) |
| `avatarUrl` | string/null | Avatar-URL |
| `isEmailBrandingEnabled` | boolean | Branding aktiv |

#### `exports/phone-call-activity-types.json` (Query: `phoneCallActivityTypes`)
Root (Shape):
```text
{ "phoneCallActivityTypes": [ PhoneCallActivityType, ... ] }
```

PhoneCallActivityType (Auszug):
| Feld | Typ | Beschreibung | Verweise |
|---|---|---|---|
| `id` | string | Typ-ID | `phoneCallActivityTypeId` in PhoneCallActivities |
| `label` | string | Label/Key | - |
| `category` | string | Kategorie | - |
| `domainType` | string | `global`/`tenant` | - |
| `order` | number | Sortierung | - |
| `isB2C` | boolean | B2C-Flag | - |
| `isInUse` | boolean | Wird genutzt | - |
| `kpiThresholds` | object/any | KPI-Schwellen (`JSONObject`) | Struktur hängt vom Typ ab |
| `createdAt` | string | Erstellzeitpunkt | - |
| `updatedAt` | string | Letzte Änderung | - |

### Deal-bezogene Exporte

#### `exports/deal-phone-call-activities.json` (Query: `dealPhoneCallActivities`)
Root (Shape):
```text
{ "dealPhoneCallActivities": [ { "dealId": "...", "items": [ PhoneCallActivity, ... ] }, ... ] }
```

PhoneCallActivity (Auszug):
| Feld | Typ | Beschreibung | Verweise |
|---|---|---|---|
| `id` | string | Aktivitäts-ID | - |
| `parentId` | string | Parent-ID | i. d. R. `deals.id` |
| `parentType` | string (optional) | Typ des Parents (`deal`) | wird nur geprüft, wenn vorhanden |
| `authorId` | string | Account des Autors | `accounts.id` |
| `description` | string | Inhalt (häufig Rich-Text als JSON-String) | - |
| `phoneCallResult` | string/enum | Ergebnis (z. B. `notReached`, `gatekeeper`) | - |
| `phoneCallActivityTypeId` | string | Aktivitäts-Typ | `phoneCallActivityTypes.id` |
| `phoneNumber` | string (optional) | Nummer/Label | - |
| `activityTime` | string | Zeitpunkt des Anrufs | - |
| `isPinned` | boolean (optional) | Pinned-Flag | - |
| `createdAt` | string | Erstellzeitpunkt | - |
| `updatedAt` | string | Letzte Änderung | - |

#### `exports/deal-email-activities.json` (Query: `dealEmailActivities`)
Root (Shape):
```text
{ "dealEmailActivities": [ { "dealId": "...", "items": [ EmailActivity, ... ] }, ... ] }
```

EmailActivity (Auszug):
| Feld | Typ | Beschreibung | Verweise |
|---|---|---|---|
| `id` | string | Aktivitäts-ID | - |
| `parentId` | string | Parent-ID | i. d. R. `deals.id` |
| `parentType` | string (optional) | Typ des Parents (`deal`) | wird nur geprüft, wenn vorhanden |
| `authorId` | string | Account des Autors | `accounts.id` |
| `description` | string | Inhalt/Notiz (häufig Rich-Text als JSON-String) | - |
| `emailAddress` | string/null | Primäre Adresse (API-spezifisch) | - |
| `subject` | string/null | Betreff | - |
| `from` | string/null | Absenderadresse | - |
| `to` | string[] | Empfänger | - |
| `cc` | string[] | CC | - |
| `bcc` | string[] | BCC | - |
| `status` | string/enum | Status (z. B. `PROTOCOL_EMAIL`) | - |
| `providerId` | string/null | Provider/Integration | - |
| `umsatzSignature` | boolean | Umsatz-Signatur aktiv | - |
| `attachments` | object[] (optional) | Anhänge (exportierte Ausnahme) | siehe Tabelle unten |
| `activityTime` | string | Zeitpunkt | - |
| `createdAt` | string | Erstellzeitpunkt | - |
| `updatedAt` | string | Letzte Änderung | - |

Attachment (Auszug):
| Feld | Typ | Beschreibung |
|---|---|---|
| `id` | string | Attachment-ID |
| `fileName` | string | Dateiname |
| `contentType` | string | MIME-Type |
| `extension` | string | Dateiendung |
| `size` | number | Größe |
| `emailActivityId` | string | Referenz auf `EmailActivity.id` |
| `createdAt` | string | Erstellzeitpunkt |
| `updatedAt` | string | Letzte Änderung |

#### `exports/deal-notes.json` (Query: `dealNotes`)
Root (Shape):
```text
{ "dealNotes": [ { "dealId": "...", "items": [ Note, ... ] }, ... ] }
```

Note (Auszug):
| Feld | Typ | Beschreibung | Verweise |
|---|---|---|---|
| `id` | string | Notiz-ID | - |
| `parentId` | string | Parent-ID | i. d. R. `deals.id` |
| `authorId` | string | Account des Autors | `accounts.id` |
| `description` | string | Notiztext (häufig Rich-Text als JSON-String) | - |
| `isPinned` | boolean | Pinned-Flag | - |
| `createdAt` | string | Erstellzeitpunkt | - |
| `updatedAt` | string | Letzte Änderung | - |

### Contact-bezogene Exporte

#### `exports/contact-phone-call-activities.json` (Query: `contactPhoneCallActivities`)
Root (Shape):
```text
{ "contactPhoneCallActivities": [ { "contactId": "...", "items": [ PhoneCallActivity, ... ] }, ... ] }
```

PhoneCallActivity: siehe Schema bei `deal-phone-call-activities.json` (mit `parentType == "contact"` und `parentId` i. d. R. `contacts.id`).

#### `exports/contact-email-activities.json` (Query: `contactEmailActivities`)
Root (Shape):
```text
{ "contactEmailActivities": [ { "contactId": "...", "items": [ EmailActivity, ... ] }, ... ] }
```

EmailActivity: siehe Schema bei `deal-email-activities.json` (mit `parentType == "contact"` und `parentId` i. d. R. `contacts.id`).

#### `exports/contact-notes.json` (Query: `contactNotes`)
Root (Shape):
```text
{ "contactNotes": [ { "contactId": "...", "items": [ Note, ... ] }, ... ] }
```

Note: siehe Schema bei `deal-notes.json` (mit `parentId` i. d. R. `contacts.id`).

### Referenzen (Kurzüberblick)
- `deals.pipelineId` -> `pipelines.id`
- `deals.stageId` -> `allStages.id`
- `allStages.pipelineId` -> `pipelines.id`
- `deals.contactId` -> `contacts.id`
- `*.authorId` -> `accounts.id`
- `*.phoneCallActivityTypeId` -> `phoneCallActivityTypes.id`
