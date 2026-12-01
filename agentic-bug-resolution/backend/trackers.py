import os
from urllib.parse import quote, urlsplit

import httpx

from .models import Ticket


def plain(value):
    if isinstance(value, dict):
        if value.get("type") == "text":
            return value.get("text", "")
        if "content" in value:
            return "\n".join(plain(v) for v in value["content"])
        return str(value.get("name") or value.get("value") or "")
    if isinstance(value, list):
        return "\n".join(plain(v) for v in value)
    return str(value or "")


async def import_ticket(request, config, transport=None):
    source, key = request.source, request.key
    cfg = config.get("trackers", {}).get(source, {})
    token = os.environ.get(cfg.get("token_env", ""), "")
    if not cfg or (source != "bugzilla" and not token):
        raise ValueError(
            "Configure the tracker and its credential environment variables first"
        )
    base = cfg.get("base_url", "").rstrip("/")
    if source != "sharepoint" and (
        urlsplit(base).scheme != "https" or urlsplit(base).username
    ):
        raise ValueError("Tracker base URL must use HTTPS without embedded credentials")
    headers, auth = {}, None
    if source == "jira":
        email = os.environ.get(cfg.get("email_env", ""), "")
        if email:
            auth = (email, token)
        else:
            headers["Authorization"] = "Bearer " + token
        url = f"{base}/rest/api/3/issue/{key}"
    elif source == "sharepoint":
        site, lst = (quote(cfg[k], safe="") for k in ("site_id", "list_id"))
        url = f"https://graph.microsoft.com/v1.0/sites/{site}/lists/{lst}/items/{key}?$expand=fields"
        headers["Authorization"] = "Bearer " + token
    else:
        url = f"{base}/rest/bug/{key}"
        if token:
            headers["X-BUGZILLA-API-KEY"] = token

    async with httpx.AsyncClient(
        timeout=20, transport=transport, headers=headers, auth=auth
    ) as client:

        async def fetch(endpoint):
            response = await client.get(endpoint)
            if not response.is_success:
                raise ValueError(f"{source} returned HTTP {response.status_code}")
            return response.json()

        data = await fetch(url)
        if source == "bugzilla":
            fields = data["bugs"][0]
            comments = (await fetch(url + "/comment"))["bugs"][str(fields["id"])][
                "comments"
            ]
            fields["description"] = comments[0]["text"] if comments else ""
        else:
            fields = data["fields"]
    mapping = {
        "title": "Title" if source == "sharepoint" else "summary",
        "description": "Description" if source == "sharepoint" else "description",
        "version": "versions" if source == "jira" else "version",
    } | cfg.get("fields", {})
    values = {
        name: plain(fields.get(field))
        for name, field in mapping.items()
        if name in Ticket.model_fields
    }
    return Ticket(**values, source=source, key=key)
