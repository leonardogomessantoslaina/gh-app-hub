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


def release(tag, assets, prerelease=False, draft=False, name=None, body="",
            published_at="2026-12-20T12:00:00Z", html_url=None):
    return {"tag_name": tag, "name": name or tag, "body": body,
            "published_at": published_at,
            "html_url": html_url or f"https://example.test/releases/{tag}",
            "prerelease": prerelease, "draft": draft, "assets": assets}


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


class LatestRelease(unittest.TestCase):
    def test_stable_beats_prerelease_and_extracts_notes(self):
        info = gh.extract_release_info([
            release("v2.0-rc1", [asset("app.apk")], prerelease=True, body="beta"),
            release("v1.9", [asset("app-universal.apk", 500)], name="Versão 1.9",
                    body="Novidades da 1.9", published_at="2026-12-25T10:00:00Z"),
        ])
        self.assertEqual(info["release_tag"], "v1.9")
        self.assertEqual(info["release_name"], "Versão 1.9")
        self.assertEqual(info["release_body"], "Novidades da 1.9")
        self.assertEqual(info["release_date"], "2026-12-25T10:00:00Z")
        self.assertFalse(info["release_prerelease"])
        self.assertEqual(info["apk_name"], "app-universal.apk")

    def test_release_without_apk_still_returns_release_info(self):
        info = gh.extract_release_info([
            release("v4.0", [asset("app.tar.gz")], body="Só Linux"),
        ])
        self.assertEqual(info["release_tag"], "v4.0")
        self.assertEqual(info["release_body"], "Só Linux")
        self.assertNotIn("apk_url", info)

    def test_draft_only_returns_none(self):
        self.assertIsNone(gh.extract_release_info([
            release("v1.0", [asset("a.apk")], draft=True),
        ]))


class DbMigrationAndFilter(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old_path = db.DB_PATH
        db.DB_PATH = os.path.join(self.tmp, "hub.db")
        db._migrated_for.discard(db.DB_PATH)
        # banco antigo, sem as colunas de APK/release (como o cache do CI)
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
        self.assertIn("release_tag", apps[0])
        self.assertIn("release_body", apps[0])

    def test_set_release_info_upsert_preserves_and_filter(self):
        db.set_release_info("dono/com-apk", {
            "apk_url": "https://example.test/a.apk",
            "apk_name": "a.apk", "apk_size": 42, "apk_version": "v1",
            "release_tag": "v1", "release_name": "Release v1",
            "release_body": "Correções e melhorias",
            "release_date": "2026-12-20T00:00:00Z",
            "release_url": "https://example.test/releases/v1",
            "release_prerelease": False,
        })
        db.set_apk("dono/sem-apk", None)
        # refresh do catálogo não pode apagar o APK nem o último release conhecido
        db.upsert_app({"full_name": "dono/com-apk", "name": "com-apk", "owner": "dono",
                       "description": "novo", "html_url": "https://github.com/dono/com-apk",
                       "stars": 11, "forks": 2, "topics": []})
        a = db.get_app("dono/com-apk")
        self.assertEqual(a["apk_url"], "https://example.test/a.apk")
        self.assertEqual(a["release_tag"], "v1")
        self.assertEqual(a["release_body"], "Correções e melhorias")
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
           "description": "Aplicação completa para testes",
           "html_url": "https://github.com/dono/com-apk",
           "homepage": "https://com-apk.example.test",
           "stars": 10, "forks": 1, "language": "Kotlin", "topics": ["android"],
           "license": "MIT", "owner_avatar": None,
           "apk_url": "https://example.test/app.apk", "apk_name": "app.apk",
           "apk_size": 12_582_912, "apk_version": "v2.0",
           "release_tag": "v2.0", "release_name": "Lançamento 2.0",
           "release_body": "Novo motor e suporte completo a Android.",
           "release_date": "2026-12-20T12:00:00Z",
           "release_url": "https://github.com/dono/com-apk/releases/tag/v2.0",
           "release_prerelease": False}

    def test_card_title_links_to_detail_with_subtle_apk_badge(self):
        html = bs._card(self.APP)
        self.assertIn('class="card-top" href="app/dono/com-apk/index.html"', html)
        self.assertNotIn('downloads/app-hub.apk', html)
        self.assertIn('class="tag apk-tag"', html)
        self.assertNotIn("⬇ Baixar APK", html)
        self.assertNotIn("⬇ Instalar APK", html)
        self.assertIn("Ver detalhes", html)
        self.assertIn("Ver no GitHub", html)

    def test_card_without_apk_has_no_badge(self):
        a = {k: v for k, v in self.APP.items() if not k.startswith("apk_")}
        self.assertNotIn("apk-tag", bs._card(a))   # dados antigos não quebram

    def test_ai_card_title_links_to_ai_detail_page(self):
        ai_item = dict(self.APP, category="texto", group="llm")
        html = bs._ai_card(ai_item, {"texto": {"label": "Texto & Chat"}})
        self.assertIn('class="card-top" href="../ia/app/dono/com-apk/index.html"', html)
        self.assertIn('class="tag apk-tag"', html)
        self.assertNotIn("ai-detail-btn", html)
        self.assertNotIn("downloads/app-hub.apk", html)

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
            self.assertIn("Sobre a aplicação", detail)
            self.assertIn("Aplicação completa para testes", detail)
            self.assertIn("Último release", detail)
            self.assertIn("Lançamento 2.0", detail)
            self.assertIn("Novo motor e suporte completo a Android.", detail)
            self.assertIn("Publicado em 20/12/2026", detail)
            self.assertIn("⬇ Baixar APK de com-apk", detail)
            self.assertIn('href="https://example.test/app.apk" download rel="noopener"', detail)
            self.assertIn("v2.0 · 12,0 MB", detail)
            self.assertNotIn("Instalar o App Hub no Android", detail)


