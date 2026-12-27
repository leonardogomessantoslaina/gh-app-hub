"""Flask app: REST API + server-rendered UI for the GitHub app hub."""
import os
import json

from flask import Flask, jsonify, request, render_template, redirect, url_for

import db
import ingest as ingest_mod
from ingest import Ingestor, LANG_COLORS
import github_api as gh

BASE = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, template_folder="templates", static_folder="static")
# templates are edited during development: reload them on change
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.jinja_env.auto_reload = True
ing = Ingestor()


# ---------------------------------------------------------------- pages
@app.route("/")
def index():
    import build_static as bs
    stats = db.stats()
    apps, total = db.list_apps(sort=request.args.get("sort", "stars"), limit=60,
                               only_apk=request.args.get("apk") in ("1", "true", "sim"))
    watches = db.list_watch()
    events = db.list_events(30)
    return render_template("index.html", stats=stats, apps=apps, total=total,
                           watches=watches, events=events, state=ing.state,
                           lang_colors=LANG_COLORS, install_mode=bs.install_mode,
                           page="home")


@app.route("/app/<path:full_name>")
def app_detail(full_name):
    full_name = full_name.removesuffix("/index.html").strip("/")
    a = db.get_app(full_name)
    if not a:
        return render_template("missing.html", full_name=full_name, state=ing.state), 404
    client = gh.GitHub()
    if not a.get("release_tag") and not a.get("apk_checked_at"):
        try:
            info = client.release_info_for_repo(full_name)
            db.set_release_info(full_name, info)
            a = db.get_app(full_name) or a
        except Exception:
            pass
    readme = ""
    try:
        readme = client.readme(full_name) or ""
    except Exception:
        pass
    import build_static as bs
    guide = bs.android_install_guide(a, is_ai=False, readme=readme)
    return render_template("app.html", a=a, readme=readme[:20000],
                           lang_colors=LANG_COLORS, page="app", state=ing.state,
                           back_url=url_for("index"), back_label="← Voltar ao catálogo",
                           is_ai=False, cat_label=None, android_guide=guide)


@app.route("/ia/app/<path:full_name>")
def ai_app_detail(full_name):
    """Página de detalhes de um modelo/app do Compilado de IA no Flask."""
    import build_static as bs
    from ai_ingest import CATEGORIES
    full_name = full_name.removesuffix("/index.html").strip("/")
    path = os.path.join(BASE, "ai_state.json")
    item = None
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            st = json.load(f)
        item = (st.get("items") or {}).get(full_name)
    if not item:
        return render_template("missing.html", full_name=full_name, state=ing.state), 404
    a = dict(item)
    a.setdefault("last_pushed", a.get("pushed_at"))
    a.setdefault("first_seen", a.get("created_at") or "")
    a["snapshots"] = [{"at": p[0], "stars": p[1]} for p in (a.get("history") or []) if len(p) >= 2]
    a["langs"] = []
    client = gh.GitHub()
    if not a.get("release_tag") and not a.get("apk_checked_at"):
        try:
            info = client.release_info_for_repo(full_name) or {}
            for k, v in info.items():
                if v is not None:
                    a[k] = v
        except Exception:
            pass
    readme = ""
    try:
        readme = client.readme(full_name) or ""
    except Exception:
        pass
    cat_label = (CATEGORIES.get(a.get("category")) or {}).get("label") or a.get("category")
    guide = bs.android_install_guide(a, is_ai=True, readme=readme)
    return render_template("app.html", a=a, readme=readme[:20000],
                           lang_colors=LANG_COLORS, page="ai", state=ing.state,
                           back_url=url_for("ai_page"), back_label="← Voltar ao compilado de IA",
                           is_ai=True, cat_label=cat_label, android_guide=guide)


# ---------------------------------------------------------------- IA page
@app.get("/ia")
@app.get("/ia/")
@app.get("/ia/index.html")
def ai_page():
    """Compilado de IA (LLMs x Modelos de IA) servido pelo Flask."""
    from flask import Response
    out = os.path.join(BASE, "docs")
    html_path = os.path.join(out, "ia", "index.html")
    if not os.path.isfile(html_path):
        import build_static
        build_static.build_ai(out)
    with open(html_path, encoding="utf-8") as f:
        html = f.read()
    for old, new in (
        ('href="../style.css"', 'href="/static/style.css"'),
        ('href="../manifest.json"', 'href="/manifest.json"'),
        ('href="../icon-192.png"', 'href="/static/icon-192.png"'),
        ('href="../icon-512.png"', 'href="/static/icon-512.png"'),
        ('href="../apple-touch-icon.png"', 'href="/static/apple-touch-icon.png"'),
        ('href="../index.html"', 'href="/"'),
        ('href="../ia/index.html"', 'href="/ia"'),
        ('href="../ia/app/', 'href="/ia/app/'),
        ('href="../downloads/app-hub.apk"', 'href="/downloads/app-hub.apk"'),
        ('src="../static_site.js"', 'src="/static_site.js"'),
        ('src="../ai_site.js"', 'src="/ai_site.js"'),
        ('window.__ROOT__ = "../";', 'window.__ROOT__ = "/";'),
    ):
        html = html.replace(old, new)
    return Response(html, mimetype="text/html")


@app.get("/ai_site.js")
def ai_site_js():
    from flask import send_from_directory
    return send_from_directory(BASE, "ai_site.js", mimetype="application/javascript")


@app.get("/static_site.js")
def static_site_js():
    from flask import send_from_directory
    return send_from_directory(BASE, "static_site.js", mimetype="application/javascript")


@app.get("/downloads/app-hub.apk")
def download_apk():
    from flask import send_from_directory
    return send_from_directory(os.path.join(BASE, "docs", "downloads"), "app-hub.apk",
                               mimetype="application/vnd.android.package-archive")


