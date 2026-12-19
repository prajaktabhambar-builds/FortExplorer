"""FORT EXPLORER - Main Python Flask Application Entry Point."""

from flask import Flask, render_template, request
from config import Config
from fortexplorer.auth import current_user, is_admin, is_logged_in
from fortexplorer.db import close_db, ensure_database
from fortexplorer.helpers import (
    csrf_field,
    csrf_token,
    format_date,
    get_difficulty_badge,
    image_url,
    render_rating_stars,
)
from fortexplorer.i18n import current_lang, is_marathi, t_val, translate
from fortexplorer.routes.admin import admin_bp
from fortexplorer.routes.api import api_bp
from fortexplorer.routes.public import public_bp


def create_app() -> Flask:
    app = Flask(__name__, template_folder="templates", static_folder=None)
    app.config.from_object(Config)

    # Ensure SQLite DB exists (on Vercel copies bundled seed DB into writable /tmp)
    ensure_database(
        app.config["DATABASE_PATH"],
        app.config["SQL_DUMP_PATH"],
        app.config.get("SEED_DATABASE_PATH"),
    )

    app.teardown_appcontext(close_db)

    # Register blueprints
    app.register_blueprint(public_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(admin_bp)

    # Global Jinja2 helpers & context
    @app.context_processor
    def inject_globals():
        return {
            "APP_NAME": app.config["APP_NAME"],
            "APP_TAGLINE": app.config["APP_TAGLINE"],
            "APP_VERSION": app.config["APP_VERSION"],
            "current_user": current_user(),
            "is_logged_in": is_logged_in(),
            "is_admin": is_admin(),
            "current_lang": current_lang(),
            "is_marathi": is_marathi(),
            "__": translate,
            "t_val": t_val,
            "csrf_token": csrf_token,
            "csrf_field": csrf_field,
            "format_date": format_date,
            "render_rating_stars": render_rating_stars,
            "get_difficulty_badge": get_difficulty_badge,
            "image_url": image_url,
            "active_endpoint": request.endpoint or "",
        }

    # Custom error handlers
    @app.errorhandler(404)
    def page_not_found(e):
        return render_template("404.html"), 404

    @app.errorhandler(500)
    def internal_error(e):
        return render_template("404.html", message="Something went wrong on our server. Please try again."), 500

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000, debug=True)