class PublishRebuild(unittest.TestCase):
    def test_old_data_plus_apk_item(self):
        import publish_static
        with tempfile.TemporaryDirectory() as docs:
            os.makedirs(os.path.join(docs, "data", "apps", "dono"))
            item = dict(Rendering.APP)
            old_item = {k: v for k, v in item.items()
                        if not k.startswith("apk_") and not k.startswith("release_")}
            old_item.update(full_name="dono/sem-apk", name="sem-apk")
            json.dump({"total": 2, "items": [item, old_item]},
                      open(os.path.join(docs, "data", "apps.json"), "w"))
            json.dump({"apps": 2, "stars": 20, "new_7d": 0, "langs": []},
                      open(os.path.join(docs, "data", "stats.json"), "w"))
            for it in (item, old_item):  # detalhe antigo, sem campos de APK/release
                det = {k: v for k, v in it.items()
                       if not k.startswith("apk_") and not k.startswith("release_")}
                det.update(snapshots=[], langs=[])
                json.dump(det, open(os.path.join(
                    docs, "data", "apps", f"{it['full_name']}.json"), "w"))
            publish_static.rebuild(docs)
            index = open(os.path.join(docs, "index.html"), encoding="utf-8").read()
            self.assertIn("apk-tag", index)
            self.assertIn('id="only-apk"', index)
            self.assertIn('class="card-top" href="app/dono/com-apk/index.html"', index)
            detail = open(os.path.join(docs, "app/dono/com-apk/index.html"),
                          encoding="utf-8").read()
            self.assertIn("https://example.test/app.apk", detail)  # veio do catálogo
            self.assertIn("Novo motor e suporte completo a Android.", detail)
            self.assertIn("⬇ Baixar APK de com-apk", detail)


