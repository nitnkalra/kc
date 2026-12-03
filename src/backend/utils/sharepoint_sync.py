"""
SharePoint sync for the KC pipeline (Microsoft Graph, delegated login).

    pull(logger)  before the run: copy SharePoint <library>/<kc folder> into
                  the local cache = KC_ROOT. Only new / changed files are
                  downloaded; files deleted on SharePoint are removed locally.
    push(logger)  after the run: upload the files the pipeline writes -
                  current season outputs/ + all_participant_history.xlsx.
                  Only changed files are uploaded.

Safety:
  * Input files (attendance, feedback, all_session_details.xlsx, ...) are
    never uploaded or deleted on SharePoint.
  * Push refuses to overwrite a file that someone changed on SharePoint after
    this run's pull (re-run the pipeline to pick up their change).
  * Local deletes only touch files this sync downloaded earlier (manifest).

Login: device code on first run (link + code printed), then cached in
TOKEN_CACHE_PATH. No client secret. Settings: config/sharepoint.py.
All times are shown in IST.
"""

import hashlib
import json
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlparse

import msal
import requests

from config import KC_ROOT, OUTPUT_FOLDER, PARTICIPANT_HISTORY_PATH
from config.sharepoint import (
    CLIENT_ID,
    GRAPH_SCOPES,
    MANIFEST_PATH,
    SHAREPOINT_KC_FOLDER,
    SHAREPOINT_LIBRARY,
    SHAREPOINT_SITE_URL,
    TENANT_ID,
    TOKEN_CACHE_PATH,
)

GRAPH = "https://graph.microsoft.com/v1.0"
IST = timezone(timedelta(hours=5, minutes=30), "IST")   # fixed offset, no DST
SKIP_PREFIXES = ("~$", "_kc_write_test_")               # Excel lock files, old test files
MAX_SIMPLE_UPLOAD = 200 * 1024 * 1024                    # Graph simple upload limit is 250 MB


class SharePointError(Exception):
    pass


