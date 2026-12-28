"""Ingestion engine: turns GitHub repositories into catalog entries."""
import os
import re
import time
import threading
from datetime import datetime, timedelta, timezone

import db
import github_api as gh
from github_api import GitHub, RateLimited

LANG_COLORS = {
    "Python": "#3572A5", "JavaScript": "#f1e05a", "TypeScript": "#3178c6", "Java": "#b07219",
    "Go": "#00ADD8", "Rust": "#dea584", "C++": "#f34b7d", "C": "#555555", "C#": "#178600",
    "Ruby": "#701516", "PHP": "#4F5D95", "Swift": "#F05138", "Kotlin": "#A97BFF",
    "Dart": "#00B4AB", "Shell": "#89e051", "HTML": "#e34c26", "CSS": "#563d7c",
    "Vue": "#41b883", "Jupyter Notebook": "#DA5B0B", "Objective-C": "#438eff",
    "Scala": "#c22d40", "Elixir": "#6e4a7e", "Haskell": "#5e5086", "Lua": "#000080",
    "R": "#198CE7", "Perl": "#0298c3", "Zig": "#ec915c", "Nix": "#7e7eff",
    "Dockerfile": "#384d54", "PowerShell": "#012456", "Clojure": "#db5855",
    "OCaml": "#3be133", "Julia": "#a270ba", "Solidity": "#AA6746", "Assembly": "#6E4C13",
    "TeX": "#3D6117", "Vim Script": "#199f4b", "Makefile": "#427819", "CMake": "#DA3434",
}

SEARCH_BUDGET = int(os.environ.get("HUB_SEARCH_BUDGET", "10"))
LANG_REFRESH = int(os.environ.get("HUB_LANG_REFRESH", "3"))
# APK discovery costs 1 core-quota request per repo (recent releases), so it
# is budgeted per cycle like the language refresh. The CI workflow, which
# runs with a token, raises it via HUB_APK_REFRESH.
APK_REFRESH = int(os.environ.get("HUB_APK_REFRESH", "10"))
APK_RECHECK_DAYS = int(os.environ.get("HUB_APK_RECHECK_DAYS", "2"))
SEARCH_PER_PAGE = int(os.environ.get("HUB_PER_PAGE", "25"))

DISCOVERY_WATCHES_V2 = [
    ("query", "stars:>30 created:>{days_ago:30}"),
    ("query", "topic:android-app stars:>15 created:>{days_ago:60}"),
    ("query", "topic:android-app stars:>50 pushed:>{days_ago:14}"),
    ("query", "topic:self-hosted stars:>50 created:>{days_ago:45}"),
]

DESKTOP_WATCHES_V3 = [
    ("topic", "desktop-app"),
    ("topic", "windows-app"),
    ("topic", "linux-app"),
    ("topic", "macos-app"),
    ("topic", "tauri"),
    ("topic", "electron-app"),
    ("query", "topic:windows stars:>30 created:>{days_ago:60}"),
    ("query", "topic:linux-desktop stars:>20 pushed:>{days_ago:30}"),
    ("query", "topic:macos stars:>30 created:>{days_ago:60}"),
    ("query", "topic:desktop stars:>30 created:>{days_ago:60}"),
]

GAMES_WATCHES_V4 = [
    ("topic", "open-source-game"),
    ("topic", "game"),
    ("topic", "android-game"),
    ("topic", "retro-gaming"),
    ("topic", "game-launcher"),
    ("topic", "godot"),
    ("query", "topic:game stars:>50 created:>{days_ago:90}"),
    ("query", "topic:game-emulator stars:>30 pushed:>{days_ago:90}"),
]

CONFIG = {
    "interval_min": int(os.environ.get("HUB_INTERVAL_MIN", "10")),
    "seed_queries": [
        ("topic", "awesome-list"),  # handled specially below
    ],
    "default_watches": [
        ("topic", "ai-agent"),
        ("topic", "cli-app"),
        ("topic", "self-hosted"),
        ("topic", "developer-tools"),
        ("topic", "webapp"),
        ("topic", "chatbot"),
        ("topic", "automation"),
        ("topic", "android-app"),
        ("topic", "f-droid"),
        ("topic", "foss-android"),
        ("query", "stars:>1000 pushed:>{days_ago:90}"),
        *DISCOVERY_WATCHES_V2,
        *DESKTOP_WATCHES_V3,
        *GAMES_WATCHES_V4,
    ],
}

_DAYS_AGO_RE = re.compile(r"\{days_ago:(\d+)\}")


