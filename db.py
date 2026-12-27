"""SQLite persistence for the app hub."""
import os
import json
import sqlite3
from datetime import datetime, timezone

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("HUB_DB", os.path.join(BASE, "data", "hub.db"))


def now():
    """Second-resolution UTC timestamp (snapshots are keyed by it)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=30000")
    try:
        _migrate(con)
    except Exception:
        pass
    return con


SCHEMA = """
CREATE TABLE IF NOT EXISTS apps (
  full_name   TEXT PRIMARY KEY,
  name        TEXT, owner TEXT, description TEXT, html_url TEXT,
  homepage    TEXT, stars INTEGER DEFAULT 0, forks INTEGER DEFAULT 0,
  language    TEXT, topics TEXT, license TEXT, archived INTEGER DEFAULT 0,
  owner_avatar TEXT,
  source      TEXT DEFAULT 'manual',   -- manual | auto | topic
  status      TEXT DEFAULT 'active',   -- active | hidden
  first_seen  TEXT, last_synced TEXT, last_pushed TEXT,
  created_at  TEXT, updated_at TEXT,
  apk_url TEXT, apk_name TEXT, apk_size INTEGER, apk_version TEXT,
  apk_checked_at TEXT,
  release_tag TEXT, release_name TEXT, release_body TEXT,
  release_date TEXT, release_url TEXT, release_prerelease INTEGER DEFAULT 0,
  release_assets TEXT, android_stores TEXT
);
CREATE TABLE IF NOT EXISTS languages (
  full_name TEXT, lang TEXT, bytes INTEGER,
  PRIMARY KEY (full_name, lang)
);
CREATE TABLE IF NOT EXISTS snapshots (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  full_name TEXT, stars INTEGER, forks INTEGER, issues INTEGER,
  at TEXT,
  UNIQUE(full_name, at)
);
CREATE TABLE IF NOT EXISTS settings (
  k TEXT PRIMARY KEY, v TEXT
);
CREATE TABLE IF NOT EXISTS watch (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT,          -- topic | query | org | user
  value TEXT,
  enabled INTEGER DEFAULT 1,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT, message TEXT, at TEXT
);
"""


# Columns added after the first release; existing databases (e.g. the CI
# cache) get them via guarded ALTER TABLE, without losing any row.
_MIGRATIONS = {
    "apps": {
        "apk_url": "TEXT", "apk_name": "TEXT", "apk_size": "INTEGER",
        "apk_version": "TEXT", "apk_checked_at": "TEXT",
        "release_tag": "TEXT", "release_name": "TEXT", "release_body": "TEXT",
        "release_date": "TEXT", "release_url": "TEXT",
        "release_prerelease": "INTEGER DEFAULT 0",
        "release_assets": "TEXT", "android_stores": "TEXT",
    },
}
_migrated_for = set()


def _migrate(con):
    if DB_PATH in _migrated_for:
        return
    for table, cols in _MIGRATIONS.items():
        have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
        if not have:
            continue  # table does not exist yet; SCHEMA will create it whole
        for col, decl in cols.items():
            if col not in have:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
    _migrated_for.add(DB_PATH)


def init():
    with connect() as con:
        con.executescript(SCHEMA)
        _migrate(con)


# ---------- settings ----------
def get_setting(k, default=None):
    with connect() as con:
        r = con.execute("SELECT v FROM settings WHERE k=?", (k,)).fetchone()
        return json.loads(r["v"]) if r else default


def set_setting(k, v):
    with connect() as con:
        con.execute("INSERT INTO settings(k,v) VALUES(?,?) "
                    "ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, json.dumps(v)))


# ---------- apps ----------
def _row(r):
    d = dict(r)
    for col in ("topics", "release_assets", "android_stores"):
        raw = d.get(col)
        if isinstance(raw, list):
            continue
        try:
            parsed = json.loads(raw or "[]")
            d[col] = parsed if isinstance(parsed, list) else []
        except Exception:
            d[col] = []
    return d


def upsert_app(a, source="manual", cycle_ts=None):
    con = connect()
    try:
        con.execute("BEGIN IMMEDIATE")
        cur = con.execute("SELECT full_name, stars, forks FROM apps WHERE full_name=?",
                          (a["full_name"],)).fetchone()
        if cur:
            con.execute("""UPDATE apps SET name=?, owner=?, description=?, html_url=?, homepage=?,
                stars=?, forks=?, language=?, topics=?, license=?, archived=?, owner_avatar=?,
                last_synced=?, last_pushed=?, created_at=?, updated_at=? WHERE full_name=?""",
                        (a["name"], a["owner"], a["description"], a["html_url"], a.get("homepage", ""),
                         a["stars"], a["forks"], a.get("language"), json.dumps(a.get("topics", [])),
                         a.get("license"), int(a.get("archived", 0)), a.get("owner_avatar"),
                         now(), a.get("pushed_at"), a.get("created_at"), a.get("updated_at"),
                         a["full_name"]))
        else:
            con.execute("""INSERT INTO apps(full_name,name,owner,description,html_url,homepage,stars,forks,
                language,topics,license,archived,owner_avatar,source,status,first_seen,last_synced,
                last_pushed,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'active', ?, ?, ?, ?, ?)""",
                        (a["full_name"], a["name"], a["owner"], a["description"], a["html_url"],
                         a.get("homepage", ""), a["stars"], a["forks"], a.get("language"),
                         json.dumps(a.get("topics", [])), a.get("license"), int(a.get("archived", 0)),
                         a.get("owner_avatar"), source, now(), now(), a.get("pushed_at"),
                         a.get("created_at"), a.get("updated_at")))
        # snapshot: one reading per app per cycle, keyed by the cycle timestamp
        # (a cycle updates ~175 apps in the same second -> same `at` for all of them)
        ts = cycle_ts or now()
        con.execute("""INSERT INTO snapshots(full_name,stars,forks,issues,at) VALUES(?,?,?,?,?)
                       ON CONFLICT(full_name, at) DO UPDATE SET stars=excluded.stars,
                           forks=excluded.forks, issues=excluded.issues""",
                    (a["full_name"], a["stars"], a["forks"], a.get("open_issues", 0), ts))
        # prune snapshots > 240 per app
        con.execute("""DELETE FROM snapshots WHERE full_name=? AND id NOT IN
            (SELECT id FROM snapshots WHERE full_name=? ORDER BY id DESC LIMIT 240)""",
                    (a["full_name"], a["full_name"]))
        con.commit()
        return not cur
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def list_apps(q="", language="", sort="stars", limit=100, offset=0, only_apk=False):
    where = ["status='active'"]
    args = []
    if q:
        where.append("(name LIKE ? OR description LIKE ? OR full_name LIKE ? OR topics LIKE ?)")
        args += [f"%{q}%"] * 4
    if language:
        where.append("language=?"); args.append(language)
    if only_apk:
        where.append("apk_url IS NOT NULL AND apk_url <> ''")
    order = {"stars": "stars DESC", "updated": "last_pushed DESC",
             "new": "first_seen DESC", "name": "name COLLATE NOCASE ASC"}.get(sort, "stars DESC")
    sql = f"SELECT * FROM apps WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ? OFFSET ?"
    with connect() as con:
        rows = con.execute(sql, args + [limit, offset]).fetchall()
        total = con.execute(f"SELECT COUNT(*) c FROM apps WHERE {' AND '.join(where)}", args).fetchone()["c"]
        return [_row(r) for r in rows], total


def get_app(full_name):
    with connect() as con:
        r = con.execute("SELECT * FROM apps WHERE full_name=?", (full_name,)).fetchone()
        if not r:
            return None
        d = _row(r)
        d["snapshots"] = [dict(x) for x in con.execute(
            "SELECT stars,forks,issues,at FROM snapshots WHERE full_name=? ORDER BY id", (full_name,))]
        d["langs"] = [dict(x) for x in con.execute(
            "SELECT lang,bytes FROM languages WHERE full_name=? ORDER BY bytes DESC", (full_name,))]
        return d


def set_apk(full_name, info):
    """Record the APK found in the repo's releases (info=None: none found).

    Always stamps apk_checked_at, so the collector knows when to look again.
    Only the apk_* columns are touched; upsert_app never writes them, so a
    catalogue refresh cannot erase a known APK.
    """
    info = info or {}
    with connect() as con:
        con.execute("""UPDATE apps SET apk_url=?, apk_name=?, apk_size=?,
            apk_version=?, apk_checked_at=? WHERE full_name=?""",
                    (info.get("apk_url"), info.get("apk_name"), info.get("apk_size"),
                     info.get("apk_version"), now(), full_name))


def set_release_info(full_name, info):
    """Record latest release metadata, assets, store links, and best APK."""
    info = info or {}
    assets = info.get("release_assets")
    stores = info.get("android_stores")
    with connect() as con:
        con.execute("""UPDATE apps SET apk_url=?, apk_name=?, apk_size=?,
            apk_version=?, release_tag=?, release_name=?, release_body=?,
            release_date=?, release_url=?, release_prerelease=?,
            release_assets=?, android_stores=?,
            apk_checked_at=? WHERE full_name=?""",
                    (info.get("apk_url"), info.get("apk_name"), info.get("apk_size"),
                     info.get("apk_version"), info.get("release_tag"),
                     info.get("release_name"), info.get("release_body"),
                     info.get("release_date"), info.get("release_url"),
                     int(bool(info.get("release_prerelease"))),
                     json.dumps(assets if isinstance(assets, list) else []),
                     json.dumps(stores if isinstance(stores, list) else []),
                     now(), full_name))


def set_status(full_name, status):
    with connect() as con:
        con.execute("UPDATE apps SET status=? WHERE full_name=?", (status, full_name))


def delete_app(full_name):
    with connect() as con:
        for t in ("apps", "languages", "snapshots"):
            con.execute(f"DELETE FROM {t} WHERE full_name=?", (full_name,))


def stats():
    with connect() as con:
        a = con.execute("SELECT COUNT(*) c, COALESCE(SUM(stars),0) s FROM apps WHERE status='active'").fetchone()
        langs = con.execute("""SELECT language l, COUNT(*) c FROM apps WHERE status='active'
                               AND language IS NOT NULL GROUP BY language ORDER BY c DESC LIMIT 12""").fetchall()
        new = con.execute("""SELECT COUNT(*) c FROM apps WHERE status='active'
                             AND first_seen >= datetime('now','-7 day')""").fetchone()["c"]
        apk = con.execute("""SELECT COUNT(*) c FROM apps WHERE status='active'
            AND apk_url IS NOT NULL AND apk_url <> ''""").fetchone()["c"]
        return {"apps": a["c"], "stars": a["s"], "new_7d": new, "apk": apk,
                "langs": [dict(x) for x in langs]}


# ---------- languages ----------
def set_languages(full_name, langs):
    with connect() as con:
        con.execute("DELETE FROM languages WHERE full_name=?", (full_name,))
        for k, v in (langs or {}).items():
            con.execute("INSERT INTO languages(full_name,lang,bytes) VALUES(?,?,?)", (full_name, k, v))


# ---------- watch ----------
def list_watch():
    with connect() as con:
        return [dict(r) for r in con.execute("SELECT * FROM watch ORDER BY id DESC")]


def init_watches(defaults=None):
    defaults = defaults or [
        ("topic", "ai-agent"), ("topic", "cli-app"), ("topic", "self-hosted"),
        ("topic", "developer-tools"), ("topic", "webapp"),
    ]
    for kind, value in defaults:
        add_watch(kind, value)


def add_watch(kind, value):
    with connect() as con:
        cur = con.execute("SELECT id FROM watch WHERE kind=? AND value=?", (kind, value)).fetchone()
        if cur:
            con.execute("UPDATE watch SET enabled=1 WHERE id=?", (cur["id"],))
            return cur["id"]
        cur = con.execute("INSERT INTO watch(kind,value,enabled,created_at) VALUES(?,?,1,?)",
                          (kind, value, now()))
        return cur.lastrowid


def remove_watch(wid):
    with connect() as con:
        con.execute("DELETE FROM watch WHERE id=?", (wid,))


def toggle_watch(wid, enabled):
    with connect() as con:
        con.execute("UPDATE watch SET enabled=? WHERE id=?", (int(enabled), wid))


# ---------- events ----------
def add_event(kind, message):
    with connect() as con:
        con.execute("INSERT INTO events(kind,message,at) VALUES(?,?,?)", (kind, message, now()))
        con.execute("DELETE FROM events WHERE id NOT IN (SELECT id FROM events ORDER BY id DESC LIMIT 200)")


def list_events(limit=50):
    with connect() as con:
        return [dict(r) for r in con.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,))]