def to_ist(iso) -> str:
    """SharePoint UTC time ('2026-12-03T04:17:12Z' / '...12.345Z') -> '03 Dec 2026 09:47 IST'."""
    if not iso:
        return "unknown time"
    dt = datetime.strptime(str(iso)[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    return dt.astimezone(IST).strftime("%d %b %Y %H:%M IST")


def _say(logger, msg: str, level: str = "info") -> None:
    """Console + log file (the log file alone is invisible while running)."""
    print(msg, flush=True)
    getattr(logger, level)(msg)


def _tag(item: dict) -> str:
    """Changes whenever the file content changes on SharePoint."""
    return item.get("cTag") or item.get("eTag") or f"{item.get('lastModifiedDateTime')}|{item.get('size')}"


def _entry(item: dict, data: bytes) -> dict:
    return {
        "id": item["id"],
        "tag": _tag(item),
        "size": len(data),
        "modified": item.get("lastModifiedDateTime"),
        "sha1": hashlib.sha1(data).hexdigest(),
    }


# ---------------------------------------------------------------------------
# Login + Graph client
# ---------------------------------------------------------------------------

def _get_token() -> tuple:
    """(access_token, username). Cached; device code sign-in when needed."""
    cache = msal.SerializableTokenCache()
    if TOKEN_CACHE_PATH.exists():
        cache.deserialize(TOKEN_CACHE_PATH.read_text(encoding="utf-8"))
    app = msal.PublicClientApplication(
        CLIENT_ID, authority=f"https://login.microsoftonline.com/{TENANT_ID}", token_cache=cache
    )
    result = None
    accounts = app.get_accounts()
    if accounts:
        result = app.acquire_token_silent(GRAPH_SCOPES, account=accounts[0])
    if not result:
        flow = app.initiate_device_flow(scopes=GRAPH_SCOPES)
        if "user_code" not in flow:
            raise SharePointError(f"Could not start sign-in: {flow.get('error_description', flow)}")
        print(flow["message"], flush=True)       # "To sign in, open ... and enter the code ..."
        result = app.acquire_token_by_device_flow(flow)
    if "access_token" not in result:
        raise SharePointError(
            f"Sign-in failed: {result.get('error')} - "
            f"{(result.get('error_description') or '').splitlines()[0] if result.get('error_description') else ''}"
        )
    if cache.has_state_changed:
        TOKEN_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        TOKEN_CACHE_PATH.write_text(cache.serialize(), encoding="utf-8")
    user = (result.get("id_token_claims") or {}).get("preferred_username") or (
        accounts[0].get("username") if accounts else "?"
    )
    return result["access_token"], user


class _Graph:
    def __init__(self, logger):
        token, user = _get_token()
        self.http = requests.Session()
        self.http.headers["Authorization"] = f"Bearer {token}"
        self.folder = SHAREPOINT_KC_FOLDER.strip("/")
        self._folders = set()
        site = self.get(f"/sites/{self._site_path()}?$select=id,webUrl")
        drives = self.get(f"/sites/{site['id']}/drives?$select=id,name")["value"]
        drive = next((d for d in drives if d["name"].lower() == SHAREPOINT_LIBRARY.lower()), None)
        if drive is None:
            raise SharePointError(
                f"Library {SHAREPOINT_LIBRARY!r} not found on {site['webUrl']} - "
                f"available: {', '.join(d['name'] for d in drives)} (config/sharepoint.py)"
            )
        self.drive = f"/drives/{drive['id']}"
        _say(logger, f"SharePoint: signed in as {user} - {site['webUrl']}/{SHAREPOINT_LIBRARY}/{self.folder}")

    @staticmethod
    def _site_path() -> str:
        u = urlparse(SHAREPOINT_SITE_URL.strip().rstrip("/"))
        if not u.netloc or not u.path.startswith(("/sites/", "/teams/")):
            raise SharePointError(f"SHAREPOINT_SITE_URL should be https://<tenant>.sharepoint.com/sites/<name> - got {SHAREPOINT_SITE_URL!r}")
        return f"{u.netloc}:{quote('/'.join(u.path.split('/')[:3]))}"

    def call(self, method: str, path: str, ok=(200,), **kw) -> requests.Response:
        url = path if path.startswith("http") else GRAPH + path
        r = self.http.request(method, url, timeout=300, **kw)
        if r.status_code in ok:
            return r
        try:
            msg = r.json().get("error", {}).get("message") or r.reason
        except ValueError:
            msg = (r.text or r.reason)[:200]
        hint = {
            401: " - login expired: delete the token cache file and run again",
            403: " - no access: check Sites.ReadWrite.All consent and that you can open the site in a browser",
            404: " - not found: check config/sharepoint.py site / library / folder",
            423: " - file is locked (open in Excel?) - close it and run again",
        }.get(r.status_code, "")
        raise SharePointError(f"Graph {r.status_code} on {method} {url}: {msg}{hint}")

    def get(self, path: str) -> dict:
        return self.call("GET", path).json()

    def _path(self, rel: str) -> str:
        full = f"{self.folder}/{rel}" if self.folder else rel
        return f"{self.drive}/root:/{quote(full)}:"

    def list_tree(self) -> dict:
        """All files under the KC folder: {relative/posix/path: item}."""
        files = {}

        def walk(rel: str):
            where = self._path(rel) if rel else (f"{self.drive}/root:/{quote(self.folder)}:" if self.folder else f"{self.drive}/root")
            url = f"{where}/children?$select=id,name,size,folder,file,cTag,eTag,lastModifiedDateTime&$top=200"
            while url:
                page = self.get(url)
                for it in page["value"]:
                    if it["name"].startswith(SKIP_PREFIXES):
                        continue
                    child = f"{rel}/{it['name']}" if rel else it["name"]
                    if "folder" in it:
                        walk(child)
                    else:
                        files[child] = it
                url = page.get("@odata.nextLink")

        walk("")
        return files

    def item(self, rel: str):
        r = self.call("GET", f"{self._path(rel)}?$select=id,size,cTag,eTag,lastModifiedDateTime", ok=(200, 404))
        return r.json() if r.status_code == 200 else None

    def download(self, item_id: str) -> bytes:
        return self.call("GET", f"{self.drive}/items/{item_id}/content").content

    def ensure_folder(self, rel_folder: str) -> None:
        parts = [p for p in rel_folder.split("/") if p]
        for i in range(len(parts)):
            rel = "/".join(parts[: i + 1])
            if rel in self._folders:
                continue
            if self.call("GET", f"{self._path(rel)}?$select=id", ok=(200, 404)).status_code == 404:
                parent = "/".join(parts[:i])
                where = self._path(parent) if parent else (f"{self.drive}/root:/{quote(self.folder)}:" if self.folder else f"{self.drive}/root")
                self.call("POST", f"{where}/children", ok=(201, 409),
                          json={"name": parts[i], "folder": {}, "@microsoft.graph.conflictBehavior": "fail"})
            self._folders.add(rel)

    def upload(self, rel: str, data: bytes) -> dict:
        if len(data) > MAX_SIMPLE_UPLOAD:
            raise SharePointError(f"{rel} is {len(data) / 1_048_576:.0f} MB - too large for upload")
        if "/" in rel:
            self.ensure_folder(rel.rsplit("/", 1)[0])
        return self.call("PUT", f"{self._path(rel)}/content", ok=(200, 201), data=data,
                         params={"@microsoft.graph.conflictBehavior": "replace"}).json()


# ---------------------------------------------------------------------------
# Manifest - what this machine last synced (outside KC_ROOT, never uploaded)
# ---------------------------------------------------------------------------

def _source() -> str:
    return f"{SHAREPOINT_SITE_URL.rstrip('/')}/{SHAREPOINT_LIBRARY}/{SHAREPOINT_KC_FOLDER.strip('/')}"


def _load_manifest() -> dict:
    if MANIFEST_PATH.exists():
        m = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        if m.get("source") == _source():
            return m["files"]
    return {}        # first run, or SharePoint location changed -> start fresh


def _save_manifest(files: dict) -> None:
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = MANIFEST_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps({"source": _source(), "files": files}, indent=1), encoding="utf-8")
    tmp.replace(MANIFEST_PATH)


def _write_local(rel: str, data: bytes) -> None:
    local = KC_ROOT / rel
    local.parent.mkdir(parents=True, exist_ok=True)
    tmp = local.with_name(local.name + ".part")
    tmp.write_bytes(data)
    tmp.replace(local)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def pull(logger) -> None:
    """SharePoint -> KC_ROOT (only new / changed files)."""
    _say(logger, f"SharePoint pull -> {KC_ROOT}")
    g = _Graph(logger)
    remote = g.list_tree()
    manifest = _load_manifest()
    KC_ROOT.mkdir(parents=True, exist_ok=True)
    downloaded, unchanged = [], 0
    try:
        for rel, it in sorted(remote.items()):
            local, prev = KC_ROOT / rel, manifest.get(rel)
            if prev and prev["tag"] == _tag(it) and local.exists() and local.stat().st_size == prev["size"]:
                unchanged += 1
                continue
            data = g.download(it["id"])
            if len(data) != it.get("size", len(data)):
                raise SharePointError(f"Incomplete download of {rel} ({len(data)} of {it['size']} bytes) - run again")
            _write_local(rel, data)
            manifest[rel] = _entry(it, data)
            downloaded.append(rel)
            _say(logger, f"  downloaded  {rel}  (SharePoint: {to_ist(it['lastModifiedDateTime'])})")

        removed = [rel for rel in manifest if rel not in remote]
        for rel in removed:                   # deleted on SharePoint -> remove our old copy
            (KC_ROOT / rel).unlink(missing_ok=True)
            del manifest[rel]
            _say(logger, f"  removed     {rel}  (no longer on SharePoint)")
    finally:
        _save_manifest(manifest)
    _say(logger, f"SharePoint pull done - {len(remote)} files: {len(downloaded)} downloaded, "
                 f"{unchanged} unchanged, {len(removed)} removed ({datetime.now(IST):%d %b %Y %H:%M IST})")


def _push_files() -> list:
    files = sorted(p for p in OUTPUT_FOLDER.rglob("*") if p.is_file() and not p.name.startswith(SKIP_PREFIXES)) \
        if OUTPUT_FOLDER.exists() else []
    if PARTICIPANT_HISTORY_PATH.exists():
        files.append(PARTICIPANT_HISTORY_PATH)
    return files


def push(logger) -> None:
    """Pipeline outputs -> SharePoint (only changed files)."""
    _say(logger, "SharePoint push - season outputs + all_participant_history.xlsx")
    g = _Graph(logger)
    manifest = _load_manifest()
    uploaded, unchanged, conflicts = [], 0, []
    try:
        for path in _push_files():
            rel = path.relative_to(KC_ROOT).as_posix()
            data = path.read_bytes()
            prev = manifest.get(rel)
            if prev and prev["sha1"] == hashlib.sha1(data).hexdigest():
                unchanged += 1
                continue
            current = g.item(rel)
            if current and (prev is None or _tag(current) != prev["tag"]):
                # Tag changed - but SharePoint can re-tag a file without changing it
                # (e.g. Office metadata after upload). Only a real content change
                # by someone else is a conflict.
                remote_sha = hashlib.sha1(g.download(current["id"])).hexdigest()
                if prev is None or remote_sha != prev["sha1"]:
                    conflicts.append(f"{rel} (changed on SharePoint {to_ist(current.get('lastModifiedDateTime'))})")
                    continue
            item = g.upload(rel, data)
            manifest[rel] = _entry(item, data)
            uploaded.append(rel)
            _say(logger, f"  uploaded    {rel}")
    finally:
        _save_manifest(manifest)
    _say(logger, f"SharePoint push done - {len(uploaded)} uploaded, {unchanged} unchanged "
                 f"({datetime.now(IST):%d %b %Y %H:%M IST})")
    if conflicts:
        raise SharePointError(
            "Not uploaded - changed on SharePoint after this run started (someone else ran the "
            "pipeline or edited them). Run the pipeline again to include their changes:\n  "
            + "\n  ".join(conflicts)
        )