def _expand_dynamic_query(q, now_dt=None):
    """Replace `{days_ago:N}` placeholders with rolling UTC YYYY-MM-DD dates."""
    base = now_dt or datetime.now(timezone.utc)
    return _DAYS_AGO_RE.sub(
        lambda m: (base - timedelta(days=int(m.group(1)))).strftime("%Y-%m-%d"),
        q,
    )


def _q_for(kind, value, now_dt=None):
    """Build a GitHub search query for a watch entry."""
    val = _expand_dynamic_query(value, now_dt=now_dt)
    if kind == "topic":
        return f"topic:{val} stars:>50"
    if kind == "query":
        return val
    if kind == "org":
        return f"org:{val} stars:>1"
    if kind == "user":
        return f"user:{val} stars:>10"
    return val


def _search_params_for_round(kind, value, round_idx=0):
    """Rotate sort/page across cycles so discovery finds both top & fresh repos.

    Round 0 (mod 3): top starred page 1 (keeps core catalog fresh)
    Round 1 (mod 3): recently updated page 1 (catches new releases/pushes fast)
    Round 2 (mod 3): top starred page 2 (expands catalog beyond top 100)
    """
    r = int(round_idx) % 3
    if kind == "query" and ("created:>" in value or "pushed:>" in value):
        return ("updated", 1) if r == 1 else ("stars", 1)
    if r == 1:
        return ("updated", 1)
    if r == 2:
        return ("stars", 2)
    return ("stars", 1)


