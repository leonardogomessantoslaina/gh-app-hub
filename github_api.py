"""GitHub API client: search, repo details, languages, README, releases/APK."""
import os
import time
import requests

API = "https://api.github.com"


class RateLimited(Exception):
    def __init__(self, reset):
        self.reset = reset
        super().__init__("GitHub rate limit")


class GitHub:
    def __init__(self, token=None):
        self.token = token or os.environ.get("GITHUB_TOKEN") or None
        self.s = requests.Session()
        self.s.headers.update({
            "Accept": "application/vnd.github+json",
            "User-Agent": "gh-app-hub",
            "X-GitHub-Api-Version": "2022-11-28",
        })
        if self.token:
            self.s.headers["Authorization"] = f"Bearer {self.token}"

    # --- low level -------------------------------------------------
    def _get(self, path, params=None, raw=False):
        url = path if path.startswith("http") else f"{API}{path}"
        r = self.s.get(url, params=params, timeout=25)
        if r.status_code in (403, 429):
            reset = int(r.headers.get("X-RateLimit-Reset", time.time() + 60))
            body = ""
            try:
                body = r.text[:300].lower()
            except Exception:
                pass
            if r.headers.get("X-RateLimit-Remaining") == "0" or "rate limit" in body:
                raise RateLimited(reset)
        if raw:
            return r
        r.raise_for_status()
        return r.json()

    # --- public ----------------------------------------------------
    def rate_limit(self):
        try:
            d = self._get("/rate_limit")
            return {"core": d["resources"]["core"], "search": d["resources"]["search"]}
        except Exception:
            return None

    def search(self, q, sort="stars", order="desc", per_page=20, page=1):
        """q: GitHub search query string, e.g. 'topic:cli stars:>100'."""
        d = self._get("/search/repositories", {
            "q": q, "sort": sort, "order": order,
            "per_page": per_page, "page": page,
        })
        return {
            "total": d.get("total_count", 0),
            "items": [normalize_repo(x) for x in d.get("items", [])],
        }

    def repo(self, full_name):
        d = self._get(f"/repos/{full_name}")
        return normalize_repo(d)

    def readme(self, full_name):
        r = self._get(f"/repos/{full_name}/readme", raw=True)
        if r.status_code != 200:
            return None
        try:
            data = r.json()
            import base64
            return base64.b64decode(data.get("content", "")).decode("utf-8", "replace")
        except Exception:
            return None

    def tree(self, full_name, branch="main"):
        try:
            d = self._get(f"/repos/{full_name}/git/trees/{branch}?recursive=1")
            return [t["path"] for t in d.get("tree", [])][:400]
        except Exception:
            return []

    def releases(self, full_name, per_page=8):
        """Most recent releases (newest first). [] when the repo has none."""
        r = self._get(f"/repos/{full_name}/releases", {"per_page": per_page}, raw=True)
        if r.status_code == 404:
            return []
        r.raise_for_status()
        d = r.json()
        return d if isinstance(d, list) else []

    def apk_for_repo(self, full_name):
        """Best installable APK from the repo's recent releases, or None.

        One core-quota request (up to 8 releases). Drafts are ignored;
        a stable release with an APK wins over a newer prerelease, and a
        prerelease APK is only used when no stable release in the window
        ships one. Raises RateLimited like every other call.
        """
        return find_apk(self.releases(full_name, per_page=8))

    def release_info_for_repo(self, full_name):
        """Latest release metadata and best installable APK in one request."""
        return extract_release_info(self.releases(full_name, per_page=8))


def normalize_repo(x):
    lic = (x.get("license") or {}).get("spdx_id")
    return {
        "id": x.get("id"),
        "name": x.get("name"),
        "full_name": x.get("full_name"),
        "description": x.get("description") or "",
        "html_url": x.get("html_url"),
        "homepage": x.get("homepage") or "",
        "stars": x.get("stargazers_count", 0),
        "forks": x.get("forks_count", 0),
        "open_issues": x.get("open_issues_count", 0),
        "language": x.get("language"),
        "topics": x.get("topics", []) or [],
        "license": lic if lic and lic != "NOASSERTION" else None,
        "updated_at": x.get("updated_at"),
        "created_at": x.get("created_at"),
        "pushed_at": x.get("pushed_at"),
        "owner": (x.get("owner") or {}).get("login"),
        "owner_avatar": (x.get("owner") or {}).get("avatar_url"),
        "archived": x.get("archived", False),
        "fork": x.get("fork", False),
    }


