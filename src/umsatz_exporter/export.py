from pathlib import Path
import json
import threading
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed

from .client import UmsatzClient

_TYPE_CACHE: dict[str, dict | None] = {}
_TYPE_CACHE_LOCK = threading.Lock()

INTROSPECT_TYPE_QUERY = """
query TypeInfo($name: String!) {
  __type(name: $name) {
    name
    kind
    fields {
      name
      args {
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
    with _TYPE_CACHE_LOCK:
        if type_name in _TYPE_CACHE:
            return _TYPE_CACHE[type_name]
    result = client.execute(INTROSPECT_TYPE_QUERY, {"name": type_name})
    resolved = (result.get("data") or {}).get("__type")
    with _TYPE_CACHE_LOCK:
        _TYPE_CACHE[type_name] = resolved
    return resolved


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


def _list_item_kind(type_info: dict | None) -> str | None:
    current = type_info
    while current and current.get("kind") != "LIST":
        current = current.get("ofType")
    if not current:
        return None
    item = current.get("ofType")
    while item and item.get("kind") == "NON_NULL":
        item = item.get("ofType")
    return item.get("kind") if item else None


def _select_list_field(fields: list[dict]) -> dict | None:
    if not fields:
        return None
    preferred = ["activities", "phoneCallActivities", "items", "data", "nodes", "results"]
    name_map = {field.get("name"): field for field in fields}
    for name in preferred:
        field = name_map.get(name)
        if field and _list_item_kind(field.get("type")) in ("OBJECT", "INTERFACE", "UNION"):
            return field
    for field in fields:
        if _list_item_kind(field.get("type")) in ("OBJECT", "INTERFACE", "UNION"):
            return field
    return None


def _field_named_type(field: dict | None) -> dict | None:
    if not field:
        return None
    return _unwrap_named_type(field.get("type"))


def _select_nested_list_field(client: UmsatzClient, object_type: str) -> tuple[str | None, str | None]:
    obj = _introspect_type(client, object_type)
    if not obj:
        return (None, None)
    nested = _select_list_field((obj or {}).get("fields", []))
    if not nested:
        return (None, None)
    item_type_name = _unwrap_list_item_type(nested.get("type"))
    return (nested.get("name"), item_type_name)


def _extract_list_from_wrapper(wrapper: dict) -> list | None:
    for key in ("items", "data", "nodes", "results", "activities", "phoneCallActivities"):
        value = wrapper.get(key)
        if isinstance(value, list):
            return value
        if isinstance(value, dict) and "edges" in value:
            edges = value.get("edges")
            if isinstance(edges, list):
                return [edge.get("node") for edge in edges if isinstance(edge, dict) and edge.get("node")]
    edges = wrapper.get("edges")
    if isinstance(edges, list):
        return [edge.get("node") for edge in edges if isinstance(edge, dict) and edge.get("node")]
    return None


def _select_id_field(type_name: str, client: UmsatzClient) -> str:
    deal_type = _introspect_type(client, type_name)
    fields = (deal_type or {}).get("fields") or []
    if not isinstance(fields, list):
        return "id"
    field_names = [f.get("name") for f in fields]
    if "id" in field_names:
        return "id"
    if "_id" in field_names:
        return "_id"
    return field_names[0] if field_names else "id"


def _leaf_kind(type_info: dict | None) -> str | None:
    current = type_info
    while current and current.get("kind") in ("NON_NULL", "LIST"):
        current = current.get("ofType")
    return current.get("kind") if current else None


def _is_required(type_info: dict | None) -> bool:
    return (type_info or {}).get("kind") == "NON_NULL"


def _unwrap_named_type(type_info: dict | None) -> dict | None:
    current = type_info
    while current and current.get("kind") in ("NON_NULL", "LIST"):
        current = current.get("ofType")
    return current


def _type_to_gql(type_info: dict | None) -> str:
    if not type_info:
        return "String"
    kind = type_info.get("kind")
    name = type_info.get("name")
    of_type = type_info.get("ofType")
    if kind == "NON_NULL":
        return f"{_type_to_gql(of_type)}!"
    if kind == "LIST":
        return f"[{_type_to_gql(of_type)}]"
    return name or "String"


def _scalar_field_names(type_name: str, client: UmsatzClient) -> list[str]:
    if not type_name:
        return []
    deal_type = _introspect_type(client, type_name)
    fields = (deal_type or {}).get("fields") or []
    if not isinstance(fields, list):
        return []
    names: list[str] = []
    for field in fields:
        kind = _leaf_kind(field.get("type"))
        if kind in ("SCALAR", "ENUM"):
            names.append(field.get("name"))
    return names


def _query_field(client: UmsatzClient, field_name: str) -> dict | None:
    query_type = _introspect_type(client, "Query")
    for field in (query_type or {}).get("fields", []):
        if field.get("name") != field_name:
            continue
        return field
    return None


def _field_return_type(field: dict | None) -> dict | None:
    if not field:
        return None
    type_info = field.get("type")
    while type_info and type_info.get("kind") == "NON_NULL":
        type_info = type_info.get("ofType")
    return type_info


def _field_is_list(field: dict | None) -> bool:
    type_info = _field_return_type(field)
    return bool(type_info and type_info.get("kind") == "LIST")


def _query_field_type_name(client: UmsatzClient, field_name: str) -> str | None:
    field = _query_field(client, field_name)
    type_info = _field_return_type(field)
    return type_info.get("name") if type_info else None


def _query_field_list_item_type_name(field: dict | None) -> str | None:
    current = _field_return_type(field)
    while current and current.get("kind") != "LIST":
        current = current.get("ofType")
    if not current:
        return None
    item = current.get("ofType")
    while item and item.get("kind") == "NON_NULL":
        item = item.get("ofType")
    return item.get("name") if item else None


def _object_field_selection(client: UmsatzClient, object_type: str, field_name: str) -> str | None:
    parent_type = _introspect_type(client, object_type)
    fields = (parent_type or {}).get("fields", [])
    for field in fields:
        if field.get("name") != field_name:
            continue
        named = _unwrap_named_type(field.get("type"))
        if not named or named.get("kind") != "OBJECT":
            return None
        child_type = named.get("name")
        child_fields = _scalar_field_names(child_type, client)
        if not child_fields:
            return None
        child_block = "\n        ".join(child_fields)
        return f"{field_name} {{\n        {child_block}\n      }}"
    return None


def _required_args(field: dict) -> list[dict]:
    args = field.get("args") or []
    return [arg for arg in args if _is_required(arg.get("type"))]


def _resolve_query_field(client: UmsatzClient, candidates: list[str]) -> str:
    for name in candidates:
        if _query_field_type_name(client, name):
            return name
    raise ValueError(f"None of the query fields exist: {', '.join(candidates)}")


def _query_field_names(client: UmsatzClient) -> list[str]:
    query_type = _introspect_type(client, "Query")
    return [field.get("name") for field in (query_type or {}).get("fields", [])]


def _find_collection_query_field(client: UmsatzClient, keyword: str) -> str | None:
    fallback = None
    for name in _query_field_names(client):
        if keyword.lower() not in (name or "").lower():
            continue
        field = _query_field(client, name)
        if not field:
            continue
        required = _required_args(field)
        list_item_type = _query_field_list_item_type_name(field)
        if list_item_type:
            return name
        response_type_name = _query_field_type_name(client, name)
        if not response_type_name:
            continue
        response_type = _introspect_type(client, response_type_name)
        if not response_type:
            continue
        if not _select_list_field(response_type.get("fields", [])):
            continue
        if not required or all(arg.get("name") == "pagination" for arg in required):
            return name
        if not fallback:
            fallback = name
    return fallback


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


def _export_collection(
    client: UmsatzClient,
    query_field: str,
    out_path: Path,
    page_size: int = 100,
    query: str | None = None,
    required_args: dict | None = None,
    extra_fields: list[str] | None = None,
    write_output: bool = True,
) ->  list[dict]:
    field = _query_field(client, query_field)
    if not field:
        raise ValueError(f"Could not resolve Query.{query_field} field.")

    list_item_type_name = _query_field_list_item_type_name(field)
    response_type_name = _query_field_type_name(client, query_field)
    if not response_type_name and not list_item_type_name:
        raise ValueError(f"Could not resolve Query.{query_field} response type.")

    list_field_name: str | None = None
    nested_list_field_name: str | None = None
    item_type_name: str | None = None
    if list_item_type_name:
        item_type_name = list_item_type_name
    else:
        response_type = _introspect_type(client, response_type_name)
        if not response_type:
            raise ValueError("Could not introspect response type. Check API key or introspection access.")
        # Prefer wrapper fields like "activities"/"notes" that contain a nested list.
        response_fields = response_type.get("fields", []) or []
        for wrapper_name in ("activities", "notes"):
            wrapper_field = next((f for f in response_fields if f.get("name") == wrapper_name), None)
            wrapper_named = _field_named_type(wrapper_field)
            if wrapper_named and wrapper_named.get("kind") == "OBJECT" and not _field_is_list(wrapper_field):
                nested_name, nested_item_type = _select_nested_list_field(client, wrapper_named.get("name"))
                if nested_name and nested_item_type:
                    list_field_name = wrapper_name
                    nested_list_field_name = nested_name
                    item_type_name = nested_item_type
                    break

        if not item_type_name:
            list_field = _select_list_field(response_fields)
            if not list_field:
                raise ValueError("Could not find a list field on response type.")
            list_field_name = list_field.get("name")
            item_type_name = _unwrap_list_item_type(list_field.get("type"))
            if not item_type_name:
                raise ValueError("Could not determine list item type.")

    scalar_fields = _scalar_field_names(item_type_name, client)
    if not scalar_fields:
        id_field = _select_id_field(item_type_name, client)
        scalar_fields = [id_field]
    if extra_fields:
        scalar_fields = scalar_fields + extra_fields

    pagination_type = _introspect_type(client, "PaginationInput")
    if not pagination_type:
        pagination_type = None

    pagination_mode = None
    if pagination_type:
        pagination_fields = pagination_type.get("inputFields", [])
        pagination_mode = _pagination_mode(pagination_fields)

    args = field.get("args") or []
    has_pagination_arg = any(arg.get("name") == "pagination" for arg in args)
    required = [arg for arg in _required_args(field) if arg.get("name") != "pagination"]
    required_args = required_args or {}
    missing = [arg.get("name") for arg in required if arg.get("name") not in required_args]
    if missing:
        raise ValueError(f"Missing required args for Query.{query_field}: {', '.join(missing)}")

    if has_pagination_arg and not pagination_mode:
        raise ValueError("Unsupported PaginationInput fields; expected page/perPage, page/limit, offset/limit, or skip/take.")

    if not query:
        fields_block = "\n      ".join(scalar_fields)
        selection = fields_block
        if list_field_name and nested_list_field_name:
            selection = (
                f"{list_field_name} {{\n"
                f"        {nested_list_field_name} {{\n"
                f"          {fields_block}\n"
                f"        }}\n"
                f"      }}"
            )
        elif list_field_name:
            selection = f"{list_field_name} {{\n        {fields_block}\n      }}"
        arg_defs: list[str] = []
        call_args: list[str] = []
        if has_pagination_arg:
            arg_defs.append("$pagination: PaginationInput!")
            call_args.append("pagination: $pagination")
        for arg in args:
            arg_name = arg.get("name")
            if arg_name in required_args:
                arg_defs.append(f"${arg_name}: {_type_to_gql(arg.get('type'))}")
                call_args.append(f"{arg_name}: ${arg_name}")
        defs = f"({', '.join(arg_defs)})" if arg_defs else ""
        call = f"({', '.join(call_args)})" if call_args else ""
        if has_pagination_arg:
            query = f"""
  query Collection{defs} {{
    {query_field}{call} {{
      {selection}
    }}
  }}
  """
        else:
            query = f"""
  query Collection{defs} {{
    {query_field}{call} {{
      {selection}
    }}
  }}