class Ingestor:
    def __init__(self):
        self.lock = threading.Lock()
        self.state = {
            "running": False, "last_run": None, "next_run": None,
            "last_added": 0, "last_updated": 0, "error": None,
            "interval_min": CONFIG["interval_min"],
        }
        self.gh = GitHub()
        self.stop_event = threading.Event()
        self.thread = None

    # ---------- helpers ----------
    def _emit(self, kind, msg):
        db.add_event(kind, msg)

    def ingest_repo(self, full_name, source="manual", detail=False):
        """Fetch one repo from GitHub, persist it. Returns (is_new, data)."""
        data = self.gh.repo(full_name)
        is_new = db.upsert_app(data, source=source)
        if detail:
            try:
                langs = self.gh._get(f"/repos/{full_name}/languages")
                db.set_languages(full_name, langs)
            except Exception:
                pass
            try:
                if hasattr(self.gh, "release_info_for_repo"):
                    info = self.gh.release_info_for_repo(full_name) or {}
                    info["android_stores"] = gh.extract_android_store_links(
                        data.get("homepage"), data.get("description"), info.get("release_body")
                    )
                    db.set_release_info(full_name, info)
                else:
                    db.set_apk(full_name, self.gh.apk_for_repo(full_name))
            except Exception:
                pass
        return is_new, data

    def run_watch(self, kind, value, per_page=20, source="auto", cycle_ts=None,
                  sort="stars", page=1):
        q = _q_for(kind, value)
        res = self.gh.search(q, sort=sort, per_page=per_page, page=page)
        added = updated = 0
        cycle_ts = cycle_ts or db.now()
        # the search response already carries the full repo objects: persist them
        # directly, so no extra per-repo request (and no core-quota burn) is needed.
        for item in res["items"]:
            try:
                is_new = db.upsert_app(item, source=source, cycle_ts=cycle_ts)
                added += int(is_new); updated += int(not is_new)
            except Exception as e:
                # a single bad row must not abort the whole watch
                self._emit("error", f"{item.get('full_name')}: {e}")
                continue
        return {"query": q, "total": res["total"], "added": added, "updated": updated,
                "items": res["items"]}

    # ---------- full cycle ----------
    def run_once(self):
        if not self.lock.acquire(blocking=False):
            return None
        added = updated = 0
        try:
            self.state["running"] = True
            self.state["error"] = None
            # a new cycle starts: clear a stale rate-limit message from a previous run
            saved = db.get_setting("state", {}) or {}
            saved["error"] = None
            db.set_setting("state", saved)
            watches = [w for w in db.list_watch() if w["enabled"]]
            if not watches:
                db.init_watches()
                watches = [w for w in db.list_watch() if w["enabled"]]
            # pure FIFO round-robin by id so every watch (topic & dynamic query) rotates fairly
            watches = sorted(watches, key=lambda w: w["id"])
            round_idx = int(db.get_setting("discovery_round", 0) or 0)
            used = 0
            cycle_ts = db.now()
            for w in watches:
                if used >= SEARCH_BUDGET:
                    self._emit("watch", f"Orçamento de busca do ciclo esgotado; {w['kind']}:{w['value']} fica para o próximo")
                    continue
                sort, page = _search_params_for_round(w["kind"], w["value"], round_idx)
                try:
                    r = self.run_watch(w["kind"], w["value"], per_page=SEARCH_PER_PAGE,
                                       cycle_ts=cycle_ts, sort=sort, page=page)
                    used += 1
                    added += r["added"]; updated += r["updated"]
                    self._emit("watch", f"{w['kind']}:{w['value']} ({sort}/p{page}) → {r['added']} novos, {r['updated']} atualizados")
                except RateLimited as e:
                    self.state["error"] = f"Limite do GitHub atingido; nova tentativa após {time.strftime('%H:%M', time.localtime(e.reset))}"
                    self._emit("rate", self.state["error"])
                    break
                except Exception as e:
                    self._emit("error", f"{w['kind']}:{w['value']} falhou: {e}")
            # round-robin: move the watches already used to the end
            self._rotate(watches[:used])
            if used:
                db.set_setting("discovery_round", (round_idx + 1) % 3)
            # language breakdown needs /languages (core quota); only when we have
            # budget and only a handful per cycle
            self._refresh_languages(limit=LANG_REFRESH)
            self._refresh_apks(limit=APK_REFRESH)
            self.state["last_added"] = added
            self.state["last_updated"] = updated
            self.state["last_run"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            # persist counters so a restart doesn't lose the visible state
            db.set_setting("state", {"last_run": self.state["last_run"], "last_added": added,
                                     "last_updated": updated, "error": self.state["error"]})
            if used:
                self._emit("cycle", f"Ciclo concluído: +{added} novos, {updated} atualizados")
        finally:
            self.state["running"] = False
            self.lock.release()
        return {"added": added, "updated": updated}

    def _rotate(self, used_watches):
        """Push the watches just consumed to the back of the queue."""
        try:
            with db.connect() as con:
                max_id = con.execute("SELECT COALESCE(MAX(id),0) m FROM watch").fetchone()["m"]
                for w in used_watches:
                    max_id += 1
                    con.execute("UPDATE watch SET id=? WHERE id=?", (max_id, w["id"]))
        except Exception:
            pass

    def _refresh_languages(self, limit=8):
        """Fetch per-language bytes for the most-starred apps lacking breakdown."""
        try:
            with db.connect() as con:
                rows = con.execute("""SELECT full_name FROM apps WHERE status='active'
                    AND full_name NOT IN (SELECT DISTINCT full_name FROM languages)
                    ORDER BY stars DESC LIMIT ?""", (limit,)).fetchall()
        except Exception:
            return
        for r in rows:
            try:
                langs = self.gh._get(f"/repos/{r['full_name']}/languages")
                if langs:
                    db.set_languages(r["full_name"], langs)
            except RateLimited:
                return
            except Exception:
                continue

    def _refresh_apks(self, limit=10, recheck_days=None):
        """Look for an installable APK and latest release in each repo.

        Budgeted per cycle (1 core-quota request per repo):
          1. Never-checked Android candidates (Kotlin/Dart/android/f-droid/flutter/apk)
          2. Remaining never-checked repos (most-starred first)
          3. Repos pushed since our last release check (last_pushed > apk_checked_at),
             prioritizing known-APK / Android repos so new releases show up quickly
          4. Stalest checks older than `recheck_days` (default 2 days)
        Stops quietly on rate limit; a failed repo keeps its previous data.
        """
        if limit <= 0:
            return 0
        days = APK_RECHECK_DAYS if recheck_days is None else recheck_days
        cutoff = (datetime.now(timezone.utc) - timedelta(days=int(days))).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            with db.connect() as con:
                rows = con.execute(
                    """SELECT full_name, homepage, description FROM apps WHERE status='active'
                       AND (apk_checked_at IS NULL
                            OR (last_pushed IS NOT NULL AND last_pushed > apk_checked_at)
                            OR apk_checked_at < ?)
                       ORDER BY CASE
                                  WHEN apk_checked_at IS NULL AND (
                                    language IN ('Kotlin', 'Dart')
                                    OR lower(COALESCE(topics, '')) LIKE '%android%'
                                    OR lower(COALESCE(topics, '')) LIKE '%f-droid%'
                                    OR lower(COALESCE(topics, '')) LIKE '%fdroid%'
                                    OR lower(COALESCE(topics, '')) LIKE '%flutter%'
                                    OR lower(COALESCE(topics, '')) LIKE '%apk%'
                                  ) THEN 0
                                  WHEN apk_checked_at IS NULL AND (
                                    language IN ('Swift', 'C#')
                                    OR lower(COALESCE(topics, '')) LIKE '%desktop%'
                                    OR lower(COALESCE(topics, '')) LIKE '%windows%'
                                    OR lower(COALESCE(topics, '')) LIKE '%macos%'
                                    OR lower(COALESCE(topics, '')) LIKE '%linux-app%'
                                    OR lower(COALESCE(topics, '')) LIKE '%tauri%'
                                    OR lower(COALESCE(topics, '')) LIKE '%electron%'
                                    OR lower(COALESCE(topics, '')) LIKE '%game%'
                                    OR lower(COALESCE(topics, '')) LIKE '%godot%'
                                  ) THEN 1
                                  WHEN apk_checked_at IS NULL THEN 2
                                  WHEN last_pushed IS NOT NULL AND last_pushed > apk_checked_at AND (
                                    (apk_url IS NOT NULL AND apk_url <> '')
                                    OR language IN ('Kotlin', 'Dart', 'Swift', 'C#')
                                    OR lower(COALESCE(topics, '')) LIKE '%android%'
                                    OR lower(COALESCE(topics, '')) LIKE '%desktop%'
                                    OR lower(COALESCE(topics, '')) LIKE '%windows%'
                                    OR lower(COALESCE(topics, '')) LIKE '%macos%'
                                    OR lower(COALESCE(topics, '')) LIKE '%tauri%'
                                    OR lower(COALESCE(topics, '')) LIKE '%electron%'
                                    OR lower(COALESCE(topics, '')) LIKE '%game%'
                                    OR lower(COALESCE(topics, '')) LIKE '%godot%'
                                  ) THEN 3
                                  WHEN last_pushed IS NOT NULL AND last_pushed > apk_checked_at THEN 4
                                  ELSE 5
                                END,
                                apk_checked_at ASC, stars DESC
                       LIMIT ?""",
                    (cutoff, limit)).fetchall()
        except Exception:
            return 0
        done = 0
        for r in rows:
            try:
                if hasattr(self.gh, "release_info_for_repo"):
                    info = self.gh.release_info_for_repo(r["full_name"]) or {}
                    info["android_stores"] = gh.extract_android_store_links(
                        r["homepage"], r["description"], info.get("release_body")
                    )
                    db.set_release_info(r["full_name"], info)
                else:
                    db.set_apk(r["full_name"], self.gh.apk_for_repo(r["full_name"]))
                done += 1
            except RateLimited:
                break
            except Exception:
                continue
        return done

    # ---------- background loop ----------
    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._loop, daemon=True, name="ingestor")
        self.thread.start()

    def stop(self):
        self.stop_event.set()

    def _loop(self):
        while not self.stop_event.is_set():
            try:
                self.run_once()
            except Exception as e:  # never die
                self.state["error"] = str(e)
                self._emit("error", str(e))
            interval = int(db.get_setting("interval_min", CONFIG["interval_min"])) * 60
            self.state["interval_min"] = interval // 60
            self.state["next_run"] = datetime.fromtimestamp(
                time.time() + interval, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            self.stop_event.wait(interval)

    def set_interval(self, minutes):
        minutes = max(1, int(minutes))
        db.set_setting("interval_min", minutes)
        self.state["interval_min"] = minutes
        return minutes


def bootstrap():
    """First run: seed watches + a couple of queries to have content."""
    db.init()
    if not db.get_setting("bootstrapped"):
        for kind, value in CONFIG["default_watches"]:
            db.add_watch(kind, value)
        # a couple of generic "app" queries so the catalog has substance even offline
        db.add_watch("query", "stars:>2000 language:python pushed:>{days_ago:180}")
        db.set_setting("bootstrapped", True)
        db.set_setting("android_watches_v1", True)
        db.set_setting("discovery_watches_v2", True)
        db.set_setting("desktop_watches_v3", True)
        db.set_setting("games_watches_v4", True)
        return
    if not db.get_setting("android_watches_v1"):
        for kind, value in (("topic", "android-app"), ("topic", "f-droid"),
                            ("topic", "foss-android")):
            db.add_watch(kind, value)
        db.set_setting("android_watches_v1", True)
    if not db.get_setting("discovery_watches_v2"):
        for kind, value in DISCOVERY_WATCHES_V2:
            db.add_watch(kind, value)
        db.set_setting("discovery_watches_v2", True)
    if not db.get_setting("desktop_watches_v3"):
        for kind, value in DESKTOP_WATCHES_V3:
            db.add_watch(kind, value)
        db.set_setting("desktop_watches_v3", True)
    if not db.get_setting("games_watches_v4"):
        for kind, value in GAMES_WATCHES_V4:
            db.add_watch(kind, value)
        db.set_setting("games_watches_v4", True)


if __name__ == "__main__":
    bootstrap()
    ing = Ingestor()
    print("Running one ingestion cycle...")
    print(ing.run_once())
