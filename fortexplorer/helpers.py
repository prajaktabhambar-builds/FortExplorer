"""Utility helpers: formatting, badges, uploads, CSRF, distance, slugify."""

import html
import math
import os
import re
import secrets
from datetime import datetime
from flask import current_app, session
from markupsafe import Markup
from werkzeug.utils import secure_filename

ALLOWED_IMAGE_EXTS = {"jpg", "jpeg", "png", "webp"}


def csrf_token() -> str:
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


def verify_csrf_token(token: str | None) -> bool:
    expected = session.get("csrf_token")
    if not expected or not token:
        return False
    return secrets.compare_digest(expected, token)


def csrf_field() -> Markup:
    return Markup(f'<input type="hidden" name="csrf_token" value="{html.escape(csrf_token())}">')


def slugify(text: str) -> str:
    text = (text or "").strip().lower()
    text = re.sub(r"[^a-z0-9-]+", "-", text)
    return re.sub(r"-+", "-", text).strip("-") or f"item-{secrets.token_hex(3)}"


def format_date(date_str: str | None, fmt: str = "%d %b %Y") -> str:
    if not date_str:
        return "N/A"
    s = str(date_str).strip()
    for pattern in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S.%f"):
        try:
            return datetime.strptime(s, pattern).strftime(fmt)
        except ValueError:
            continue
    return s


def strip_tags(value: str | None) -> str:
    return re.sub(r"<[^>]+>", "", value or "").strip()


def calculate_haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    earth_radius = 6371.0
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(d_lon / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return round(earth_radius * c, 1)


def render_rating_stars(rating: float | int | None, max_stars: int = 5) -> Markup:
    r = float(rating or 0.0)
    full = int(math.floor(r))
    half = 1 if (r - full) >= 0.5 else 0
    empty = max(0, max_stars - full - half)
    parts = [
        f'<div class="star-rating d-inline-flex align-items-center text-warning" title="{r:.1f} / {max_stars}">'
    ]
    parts.extend('<i class="fa-solid fa-star"></i>' for _ in range(full))
    if half:
        parts.append('<i class="fa-solid fa-star-half-stroke"></i>')
    parts.extend('<i class="fa-regular fa-star text-muted opacity-50"></i>' for _ in range(empty))
    parts.append(f'<span class="ms-1 fw-bold text-dark rating-score">({r:.1f})</span></div>')
    return Markup("".join(parts))


def get_difficulty_badge(difficulty: str | None) -> Markup:
    diff = difficulty or "Moderate"
    styles = {
        "easy": "bg-success text-white",
        "moderate": "bg-primary text-white",
        "challenging": "bg-warning text-dark",
        "difficult": "bg-danger text-white",
    }
    cls = styles.get(diff.lower(), "bg-secondary text-white")
    return Markup(
        f'<span class="badge {cls} px-2.5 py-1 rounded-pill">'
        f'<i class="fa-solid fa-gauge-high me-1"></i>{html.escape(diff)}</span>'
    )


def save_uploaded_image(file_storage, subfolder: str = "uploads") -> dict:
    if not file_storage or not file_storage.filename:
        return {"success": False, "error": "No file selected."}

    filename = secure_filename(file_storage.filename)
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED_IMAGE_EXTS:
        return {"success": False, "error": "Invalid file type. Only JPG, PNG, and WebP are allowed."}

    file_storage.stream.seek(0, os.SEEK_END)
    size = file_storage.stream.tell()
    file_storage.stream.seek(0)
    if size > 5 * 1024 * 1024:
        return {"success": False, "error": "File size exceeds maximum limit of 5MB."}

    if subfolder == "uploads":
        target_dir = current_app.config["UPLOADS_DIR"]
    else:
        target_dir = os.path.join(current_app.root_path, "assets", "images", subfolder)
    os.makedirs(target_dir, exist_ok=True)
    new_name = f"fe_{secrets.token_hex(8)}.{ext}"
    target_path = os.path.join(target_dir, new_name)
    file_storage.save(target_path)
    return {"success": True, "path": f"/assets/images/{subfolder}/{new_name}", "fileName": new_name}


def image_url(path: str | None, fallback: str = "/assets/images/default-fort.svg") -> str:
    if not path:
        return fallback
    p = path.strip()
    if p.startswith(("http://", "https://", "/")):
        return p
    return "/" + p


def get_user_journey_badges(visited_count: int, fort_count: int, district_count: int) -> list[dict]:
    return [
        {
            "title": "Sahyadri Wanderer",
            "title_mr": "सह्याद्री वाटसरू",
            "desc": "Began the journey by visiting your first destination." if visited_count >= 1 else "Visit your first destination to unlock.",
            "icon": "fa-compass",
            "color": "#15803d" if visited_count >= 1 else "#6b7280",
            "unlocked": visited_count >= 1,
        },
        {
            "title": "Fort Trekker",
            "title_mr": "दुर्ग भ्रमंतीकार",
            "desc": "Conquered 3 or more historic forts of Maharashtra." if fort_count >= 3 else f"Conquer 3 forts to unlock ({fort_count}/3 conquered).",
            "icon": "fa-shield-halved",
            "color": "#8b2616" if fort_count >= 3 else "#6b7280",
            "unlocked": fort_count >= 3,
        },
        {
            "title": "Maratha Heritage Master",
            "title_mr": "मराठा दुर्ग अभ्यासक",
            "desc": "Explored 6+ legendary forts of Chhatrapati Shivaji Maharaj." if fort_count >= 6 else f"Explore 6 Shivaji Maharaj forts to unlock ({fort_count}/6).",
            "icon": "fa-crown",
            "color": "#c59b27" if fort_count >= 6 else "#6b7280",
            "unlocked": fort_count >= 6,
        },
        {
            "title": "District Voyager",
            "title_mr": "महाराष्ट्र भ्रमंतीकार",
            "desc": "Explored heritage sites across 3 or more districts." if district_count >= 3 else f"Visit sites across 3+ districts ({district_count}/3).",
            "icon": "fa-map-location-dot",
            "color": "#0284c7" if district_count >= 3 else "#6b7280",
            "unlocked": district_count >= 3,
        },
    ]