"""

    all_items: list[dict] = []
    variables: dict | None = None
    pagination: dict[str, int] | None = None
    page_field = ""
    if has_pagination_arg:
        page_field, size_field = pagination_mode or ("", "")
        pagination = {page_field: 1, size_field: page_size}
        variables = {"pagination": pagination, **required_args}
    elif required_args:
        variables = dict(required_args)

    while True:
        result = client.execute(query, variables)
        if "errors" in result:
            raise ValueError(f"GraphQL errors: {result['errors']}")

        payload = (result.get("data") or {}).get(query_field)
        if list_field_name and nested_list_field_name:
            if isinstance(payload, dict):
                wrapper = payload.get(list_field_name)
                if wrapper is None:
                    items = []
                elif isinstance(wrapper, list):
                    items = wrapper
                else:
                    items = wrapper.get(nested_list_field_name) if isinstance(wrapper, dict) else None
                if not isinstance(items, list):
                    if isinstance(wrapper, dict):
                        items = _extract_list_from_wrapper(wrapper)
                if not isinstance(items, list):
                    keys = list(wrapper.keys()) if isinstance(wrapper, dict) else []
                    raise ValueError(
                        f"Unexpected nested list shape in GraphQL response. Wrapper keys: {keys}"
                    )
                all_items.extend(items)
            else:
                raise ValueError("Unexpected response shape in GraphQL response.")
        elif list_field_name:
            if isinstance(payload, dict):
                items = payload.get(list_field_name)
                if not isinstance(items, list):
                    raise ValueError("Unexpected list shape in GraphQL response.")
                all_items.extend(items)
            else:
                raise ValueError("Unexpected response shape in GraphQL response.")
        else:
            if isinstance(payload, list):
                all_items.extend(payload)
                items = payload
            else:
                raise ValueError("Unexpected response shape in GraphQL response.")

        if not items:
            break

        if not has_pagination_arg:
            break

        if page_field in ("page",) and pagination:
            pagination[page_field] += 1
        elif pagination:
            pagination[page_field] += page_size

    if write_output:
        export_json(out_path, {query_field: all_items})
    return all_items


def export_deals(
    client: UmsatzClient,
    out_path: Path,
    page_size: int = 100,
    query: str | None = None,
    required_args: dict | None = None,
) -> list[dict]:
    if required_args is None:
        required_args = {"isFilterActive": False, "isArchived": False}
    return _export_collection(
        client,
        "deals",
        out_path,
        page_size=page_size,
        query=query,
        required_args=required_args,
    )


def export_pipelines(
    client: UmsatzClient,
    out_path: Path,
    page_size: int = 100,
    query: str | None = None,
) -> list[dict]:
    query_field = _find_collection_query_field(client, "pipelines")
    if not query_field:
        candidates = [name for name in _query_field_names(client) if "pipeline" in (name or "").lower()]
        raise ValueError(f"Could not find a pipelines collection field. Candidates: {', '.join(candidates) or 'none'}")
    return _export_collection(
        client,
        query_field,
        out_path,
        page_size=page_size,
        query=query,
    )


def export_contacts(
    client: UmsatzClient,
    out_path: Path,
    page_size: int = 100,
    query: str | None = None,
    required_args: dict | None = None,
) -> list[dict]:
    if not required_args:
        required_args = {"isArchived": False, "isFilterActive": False}
    return _export_collection(
        client,
        "contacts",
        out_path,
        page_size=page_size,
        query=query,
        required_args=required_args,
    )


def export_accounts(
    client: UmsatzClient,
    out_path: Path,
    page_size: int = 100,
    query: str | None = None,
    required_args: dict | None = None,
) -> list[dict]:
    if not required_args:
        required_args = {"isArchived": False, "isFilterActive": False}
    accounts_field = _query_field(client, "accounts")
    list_item_type_name = _query_field_list_item_type_name(accounts_field)
    if not list_item_type_name:
        response_type_name = _query_field_type_name(client, "accounts")
        response_type = _introspect_type(client, response_type_name) if response_type_name else None
        list_field = _select_list_field((response_type or {}).get("fields", []))
        list_item_type_name = _unwrap_list_item_type(list_field.get("type")) if list_field else None

    extra_fields: list[str] = []
    if list_item_type_name:
        profile_selection = _object_field_selection(client, list_item_type_name, "profile")
        if profile_selection:
            extra_fields.append(profile_selection)

    return _export_collection(
        client,
        "accounts",
        out_path,
        page_size=page_size,
        query=query,
        required_args=required_args,
        extra_fields=extra_fields,
    )


def export_all_stages(
    client: UmsatzClient,
    out_path: Path,
    page_size: int = 100,
    query: str | None = None,
) -> list[dict]:
    return _export_collection(client, "allStages", out_path, page_size=page_size, query=query)

def export_phone_call_activity_types(
    client: UmsatzClient,
    out_path: Path,
    page_size: int = 100,
    query: str | None = None,
) -> list[dict]:
    return _export_collection(client, "phoneCallActivityTypes", out_path, page_size=page_size, query=query)


def export_deal_phone_call_activities(
    client: UmsatzClient,
    deal_ids: list[str],
    out_path: Path,
    page_size: int = 100,
    query: str | None = None,
    deal_id_arg: str | None = None,
    max_workers: int = 16,
) -> list[dict]:
    query_field = "dealPhoneCallActivities"
    field = _query_field(client, query_field)
    if not field:
        raise ValueError(f"Could not resolve Query.{query_field} field.")

    required = [arg for arg in _required_args(field) if arg.get("name") != "pagination"]
    if not deal_id_arg:
        if len(required) == 1:
            deal_id_arg = required[0].get("name")
        else:
            names = ", ".join([arg.get("name") for arg in required])
            raise ValueError(f"Ambiguous required args for Query.{query_field}: {names}")

    results: list[dict] = []
    total = len(deal_ids)
    completed = 0
    lock = threading.Lock()

    def _run(deal_id: str) -> dict:
        items = _export_collection(
            client,
            query_field,
            out_path,
            page_size=page_size,
            query=query,
            required_args={deal_id_arg: deal_id},
            write_output=False,
        )
        items = [
            item
            for item in items
            if isinstance(item, dict)
            and ("parentType" not in item or item.get("parentType") == "deal")
        ]
        return {"dealId": deal_id, "items": items}

    executor = ThreadPoolExecutor(max_workers=max_workers)
    error_log = out_path.parent / "error.log"
    try:
        futures = {executor.submit(_run, deal_id): deal_id for deal_id in deal_ids}
        for future in as_completed(futures):
            try:
                result = future.result()
            except ValueError as exc:
                with lock:
                    completed += 1
                    print(f"[{completed}/{total}] dealPhoneCallActivities failed: {exc}")
                    timestamp = datetime.now(timezone.utc).isoformat()
                    error_log.parent.mkdir(parents=True, exist_ok=True)
                    with error_log.open("a", encoding="utf-8") as f:
                        f.write(f"{timestamp}\tdealPhoneCallActivities\t{futures[future]}\t{exc}\n")
                continue
            with lock:
                completed += 1
                print(f"[{completed}/{total}] dealPhoneCallActivities for deal {result['dealId']}")
            if len(result["items"]) > 0:
                results.append(result["items"])
    except KeyboardInterrupt:
        for future in futures:
            future.cancel()
        executor.shutdown(cancel_futures=True)
        raise SystemExit("Abgebrochen durch Benutzer (STRG+C).")
    finally:
        executor.shutdown(wait=True, cancel_futures=False)

    export_json(out_path, {query_field: results})
    return results


def export_contact_email_activities(
    client: UmsatzClient,
    contact_ids: list[str],
    out_path: Path,
    page_size: int = 100,
    query: str | None = None,
    contact_id_arg: str | None = None,
    max_workers: int = 16,
) -> list[dict]:
    query_field = "contactEmailActivities"
    field = _query_field(client, query_field)
    if not field:
        raise ValueError(f"Could not resolve Query.{query_field} field.")

    required = [arg for arg in _required_args(field) if arg.get("name") != "pagination"]
    if not contact_id_arg:
        if len(required) == 1:
            contact_id_arg = required[0].get("name")
        else:
            names = ", ".join([arg.get("name") for arg in required])
            raise ValueError(f"Ambiguous required args for Query.{query_field}: {names}")

    results: list[dict] = []
    total = len(contact_ids)
    completed = 0
    lock = threading.Lock()

    def _run(contact_id: str) -> dict:
        items = _export_collection(
            client,
            query_field,
            out_path,
            page_size=page_size,
            query=query,
            required_args={contact_id_arg: contact_id},
            write_output=False,
        )
        items = [
            item
            for item in items
            if isinstance(item, dict)
            and ("parentType" not in item or item.get("parentType") == "contact")
        ]
        return {"contactId": contact_id, "items": items}

    executor = ThreadPoolExecutor(max_workers=max_workers)
    error_log = out_path.parent / "error.log"
    try:
        futures = {executor.submit(_run, contact_id): contact_id for contact_id in contact_ids}
        for future in as_completed(futures):
            try:
                result = future.result()
            except ValueError as exc:
                with lock:
                    completed += 1
                    print(f"[{completed}/{total}] contactEmailActivities failed: {exc}")
                    timestamp = datetime.now(timezone.utc).isoformat()
                    error_log.parent.mkdir(parents=True, exist_ok=True)
                    with error_log.open("a", encoding="utf-8") as f:
                        f.write(f"{timestamp}\tcontactEmailActivities\t{futures[future]}\t{exc}\n")
                continue
            with lock:
                completed += 1
                print(f"[{completed}/{total}] contactEmailActivities for contact {result['contactId']}")
            if len(result["items"]) > 0:
                results.append(result['items'])
    except KeyboardInterrupt:
        for future in futures:
            future.cancel()
        executor.shutdown(cancel_futures=True)
        raise SystemExit("Abgebrochen durch Benutzer (STRG+C).")
    finally:
        executor.shutdown(wait=True, cancel_futures=False)

    export_json(out_path, {query_field: results})
    return results


def export_contact_notes(
    client: UmsatzClient,
    contact_ids: list[str],
    out_path: Path,
    page_size: int = 100,
    query: str | None = None,
    contact_id_arg: str | None = None,
    max_workers: int = 16,
) -> list[dict]:
    query_field = "contactNotes"
    field = _query_field(client, query_field)
    if not field:
        raise ValueError(f"Could not resolve Query.{query_field} field.")

    required = [arg for arg in _required_args(field) if arg.get("name") != "pagination"]
    if not contact_id_arg:
        if len(required) == 1:
            contact_id_arg = required[0].get("name")
        else:
            names = ", ".join([arg.get("name") for arg in required])
            raise ValueError(f"Ambiguous required args for Query.{query_field}: {names}")

    results: list[dict] = []
    total = len(contact_ids)
    completed = 0
    lock = threading.Lock()
    contact_id_set = set(contact_ids)

    def _run(contact_id: str) -> dict:
        items = _export_collection(
            client,
            query_field,
            out_path,
            page_size=page_size,
            query=query,
            required_args={contact_id_arg: contact_id},
            write_output=False,
        )
        items = [
            item
            for item in items
            if isinstance(item, dict)
            and ("parentType" not in item or item.get("parentType") == "contact")
            and item.get("parentId") in contact_id_set
        ]
        return {"contactId": contact_id, "items": items}

    executor = ThreadPoolExecutor(max_workers=max_workers)
    error_log = out_path.parent / "error.log"
    try:
        futures = {executor.submit(_run, contact_id): contact_id for contact_id in contact_ids}
        for future in as_completed(futures):
            try:
                result = future.result()
            except ValueError as exc:
                with lock:
                    completed += 1
                    print(f"[{completed}/{total}] contactNotes failed: {exc}")
                    timestamp = datetime.now(timezone.utc).isoformat()
                    error_log.parent.mkdir(parents=True, exist_ok=True)
                    with error_log.open("a", encoding="utf-8") as f:
                        f.write(f"{timestamp}\tcontactNotes\t{futures[future]}\t{exc}\n")
                continue
            with lock:
                completed += 1
                print(f"[{completed}/{total}] contactNotes for contact {result['contactId']}")
            if len(result["items"]) > 0:
                results.append(result['items'])
    except KeyboardInterrupt:
        for future in futures:
            future.cancel()
        executor.shutdown(cancel_futures=True)
        raise SystemExit("Abgebrochen durch Benutzer (STRG+C).")
    finally:
        executor.shutdown(wait=True, cancel_futures=False)

    export_json(out_path, {query_field: results})
    return results

def export_deal_email_activities(
    client: UmsatzClient,
    deal_ids: list[str],
    out_path: Path,
    page_size: int = 100,
    query: str | None = None,
    deal_id_arg: str | None = None,
    max_workers: int = 16,
) -> list[dict]:
    query_field = "dealEmailActivities"
    field = _query_field(client, query_field)
    if not field:
        raise ValueError(f"Could not resolve Query.{query_field} field.")

    required = [arg for arg in _required_args(field) if arg.get("name") != "pagination"]
    if not deal_id_arg:
        if len(required) == 1:
            deal_id_arg = required[0].get("name")
        else:
            names = ", ".join([arg.get("name") for arg in required])
            raise ValueError(f"Ambiguous required args for Query.{query_field}: {names}")

    results: list[dict] = []
    total = len(deal_ids)
    completed = 0
    lock = threading.Lock()

    def _run(deal_id: str) -> dict:
        items = _export_collection(
            client,
            query_field,
            out_path,
            page_size=page_size,
            query=query,
            required_args={deal_id_arg: deal_id},
            write_output=False,
        )
        items = [
            item
            for item in items
            if isinstance(item, dict)
            and ("parentType" not in item or item.get("parentType") == "deal")
        ]
        return {"dealId": deal_id, "items": items}

    executor = ThreadPoolExecutor(max_workers=max_workers)
    error_log = out_path.parent / "error.log"
    try:
        futures = {executor.submit(_run, deal_id): deal_id for deal_id in deal_ids}
        for future in as_completed(futures):
            try:
                result = future.result()
            except ValueError as exc:
                with lock:
                    completed += 1
                    print(f"[{completed}/{total}] dealEmailActivities failed: {exc}")
                    timestamp = datetime.now(timezone.utc).isoformat()
                    error_log.parent.mkdir(parents=True, exist_ok=True)
                    with error_log.open("a", encoding="utf-8") as f:
                        f.write(f"{timestamp}\tdealEmailActivities\t{futures[future]}\t{exc}\n")
                continue
            with lock:
                completed += 1
                print(f"[{completed}/{total}] dealEmailActivities for deal {result['dealId']}")
            if len(result["items"]) > 0:
                results.append(result["items"])
    except KeyboardInterrupt:
        for future in futures:
            future.cancel()
        executor.shutdown(cancel_futures=True)
        raise SystemExit("Abgebrochen durch Benutzer (STRG+C).")
    finally:
        executor.shutdown(wait=True, cancel_futures=False)

    export_json(out_path, {query_field: results})
    return results


def export_deal_notes(
    client: UmsatzClient,
    deal_ids: list[str],
    out_path: Path,
    page_size: int = 100,
    query: str | None = None,
    deal_id_arg: str | None = None,
    max_workers: int = 16,
) -> list[dict]:
    query_field = "dealNotes"
    field = _query_field(client, query_field)
    if not field:
        raise ValueError(f"Could not resolve Query.{query_field} field.")

    required = [arg for arg in _required_args(field) if arg.get("name") != "pagination"]
    if not deal_id_arg:
        if len(required) == 1:
            deal_id_arg = required[0].get("name")
        else:
            names = ", ".join([arg.get("name") for arg in required])
            raise ValueError(f"Ambiguous required args for Query.{query_field}: {names}")

    results: list[dict] = []
    total = len(deal_ids)
    completed = 0
    lock = threading.Lock()
    deal_id_set = set(deal_ids)
    
    def _run(deal_id: str) -> dict:
        items = _export_collection(
            client,
            query_field,
            out_path,
            page_size=page_size,
            query=query,
            required_args={deal_id_arg: deal_id},
            write_output=False,
        )
        items = [
            item
            for item in items
            if isinstance(item, dict)
            and ("parentType" not in item or item.get("parentType") == "deal")
            and item.get("parentId") in deal_id_set
        ]
        return {"dealId": deal_id, "items": items}

    executor = ThreadPoolExecutor(max_workers=max_workers)
    error_log = out_path.parent / "error.log"
    try:
        futures = {executor.submit(_run, deal_id): deal_id for deal_id in deal_ids}
        for future in as_completed(futures):
            try:
                result = future.result()
            except ValueError as exc:
                with lock:
                    completed += 1
                    print(f"[{completed}/{total}] dealNotes failed: {exc}")
                    timestamp = datetime.now(timezone.utc).isoformat()
                    error_log.parent.mkdir(parents=True, exist_ok=True)
                    with error_log.open("a", encoding="utf-8") as f:
                        f.write(f"{timestamp}\tdealNotes\t{futures[future]}\t{exc}\n")
                continue
            with lock:
                completed += 1
                print(f"[{completed}/{total}] dealNotes for deal {result['dealId']}")
            if len(result["items"]) > 0:
                results.append(result["items"])
    except KeyboardInterrupt:
        for future in futures:
            future.cancel()
        executor.shutdown(cancel_futures=True)
        raise SystemExit("Abgebrochen durch Benutzer (STRG+C).")
    finally:
        executor.shutdown(wait=True, cancel_futures=False)

    export_json(out_path, {query_field: results})
    return results


def export_contact_phone_call_activities(
    client: UmsatzClient,
    contact_ids: list[str],
    out_path: Path,
    page_size: int = 100,
    query: str | None = None,
    contact_id_arg: str | None = None,
    max_workers: int = 16,
) -> list[dict]:
    query_field = "contactPhoneCallActivities"
    field = _query_field(client, query_field)
    if not field:
        raise ValueError(f"Could not resolve Query.{query_field} field.")

    required = [arg for arg in _required_args(field) if arg.get("name") != "pagination"]
    if not contact_id_arg:
        if len(required) == 1:
            contact_id_arg = required[0].get("name")
        else:
            names = ", ".join([arg.get("name") for arg in required])
            raise ValueError(f"Ambiguous required args for Query.{query_field}: {names}")

    results: list[dict] = []
    total = len(contact_ids)
    completed = 0
    lock = threading.Lock()

    def _run(contact_id: str) -> dict:
        items = _export_collection(
            client,
            query_field,
            out_path,
            page_size=page_size,
            query=query,
            required_args={contact_id_arg: contact_id},
            write_output=False,
        )
        items = [
            item
            for item in items
            if isinstance(item, dict)
            and ("parentType" not in item or item.get("parentType") == "contact")
        ]

        return {"contactId": contact_id, "items": items}

    executor = ThreadPoolExecutor(max_workers=max_workers)
    error_log = out_path.parent / "error.log"
    try:
        futures = {executor.submit(_run, contact_id): contact_id for contact_id in contact_ids}
        for future in as_completed(futures):
            try:
                result = future.result()
            except ValueError as exc:
                with lock:
                    completed += 1
                    print(f"[{completed}/{total}] contactPhoneCallActivities failed: {exc}")
                    timestamp = datetime.now(timezone.utc).isoformat()
                    error_log.parent.mkdir(parents=True, exist_ok=True)
                    with error_log.open("a", encoding="utf-8") as f:
                        f.write(f"{timestamp}\tcontactPhoneCallActivities\t{futures[future]}\t{exc}\n")
                continue
            with lock:
                completed += 1
                print(f"[{completed}/{total}] contactPhoneCallActivities for contact {result['contactId']}")
            if len(result["items"]) > 0:
                results.append(result["items"])
    except KeyboardInterrupt:
        for future in futures:
            future.cancel()
        executor.shutdown(cancel_futures=True)
        raise SystemExit("Abgebrochen durch Benutzer (STRG+C).")
    finally:
        executor.shutdown(wait=True, cancel_futures=False)

    export_json(out_path, {query_field: results})
    return results
