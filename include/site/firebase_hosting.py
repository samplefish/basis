"""Deploy a folder to Firebase Hosting through its REST API (no Node / firebase-tools needed).

What `firebase deploy --only hosting` does under the hood, in five calls:
  1. create a new version of the site, with its config (rewrites, headers)
  2. populateFiles: send {path: sha256 of the gzipped file} for every file;
     Firebase answers with the hashes it doesn't have yet
  3. upload only those (unchanged files from earlier deploys are reused, so a daily data
     refresh uploads a few hundred KB, not the whole site)
  4. finalize the version
  5. release it: the site now serves it. Old versions stay in the console for rollback.

Auth: a Google service account JSON key with the "Firebase Hosting Admin" role.
Keep CONFIG in step with firebase.json, which `firebase deploy` from your laptop uses.
"""

from __future__ import annotations

import gzip
import hashlib
from pathlib import Path

import requests

API = "https://firebasehosting.googleapis.com/v1beta1"
SCOPES = ["https://www.googleapis.com/auth/firebase.hosting"]

# Same meaning as the "hosting" block of firebase.json, in the REST API's spelling
# (glob/path instead of source/destination, headers as a map).
CONFIG = {
    # Single-page app: any URL that isn't a file (e.g. /ticker/NVDA) serves index.html,
    # and the React router picks the page.
    "rewrites": [{"glob": "**", "path": "/index.html"}],
    "headers": [
        # Data changes every day: browsers must re-check it (cheap: Firebase answers 304 if unchanged).
        {"glob": "/data/**", "headers": {"Cache-Control": "no-cache"}},
        # Vite puts a content hash in every asset file name, so they can be cached forever.
        {"glob": "/assets/**", "headers": {"Cache-Control": "public, max-age=31536000, immutable"}},
    ],
}


def _token(credentials_file: str) -> str:
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    creds = service_account.Credentials.from_service_account_file(credentials_file, scopes=SCOPES)
    creds.refresh(Request())
    return creds.token


def _check(resp: requests.Response) -> dict:
    if resp.status_code >= 400:
        raise RuntimeError(f"Firebase Hosting API {resp.request.method} {resp.url.split('?')[0]} "
                           f"-> {resp.status_code}: {resp.text[:500]}")
    return resp.json() if resp.content else {}


def deploy(site_dir: Path, site_id: str, credentials_file: str, message: str = "") -> dict:
    files: dict[str, bytes] = {}
    for path in sorted(site_dir.rglob("*")):
        if path.is_file() and not path.name.endswith(".tmp"):
            # mtime=0: the same content always gzips to the same bytes, so the hash is stable
            # across deploys and Firebase can skip re-uploading unchanged files.
            files["/" + path.relative_to(site_dir).as_posix()] = gzip.compress(path.read_bytes(), mtime=0)
    if "/index.html" not in files:
        raise FileNotFoundError(f"{site_dir}/index.html not found: build the site first (cd site && npm run build)")
    hashes = {p: hashlib.sha256(b).hexdigest() for p, b in files.items()}
    by_hash = {h: files[p] for p, h in hashes.items()}

    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_token(credentials_file)}"

    version = _check(s.post(f"{API}/sites/{site_id}/versions", json={"config": CONFIG}, timeout=60))["name"]
    populated = _check(s.post(f"{API}/{version}:populateFiles", json={"files": hashes}, timeout=120))
    required = populated.get("uploadRequiredHashes", [])
    for h in required:
        _check(s.post(f"{populated['uploadUrl']}/{h}", data=by_hash[h],
                      headers={"Content-Type": "application/octet-stream"}, timeout=120))
    _check(s.patch(f"{API}/{version}", params={"update_mask": "status"}, json={"status": "FINALIZED"}, timeout=60))
    release = _check(s.post(f"{API}/sites/{site_id}/releases", params={"versionName": version},
                            json={"message": message}, timeout=60))
    return {"version": version, "files": len(files), "uploaded": len(required),
            "release": release.get("name"), "url": f"https://{site_id}.web.app"}