class AndroidInstallGuide(unittest.TestCase):
    def test_extract_store_links(self):
        links = gh.extract_android_store_links(
            "Baixe em https://f-droid.org/packages/org.example.app/ ou "
            "https://play.google.com/store/apps/details?id=org.example.app"
        )
        keys = [x["key"] for x in links]
        self.assertEqual(keys, ["fdroid", "play"])

    def test_guide_for_apk_shows_collapsible_apk_steps(self):
        g = bs.android_install_guide(Rendering.APP)
        self.assertEqual(g["kind"], "apk")
        self.assertIn("Como instalar o APK de com-apk", g["title"])

    def test_guide_for_web_app_suggests_pwa(self):
        app = {"full_name": "d/web", "name": "web", "html_url": "https://github.com/d/web",
               "homepage": "https://web.example.test", "language": "TypeScript", "topics": ["webapp"]}
        g = bs.android_install_guide(app)
        self.assertEqual(g["kind"], "web")
        self.assertEqual(g["homepage"], "https://web.example.test")
        self.assertTrue(any("tela inicial" in s for s in g["steps"]))

    def test_guide_for_android_source_includes_fdroid_and_obtainium(self):
        app = {"full_name": "d/droid", "name": "droid", "html_url": "https://github.com/d/droid",
               "description": "An open source Android app", "language": "Kotlin", "topics": ["android"],
               "release_body": "Also on https://f-droid.org/packages/dev.droid.app"}
        g = bs.android_install_guide(app)
        self.assertEqual(g["kind"], "android_source")
        self.assertEqual(g["stores"][0]["key"], "fdroid")
        self.assertTrue(any("Obtainium" in s for s in g["steps"]))

    def test_guide_for_ai_model(self):
        app = {"full_name": "ollama/ollama", "name": "ollama",
               "html_url": "https://github.com/ollama/ollama", "language": "Go", "topics": ["llm"]}
        g = bs.android_install_guide(app, is_ai=True)
        self.assertEqual(g["kind"], "ai")
        self.assertIn("pkg install -y git golang", g["commands"])

    def test_guide_for_cli_uses_termux(self):
        app = {"full_name": "d/tool", "name": "tool", "html_url": "https://github.com/d/tool",
               "language": "Python", "topics": ["cli-app"]}
        g = bs.android_install_guide(app)
        self.assertEqual(g["kind"], "termux")
        self.assertIn("pkg install -y git python", g["commands"])

    def test_android_repos_prioritized_in_refresh_apks(self):
        import ingest
        tmp = tempfile.mkdtemp()
        old = db.DB_PATH
        db.DB_PATH = os.path.join(tmp, "hub.db")
        db._migrated_for.discard(db.DB_PATH)
        try:
            db.init()
            db.upsert_app({"full_name": "d/popular-py", "name": "popular-py", "owner": "d",
                           "description": "", "html_url": "https://x", "stars": 9999,
                           "forks": 0, "language": "Python", "topics": ["cli"]})
            db.upsert_app({"full_name": "d/kotlin-app", "name": "kotlin-app", "owner": "d",
                           "description": "", "html_url": "https://x", "stars": 50,
                           "forks": 0, "language": "Kotlin", "topics": ["android-app"]})
            ing = ingest.Ingestor.__new__(ingest.Ingestor)
            order = []

            class FakeGH:
                def release_info_for_repo(self, fn):
                    order.append(fn)
                    return {"release_tag": "v1.0", "release_assets": [
                        {"name": "app.apk", "size": 100, "url": "https://example.test/app.apk"}
                    ]}

            ing.gh = FakeGH()
            done = ing._refresh_apks(limit=2)
            self.assertEqual(done, 2)
            self.assertEqual(order, ["d/kotlin-app", "d/popular-py"])
            saved = db.get_app("d/kotlin-app")
            self.assertEqual(saved["release_assets"][0]["name"], "app.apk")
        finally:
            db.DB_PATH = old

    def test_detail_renders_copy_share_fav_and_cached_assets(self):
        app = {
            "full_name": "dono/cli-tool", "name": "cli-tool", "owner": "dono",
            "description": "Ferramenta CLI", "html_url": "https://github.com/dono/cli-tool",
            "stars": 10, "forks": 1, "language": "Python", "topics": ["cli-app"],
            "license": "MIT", "owner_avatar": None, "snapshots": [], "langs": [],
            "release_tag": "v1.2", "release_body": "## Novidades\n- Item 1",
            "release_assets": [
                {"name": "cli-linux.tar.gz", "size": 2048, "url": "https://example.test/cli.tar.gz"}
            ],
            "android_stores": [
                {"key": "fdroid", "label": "F-Droid", "url": "https://f-droid.org/packages/org.example.cli"}
            ],
        }
        with tempfile.TemporaryDirectory() as out:
            bs.build_detail(out, app)
            with open(os.path.join(out, "app/dono/cli-tool/index.html"), encoding="utf-8") as f:
                html = f.read()
            self.assertIn('id="detail-fav-btn"', html)
            self.assertIn('id="btn-share"', html)
            self.assertIn("cli-linux.tar.gz", html)
            self.assertIn("https://f-droid.org/packages/org.example.cli", html)
            self.assertIn('id="release-notes"', html)

    def test_index_has_quick_filters_and_load_more(self):
        web_app = {"full_name": "dono/web-app", "name": "web-app", "owner": "dono",
                   "description": "Web app", "html_url": "https://github.com/dono/web-app",
                   "homepage": "https://web.example.test", "stars": 5, "forks": 0,
                   "language": "TypeScript", "topics": ["webapp"]}
        cli_app = {"full_name": "dono/cli-app", "name": "cli-app", "owner": "dono",
                   "description": "CLI tool", "html_url": "https://github.com/dono/cli-app",
                   "homepage": "", "stars": 3, "forks": 0,
                   "language": "Rust", "topics": ["cli"]}
        with tempfile.TemporaryDirectory() as out:
            stats = {"apps": 3, "stars": 18, "new_7d": 0, "langs": []}
            bs.build_index(out, stats, [Rendering.APP, web_app, cli_app])
            with open(os.path.join(out, "index.html"), encoding="utf-8") as f:
                html = f.read()
            self.assertIn('viewport-fit=cover', html)
            self.assertIn('name="color-scheme" content="light dark"', html)
            self.assertIn('id="cat-rail"', html)
            self.assertIn('class="bottom-nav"', html)
            self.assertIn('id="btn-theme"', html)
            self.assertIn('id="btn-layout"', html)
            self.assertIn('id="mode-filter"', html)
            self.assertIn('id="mode-apk-count">1<', html)
            self.assertIn('id="mode-web-count">1<', html)
            self.assertIn('id="mode-cli-count">1<', html)
            self.assertIn('id="fav-count"', html)
            self.assertIn('id="btn-more-home"', html)
            self.assertIn('id="apk-count"', html)

    def test_card_install_mode_badges_apk_web_and_cli(self):
        apk_card = bs._card(Rendering.APP)
        self.assertEqual(bs.install_mode(Rendering.APP), "apk")
        self.assertIn('class="tag apk-tag"', apk_card)
        self.assertIn('class="tag apk-tag"', apk_card)
        self.assertIn(" APK</span>", apk_card)
        self.assertIn('class="os-ico"', apk_card)

        web_app = {"full_name": "dono/web-app", "name": "web-app", "owner": "dono",
                   "description": "App Web", "html_url": "https://github.com/dono/web-app",
                   "homepage": "https://web.example.test", "stars": 5, "forks": 0,
                   "language": "TypeScript", "topics": ["webapp"]}
        web_card = bs._card(web_app)
        self.assertEqual(bs.install_mode(web_app), "web")
        self.assertIn('class="tag web-tag"', web_card)
        self.assertIn("🌐 Web (Navegador)", web_card)
        self.assertNotIn("apk-tag", web_card)

        cli_app = {"full_name": "dono/cli-app", "name": "cli-app", "owner": "dono",
                   "description": "Ferramenta terminal", "html_url": "https://github.com/dono/cli-app",
                   "homepage": "https://github.com/dono/cli-app", "stars": 3, "forks": 0,
                   "language": "Go", "topics": ["terminal"]}
        cli_card = bs._card(cli_app)
        self.assertEqual(bs.install_mode(cli_app), "cli")
        self.assertIn('class="tag cli-tag"', cli_card)
        self.assertIn("&gt;_ Linha de comando", cli_card)
        self.assertNotIn("apk-tag", cli_card)
        self.assertNotIn("web-tag", cli_card)

        ai_cli = dict(cli_app, category="texto", group="llm")
        ai_html = bs._ai_card(ai_cli, {"texto": {"label": "Texto & Chat"}})
        self.assertIn('class="tag cli-tag"', ai_html)
        self.assertIn("&gt;_ Linha de comando", ai_html)


