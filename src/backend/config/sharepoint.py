"""
SharePoint access via Microsoft Graph (Entra app "Knowledge Club Data").

Login = delegated device code flow with YOUR account: first run prints a
code + link, you sign in once in the browser, the token is cached outside
the repo (TOKEN_CACHE_PATH). No client secret is used or needed.

Client / tenant IDs are identifiers, not passwords - safe to keep here.
Never put a client secret or the token cache in git.
"""

from pathlib import Path

# Entra app registration "Knowledge Club Data" (single tenant)
CLIENT_ID = "78ba2ff1-329a-4a12-a2c0-2115cbd44757"
TENANT_ID = "f696f87f-4cec-4617-890c-c901f4d9682c"

# Delegated Microsoft Graph permission granted on the app.
# (offline_access / openid / profile are added automatically by MSAL.)
GRAPH_SCOPES = ["Sites.ReadWrite.All"]

# --- Fill these in (from the SharePoint folder URL in your browser) -------
# Site URL up to the site name (share links "/:x:/s/<name>/..." = "/sites/<name>")
SHAREPOINT_SITE_URL = "https://inxiteoutprivatelimited.sharepoint.com/sites/KnowledgeClub"
# Document library name as shown in SharePoint (usually "Documents" or "Shared Documents")
SHAREPOINT_LIBRARY = "Documents"
# KC folder inside the library = same content as local KC_ROOT, browser URL .../sites/KnowledgeClub/kc/
SHAREPOINT_KC_FOLDER = "kc"

# Login token cache + sync manifest - in your user profile, NOT in the repo.
# The manifest tracks which SharePoint files were downloaded, so the next run
# only downloads new / changed files.
TOKEN_CACHE_PATH = Path.home() / ".kc" / "msal_token_cache.json"
MANIFEST_PATH    = Path.home() / ".kc" / "sync_manifest.json"
