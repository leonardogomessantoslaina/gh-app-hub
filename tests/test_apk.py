"""Testes da descoberta/botão de APK — dados fake, sem rede.

Rodar: python3 -m unittest discover -s tests -v
"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db
import github_api as gh
import build_static as bs


def asset(name, size=10_000_000):
    return {"name": name, "size": size,
            "browser_download_url": f"https://example.test/dl/{name}"}


def release(tag, assets, prerelease=False, draft=False):
    return {"tag_name": tag, "prerelease": prerelease, "draft": draft,
            "assets": assets}


class PickAsset(unittest.TestCase):
    def test_universal_wins(self):
        a = gh.pick_apk_asset([asset("app-x86.apk"), asset("app-arm64-v8a.apk"),
                               asset("app-universal.apk")])
        self.assertEqual(a["name"], "app-universal.apk")

    def test_arm64_beats_generic_and_x86(self):
        a = gh.pick_apk_asset([asset("app.apk"), asset("app-x86_64.apk"),
                               asset("app-arm64-v8a.apk")])
        self.assertEqual(a["name"], "app-arm64-v8a.apk")

    def test_generic_beats_32bit_and_x86(self):
        a = gh.pick_apk_asset([asset("app-armeabi-v7a.apk"), asset("app.apk")])
        self.assertEqual(a["name"], "app.apk")

    def test_debug_and_unsigned_avoided(self):
        a = gh.pick_apk_asset([asset("app-universal-debug.apk"),
                               asset("app-arm64-v8a.apk")])
        self.assertEqual(a["name"], "app-arm64-v8a.apk")

    def test_no_apk(self):
        self.assertIsNone(gh.pick_apk_asset([asset("app.zip"), asset("app.aab")]))
        self.assertIsNone(gh.pick_apk_asset([]))
        self.assertIsNone(gh.pick_apk_asset(None))


class FindApk(unittest.TestCase):
    def test_stable_beats_newer_prerelease(self):
        info = gh.find_apk([
            release("v2.0-beta", [asset("app.apk")], prerelease=True),
            release("v1.9", [asset("app.apk")]),
        ])
        self.assertEqual(info["apk_version"], "v1.9")

    def test_prerelease_only_when_no_stable_apk(self):
        info = gh.find_apk([
            release("v2.0-beta", [asset("app.apk")], prerelease=True),
            release("v1.9", [asset("app.zip")]),
        ])
        self.assertEqual(info["apk_version"], "v2.0-beta")

    def test_draft_ignored_and_none(self):
        self.assertIsNone(gh.find_apk([release("v1", [asset("a.apk")], draft=True)]))
        self.assertIsNone(gh.find_apk([]))
        self.assertIsNone(gh.find_apk(None))

    def test_fields(self):
        info = gh.find_apk([release("v3.1", [asset("app-universal.apk", 123)])])
        self.assertEqual(info, {"apk_url": "https://example.test/dl/app-universal.apk",
                                "apk_name": "app-universal.apk", "apk_size": 123,
                                "apk_version": "v3.1"})


class DbMigrationAndFilter(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old_path = db.DB_PATH
        db.DB_PATH = os.path.join(self.tmp, "hub.db")
        db._migrated_for.discard(db.DB_PATH)
        # banco antigo, sem as colunas de APK (como o cache do CI)
        con = sqlite3.connect(db.DB_PATH)
        con.executescript("""
        CREATE TABLE apps (full_name TEXT PRIMARY KEY, name TEXT, owner TEXT,
          description TEXT, html_url TEXT, homepage TEXT, stars INTEGER DEFAULT 0,
          forks INTEGER DEFAULT 0, language TEXT, topics TEXT, license TEXT,
          archived INTEGER DEFAULT 0, owner_avatar TEXT,
          source TEXT DEFAULT 'manual', status TEXT DEFAULT 'active',
          first_seen TEXT, last_synced TEXT, last_pushed TEXT,
          created_at TEXT, updated_at TEXT);
        INSERT INTO apps(full_name,name,owner,description,html_url,stars,forks,topics)
        VALUES ('dono/com-apk','com-apk','dono','x','https://github.com/dono/com-apk',10,1,'[]'),
               ('dono/sem-apk','sem-apk','dono','y','https://github.com/dono/sem-apk',5,0,'[]');
        """)
        con.commit(); con.close()
        db.init()

    def tearDown(self):
        db.DB_PATH = self.old_path

    def test_migration_keeps_rows_and_adds_columns(self):
        apps, total = db.list_apps()
        self.assertEqual(total, 2)
        self.assertIn("apk_url", apps[0])

    def test_set_apk_upsert_preserves_and_filter(self):
        db.set_apk("dono/com-apk", {"apk_url": "https://example.test/a.apk",
                                    "apk_name": "a.apk", "apk_size": 42,
                                    "apk_version": "v1"})
        db.set_apk("dono/sem-apk", None)
        # refresh do catálogo não pode apagar o APK conhecido
        db.upsert_app({"full_name": "dono/com-apk", "name": "com-apk", "owner": "dono",
                       "description": "novo", "html_url": "https://github.com/dono/com-apk",
                       "stars": 11, "forks": 2, "topics": []})
        a = db.get_app("dono/com-apk")
        self.assertEqual(a["apk_url"], "https://example.test/a.apk")
        self.assertTrue(a["apk_checked_at"])
        only, total = db.list_apps(only_apk=True)
        self.assertEqual((total, only[0]["full_name"]), (1, "dono/com-apk"))
        self.assertEqual(db.stats()["apk"], 1)


class RefreshBudget(unittest.TestCase):
    def test_priority_limit_and_rate_limit(self):
        import ingest
        tmp = tempfile.mkdtemp()
        old = db.DB_PATH
        db.DB_PATH = os.path.join(tmp, "hub.db")
        db._migrated_for.discard(db.DB_PATH)
        try:
            db.init()
            for i, stars in enumerate((100, 50, 10)):
                db.upsert_app({"full_name": f"d/app{i}", "name": f"app{i}", "owner": "d",
                               "description": "", "html_url": "https://x", "stars": stars,
                               "forks": 0, "topics": []})
            ing = ingest.Ingestor.__new__(ingest.Ingestor)
            calls = []

            class FakeGH:
                def apk_for_repo(self, fn):
                    calls.append(fn)
                    if len(calls) == 2:
                        raise gh.RateLimited(0)
                    return {"apk_url": "https://example.test/a.apk",
                            "apk_name": "a.apk", "apk_size": 1, "apk_version": "v1"}
            ing.gh = FakeGH()
            done = ing._refresh_apks(limit=10)
            self.assertEqual(done, 1)                 # parou no rate limit
            self.assertEqual(calls, ["d/app0", "d/app1"])  # mais estrelas primeiro
            self.assertIsNotNone(db.get_app("d/app0")["apk_checked_at"])
            self.assertIsNone(db.get_app("d/app1")["apk_checked_at"])  # fica na fila
            self.assertEqual(ing._refresh_apks(limit=0), 0)
        finally:
            db.DB_PATH = old


class Rendering(unittest.TestCase):
    APP = {"full_name": "dono/com-apk", "name": "com-apk", "owner": "dono",
           "description": "desc", "html_url": "https://github.com/dono/com-apk",
           "stars": 10, "forks": 1, "language": "Kotlin", "topics": ["android"],
           "license": "MIT", "owner_avatar": None,
           "apk_url": "https://example.test/app.apk", "apk_name": "app.apk",
           "apk_size": 12_582_912, "apk_version": "v2.0"}

    def test_card_button_and_title_unchanged(self):
        html = bs._card(self.APP)
        self.assertIn('href="downloads/app-hub.apk"', html)          # título igual
        self.assertIn("⬇ Instalar APK", html)
        self.assertIn('href="https://example.test/app.apk" download rel="noopener"', html)
        self.assertIn("v2.0 · 12,0 MB", html)
        self.assertIn("Ver detalhes", html)
        self.assertIn("Ver no GitHub", html)

    def test_card_without_apk_has_no_button(self):
        a = {k: v for k, v in self.APP.items() if not k.startswith("apk_")}
        self.assertNotIn("Instalar APK", bs._card(a))   # dados antigos não quebram

    def test_index_filter_and_detail(self):
        with tempfile.TemporaryDirectory() as out:
            stats = {"apps": 1, "stars": 10, "new_7d": 0, "langs": []}
            bs.build_index(out, stats, [self.APP])
            index = open(os.path.join(out, "index.html"), encoding="utf-8").read()
            self.assertIn('id="only-apk"', index)
            self.assertIn("Só com APK", index)
            bs.build_detail(out, dict(self.APP, snapshots=[], langs=[]))
            detail = open(os.path.join(out, "app/dono/com-apk/index.html"),
                          encoding="utf-8").read()
            self.assertIn("⬇ Instalar APK", detail)
            self.assertIn("Instalar o App Hub no Android", detail)


class PublishRebuild(unittest.TestCase):
    def test_old_data_plus_apk_item(self):
        import publish_static
        with tempfile.TemporaryDirectory() as docs:
            os.makedirs(os.path.join(docs, "data", "apps", "dono"))
            item = dict(Rendering.APP)
            old_item = {k: v for k, v in item.items() if not k.startswith("apk_")}
            old_item.update(full_name="dono/sem-apk", name="sem-apk")
            json.dump({"total": 2, "items": [item, old_item]},
                      open(os.path.join(docs, "data", "apps.json"), "w"))
            json.dump({"apps": 2, "stars": 20, "new_7d": 0, "langs": []},
                      open(os.path.join(docs, "data", "stats.json"), "w"))
            for it in (item, old_item):  # detalhe antigo, sem campos de APK
                det = {k: v for k, v in it.items() if not k.startswith("apk_")}
                det.update(snapshots=[], langs=[])
                json.dump(det, open(os.path.join(
                    docs, "data", "apps", f"{it['full_name']}.json"), "w"))
            publish_static.rebuild(docs)
            index = open(os.path.join(docs, "index.html"), encoding="utf-8").read()
            self.assertIn("⬇ Instalar APK", index)
            self.assertIn('id="only-apk"', index)
            detail = open(os.path.join(docs, "app/dono/com-apk/index.html"),
                          encoding="utf-8").read()
            self.assertIn("https://example.test/app.apk", detail)  # veio do catálogo


if __name__ == "__main__":
    unittest.main()