# ---------------------------------------------------------------- APK assets
# Architecture preference, most universal first. A name with no arch marker is
# usually the universal build, so it sits between arm64 and 32-bit ARM.
_ARCH_RANK = (
    (0, ("universal", "noarch", "all-arch", "fat")),
    (1, ("arm64-v8a", "arm64", "aarch64")),
    (3, ("armeabi-v7a", "armeabi", "arm-v7", "armv7")),
    (4, ("x86_64", "x86-64", "amd64")),
    (5, ("x86", "i386", "i686")),
)


def _apk_rank(name):
    n = (name or "").lower()
    rank = 2  # no architecture marker: treat as (probably) universal
    for r, markers in _ARCH_RANK:
        if any(m in n for m in markers):
            rank = r
            break
    if "debug" in n:
        rank += 10  # never prefer a debug build over a release build
    if "unsigned" in n:
        rank += 5
    return rank


def pick_apk_asset(assets):
    """Choose the most universal .apk asset from a release's asset list."""
    apks = [a for a in (assets or [])
            if (a.get("name") or "").lower().endswith(".apk")
            and a.get("browser_download_url")]
    if not apks:
        return None
    return min(apks, key=lambda a: (_apk_rank(a.get("name")),
                                    -(a.get("size") or 0),
                                    (a.get("name") or "").lower()))


def find_apk(releases):
    """Best APK across recent releases -> dict(apk_url, apk_name, apk_size,
    apk_version) or None. Stable releases are scanned newest-first; only if
    none of them ships an APK do prereleases get a chance."""
    rels = [r for r in (releases or []) if not r.get("draft")]
    for pool in ([r for r in rels if not r.get("prerelease")],
                 [r for r in rels if r.get("prerelease")]):
        for rel in pool:
            asset = pick_apk_asset(rel.get("assets"))
            if asset:
                return {
                    "apk_url": asset["browser_download_url"],
                    "apk_name": asset.get("name"),
                    "apk_size": asset.get("size"),
                    "apk_version": rel.get("tag_name") or rel.get("name"),
                }
    return None


def _asset_sort_key(name):
    n = (name or "").lower()
    if n.endswith(".apk"):
        return (0, _apk_rank(n), n)
    if n.endswith(".aab"):
        return (1, 0, n)
    if n.endswith((".appimage", ".deb", ".exe", ".msi", ".dmg")):
        return (2, 0, n)
    return (3, 0, n)


def find_latest_release(releases):
    """Latest non-draft release metadata -> dict or None.

    Prefers the newest stable release; falls back to the newest prerelease
    when no stable release exists in the window.
    """
    rels = [r for r in (releases or []) if not r.get("draft")]
    for pool in ([r for r in rels if not r.get("prerelease")],
                 [r for r in rels if r.get("prerelease")]):
        if pool:
            rel = pool[0]
            body = (rel.get("body") or "").strip()
            assets = [
                {"name": a.get("name"), "size": a.get("size") or 0,
                 "url": a.get("browser_download_url")}
                for a in (rel.get("assets") or [])
                if a.get("name") and a.get("browser_download_url")
            ]
            assets.sort(key=lambda a: _asset_sort_key(a["name"]))
            return {
                "release_tag": rel.get("tag_name") or "",
                "release_name": rel.get("name") or rel.get("tag_name") or "",
                "release_body": body[:4000],
                "release_date": rel.get("published_at") or rel.get("created_at") or "",
                "release_url": rel.get("html_url") or "",
                "release_prerelease": bool(rel.get("prerelease", False)),
                "release_assets": assets[:10],
            }
    return None


def extract_release_info(releases):
    """Combined latest release metadata and best APK info, or None."""
    rel = find_latest_release(releases)
    apk = find_apk(releases)
    if not rel and not apk:
        return None
    out = {}
    if rel:
        out.update(rel)
    if apk:
        out.update(apk)
    return out


_STORE_PATTERNS = (
    ("fdroid", "F-Droid",
     r"https://(?:www\.)?f-droid\.org/(?:[a-z_-]+/)?packages/[A-Za-z0-9._-]+/?"),
    ("izzy", "IzzyOnDroid",
     r"https://apt\.izzysoft\.de/fdroid/index/apk/[A-Za-z0-9._-]+/?"),
    ("play", "Google Play",
     r"https://play\.google\.com/store/apps/details\?id=[A-Za-z0-9._-]+"),
)


def extract_android_store_links(*texts):
    """Find official Android store links (F-Droid, IzzyOnDroid, Google Play) in text."""
    import re
    blob = "\n".join(str(t) for t in texts if t)
    if not blob:
        return []
    found = []
    seen = set()
    for key, label, pattern in _STORE_PATTERNS:
        m = re.search(pattern, blob)
        if m and key not in seen:
            seen.add(key)
            found.append({"key": key, "label": label, "url": m.group(0)})
    return found
