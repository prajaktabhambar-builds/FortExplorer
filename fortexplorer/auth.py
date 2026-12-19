"""Authentication, bcrypt password verification (PHP $2y$ compatible), and decorators."""

from functools import wraps
import bcrypt
from flask import flash, g, redirect, request, session, url_for
from fortexplorer.db import query_one


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, stored_hash: str) -> bool:
    if not password or not stored_hash:
        return False
    # PHP password_hash() outputs $2y$ which is compatible with bcrypt $2b$
    normalized = stored_hash.replace("$2y$", "$2b$", 1) if stored_hash.startswith("$2y$") else stored_hash
    try:
        return bcrypt.checkpw(password.encode("utf-8"), normalized.encode("utf-8"))
    except ValueError:
        return False


def is_logged_in() -> bool:
    return bool(session.get("user_id"))


def is_admin() -> bool:
    return is_logged_in() and session.get("user_role") == "admin"


def current_user() -> dict | None:
    if not is_logged_in():
        return None
    if hasattr(g, "_current_user"):
        return g._current_user
    user = query_one(
        "SELECT id, name, email, role, avatar, bio, phone, home_district, created_at FROM users WHERE id = ?",
        (session["user_id"],),
    )
    if user:
        session["user_name"] = user["name"]
        session["user_role"] = user["role"]
        g._current_user = user
        return user
    logout_user()
    g._current_user = None
    return None


def login_user(user: dict) -> None:
    session.clear()
    session.permanent = True
    session["user_id"] = user["id"]
    session["user_name"] = user["name"]
    session["user_email"] = user["email"]
    session["user_role"] = user["role"]


def logout_user() -> None:
    session.clear()


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not is_logged_in():
            flash("Please sign in or register to access this feature.", "warning")
            return redirect(url_for("public.login", redirect=request.full_path.rstrip("?")))
        return fn(*args, **kwargs)
    return wrapper


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not is_logged_in():
            flash("Please sign in with an administrator account.", "warning")
            return redirect(url_for("public.login", redirect=request.full_path.rstrip("?")))
        if not is_admin():
            flash("Access denied. Administrator privileges required.", "danger")
            return redirect(url_for("public.index"))
        return fn(*args, **kwargs)
    return wrapper
