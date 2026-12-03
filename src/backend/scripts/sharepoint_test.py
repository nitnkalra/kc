"""
SharePoint connection test - signs in and lists the KC folder. Read-only.

Run from src/backend:
    python -m scripts.sharepoint_test
    python -m scripts.sharepoint_test --site https://accenture.sharepoint.com/sites/<name> --folder "<KC folder>"

First run: a link + code is printed -> open the link, enter the code, sign in
with your Accenture account. Next runs reuse the cached login (no code).
Values not passed on the command line come from config/sharepoint.py.
"""

import argparse
import sys
from pathlib import Path
from urllib.parse import quote, urlparse

import msal
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # src/backend

from config.sharepoint import (  # noqa: E402
    CLIENT_ID,
    GRAPH_SCOPES,
    SHAREPOINT_KC_FOLDER,
    SHAREPOINT_LIBRARY,
    SHAREPOINT_SITE_URL,
    TENANT_ID,
    TOKEN_CACHE_PATH,
)

GRAPH = "https://graph.microsoft.com/v1.0"


def get_token() -> tuple:
    """(access_token, signed-in username) - cached, device code on first run."""
    cache = msal.SerializableTokenCache()
    if TOKEN_CACHE_PATH.exists():
        cache.deserialize(TOKEN_CACHE_PATH.read_text(encoding="utf-8"))
    app = msal.PublicClientApplication(
        CLIENT_ID,
        authority=f"https://login.microsoftonline.com/{TENANT_ID}",
        token_cache=cache,
    )
    result = None
    accounts = app.get_accounts()
    if accounts:
        result = app.acquire_token_silent(GRAPH_SCOPES, account=accounts[0])
    if not result:
        flow = app.initiate_device_flow(scopes=GRAPH_SCOPES)
        if "user_code" not in flow:
            sys.exit(f"Could not start sign-in: {flow.get('error_description', flow)}")
        print(flow["message"], flush=True)   # "To sign in, open ... and enter the code ..."
        result = app.acquire_token_by_device_flow(flow)
    if "access_token" not in result:
        sys.exit(
            "Sign-in failed: "
            f"{result.get('error')} - {result.get('error_description', '').splitlines()[0]}\n"
            "Check in Entra: API permissions (Microsoft Graph Sites.ReadWrite.All granted) "
            "and Authentication -> 'Allow public client flows' = Yes."
        )
    if cache.has_state_changed:
        TOKEN_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        TOKEN_CACHE_PATH.write_text(cache.serialize(), encoding="utf-8")
    user = (result.get("id_token_claims") or {}).get("preferred_username") or (
        accounts[0].get("username") if accounts else "?"
    )
    return result["access_token"], user


def graph_get(token: str, url: str) -> dict:
    r = requests.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=60)
    if r.status_code == 200:
        return r.json()
    try:
        msg = r.json().get("error", {}).get("message") or r.reason
    except ValueError:            # non-JSON error body (e.g. HTML)
        msg = (r.text or r.reason)[:200]
    hint = {
        401: "Login token rejected - delete the token cache file and run again.",
        403: "No access - check Sites.ReadWrite.All is granted (admin consent) and that YOU can open this site in the browser.",
        404: "Not found - check the site URL / library / folder path spelling.",
    }.get(r.status_code, "")
    sys.exit(f"Graph error {r.status_code}: {msg}\n{hint}\nURL: {url}")


def site_api_path(site_url: str) -> str:
    """'https://x.sharepoint.com/sites/KC' -> 'x.sharepoint.com:/sites/KC'."""
    u = urlparse(site_url.strip().rstrip("/"))
    if not u.netloc or not u.path.startswith(("/sites/", "/teams/")):
        sys.exit(f"Site URL should look like https://<tenant>.sharepoint.com/sites/<name> - got: {site_url!r}")
    site_root = "/".join(u.path.split("/")[:3])     # only /sites/<name>
    return f"{u.netloc}:{quote(site_root)}"


def main() -> None:
    ap = argparse.ArgumentParser(description="List the KC folder on SharePoint (read-only test).")
    ap.add_argument("--site", default=SHAREPOINT_SITE_URL, help="SharePoint site URL")
    ap.add_argument("--library", default=SHAREPOINT_LIBRARY, help="Document library name")
    ap.add_argument("--folder", default=SHAREPOINT_KC_FOLDER, help="KC folder path inside the library")
    args = ap.parse_args()
    if not args.site:
        sys.exit("Set SHAREPOINT_SITE_URL in config/sharepoint.py or pass --site.")

    token, user = get_token()     # name comes from the login itself - no User.Read call needed
    print(f"Signed in as: {user}")

    site = graph_get(token, f"{GRAPH}/sites/{site_api_path(args.site)}?$select=id,displayName,webUrl")
    print(f"Site: {site['displayName']}  {site['webUrl']}")

    drives = graph_get(token, f"{GRAPH}/sites/{site['id']}/drives?$select=id,name")["value"]
    print("Libraries on this site:", ", ".join(d["name"] for d in drives))
    drive = next((d for d in drives if d["name"].lower() == args.library.lower()), None)
    if drive is None:
        sys.exit(f"Library {args.library!r} not found - use one of the names above with --library.")

    folder = args.folder.strip("/")
    where = f"root:/{quote(folder)}:" if folder else "root"
    items = graph_get(
        token,
        f"{GRAPH}/drives/{drive['id']}/{where}/children?$select=name,size,folder,file,lastModifiedDateTime&$top=200",
    )["value"]
    print(f"\n{args.library}/{folder}  ({len(items)} items)")
    for it in sorted(items, key=lambda i: ("folder" not in i, i["name"].lower())):
        kind = f"[folder, {it['folder'].get('childCount', 0)} items]" if "folder" in it else f"{it.get('size', 0):>10,} bytes"
        print(f"  {it['name']:<45} {kind:<22} modified {it['lastModifiedDateTime'][:16].replace('T', ' ')} UTC")
    print("\nConnection OK - read access works.")


if __name__ == "__main__":
    main()
