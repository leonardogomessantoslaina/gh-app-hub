"""GitHub API client: search, repo details, languages, README, issues."""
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