class ContinuousDiscoveryAndReleaseRecheck(unittest.TestCase):
    def test_expand_dynamic_query_and_search_round_rotation(self):
        from datetime import datetime, timezone
        import ingest
        import ai_ingest
        fixed = datetime(2026, 12, 27, 12, 0, 0, tzinfo=timezone.utc)
        self.assertEqual(
            ingest._q_for("query", "stars:>30 created:>{days_ago:30}", now_dt=fixed),
            "stars:>30 created:>2026-11-27",
        )
        self.assertEqual(
            ai_ingest.expand_query("topic:llm created:>{days_ago:45}", now_dt=fixed),
            "topic:llm created:>2026-11-12",
        )
        self.assertEqual(ingest._search_params_for_round("topic", "android-app", 0), ("stars", 1))
        self.assertEqual(ingest._search_params_for_round("topic", "android-app", 1), ("updated", 1))
        self.assertEqual(ingest._search_params_for_round("topic", "android-app", 2), ("stars", 2))
        self.assertEqual(
            ingest._search_params_for_round("query", "stars:>30 created:>{days_ago:30}", 1),
            ("updated", 1),
        )
        self.assertEqual(
            ingest._search_params_for_round("query", "stars:>30 created:>{days_ago:30}", 2),
            ("stars", 1),
        )

    def test_refresh_apks_rechecks_immediately_when_pushed_after_last_check(self):
        import ingest
        tmp = tempfile.mkdtemp()
        old = db.DB_PATH
        db.DB_PATH = os.path.join(tmp, "hub.db")
        db._migrated_for.discard(db.DB_PATH)
        try:
            db.init()
            # 1) já checado agora, sem push novo -> NÃO deve rechecar
            db.upsert_app({"full_name": "d/quiet", "name": "quiet", "owner": "d",
                           "description": "", "html_url": "https://x", "stars": 500,
                           "forks": 0, "topics": [], "pushed_at": "2026-12-20T00:00:00Z"})
            db.set_release_info("d/quiet", {"release_tag": "v1.0"})
            # 2) checado antes, mas recebeu push mais recente -> DEVE rechecar já
            db.upsert_app({"full_name": "d/pushed", "name": "pushed", "owner": "d",
                           "description": "", "html_url": "https://x", "stars": 200,
                           "forks": 0, "topics": ["android"], "pushed_at": "2099-01-01T00:00:00Z"})
            db.set_release_info("d/pushed", {"release_tag": "v1.0"})
            # 3) checado há mais de 2 dias -> DEVE rechecar
            db.upsert_app({"full_name": "d/stale", "name": "stale", "owner": "d",
                           "description": "", "html_url": "https://x", "stars": 100,
                           "forks": 0, "topics": [], "pushed_at": "2026-01-01T00:00:00Z"})
            with db.connect() as con:
                con.execute("UPDATE apps SET apk_checked_at=? WHERE full_name=?",
                            ("2025-01-01T00:00:00Z", "d/stale"))

            ing = ingest.Ingestor.__new__(ingest.Ingestor)
            checked = []

            class FakeGH:
                def release_info_for_repo(self, fn):
                    checked.append(fn)
                    return {"release_tag": "v2.0", "apk_url": "https://example.test/v2.apk",
                            "apk_name": "v2.apk", "apk_size": 10, "apk_version": "v2.0"}

            ing.gh = FakeGH()
            done = ing._refresh_apks(limit=10, recheck_days=2)
            self.assertEqual(done, 2)
            self.assertEqual(checked, ["d/pushed", "d/stale"])
            self.assertEqual(db.get_app("d/pushed")["release_tag"], "v2.0")
        finally:
            db.DB_PATH = old

    def test_ai_refresh_apks_rechecks_on_fresh_push(self):
        import ai_ingest
        now_ts = ai_ingest.now_iso()
        items = {
            "a/quiet": {"full_name": "a/quiet", "stars": 500, "pushed_at": "2020-01-01T00:00:00Z",
                        "apk_checked_at": now_ts},
            "a/pushed": {"full_name": "a/pushed", "stars": 100, "pushed_at": "2099-01-01T00:00:00Z",
                         "apk_checked_at": now_ts},
        }
        calls = []

        class FakeGH:
            def release_info_for_repo(self, fn):
                calls.append(fn)
                return {"release_tag": "v3.0"}

        done = ai_ingest.refresh_apks(items, FakeGH(), limit=5, recheck_days=2)
        self.assertEqual(done, 1)
        self.assertEqual(calls, ["a/pushed"])
        self.assertEqual(items["a/pushed"]["release_tag"], "v3.0")

    def test_bootstrap_adds_discovery_watches_v2_to_existing_db(self):
        import ingest
        tmp = tempfile.mkdtemp()
        old = db.DB_PATH
        db.DB_PATH = os.path.join(tmp, "hub.db")
        db._migrated_for.discard(db.DB_PATH)
        try:
            db.init()
            db.set_setting("bootstrapped", True)
            db.set_setting("android_watches_v1", True)
            ingest.bootstrap()
            values = {w["value"] for w in db.list_watch()}
            for _, v in ingest.DISCOVERY_WATCHES_V2:
                self.assertIn(v, values)
        finally:
            db.DB_PATH = old


    def test_build_feed_includes_apks_versions_and_ai_items(self):
        with tempfile.TemporaryDirectory() as out:
            os.makedirs(os.path.join(out, "data"), exist_ok=True)
            with open(os.path.join(out, "data", "ai.json"), "w", encoding="utf-8") as f:
                json.dump({"items": [
                    {"full_name": "ai/model", "name": "model", "release_tag": "v0.9"},
                    {"full_name": "dono/com-apk", "name": "com-apk", "release_tag": "v0.1"},
                ]}, f)
            apps = [
                dict(Rendering.APP, first_seen="2026-12-27T10:00:00Z", release_tag="v1.0.0"),
                {"full_name": "dono/cli-only", "name": "cli-only", "owner": "dono",
                 "html_url": "https://github.com/dono/cli-only", "stars": 5, "forks": 0,
                 "release_tag": "v2.5", "first_seen": "2026-12-28T00:00:00Z"},
            ]
            feed = bs.build_feed(out, apps, generated_at="2026-12-28T01:00:00Z")
            feed_path = os.path.join(out, "data", "feed.json")
            self.assertTrue(os.path.isfile(feed_path))
            with open(feed_path, encoding="utf-8") as f:
                disk = json.load(f)
            self.assertEqual(disk["total_apps"], 2)
            self.assertEqual(disk["total_apk"], 1)
            self.assertEqual(disk["apk_apps"][0]["fn"], "dono/com-apk")
            self.assertEqual(disk["versions"]["dono/com-apk"], "v1.0.0")
            self.assertEqual(disk["versions"]["dono/cli-only"], "v2.5")
            self.assertEqual(disk["versions"]["ai/model"], "v0.9")
            self.assertEqual(disk["ai_only"], ["ai/model"])
            self.assertEqual(feed["generated_at"], "2026-12-28T01:00:00Z")

    def test_index_renders_notifications_bell_and_panel(self):
        with tempfile.TemporaryDirectory() as out:
            stats = {"apps": 1, "stars": 10, "new_7d": 1, "langs": []}
            bs.build_index(out, stats, [Rendering.APP])
            with open(os.path.join(out, "index.html"), encoding="utf-8") as f:
                html = f.read()
            self.assertIn('id="btn-notif"', html)
            self.assertIn('id="notif-badge"', html)
            self.assertIn('id="notif-panel"', html)
            self.assertIn('popover="auto"', html)
            self.assertIn('id="notif-mark-read"', html)


