"""Flask application factory for EventSync – Live Workshop Check-In."""

from pathlib import Path
import os

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from sqlalchemy import event
from sqlalchemy.engine import Engine

from app.config import CONFIG_MAP, INSTANCE_DIR
from app.extensions import csrf, db, login_manager
from app import models  # noqa: F401


@event.listens_for(Engine, "connect")
def _configure_sqlite_connection(dbapi_connection, _connection_record):
    """Enable SQLite foreign keys and WAL concurrency pragmas."""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=15000")
        cursor.execute("PRAGMA synchronous=NORMAL")
    except Exception:
        # In-memory SQLite or non-SQLite drivers may ignore WAL pragma cleanly.
        pass
    finally:
        cursor.close()


def create_app(config_name: str | None = None, config_overrides: dict | None = None) -> Flask:
    """Create and configure the EventSync Flask application."""
    load_dotenv()

    env_name = config_name or os.environ.get("FLASK_ENV", "development")
    config_cls = CONFIG_MAP.get(env_name, CONFIG_MAP["development"])

    INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
    Path(config_cls.EXPORTS_DIR).mkdir(parents=True, exist_ok=True)
    Path(config_cls.QR_DIR).mkdir(parents=True, exist_ok=True)

    app = Flask(
        __name__,
        instance_path=str(INSTANCE_DIR),
        instance_relative_config=True,
    )
    app.config.from_object(config_cls)
    app.config["SECRET_KEY"] = config_cls.init_secret_key()
    if config_overrides:
        app.config.update(config_overrides)

    # Use NullPool for file-backed SQLite so concurrent threads never share a raw sqlite3 connection
    db_uri = str(app.config.get("SQLALCHEMY_DATABASE_URI", ""))
    if db_uri.startswith("sqlite:///") and ":memory:" not in db_uri:
        from sqlalchemy.pool import NullPool

        opts = dict(app.config.get("SQLALCHEMY_ENGINE_OPTIONS", {}))
        opts["poolclass"] = NullPool
        app.config["SQLALCHEMY_ENGINE_OPTIONS"] = opts

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    from app.routes.auth import auth_bp
    from app.routes.main import main_bp
    from app.routes.events import events_bp
    from app.routes.participants import participants_bp
    from app.routes.checkin import checkin_bp
    from app.routes.reports import reports_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(events_bp)
    app.register_blueprint(participants_bp)
    app.register_blueprint(checkin_bp)
    app.register_blueprint(reports_bp)

    @app.context_processor
    def inject_globals():
        from app.routes.main import resolve_event_image

        return {
            "app_title": app.config["APP_TITLE"],
            "resolve_event_image": resolve_event_image,
        }

    @app.errorhandler(403)
    def forbidden_error(_err):
        if request.is_json or request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": "Forbidden: insufficient role permissions."}), 403
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found_error(_err):
        if request.is_json or request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": "Resource not found."}), 404
        return render_template("errors/404.html"), 404

    @app.errorhandler(500)
    def internal_error(_err):
        db.session.rollback()
        if request.is_json or request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": "Internal server error."}), 500
        return render_template("errors/500.html"), 500

    @app.after_request
    def _apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    @app.route("/health")
    def health_check():
        return jsonify(
            {
                "status": "ok",
                "app": app.config["APP_TITLE"],
            }
        ), 200

    @app.cli.command("init-db")
    def init_db_command():
        """Create all database tables."""
        db.create_all()
        print("Initialized EventSync SQLite database tables.")

    with app.app_context():
        db.create_all()

    return app
