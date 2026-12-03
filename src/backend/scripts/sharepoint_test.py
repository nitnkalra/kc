"""
SharePoint connection test.

Run from src/backend:
    python -m scripts.sharepoint_test            # quick: sign in + list KC folder (read-only)
    python -m scripts.sharepoint_test --full     # everything the pipeline needs:
        login, site/library, full KC folder tree, download + open
        all_session_details.xlsx, and a WRITE test on a temporary file
        (_kc_write_test_<timestamp>.txt: upload -> read back -> overwrite ->
        delete). Only that temporary file is ever written or deleted;
        it goes to the SharePoint recycle bin.
    Options: --site <url> --library <name> --folder <path>

First run: a link + code is printed -> open the link, enter the code, sign in
with your KC SharePoint account. Next runs reuse the cached login (no code).
Values not passed on the command line come from config/sharepoint.py.
"""

import argparse
import io
import sys
from datetime import datetime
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


class GraphError(Exception):
    pass


def graph_call(token: str, method: str, url: str, ok=(200,), **kw) -> requests.Response:
    """One Graph request; raises GraphError (with a hint) on an unexpected status."""
    r = requests.request(method, url, headers={"Authorization": f"Bearer {token}", **kw.pop("headers", {})},
                         timeout=120, **kw)
    if r.status_code in ok:
        return r
    try:
        msg = r.json().get("error", {}).get("message") or r.reason
    except ValueError:            # non-JSON error body (e.g. HTML)
        msg = (r.text or r.reason)[:200]
    hint = {
        401: "Login token rejected - delete the token cache file and run again.",
        403: "No access - check Sites.ReadWrite.All is granted (admin consent) and that YOU can open this site in the browser.",
        404: "Not found - check the site URL / library / folder path spelling.",
        409: "Name conflict - a file with this name already exists.",
    }.get(r.status_code, "")
    raise GraphError(f"Graph error {r.status_code}: {msg}\n{hint}\n{method} {url}")


def graph_get(token: str, url: str) -> dict:
    return graph_call(token, "GET", url).json()


def list_children(token: str, drive_id: str, path: str) -> list:
    """All items in a folder (follows paging)."""
    where = f"root:/{quote(path)}:" if path else "root"
    url = f"{GRAPH}/drives/{drive_id}/{where}/children?$select=id,name,size,folder,file,lastModifiedDateTime&$top=200"
    items = []
    while url:
        page = graph_get(token, url)
        items += page["value"]
        url = page.get("@odata.nextLink")
    return sorted(items, key=lambda i: ("folder" not in i, i["name"].lower()))


def site_api_path(site_url: str) -> str:
    """'https://x.sharepoint.com/sites/KC' -> 'x.sharepoint.com:/sites/KC'."""
    u = urlparse(site_url.strip().rstrip("/"))
    if not u.netloc or not u.path.startswith(("/sites/", "/teams/")):
        sys.exit(f"Site URL should look like https://<tenant>.sharepoint.com/sites/<name> - got: {site_url!r}")
    site_root = "/".join(u.path.split("/")[:3])     # only /sites/<name>
    return f"{u.netloc}:{quote(site_root)}"


def _line(it: dict, indent: str = "  ") -> str:
    kind = f"[folder, {it['folder'].get('childCount', 0)} items]" if "folder" in it else f"{it.get('size', 0):>10,} bytes"
    return f"{indent}{it['name']:<45} {kind:<22} modified {it['lastModifiedDateTime'][:16].replace('T', ' ')} UTC"


def connect(args) -> tuple:
    """Sign in, resolve site + library. Returns (token, drive_id)."""
    token, user = get_token()     # name comes from the login itself - no User.Read call needed
    print(f"Signed in as: {user}")
    site = graph_get(token, f"{GRAPH}/sites/{site_api_path(args.site)}?$select=id,displayName,webUrl")
    print(f"Site: {site['displayName']}  {site['webUrl']}")
    drives = graph_get(token, f"{GRAPH}/sites/{site['id']}/drives?$select=id,name")["value"]
    print("Libraries on this site:", ", ".join(d["name"] for d in drives))
    drive = next((d for d in drives if d["name"].lower() == args.library.lower()), None)
    if drive is None:
        raise GraphError(f"Library {args.library!r} not found - use one of the names above with --library.")
    return token, drive["id"]


def quick_test(args) -> None:
    token, drive_id = connect(args)
    folder = args.folder.strip("/")
    items = list_children(token, drive_id, folder)
    print(f"\n{args.library}/{folder}  ({len(items)} items)")
    for it in items:
        print(_line(it))
    print("\nConnection OK - read access works.")


REQUIRED_COLUMNS = ["Season", "Session_ID", "Email", "Topic", "Session_Type"]
OPTIONAL_COLUMNS = ["Category", "OpenMic_Email", "Quiz_Winner_Email"]