class MultiPlatformDesktop(unittest.TestCase):
    DESKTOP_APP = {
        "full_name": "org/cross-app", "name": "CrossApp", "owner": "org",
        "description": "App desktop multiplataforma", "html_url": "https://github.com/org/cross-app",
        "stars": 320, "forks": 40, "language": "Rust", "topics": ["desktop-app", "tauri"],
        "license": "MIT", "owner_avatar": None, "snapshots": [], "langs": [],
        "release_tag": "v2.4.0",
        "release_assets": [
            {"name": "CrossApp-2.4.0-x64-setup.exe.sha256", "size": 64, "url": "https://example.test/win.sha256"},
            {"name": "CrossApp-2.4.0-x86.exe", "size": 20_000_000, "url": "https://example.test/win-x86.exe"},
            {"name": "CrossApp-2.4.0-x64-setup.exe", "size": 25_000_000, "url": "https://example.test/win-x64.exe"},
            {"name": "CrossApp-2.4.0-amd64.deb", "size": 21_000_000, "url": "https://example.test/linux.deb"},
            {"name": "CrossApp-2.4.0-x86_64.AppImage", "size": 28_000_000, "url": "https://example.test/linux.AppImage"},
            {"name": "CrossApp-2.4.0-x64.dmg", "size": 24_000_000, "url": "https://example.test/mac-x64.dmg"},
            {"name": "CrossApp-2.4.0-universal.dmg", "size": 30_000_000, "url": "https://example.test/mac-uni.dmg"},
        ],
    }

    def test_pick_platform_assets_ranks_best_installers_and_skips_noise(self):
        picked = gh.pick_platform_assets(self.DESKTOP_APP["release_assets"])
        self.assertEqual(picked["windows"]["name"], "CrossApp-2.4.0-x64-setup.exe")
        self.assertEqual(picked["windows"]["fmt"], "EXE")
        self.assertEqual(picked["linux"]["name"], "CrossApp-2.4.0-x86_64.AppImage")
        self.assertEqual(picked["linux"]["fmt"], "AppImage")
        self.assertEqual(picked["macos"]["name"], "CrossApp-2.4.0-universal.dmg")
        self.assertEqual(picked["macos"]["fmt"], "DMG")

    def test_card_index_and_detail_render_windows_linux_macos(self):
        card = bs._card(self.DESKTOP_APP)
        self.assertIn('class="tag win-tag"', card)
        self.assertIn('class="tag linux-tag"', card)
        self.assertIn('class="tag mac-tag"', card)

        with tempfile.TemporaryDirectory() as out:
            stats = {"apps": 1, "stars": 320, "new_7d": 1, "langs": []}
            bs.build_index(out, stats, [self.DESKTOP_APP])
            with open(os.path.join(out, "index.html"), encoding="utf-8") as f:
                idx = f.read()
            self.assertIn('data-cat="desktop"', idx)
            self.assertIn('id="mode-win-count">1<', idx)
            self.assertIn('id="mode-linux-count">1<', idx)
            self.assertIn('id="mode-mac-count">1<', idx)
            self.assertIn('id="st-desktop">1<', idx)

            bs.build_detail(out, self.DESKTOP_APP)
            with open(os.path.join(out, "app/org/cross-app/index.html"), encoding="utf-8") as f:
                det = f.read()
            self.assertIn('id="desktop-downloads"', det)
            self.assertIn('data-os="windows"', det)
            self.assertIn('data-os="linux"', det)
            self.assertIn('data-os="macos"', det)
            self.assertIn("https://example.test/win-x64.exe", det)
            self.assertIn("https://example.test/linux.AppImage", det)
            self.assertIn("https://example.test/mac-uni.dmg", det)
            self.assertIn('id="desktop-guide"', det)
            self.assertIn("chmod +x CrossApp-2.4.0-x86_64.AppImage", det)

    def test_bootstrap_adds_desktop_watches_v3_to_existing_db(self):
        import ingest
        tmp = tempfile.mkdtemp()
        old = db.DB_PATH
        db.DB_PATH = os.path.join(tmp, "hub.db")
        db._migrated_for.discard(db.DB_PATH)
        try:
            db.init()
            db.set_setting("bootstrapped", True)
            db.set_setting("android_watches_v1", True)
            db.set_setting("discovery_watches_v2", True)
            ingest.bootstrap()
            values = {w["value"] for w in db.list_watch()}
            for _, v in ingest.DESKTOP_WATCHES_V3:
                self.assertIn(v, values)
        finally:
            db.DB_PATH = old

    def test_footer_shows_version_and_about_dialog(self):
        with tempfile.TemporaryDirectory() as out:
            stats = {"apps": 1, "stars": 10, "new_7d": 1, "langs": []}
            bs.build_index(out, stats, [self.DESKTOP_APP])
            with open(os.path.join(out, "index.html"), encoding="utf-8") as f:
                html = f.read()
            self.assertIn(f'id="app-version">v{bs.APP_VERSION}<', html)
            self.assertIn('id="btn-about"', html)
            self.assertIn('command="show-modal" commandfor="about-dialog"', html)
            self.assertIn('<dialog id="about-dialog" class="about-dialog" closedby="any"', html)
            self.assertIn('id="about-catalog-stats"', html)

    def test_index_renders_stars_and_metadata_filters(self):
        with tempfile.TemporaryDirectory() as out:
            stats = {"apps": 1, "stars": 320, "new_7d": 1, "langs": []}
            bs.build_index(out, stats, [self.DESKTOP_APP])
            with open(os.path.join(out, "index.html"), encoding="utf-8") as f:
                html = f.read()
            self.assertIn('data-cat="games"', html)
            self.assertIn("🎮 Jogos", html)
            self.assertIn('id="min-stars"', html)
            self.assertIn('id="license-filter"', html)
            self.assertIn('id="updated-filter"', html)
            self.assertIn('id="only-release"', html)
            self.assertIn('id="btn-clear-filters"', html)
            self.assertIn('data-sort="forks"', html)

    def test_bootstrap_adds_games_watches_v4_to_existing_db(self):
        import ingest
        tmp = tempfile.mkdtemp()
        old = db.DB_PATH
        db.DB_PATH = os.path.join(tmp, "hub.db")
        db._migrated_for.discard(db.DB_PATH)
        try:
            db.init()
            db.set_setting("bootstrapped", True)
            db.set_setting("android_watches_v1", True)
            db.set_setting("discovery_watches_v2", True)
            db.set_setting("desktop_watches_v3", True)
            ingest.bootstrap()
            values = {w["value"] for w in db.list_watch()}
            for _, v in ingest.GAMES_WATCHES_V4:
                self.assertIn(v, values)
        finally:
            db.DB_PATH = old

    def test_compute_star_growth_and_compact_index(self):
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        snaps = [
            {"at": (now - timedelta(days=5)).isoformat(), "stars": 100},
            {"at": (now - timedelta(days=1)).isoformat(), "stars": 145},
        ]
        self.assertEqual(bs.compute_star_growth(snaps), 45)
        self.assertEqual(bs.compute_star_growth([]), 0)

        with tempfile.TemporaryDirectory() as out:
            app = dict(self.DESKTOP_APP)
            app["owner_avatar"] = "https://avatars.githubusercontent.com/u/1?v=4"
            payload = bs.build_compact_index(out, [app], growth_map={app["full_name"]: 42})
            self.assertEqual(payload["total"], 1)
            row = payload["items"][0]
            self.assertEqual(row["sg"], 42)
            self.assertIn("s=96", row["owner_avatar"])
            self.assertNotIn("release_assets", row)
            self.assertIn("windows", row["pl"])
            self.assertIn("linux", row["pl"])
            self.assertIn("macos", row["pl"])
            self.assertTrue(os.path.isfile(os.path.join(out, "data", "apps-index.json")))

    def test_prerender_keeps_index_html_lean(self):
        with tempfile.TemporaryDirectory() as out:
            apps = []
            for i in range(85):
                a = dict(self.DESKTOP_APP)
                a["full_name"] = f"org/app-{i}"
                a["name"] = f"app-{i}"
                a["stars"] = 1000 - i
                apps.append(a)
            stats = {"apps": len(apps), "stars": 50000, "new_7d": 5, "langs": []}
            bs.build_compact_index(out, apps)
            bs.build_index(out, stats, apps)
            bs.prerender(out)
            with open(os.path.join(out, "index.html"), encoding="utf-8") as f:
                html = f.read()
            self.assertIn("window.__APPS_TOP__=", html)
            self.assertNotIn("window.__APPS__=", html)
            self.assertIn("org/app-0", html)
            self.assertNotIn("org/app-84", html)

    def test_feed_includes_app_hub_self_update_metadata(self):
        with tempfile.TemporaryDirectory() as out:
            feed = bs.build_feed(out, [self.DESKTOP_APP])
            self.assertIn("app_hub", feed)
            self.assertEqual(feed["app_hub"]["version"], bs.APP_VERSION)
            self.assertEqual(feed["app_hub"]["code"], int(bs.APP_VERSION_CODE))
            self.assertTrue(feed["app_hub"]["apk_url"].endswith("/downloads/app-hub.apk"))

    def test_index_and_detail_have_trending_library_tools_and_similar_section(self):
        with tempfile.TemporaryDirectory() as out:
            stats = {"apps": 1, "stars": 320, "new_7d": 1, "langs": []}
            bs.build_index(out, stats, [self.DESKTOP_APP])
            with open(os.path.join(out, "index.html"), encoding="utf-8") as f:
                idx = f.read()
            self.assertIn('data-sort="trending"', idx)
            self.assertIn('id="library-tools"', idx)
            self.assertIn('id="btn-fav-export"', idx)
            self.assertIn('id="btn-fav-import"', idx)
            self.assertIn('id="btn-fav-share"', idx)
            self.assertIn('id="app-update-banner"', idx)
            self.assertIn('href="./data/apps-index.json"', idx)

            bs.build_detail(out, self.DESKTOP_APP)
            with open(os.path.join(out, "app/org/cross-app/index.html"), encoding="utf-8") as f:
                det = f.read()
            self.assertIn('id="similar-section"', det)
            self.assertIn('id="similar-grid"', det)

    def test_auth_dialog_and_assets(self):
        with tempfile.TemporaryDirectory() as out:
            stats = {"apps": 1, "stars": 320, "new_7d": 1, "langs": []}
            bs.build_index(out, stats, [self.DESKTOP_APP])
            bs.build_assets(out)
            with open(os.path.join(out, "index.html"), encoding="utf-8") as f:
                idx = f.read()
            self.assertIn('id="btn-auth"', idx)
            self.assertIn('id="auth-dialog"', idx)
            self.assertIn('id="btn-auth-google"', idx)
            self.assertIn('id="btn-auth-github"', idx)
            self.assertIn('id="auth-email-form"', idx)
            self.assertIn('<script type="module" src="./auth.js"></script>', idx)
            self.assertTrue(os.path.isfile(os.path.join(out, "auth.js")))
            self.assertTrue(os.path.isfile(os.path.join(out, "data", "firebase-config.json")))

    def test_seo_tags_and_support_dialog(self):
        with tempfile.TemporaryDirectory() as out:
            stats = {"apps": 1, "stars": 320, "new_7d": 1, "langs": []}
            bs.build_index(out, stats, [self.DESKTOP_APP])
            bs.build_detail(out, self.DESKTOP_APP)
            with open(os.path.join(out, "index.html"), encoding="utf-8") as f:
                idx = f.read()
            self.assertIn('<meta name="description"', idx)
            self.assertIn('<link rel="canonical"', idx)
            self.assertIn('property="og:title"', idx)
            self.assertIn('"@type":"WebSite"', idx)
            self.assertIn('"@type":"SearchAction"', idx)
            self.assertIn('id="btn-support"', idx)
            self.assertIn('id="support-dialog"', idx)
            self.assertIn('href="./privacidade/index.html"', idx)
            self.assertIn('href="./termos/index.html"', idx)
            self.assertNotIn("adsbygoogle.js", idx)

            det_path = os.path.join(out, "app", self.DESKTOP_APP["full_name"], "index.html")
            with open(det_path, encoding="utf-8") as f:
                det = f.read()
            self.assertIn('"@type":"SoftwareApplication"', det)
            self.assertIn('<link rel="canonical"', det)

    def test_legal_pages_and_seo_files(self):
        with tempfile.TemporaryDirectory() as out:
            bs.build_legal_pages(out)
            n_urls = bs.build_seo_files(out, [self.DESKTOP_APP], ai_items=[])
            self.assertGreaterEqual(n_urls, 5)

            priv = os.path.join(out, "privacidade", "index.html")
            terms = os.path.join(out, "termos", "index.html")
            robots = os.path.join(out, "robots.txt")
            sitemap = os.path.join(out, "sitemap.xml")
            for p in (priv, terms, robots, sitemap):
                self.assertTrue(os.path.isfile(p), f"faltando {p}")

            with open(priv, encoding="utf-8") as f:
                priv_html = f.read()
            self.assertIn("Política de Privacidade", priv_html)
            self.assertIn("LGPD", priv_html)

            with open(terms, encoding="utf-8") as f:
                terms_html = f.read()
            self.assertIn("Termos de Uso", terms_html)

            with open(robots, encoding="utf-8") as f:
                robots_txt = f.read()
            self.assertIn("Sitemap:", robots_txt)

            with open(sitemap, encoding="utf-8") as f:
                sm_xml = f.read()
            self.assertIn("<urlset", sm_xml)
            self.assertIn("/privacidade/", sm_xml)
            self.assertIn("/termos/", sm_xml)
            self.assertIn(f"/app/{self.DESKTOP_APP['full_name']}/", sm_xml)

    def test_ai_licenses_agents_hf_and_free_ais(self):
        import ai_ingest as ai
        self.assertEqual(ai.classify_license("MIT")[0], "free")
        self.assertEqual(ai.classify_license("Apache-2.0")[0], "free")
        self.assertEqual(ai.classify_license("NOASSERTION", "fishaudio/fish-speech")[0], "cond")
        self.assertEqual(ai.classify_license("other", "MiniMaxAI/MiniMax-H3")[0], "cond")
        self.assertEqual(ai.classify_license("cc-by-nc-4.0")[0], "nc")
        self.assertEqual(ai.classify_license("other", "hf/black-forest-labs/FLUX.1-dev")[0], "nc")

        self.assertEqual(ai.classify({"full_name": "Aider-AI/aider"}, "llm", "texto"), ("agent", "agentes"))
        self.assertEqual(ai.classify({"full_name": "ollama/ollama"}, "llm", "texto"), ("agent", "local"))
        self.assertEqual(ai.classify({"full_name": "hf/TucanoBR/Tucano-2b4-Instruct"}, "llm", "texto"), ("llm", "portugues"))
        self.assertEqual(ai.classify({"full_name": "dmlc/xgboost"}, "model", "texto"), ("model", "preditiva"))
        self.assertEqual(ai.classify({"full_name": "explosion/spaCy"}, "llm", "texto"), ("llm", "nlp"))
        self.assertEqual(ai.classify({"full_name": "huggingface/lerobot"}, "model", "texto"), ("model", "robotica"))
        self.assertEqual(ai.classify({"full_name": "google-deepmind/alphageometry"}, "model", "texto"), ("model", "simbolica"))
        self.assertEqual(ai.classify({"full_name": "google-ai-edge/mediapipe"}, "agent", "texto"), ("agent", "edge"))
        self.assertEqual(ai.classify({"full_name": "fchollet/ARC-AGI"}, "agent", "texto"), ("agent", "agi"))
        self.assertEqual(ai.classify({"full_name": "hf/dphn/dolphin-2.9.1-yi-1.5-34b"}, "llm", "texto"), ("llm", "sem-censura"))

        hf_it, g, c = ai._hf_record_to_item({
            "id": "Amazon-FMR/Ergo",
            "downloads": 96103,
            "likes": 3466,
            "pipeline_tag": "text-generation",
            "tags": ["license:apache-2.0", "transformers"],
            "library_name": "transformers",
        })
        self.assertEqual(hf_it["source"], "huggingface")
        self.assertEqual(hf_it["full_name"], "hf/Amazon-FMR/Ergo")
        self.assertEqual(hf_it["license"], "apache-2.0")
        self.assertEqual(hf_it["downloads"], 96103)
        self.assertEqual((g, c), ("llm", "texto"))

        with tempfile.TemporaryDirectory() as out:
            bs.build_ai(out)
            with open(os.path.join(out, "ia", "index.html"), encoding="utf-8") as f:
                ia_html = f.read()
            self.assertIn('id="tab-agent"', ia_html)
            self.assertIn('id="tab-free"', ia_html)
            self.assertIn('id="ai-lic-filter"', ia_html)
            self.assertIn('id="ai-src-filter"', ia_html)
            with open(os.path.join(out, "data", "ai-index.json"), encoding="utf-8") as f:
                ia_data = json.load(f)
            self.assertGreaterEqual(len(ia_data.get("free_ais") or []), 10)

    def test_collections_and_finder_dialog(self):
        with tempfile.TemporaryDirectory() as out:
            stats = {"apps": 1, "stars": 320, "new_7d": 1, "langs": []}
            bs.build_index(out, stats, [self.DESKTOP_APP])
            bs.build_ai(out)
            n_col = bs.build_collections(out, [self.DESKTOP_APP])
            self.assertEqual(n_col, len(bs.COLLECTIONS))
            with open(os.path.join(out, "index.html"), encoding="utf-8") as f:
                idx = f.read()
            self.assertIn('id="btn-finder"', idx)
            self.assertIn('id="finder-dialog"', idx)
            self.assertIn('./colecoes/index.html', idx)
            self.assertTrue(os.path.isfile(os.path.join(out, "colecoes", "index.html")))
            for col in bs.COLLECTIONS:
                p = os.path.join(out, "colecoes", col["slug"], "index.html")
                self.assertTrue(os.path.isfile(p), f"faltando coleção {p}")
                with open(p, encoding="utf-8") as f:
                    h = f.read()
                self.assertIn('"@type":"ItemList"', h)
            bs.build_seo_files(out, [self.DESKTOP_APP], ai_items=[])
            with open(os.path.join(out, "sitemap.xml"), encoding="utf-8") as f:
                sm = f.read()
            self.assertIn("/colecoes/", sm)
            self.assertIn("/colecoes/melhores-ias-criar-apps/", sm)

    def test_infinite_ease_downloads_and_lang_switch(self):
        import ai_ingest as ai
        self.assertTrue(ai.is_infinite_ai({"full_name": "ollama/ollama", "category": "local", "license": "MIT"}))
        self.assertTrue(ai.is_infinite_ai({"full_name": "hf/Amazon-FMR/Ergo", "source": "huggingface", "category": "texto"}))
        self.assertFalse(ai.is_infinite_ai({"full_name": "maritaca-ai/maritalk-api", "category": "portugues", "license": "MIT"}))
        self.assertEqual(ai.classify_ease({"apk_url": "https://example.com/a.apk"})[0], 1)
        self.assertEqual(ai.classify_ease({"category": "local"})[0], 2)
        self.assertEqual(ai.classify_ease({"category": "rl"})[0], 3)

        with tempfile.TemporaryDirectory() as out:
            stats = {"apps": 1, "stars": 320, "new_7d": 1, "langs": []}
            bs.build_index(out, stats, [self.DESKTOP_APP])
            bs.build_ai(out)
            bs.build_downloads_page(out)
            bs.build_seo_files(out, [self.DESKTOP_APP], ai_items=[])

            with open(os.path.join(out, "index.html"), encoding="utf-8") as f:
                idx = f.read()
            self.assertIn('id="lang-switch"', idx)
            self.assertIn('./downloads/index.html', idx)

            with open(os.path.join(out, "ia", "index.html"), encoding="utf-8") as f:
                ia_html = f.read()
            self.assertIn('id="ai-only-inf"', ia_html)
            self.assertIn('data-sort="easy"', ia_html)

            dl_page = os.path.join(out, "downloads", "index.html")
            self.assertTrue(os.path.isfile(dl_page))
            with open(dl_page, encoding="utf-8") as f:
                dl_html = f.read()
            self.assertIn("app-hub.apk", dl_html)
            self.assertIn("Microsoft Windows", dl_html)

            with open(os.path.join(out, "sitemap.xml"), encoding="utf-8") as f:
                sm = f.read()
            self.assertIn("/downloads/", sm)

    def test_ai_courses_page_and_bottom_nav(self):
        import courses_catalog as cc
        items = cc.get_all_courses([
            {
                "full_name": "demo/ai-course-free",
                "name": "ai-course-free",
                "description": "Complete AI tutorial and course for beginners",
                "stars": 5000,
                "html_url": "https://github.com/demo/ai-course-free",
            }
        ])
        self.assertGreaterEqual(len(items), 45)
        self.assertTrue(any(c["price_type"] == "free_cert" for c in items))
        self.assertTrue(any(c["price_type"] == "paid" for c in items))
        self.assertTrue(any(c["kind"] == "certificacao" for c in items))
        self.assertTrue(any(c.get("repo") == "demo/ai-course-free" for c in items))

        with tempfile.TemporaryDirectory() as out:
            stats = {"apps": 1, "stars": 320, "new_7d": 1, "langs": []}
            bs.build_index(out, stats, [self.DESKTOP_APP])
            bs.build_assets(out)
            n = bs.build_courses_page(out, ai_items=[])
            bs.build_seo_files(out, [self.DESKTOP_APP], ai_items=[])
            self.assertGreaterEqual(n, 45)
            self.assertTrue(os.path.isfile(os.path.join(out, "courses_site.js")))
            self.assertTrue(os.path.isfile(os.path.join(out, "data", "courses.json")))

            with open(os.path.join(out, "index.html"), encoding="utf-8") as f:
                idx = f.read()
            self.assertIn('cursos-ia/index.html', idx)
            self.assertIn('Cursos IA', idx)

            with open(os.path.join(out, "cursos-ia", "index.html"), encoding="utf-8") as f:
                ch = f.read()
            self.assertIn('id="courses-grid"', ch)
            self.assertIn('AI-900', ch)
            self.assertIn('AIF-C01', ch)
            self.assertIn('ENAP', ch)

            with open(os.path.join(out, "sitemap.xml"), encoding="utf-8") as f:
                sm = f.read()
            self.assertIn("/cursos-ia/", sm)


if __name__ == "__main__":
    unittest.main()
