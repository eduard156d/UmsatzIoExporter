from pathlib import Path
import json

from .client import UmsatzClient

INTROSPECT_TYPE_QUERY = """
query TypeInfo($name: String!) {
  __type(name: $name) {
    name
    kind
    fields {
      name
      type {
        kind
        name
        ofType {
          kind
          name
          ofType {
            kind
            name
            ofType {
              kind
              name
            }
          }
        }
      }
    }
    inputFields {
      name
      type {
        kind
        name
        ofType {
          kind
          name
          ofType {
            kind
            name
            ofType {
              kind
              name
            }
          }
        }
      }
    }
  }
}
"""


def export_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def run_export(client: UmsatzClient, query: str, variables: dict | None, out_path: Path) -> None:
    result = client.execute(query, variables)
    export_json(out_path, result)


def _introspect_type(client: UmsatzClient, type_name: str) -> dict | None:
    result = client.execute(INTROSPECT_TYPE_QUERY, {"name": type_name})
    return (result.get("data") or {}).get("__type")


def _unwrap_list_item_type(type_info: dict | None) -> str | None:
    current = type_info
    while current and current.get("kind") != "LIST":
        current = current.get("ofType")
    if not current:
        return None
    item = current.get("ofType")
    while item and item.get("kind") == "NON_NULL":
        item = item.get("ofType")
    return item.get("name") if item else None


def _select_list_field(fields: list[dict]) -> dict | None:
    preferred = ["items", "data", "nodes", "results"]
    name_map = {field.get("name"): field for field in fields}
    for name in preferred:
        field = name_map.get(name)
        if field and _unwrap_list_item_type(field.get("type")):
            return field
    for field in fields:
        if _unwrap_list_item_type(field.get("type")):
            return field
    return None


def _select_id_field(type_name: str, client: UmsatzClient) -> str:
    deal_type = _introspect_type(client, type_name)
    field_names = [f.get("name") for f in (deal_type or {}).get("fields", [])]
    if "id" in field_names:
        return "id"
    if "_id" in field_names:
        return "_id"
    return field_names[0] if field_names else "id"


def _pagination_mode(input_fields: list[dict]) -> tuple[str, str] | None:
    names = {f.get("name") for f in input_fields}
    if {"page", "perPage"} <= names:
        return ("page", "perPage")
    if {"page", "limit"} <= names:
        return ("page", "limit")
    if {"offset", "limit"} <= names:
        return ("offset", "limit")
    if {"skip", "take"} <= names:
        return ("skip", "take")
    return None


def export_deals(
    client: UmsatzClient,
    out_path: Path,
    page_size: int = 100,
    query: str | None = None,
) -> None:
    response_type = _introspect_type(client, "CRMDealResponse")
    if not response_type:
        raise ValueError("Could not introspect CRMDealResponse. Check API key or introspection access.")

    list_field = _select_list_field(response_type.get("fields", []))
    if not list_field:
        raise ValueError("Could not find a list field on CRMDealResponse.")

    item_type_name = _unwrap_list_item_type(list_field.get("type"))
    if not item_type_name:
        raise ValueError("Could not determine list item type for deals.")

    id_field = _select_id_field(item_type_name, client)

    pagination_type = _introspect_type(client, "PaginationInput")
    if not pagination_type:
        raise ValueError("Could not introspect PaginationInput.")

    pagination_fields = pagination_type.get("inputFields", [])
    pagination_mode = _pagination_mode(pagination_fields)
    if not pagination_mode:
        raise ValueError("Unsupported PaginationInput fields; expected page/perPage, page/limit, offset/limit, or skip/take.")

    page_field, size_field = pagination_mode
    if not query:
        query = f"""
query Deals($pagination: PaginationInput!) {{
  deals(pagination: $pagination) {{
    {list_field.get('name')} {{
      {id_field}
    }}
  }}
}}
"""

    all_deals: list[dict] = []
    pagination: dict[str, int] = {page_field: 1, size_field: page_size}
    variables: dict | None = {"pagination": pagination}

    while True:
        result = client.execute(query, variables)
        if "errors" in result:
            raise ValueError(f"GraphQL errors: {result['errors']}")

        deals = (result.get("data") or {}).get("deals")
        if isinstance(deals, dict):
            items = deals.get(list_field.get("name"))
            if not isinstance(items, list):
                raise ValueError("Unexpected deals list shape in GraphQL response.")
            all_deals.extend(items)
        elif isinstance(deals, list):
            all_deals.extend(deals)
            items = deals
        else:
            raise ValueError("Unexpected deals response shape in GraphQL response.")

        if not items:
            break

        if page_field in ("page",):
            pagination[page_field] += 1
        else:
            pagination[page_field] += page_size

    export_json(out_path, {"data": {"deals": all_deals}})