def full_test(args) -> bool:
    results = []          # (test name, passed, detail)

    def record(name, passed, detail=""):
        results.append((name, passed, detail))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}" + (f" - {detail}" if detail else ""))

    # 1. login + site + library -----------------------------------------
    print("=== 1. Login, site, library ===")
    try:
        token, drive_id = connect(args)
        record("Login + site + library", True)
    except GraphError as e:
        record("Login + site + library", False, str(e))
        return _summary(results)

    # 2. full KC folder tree --------------------------------------------
    folder = args.folder.strip("/")
    print(f"\n=== 2. Folder tree: {args.library}/{folder} ===")
    files, root_items = [], []
    has_details = False
    try:
        def walk(path, depth):
            for it in list_children(token, drive_id, path):
                if depth == 0:
                    root_items.append(it)
                print(_line(it, "  " * (depth + 1)))
                child = f"{path}/{it['name']}" if path else it["name"]
                if "folder" in it:
                    walk(child, depth + 1)
                else:
                    files.append((child, it))
        walk(folder, 0)
        total = sum(it.get("size", 0) for _, it in files)
        seasons = sorted(i["name"] for i in root_items if "folder" in i and i["name"].lower().startswith("season_"))
        has_details = any(i["name"].lower() == "all_session_details.xlsx" for i in root_items if "file" in i)
        record("Folder tree", True, f"{len(files)} files, {total / 1_048_576:.1f} MB")
        record("Season folders found", bool(seasons), ", ".join(seasons) or "no season_* folder at top level")
        record("all_session_details.xlsx at top level", has_details)
    except GraphError as e:
        record("Folder tree", False, str(e))

    # 3. download + open all_session_details.xlsx ------------------------
    print("\n=== 3. Download all_session_details.xlsx ===")
    if has_details:
        try:
            item = next(i for i in root_items if i["name"].lower() == "all_session_details.xlsx")
            data = graph_call(token, "GET", f"{GRAPH}/drives/{drive_id}/items/{item['id']}/content").content
            ok = len(data) == item.get("size") and data[:2] == b"PK"
            record("Download", ok, f"{len(data):,} bytes (SharePoint says {item.get('size'):,})")
            try:
                import openpyxl
            except ImportError:
                record("Open in Excel reader", True, "skipped - openpyxl not installed (pip install -r requirements.txt)")
            else:
                wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True)
                ws = wb[wb.sheetnames[0]]
                rows = [r for r in ws.iter_rows(values_only=True) if any(c is not None for c in r)]
                header = [str(c).strip() for c in (rows[0] if rows else []) if c is not None]
                missing = [c for c in REQUIRED_COLUMNS if c not in header]
                opt = [f"{c} {'yes' if c in header else 'NO'}" for c in OPTIONAL_COLUMNS]
                record("Open in Excel reader", not missing,
                       f"sheet '{ws.title}', {max(len(rows) - 1, 0)} session rows"
                       + (f", MISSING columns: {missing}" if missing else ", required columns OK")
                       + f" | optional: {', '.join(opt)}")
        except GraphError as e:
            record("Download", False, str(e))
    else:
        record("Download", False, "skipped - all_session_details.xlsx not found")

    # 4. write test on a temporary file -----------------------------------
    print("\n=== 4. Write test (temporary file) ===")
    name = f"_kc_write_test_{datetime.now():%Y%m%d_%H%M%S}.txt"
    path = f"{folder}/{name}" if folder else name
    put_url = f"{GRAPH}/drives/{drive_id}/root:/{quote(path)}:/content"
    body1, body2 = b"KC write test - upload\n", b"KC write test - overwrite (pipeline push uses this)\n"
    item_id = None
    try:
        # fail (409) instead of overwriting if the name somehow exists
        item = graph_call(token, "PUT", put_url, ok=(200, 201), data=body1,
                          params={"@microsoft.graph.conflictBehavior": "fail"},
                          headers={"Content-Type": "text/plain"}).json()
        item_id = item["id"]
        record("Upload new file", True, f"{args.library}/{path}")
        back = graph_call(token, "GET", f"{GRAPH}/drives/{drive_id}/items/{item_id}/content").content
        record("Read back", back == body1)
        graph_call(token, "PUT", put_url, ok=(200, 201), data=body2,
                   params={"@microsoft.graph.conflictBehavior": "replace"}, headers={"Content-Type": "text/plain"})
        back = graph_call(token, "GET", f"{GRAPH}/drives/{drive_id}/items/{item_id}/content").content
        record("Overwrite existing file", back == body2)
    except GraphError as e:
        record("Write test", False, str(e))
    finally:
        if item_id:                      # always clean up OUR temporary file only
            try:
                graph_call(token, "DELETE", f"{GRAPH}/drives/{drive_id}/items/{item_id}", ok=(204,))
                gone = graph_call(token, "GET", f"{GRAPH}/drives/{drive_id}/items/{item_id}", ok=(200, 404)).status_code == 404
                record("Delete temporary file", gone, "moved to SharePoint recycle bin" if gone else "still there - delete it manually")
            except GraphError as e:
                record("Delete temporary file", False, f"{e}\nDelete {name} manually from SharePoint.")

    return _summary(results)


def _summary(results) -> bool:
    passed = sum(ok for _, ok, _ in results)
    print(f"\n=== Summary: {passed}/{len(results)} passed ===")
    for name, ok, _ in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
    all_ok = passed == len(results)
    print("\nAll good - SharePoint read + write works." if all_ok else "\nSome tests FAILED - send this output.")
    return all_ok


def main() -> None:
    ap = argparse.ArgumentParser(description="Test SharePoint access for the KC pipeline.")
    ap.add_argument("--site", default=SHAREPOINT_SITE_URL, help="SharePoint site URL")
    ap.add_argument("--library", default=SHAREPOINT_LIBRARY, help="Document library name")
    ap.add_argument("--folder", default=SHAREPOINT_KC_FOLDER, help="KC folder path inside the library")
    ap.add_argument("--full", action="store_true", help="run all tests incl. download and write test")
    args = ap.parse_args()
    if not args.site:
        sys.exit("Set SHAREPOINT_SITE_URL in config/sharepoint.py or pass --site.")
    if args.full:
        sys.exit(0 if full_test(args) else 1)
    try:
        quick_test(args)
    except GraphError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
