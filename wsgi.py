"""WSGI entrypoint for production servers (gunicorn, waitress, etc.)."""
import app as app_module

# init the database and start the background ingestor once per process
app_module.db.init()
app_module.ingest_mod.bootstrap()
if not app_module.ing.state.get("running"):
    app_module.ing.start()

application = app_module.app
app = application  # alias