@app.get("/api/ai")
def api_ai():
    path = os.path.join(BASE, "ai_state.json")
    if not os.path.isfile(path):
        return jsonify({"total": 0, "items": []})
    with open(path, encoding="utf-8") as f:
        st = json.load(f)
    items = list((st.get("items") or {}).values())
    items.sort(key=lambda x: -(x.get("stars") or 0))
    return jsonify({"total": len(items), "updated_at": st.get("updated_at"), "items": items})


# ---------------------------------------------------------------- api
@app.get("/favicon.ico")
def favicon():
    return "", 204


@app.get("/manifest.json")
def manifest():
    """Serve the PWA manifest with correct content type."""
    from flask import send_from_directory
    return send_from_directory(os.path.join(BASE, "static"), "manifest.json",
                               mimetype="application/manifest+json")


@app.get("/sw.js")
def service_worker():
    """Serve the service worker from the root so it controls the whole scope."""
    from flask import send_from_directory
    resp = send_from_directory(os.path.join(BASE, "static"), "sw.js",
                               mimetype="application/javascript")
    resp.headers["Service-Worker-Allowed"] = "/"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/api/apps")
def api_apps():
    q = request.args.get("q", "")
    language = request.args.get("language", "")
    sort = request.args.get("sort", "stars")
    limit = min(int(request.args.get("limit", 60)), 200)
    offset = int(request.args.get("offset", 0))
    only_apk = request.args.get("apk") in ("1", "true", "sim")
    items, total = db.list_apps(q, language, sort, limit, offset, only_apk=only_apk)
    return jsonify({"total": total, "items": items})


@app.get("/api/apps/<path:full_name>")
def api_app(full_name):
    a = db.get_app(full_name)
    if not a:
        return jsonify({"error": "not found"}), 404
    return jsonify(a)


@app.post("/api/apps")
def api_add_app():
    data = request.get_json(silent=True) or {}
    full_name = (data.get("full_name") or "").strip()
    if not full_name:
        return jsonify({"error": "full_name é obrigatório"}), 400
    if "/" not in full_name:
        return jsonify({"error": "use o formato owner/repo"}), 400
    try:
        is_new, item = ing.ingest_repo(full_name, source="manual", detail=True)
    except Exception as e:
        return jsonify({"error": str(e)}), 400
    db.add_event("manual", f"Repositório adicionado: {full_name}")
    return jsonify({"created": is_new, "app": item}), 201 if is_new else 200


@app.delete("/api/apps/<path:full_name>")
def api_delete_app(full_name):
    db.delete_app(full_name)
    db.add_event("manual", f"Repositório removido: {full_name}")
    return jsonify({"ok": True})


@app.post("/api/apps/<path:full_name>/refresh")
def api_refresh(full_name):
    try:
        is_new, item = ing.ingest_repo(full_name, source="manual", detail=True)
    except Exception as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"ok": True, "app": item})


# ---- watch
@app.get("/api/watch")
def api_watch_list():
    return jsonify(db.list_watch())


@app.post("/api/watch")
def api_watch_add():
    data = request.get_json(silent=True) or {}
    kind = data.get("kind", "topic")
    value = (data.get("value") or "").strip()
    if not value:
        return jsonify({"error": "value é obrigatório"}), 400
    wid = db.add_watch(kind, value)
    db.add_event("manual", f"Fonte adicionada: {kind}:{value}")
    return jsonify({"id": wid, "kind": kind, "value": value}), 201


@app.delete("/api/watch/<int:wid>")
def api_watch_del(wid):
    db.remove_watch(wid)
    return jsonify({"ok": True})


@app.post("/api/watch/<int:wid>/toggle")
def api_watch_toggle(wid):
    data = request.get_json(silent=True) or {}
    db.toggle_watch(wid, data.get("enabled", 1))
    return jsonify({"ok": True})


# ---- control
@app.post("/api/sync")
def api_sync():
    """Run one ingestion cycle synchronously (used by the UI's 'Sync now')."""
    if not ing.lock.acquire(blocking=False):
        return jsonify({"ok": False, "message": "Um ciclo já está em execução."}), 409
    try:
        added = updated = 0
        watches = [w for w in db.list_watch() if w["enabled"]]
        for w in watches:
            try:
                r = ing.run_watch(w["kind"], w["value"], per_page=20)
                added += r["added"]; updated += r["updated"]
            except gh.RateLimited as e:
                ing.state["error"] = f"Limite do GitHub atingido até {e.reset}"
                break
            except Exception as e:
                db.add_event("error", f"{w['kind']}:{w['value']} falhou: {e}")
        ing._refresh_languages(limit=ingest_mod.LANG_REFRESH)
        ing._refresh_apks(limit=ingest_mod.APK_REFRESH)
        ing.state["last_added"] = added
        ing.state["last_updated"] = updated
        ing.state["last_run"] = db.now()
        db.add_event("cycle", f"Sync manual: +{added} novos, {updated} atualizados")
    finally:
        ing.lock.release()
    return jsonify({"ok": True, "added": added, "updated": updated})


@app.get("/api/status")
def api_status():
    return jsonify({**ing.state, "stats": db.stats()})


@app.post("/api/interval")
def api_interval():
    data = request.get_json(silent=True) or {}
    try:
        m = ing.set_interval(int(data.get("minutes", 10)))
    except Exception as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"ok": True, "minutes": m})


@app.get("/api/events")
def api_events():
    return jsonify(db.list_events(50))


@app.get("/api/stats")
def api_stats():
    return jsonify(db.stats())


def create_app():
    db.init()
    return app


def run():
    db.init()
    ingest_mod.bootstrap()
    ing.start()
    port = int(os.environ.get("PORT", "8000"))
    app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    run()
