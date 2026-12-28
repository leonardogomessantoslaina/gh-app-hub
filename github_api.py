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


_NOISE_SUFFIXES = (
    ".sha256", ".sha512", ".sha1", ".md5", ".sig", ".asc", ".minisig",
    ".blockmap", ".yml", ".yaml", ".txt", ".json", ".zsync", ".pdb",
    ".map", ".sbom", ".spdx", ".checksum", ".checksums", ".sum", ".sums",
)


def _is_noise_asset(name):
    n = (name or "").strip().lower()
    if not n:
        return True
    if n.endswith(_NOISE_SUFFIXES):
        return True
    if any(k in n for k in ("sha256sum", "checksums", "dsym", "debuginfo", "source-code")):
        return True
    return False


def _desktop_arch_rank(name, prefer_apple_silicon=False):
    n = (name or "").lower()
    if any(m in n for m in ("universal", "fat", "all-arch", "all_arch")):
        return 0
    if prefer_apple_silicon:
        if any(m in n for m in ("arm64", "aarch64", "apple-silicon", "apple_silicon")):
            return 1
        if any(m in n for m in ("x86_64", "x86-64", "amd64", "x64", "intel")):
            return 3
        return 2
    if any(m in n for m in ("x86_64", "x86-64", "amd64", "x64", "win64")):
        return 0
    if any(m in n for m in ("arm64", "aarch64")):
        return 2
    if any(m in n for m in ("x86", "ia32", "i386", "i686", "armv7", "armhf", "32bit")):
        return 3
    return 1


def _windows_rank(name):
    n = (name or "").lower()
    if _is_noise_asset(n):
        return None
    if any(x in n for x in ("macos", "darwin", "osx", "linux", "android", ".apk", ".dmg", ".appimage", ".deb", ".rpm")):
        return None
    fmt_rank = None
    fmt_label = ""
    if n.endswith(".msi"):
        fmt_rank, fmt_label = 0, "MSI"
    elif n.endswith(".exe"):
        is_setup = any(k in n for k in ("setup", "installer", "install"))
        fmt_rank, fmt_label = (0 if is_setup else 1), "EXE"
    elif n.endswith((".msix", ".appx", ".msixbundle")):
        fmt_rank, fmt_label = 1, "MSIX"
    elif n.endswith((".zip", ".7z")) and any(k in n for k in ("windows", "win64", "win32", "-win", "_win", ".win", "msvc")):
        fmt_rank, fmt_label = 2, "ZIP"
    if fmt_rank is None:
        return None
    pen = (10 if "debug" in n else 0) + (5 if "unsigned" in n else 0)
    return (fmt_rank, _desktop_arch_rank(n) + pen, fmt_label)


def _linux_rank(name):
    n = (name or "").lower()
    if _is_noise_asset(n):
        return None
    if any(x in n for x in ("windows", "win64", "win32", "macos", "darwin", "osx", "android", ".apk", ".exe", ".msi", ".dmg")):
        return None
    fmt_rank = None
    fmt_label = ""
    if n.endswith(".appimage"):
        fmt_rank, fmt_label = 0, "AppImage"
    elif n.endswith(".deb"):
        fmt_rank, fmt_label = 1, "DEB"
    elif n.endswith(".rpm"):
        fmt_rank, fmt_label = 2, "RPM"
    elif n.endswith(".flatpak"):
        fmt_rank, fmt_label = 3, "Flatpak"
    elif n.endswith(".snap"):
        fmt_rank, fmt_label = 4, "Snap"
    elif n.endswith((".tar.gz", ".tar.xz", ".tgz", ".tar.bz2", ".zip")) and any(
        k in n for k in ("linux", "ubuntu", "debian", "fedora", "archlinux", "unknown-linux")
    ):
        fmt_rank, fmt_label = 5, "TAR" if not n.endswith(".zip") else "ZIP"
    if fmt_rank is None:
        return None
    pen = (10 if "debug" in n else 0) + (5 if "musl" in n else 0)
    return (fmt_rank, _desktop_arch_rank(n) + pen, fmt_label)


def _macos_rank(name):
    n = (name or "").lower()
    if _is_noise_asset(n):
        return None
    if any(x in n for x in ("windows", "win64", "win32", "linux", "android", ".apk", ".exe", ".msi", ".appimage", ".deb", ".rpm")):
        return None
    fmt_rank = None
    fmt_label = ""
    if n.endswith(".dmg"):
        fmt_rank, fmt_label = 0, "DMG"
    elif n.endswith(".pkg"):
        fmt_rank, fmt_label = 1, "PKG"
    elif n.endswith((".zip", ".tar.gz", ".tgz")) and any(
        k in n for k in ("macos", "darwin", "osx", "apple-darwin", "-mac", "_mac", ".mac")
    ):
        fmt_rank, fmt_label = 2, "ZIP" if n.endswith(".zip") else "TAR"
    if fmt_rank is None:
        return None
    pen = (10 if "debug" in n else 0) + (5 if "unsigned" in n else 0)
    return (fmt_rank, _desktop_arch_rank(n, prefer_apple_silicon=True) + pen, fmt_label)


def pick_platform_assets(assets):
    """Pick the best installer asset per desktop OS (windows, linux, macos)."""
    result = {}
    rankers = (("windows", _windows_rank), ("linux", _linux_rank), ("macos", _macos_rank))
    for os_key, rank_fn in rankers:
        candidates = []
        for a in (assets or []):
            if not isinstance(a, dict):
                continue
            name = a.get("name") or ""
            url = a.get("url") or a.get("browser_download_url") or ""
            if not name or not url:
                continue
            r = rank_fn(name)
            if r is not None:
                candidates.append((r[0], r[1], -(a.get("size") or 0), name.lower(), r[2], {
                    "name": name,
                    "size": a.get("size") or 0,
                    "url": url,
                    "fmt": r[2],
                }))
        if candidates:
            candidates.sort(key=lambda t: (t[0], t[1], t[2], t[3]))
            result[os_key] = candidates[0][5]
    return result


def _asset_sort_key(name):
    n = (name or "").lower()
    if n.endswith(".apk"):
        return (0, _apk_rank(n), n)
    if n.endswith(".aab"):
        return (1, 0, n)
    w = _windows_rank(n)
    if w is not None:
        return (2, w[0] * 10 + w[1], n)
    l = _linux_rank(n)
    if l is not None:
        return (3, l[0] * 10 + l[1], n)
    m = _macos_rank(n)
    if m is not None:
        return (4, m[0] * 10 + m[1], n)
    if _is_noise_asset(n):
        return (6, 0, n)
    return (5, 0, n)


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
                "release_assets": assets[:24],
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
