"""FORT EXPLORER - Public & Authenticated User Routes Blueprint."""

import json
import math
import os
import secrets
from datetime import datetime
from flask import (
    Blueprint,
    current_app,
    flash,
    make_response,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from fortexplorer.auth import (
    current_user,
    hash_password,
    is_logged_in,
    login_required,
    login_user,
    logout_user,
    verify_password,
)
from fortexplorer.db import execute_db, get_db, query_all, query_one
from fortexplorer.helpers import (
    save_uploaded_image,
    slugify,
    strip_tags,
    verify_csrf_token,
)
from fortexplorer.i18n import current_lang, t_val
from fortexplorer.weather import get_destination_weather

public_bp = Blueprint("public", __name__)


# ---- Static assets & PWA files ----

@public_bp.route("/assets/<path:filename>")
def serve_assets(filename):
    if filename.startswith("images/uploads/"):
        upload_name = filename[len("images/uploads/"):]
        tmp_dir = current_app.config.get("UPLOADS_DIR")
        if tmp_dir and os.path.exists(os.path.join(tmp_dir, upload_name)):
            return send_from_directory(tmp_dir, upload_name)
    return send_from_directory(os.path.join(current_app.root_path, "assets"), filename)


@public_bp.route("/manifest.json")
def manifest():
    return send_from_directory(current_app.root_path, "manifest.json", mimetype="application/manifest+json")


@public_bp.route("/sw.js")
def service_worker():
    return send_from_directory(current_app.root_path, "sw.js", mimetype="application/javascript")


@public_bp.route("/offline.html")
def offline_page():
    return send_from_directory(current_app.root_path, "offline.html")


@public_bp.route("/favicon.ico")
def favicon():
    icon_192 = os.path.join(current_app.root_path, "assets", "images", "icons", "icon-192.png")
    if os.path.exists(icon_192):
        return send_from_directory(os.path.dirname(icon_192), "icon-192.png", mimetype="image/png")
    return send_from_directory(os.path.join(current_app.root_path, "assets", "images"), "logo.svg", mimetype="image/svg+xml")


@public_bp.route("/.well-known/assetlinks.json")
def assetlinks():
    """Android Digital Asset Links file for Google Play Store Trusted Web Activity (TWA)."""
    package_name = os.environ.get("ANDROID_PACKAGE_NAME", "in.fortexplorer.app")
    sha256_fp = os.environ.get("ANDROID_SHA256_FINGERPRINT", "REPLACE_WITH_PLAY_STORE_SHA256_FINGERPRINT")
    return make_response(
        json.dumps([
            {
                "relation": ["delegate_permission/common.handle_all_urls"],
                "target": {
                    "namespace": "android_app",
                    "package_name": package_name,
                    "sha256_cert_fingerprints": [sha256_fp],
                },
            }
        ], indent=2),
        200,
        {"Content-Type": "application/json"},
    )


@public_bp.route("/set-lang/<lang>")
def set_language(lang):
    if lang in ("en", "mr"):
        session["lang"] = lang
    nxt = request.args.get("next") or request.referrer or url_for("public.index")
    if nxt.startswith("http") and request.host not in nxt:
        nxt = url_for("public.index")
    resp = make_response(redirect(nxt))
    if lang in ("en", "mr"):
        resp.set_cookie("fe_lang", lang, max_age=86400 * 365, path="/")
    return resp


# ---- Home Page ----

@public_bp.route("/")
@public_bp.route("/index")
@public_bp.route("/index.php")
def index():
    stats = {
        "destinations": query_one("SELECT COUNT(*) AS c FROM destinations")["c"],
        "forts": query_one("SELECT COUNT(*) AS c FROM forts")["c"],
        "districts": query_one("SELECT COUNT(DISTINCT district_id) AS c FROM destinations")["c"],
        "users": query_one("SELECT COUNT(*) AS c FROM users")["c"],
        "reviews": query_one("SELECT COUNT(*) AS c FROM reviews WHERE status = 'approved'")["c"],
        "unesco": query_one("SELECT COUNT(*) AS c FROM forts WHERE is_unesco_site = 1")["c"],
    }

    featured_forts = query_all(
        """
        SELECT d.*, c.slug AS category_slug, c.name_en AS category_name, c.name_mr AS category_name_mr,
               dist.name_en AS district_name, dist.name_mr AS district_name_mr,
               COALESCE(AVG(r.rating), 5.0) AS avg_rating, COUNT(r.id) AS review_count
        FROM destinations d
        JOIN destination_categories c ON d.category_id = c.id
        JOIN districts dist ON d.district_id = dist.id
        LEFT JOIN reviews r ON d.id = r.destination_id AND r.status = 'approved'
        WHERE d.is_shivaji_fort = 1
        GROUP BY d.id
        ORDER BY d.is_unesco_site DESC, d.is_featured DESC, d.id ASC
        LIMIT 6
        """
    )

    popular_destinations = query_all(
        """
        SELECT d.*, c.slug AS category_slug, c.name_en AS category_name, c.name_mr AS category_name_mr,
               dist.name_en AS district_name, dist.name_mr AS district_name_mr,
               COALESCE(AVG(r.rating), 4.9) AS avg_rating, COUNT(r.id) AS review_count
        FROM destinations d
        JOIN destination_categories c ON d.category_id = c.id
        JOIN districts dist ON d.district_id = dist.id
        LEFT JOIN reviews r ON d.id = r.destination_id AND r.status = 'approved'
        WHERE d.category_id != 1
        GROUP BY d.id
        ORDER BY d.is_featured DESC, d.id ASC
        LIMIT 4
        """
    )

    wishlist_ids = set()
    if is_logged_in():
        wishlist_ids = {
            r["destination_id"]
            for r in query_all("SELECT destination_id FROM wishlists WHERE user_id = ?", (session["user_id"],))
        }

    recent_events = query_all(
        "SELECT * FROM historical_events ORDER BY event_year ASC, id ASC LIMIT 5"
    )

    return render_template(
        "index.html",
        stats=stats,
        featured_forts=featured_forts,
        popular_destinations=popular_destinations,
        wishlist_ids=wishlist_ids,
        recent_events=recent_events,
    )


# ---- Explore All Destinations ----

@public_bp.route("/explore")
@public_bp.route("/explore.php")
def explore():
    search = (request.args.get("q") or "").strip()
    category_slug = (request.args.get("cat") or "").strip()
    district_id = request.args.get("district", type=int)
    difficulty = (request.args.get("difficulty") or "").strip()
    sort = (request.args.get("sort") or "popular").strip()
    page = max(1, request.args.get("page", default=1, type=int))
    per_page = 18

    categories = query_all("SELECT * FROM destination_categories ORDER BY id ASC")
    districts = query_all("SELECT * FROM districts ORDER BY name_en ASC")

    where = ["1=1"]
    params = []
    if search:
        where.append("(d.name LIKE ? OR d.name_mr LIKE ? OR d.short_description LIKE ? OR dist.name_en LIKE ? OR dist.name_mr LIKE ?)")
        like = f"%{search}%"
        params.extend([like] * 5)
    if category_slug and category_slug != "all":
        where.append("c.slug = ?")
        params.append(category_slug)
    if district_id:
        where.append("d.district_id = ?")
        params.append(district_id)
    if difficulty and difficulty.capitalize() in ("Easy", "Moderate", "Challenging", "Difficult"):
        where.append("d.difficulty_level = ?")
        params.append(difficulty.capitalize())

    where_sql = " AND ".join(where)
    order_map = {
        "rating": "avg_rating DESC, d.is_featured DESC",
        "name": "d.name ASC",
        "duration": "d.trek_duration_hours ASC",
    }
    order_sql = order_map.get(sort, "d.is_featured DESC, d.is_unesco_site DESC, avg_rating DESC, d.id ASC")

    total = query_one(
        f"""SELECT COUNT(*) AS c FROM destinations d
            JOIN destination_categories c ON d.category_id = c.id
            JOIN districts dist ON d.district_id = dist.id
            WHERE {where_sql}""",
        tuple(params),
    )["c"]
    total_pages = max(1, math.ceil(total / per_page))
    page = min(page, total_pages)
    offset = (page - 1) * per_page

    destinations = query_all(
        f"""
        SELECT d.*, c.slug AS category_slug, c.name_en AS category_name, c.name_mr AS category_name_mr,
               dist.name_en AS district_name, dist.name_mr AS district_name_mr,
               COALESCE(AVG(r.rating), 4.8) AS avg_rating, COUNT(r.id) AS review_count
        FROM destinations d
        JOIN destination_categories c ON d.category_id = c.id
        JOIN districts dist ON d.district_id = dist.id
        LEFT JOIN reviews r ON d.id = r.destination_id AND r.status = 'approved'
        WHERE {where_sql}
        GROUP BY d.id
        ORDER BY {order_sql}
        LIMIT ? OFFSET ?
        """,
        tuple(params) + (per_page, offset),
    )

    wishlist_ids = set()
    if is_logged_in():
        wishlist_ids = {
            r["destination_id"]
            for r in query_all("SELECT destination_id FROM wishlists WHERE user_id = ?", (session["user_id"],))
        }

    return render_template(
        "explore.html",
        destinations=destinations,
        categories=categories,
        districts=districts,
        wishlist_ids=wishlist_ids,
        search=search,
        category_slug=category_slug,
        district_id=district_id,
        difficulty=difficulty,
        sort=sort,
        page=page,
        total_pages=total_pages,
        total=total,
    )


# ---- Complete Maharashtra Fort Directory (367+ Forts, 36 Districts, 11 UNESCO) ----

@public_bp.route("/forts")
@public_bp.route("/forts.php")
def forts():
    categories = query_all("SELECT * FROM fort_categories ORDER BY id ASC")
    cat_by_code = {c["code"]: c for c in categories}

    districts = query_all(
        """
        SELECT dist.id, dist.name_en, dist.name_mr, dist.division, COUNT(f.id) AS fort_count
        FROM districts dist
        LEFT JOIN forts f ON dist.id = f.district_id
        GROUP BY dist.id, dist.name_en, dist.name_mr, dist.division
        ORDER BY dist.division ASC, dist.name_en ASC
        """
    )

    total_forts_count = query_one("SELECT COUNT(*) AS c FROM forts")["c"]
    unesco_count = query_one("SELECT COUNT(*) AS c FROM forts WHERE is_unesco_site = 1")["c"]

    page = max(1, request.args.get("page", default=1, type=int))
    per_page = 18
    selected_district = request.args.get("district", type=int)
    selected_category = (request.args.get("category") or "").strip()
    is_unesco = request.args.get("unesco") == "1"
    is_shivaji = request.args.get("shivaji") == "1"
    search_q = (request.args.get("q") or "").strip()
    selected_diff = (request.args.get("difficulty") or "").strip()
    sort_by = (request.args.get("sort") or "significance").strip()

    where = ["1=1"]
    params = []
    if selected_district:
        where.append("f.district_id = ?")
        params.append(selected_district)
    if selected_category and selected_category in cat_by_code:
        where.append("f.category_id = ?")
        params.append(cat_by_code[selected_category]["id"])
    if is_unesco:
        where.append("f.is_unesco_site = 1")
    if is_shivaji:
        where.append("f.is_shivaji_fort = 1")
    if search_q:
        where.append("(f.name LIKE ? OR f.name_mr LIKE ? OR f.alternate_names LIKE ? OR f.taluka LIKE ? OR f.village LIKE ?)")
        like = f"%{search_q}%"
        params.extend([like] * 5)
    if selected_diff in ("Easy", "Moderate", "Challenging", "Difficult"):
        where.append("f.trekking_difficulty = ?")
        params.append(selected_diff)

    where_sql = " AND ".join(where)
    order_map = {
        "name_asc": "f.name ASC",
        "altitude_desc": "COALESCE(f.altitude_meters, 0) DESC",
        "altitude_asc": "COALESCE(f.altitude_meters, 99999) ASC",
        "district": "dist.name_en ASC, f.name ASC",
    }
    order_sql = order_map.get(sort_by, "f.is_unesco_site DESC, f.is_shivaji_fort DESC, COALESCE(f.altitude_meters, 0) DESC")

    total_matching = query_one(
        f"SELECT COUNT(*) AS c FROM forts f JOIN districts dist ON f.district_id = dist.id WHERE {where_sql}",
        tuple(params),
    )["c"]
    total_pages = max(1, math.ceil(total_matching / per_page))
    page = min(page, total_pages)
    offset = (page - 1) * per_page

    fort_list = query_all(
        f"""
        SELECT f.*,
               dist.name_en AS district_name, dist.name_mr AS district_name_mr,
               fc.code AS cat_code, fc.name_en AS category_name, fc.name_mr AS category_name_mr,
               fc.traditional_name, fc.traditional_name_mr, fc.badge_icon, fc.badge_color
        FROM forts f
        JOIN districts dist ON f.district_id = dist.id
        LEFT JOIN fort_categories fc ON f.category_id = fc.id
        WHERE {where_sql}
        ORDER BY {order_sql}
        LIMIT ? OFFSET ?
        """,
        tuple(params) + (per_page, offset),
    )

    wishlist_ids = set()
    if is_logged_in():
        wishlist_ids = {
            r["destination_id"]
            for r in query_all("SELECT destination_id FROM wishlists WHERE user_id = ?", (session["user_id"],))
        }

    # Group districts by division for optgroups
    divisions: dict[str, list[dict]] = {}
    for d in districts:
        div = d.get("division") or "Maharashtra"
        divisions.setdefault(div, []).append(d)

    return render_template(
        "forts.html",
        forts=fort_list,
        categories=categories,
        districts=districts,
        divisions=divisions,
        total_forts_count=total_forts_count,
        unesco_count=unesco_count,
        total_matching=total_matching,
        wishlist_ids=wishlist_ids,
        selected_district=selected_district,
        selected_category=selected_category,
        is_unesco=is_unesco,
        is_shivaji=is_shivaji,
        search_q=search_q,
        selected_diff=selected_diff,
        sort_by=sort_by,
        page=page,
        total_pages=total_pages,
    )


# ---- Destination / Fort Details Page ----

@public_bp.route("/destination", methods=["GET", "POST"])
@public_bp.route("/destination.php", methods=["GET", "POST"])
def destination():
    slug = (request.args.get("slug") or request.form.get("slug") or "").strip()
    dest_id = request.args.get("id", type=int)

    if not slug and not dest_id:
        return redirect(url_for("public.explore"))

    if slug:
        dest = query_one(
            """
            SELECT d.*, c.slug AS category_slug, c.name_en AS category_name, c.name_mr AS category_name_mr,
                   dist.name_en AS district_name, dist.name_mr AS district_name_mr
            FROM destinations d
            JOIN destination_categories c ON d.category_id = c.id
            JOIN districts dist ON d.district_id = dist.id
            WHERE d.slug = ?
            """,
            (slug,),
        )
    else:
        dest = query_one(
            """
            SELECT d.*, c.slug AS category_slug, c.name_en AS category_name, c.name_mr AS category_name_mr,
                   dist.name_en AS district_name, dist.name_mr AS district_name_mr
            FROM destinations d
            JOIN destination_categories c ON d.category_id = c.id
            JOIN districts dist ON d.district_id = dist.id
            WHERE d.id = ?
            """,
            (dest_id,),
        )

    if not dest:
        flash("Destination not found.", "danger")
        return redirect(url_for("public.explore"))

    dest_id = dest["id"]

    # Handle review submission
    if request.method == "POST" and request.form.get("action") == "submit_review":
        if not is_logged_in():
            flash("Please sign in to submit a review.", "warning")
            return redirect(url_for("public.login", redirect=url_for("public.destination", slug=dest["slug"])))
        if not verify_csrf_token(request.form.get("csrf_token")):
            flash("Invalid security token. Please try again.", "danger")
        else:
            rating = max(1, min(5, request.form.get("rating", default=5, type=int)))
            title = (request.form.get("review_title") or "").strip()
            body = (request.form.get("review_text") or "").strip()
            photo_path = None
            file_obj = request.files.get("review_photo")
            if file_obj and file_obj.filename:
                up = save_uploaded_image(file_obj, "uploads")
                if up["success"]:
                    photo_path = up["path"]
            if body:
                execute_db(
                    """INSERT INTO reviews (destination_id, user_id, rating, review_title, review_text, photo_path, status)
                       VALUES (?, ?, ?, ?, ?, ?, 'approved')""",
                    (dest_id, session["user_id"], rating, title, body, photo_path),
                )
                flash("Thank you! Your review has been published.", "success")
                return redirect(url_for("public.destination", slug=dest["slug"]) + "#reviews")
            flash("Please write your review text.", "warning")

    # Fort metadata & archival references
    fort_data = query_one(
        """
        SELECT f.*, fc.name_en AS fort_category_name_en, fc.name_mr AS fort_category_name_mr,
               fc.traditional_name AS fort_trad_name, fc.traditional_name_mr AS fort_trad_name_mr,
               fc.badge_icon, fc.badge_color
        FROM forts f
        LEFT JOIN fort_categories fc ON f.category_id = fc.id
        WHERE f.destination_id = ? OR f.slug = ?
        LIMIT 1
        """,
        (dest_id, dest["slug"]),
    )
    fort_references = []
    if fort_data:
        fort_references = query_all(
            "SELECT * FROM fort_references WHERE fort_id = ? ORDER BY id ASC",
            (fort_data["id"],),
        )

    gallery = query_all(
        "SELECT * FROM destination_images WHERE destination_id = ? ORDER BY is_primary DESC, display_order ASC",
        (dest_id,),
    )
    if not gallery:
        gallery = [{"image_url": dest["primary_image"], "caption": dest["name"], "attribution": "Heritage Archives"}]

    reviews = query_all(
        """
        SELECT r.*, u.name AS user_name, u.avatar AS user_avatar
        FROM reviews r
        JOIN users u ON r.user_id = u.id
        WHERE r.destination_id = ? AND r.status = 'approved'
        ORDER BY COALESCE(r.helpful_votes, 0) DESC, r.created_at DESC
        """,
        (dest_id,),
    )

    is_wishlisted = False
    is_visited = False
    visited_record = None
    helpful_votes = set()
    if is_logged_in():
        uid = session["user_id"]
        is_wishlisted = bool(query_one("SELECT id FROM wishlists WHERE user_id = ? AND destination_id = ?", (uid, dest_id)))
        visited_record = query_one("SELECT * FROM visited_places WHERE user_id = ? AND destination_id = ?", (uid, dest_id))
        is_visited = bool(visited_record)
        helpful_votes = {
            r["review_id"]
            for r in query_all("SELECT review_id FROM review_helpful_votes WHERE user_id = ?", (uid,))
        }

    nearby_destinations = query_all(
        """
        SELECT d.id, d.name, d.name_mr, d.slug, d.primary_image, d.difficulty_level, d.altitude_meters,
               c.name_en AS category_name, dist.name_en AS district_name
        FROM destinations d
        JOIN destination_categories c ON d.category_id = c.id
        JOIN districts dist ON d.district_id = dist.id
        WHERE d.id != ? AND (d.district_id = ? OR d.category_id = ?)
        LIMIT 4
        """,
        (dest_id, dest["district_id"], dest["category_id"]),
    )

    nearby_places = query_all(
        "SELECT * FROM nearby_places WHERE destination_id = ? ORDER BY distance_km ASC LIMIT 10",
        (dest_id,),
    )

    weather = get_destination_weather(dest.get("latitude") or 0, dest.get("longitude") or 0)
    qr_target_url = request.url_root.rstrip("/") + url_for("public.qr_guide", slug=dest["slug"])

    avg_rating = (
        round(sum(r["rating"] for r in reviews) / len(reviews), 1) if reviews else 4.9
    )

    audio_en = dest.get("audio_summary_en") or strip_tags(dest.get("overview") or dest.get("short_description"))
    audio_mr = dest.get("audio_summary_mr") or strip_tags(dest.get("short_description_mr") or dest.get("short_description"))
    audio_hi = dest.get("audio_summary_hi") or strip_tags(dest.get("short_description"))

    return render_template(
        "destination.html",
        dest=dest,
        fort_data=fort_data,
        fort_references=fort_references,
        gallery=gallery,
        reviews=reviews,
        avg_rating=avg_rating,
        is_wishlisted=is_wishlisted,
        is_visited=is_visited,
        visited_record=visited_record,
        helpful_votes=helpful_votes,
        nearby_destinations=nearby_destinations,
        nearby_places=nearby_places,
        weather=weather,
        qr_target_url=qr_target_url,
        audio_en=audio_en,
        audio_mr=audio_mr,
        audio_hi=audio_hi,
    )


# ---- Historical Timeline ----

@public_bp.route("/history")
@public_bp.route("/history.php")
def history():
    events = query_all(
        """
        SELECT he.*, d.slug AS dest_slug, d.name AS dest_name, d.name_mr AS dest_name_mr
        FROM historical_events he
        LEFT JOIN destinations d ON he.related_destination_id = d.id
        ORDER BY he.event_year ASC, he.id ASC
        """
    )
    return render_template("history.html", events=events)


# ---- Interactive Map ----

@public_bp.route("/map")
@public_bp.route("/map.php")
def map_view():
    districts = query_all("SELECT id, name_en, name_mr, division FROM districts ORDER BY name_en ASC")
    fort_categories = query_all("SELECT * FROM fort_categories ORDER BY id ASC")
    destinations = query_all(
        """
        SELECT d.id, d.name, d.name_mr, d.slug, d.short_description, d.short_description_mr,
               d.latitude, d.longitude, d.altitude_meters, d.difficulty_level, d.primary_image,
               d.is_unesco_site, d.is_shivaji_fort, d.taluka,
               c.slug AS category_slug, c.name_en AS category_name, c.name_mr AS category_name_mr,
               dist.id AS district_id, dist.name_en AS district_name, dist.name_mr AS district_name_mr,
               fc.code AS fort_cat_code, fc.name_en AS fort_cat_name, fc.name_mr AS fort_cat_name_mr,
               fc.traditional_name AS fort_cat_trad, fc.traditional_name_mr AS fort_cat_trad_mr
        FROM destinations d
        JOIN destination_categories c ON d.category_id = c.id
        JOIN districts dist ON d.district_id = dist.id
        LEFT JOIN fort_categories fc ON d.fort_category_id = fc.id
        ORDER BY d.is_unesco_site DESC, d.is_featured DESC, d.name ASC
        """
    )
    unesco_count = sum(1 for d in destinations if d.get("is_unesco_site"))
    shivaji_count = sum(1 for d in destinations if d.get("is_shivaji_fort"))
    return render_template(
        "map.html",
        destinations=destinations,
        districts=districts,
        fort_categories=fort_categories,
        unesco_count=unesco_count,
        shivaji_count=shivaji_count,
    )


# ---- Smart Trip Planner ----

@public_bp.route("/trip-planner", methods=["GET", "POST"])
@public_bp.route("/trip-planner.php", methods=["GET", "POST"])
def trip_planner():
    all_destinations = query_all(
        """
        SELECT d.id, d.name, d.name_mr, d.latitude, d.longitude, d.primary_image, d.difficulty_level,
               d.trek_duration_hours, c.name_en AS category_name, dist.name_en AS district_name
        FROM destinations d
        JOIN destination_categories c ON d.category_id = c.id
        JOIN districts dist ON d.district_id = dist.id
        ORDER BY d.is_shivaji_fort DESC, d.name ASC
        """
    )

    if request.method == "POST":
        action = request.form.get("action")
        if not is_logged_in():
            flash("Please sign in to save trips.", "warning")
            return redirect(url_for("public.login", redirect=url_for("public.trip_planner")))
        if not verify_csrf_token(request.form.get("csrf_token")):
            flash("Invalid security token.", "danger")
        elif action == "save_trip":
            title = (request.form.get("title") or "My Sahyadri Trip").strip()
            desc = (request.form.get("description") or "").strip()
            start_loc = (request.form.get("start_location") or "Pune").strip()
            start_date = request.form.get("start_date") or None
            end_date = request.form.get("end_date") or None
            total_km = float(request.form.get("total_distance_km") or 0)
            est_hours = float(request.form.get("estimated_duration_hours") or 0)
            edit_id = request.form.get("trip_id", type=int)
            stops_raw = request.form.get("stops_json") or "[]"
            try:
                stops = json.loads(stops_raw)
            except json.JSONDecodeError:
                stops = []

            uid = session["user_id"]
            if edit_id:
                execute_db(
                    """UPDATE trips SET title=?, description=?, start_location=?, start_date=?, end_date=?,
                       total_distance_km=?, estimated_duration_hours=? WHERE id=? AND user_id=?""",
                    (title, desc, start_loc, start_date, end_date, total_km, est_hours, edit_id, uid),
                )
                trip_id = edit_id
                execute_db("DELETE FROM trip_destinations WHERE trip_id = ?", (trip_id,))
            else:
                share_tok = secrets.token_hex(8)
                trip_id = execute_db(
                    """INSERT INTO trips (user_id, title, description, start_location, start_date, end_date,
                       total_distance_km, estimated_duration_hours, share_token)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (uid, title, desc, start_loc, start_date, end_date, total_km, est_hours, share_tok),
                )

            db = get_db()
            for idx, st in enumerate(stops, start=1):
                did = int(st.get("id") or 0)
                if did:
                    db.execute(
                        """INSERT INTO trip_destinations (trip_id, destination_id, day_number, visit_order, notes)
                           VALUES (?, ?, ?, ?, ?)""",
                        (trip_id, did, int(st.get("day") or 1), idx, str(st.get("notes") or "")),
                    )
            db.commit()
            flash("Your Sahyadri trip itinerary has been saved!", "success")
            return redirect(url_for("public.trip_planner", id=trip_id))
        elif action == "delete_trip":
            tid = request.form.get("trip_id", type=int)
            if tid:
                execute_db("DELETE FROM trip_destinations WHERE trip_id = ?", (tid,))
                execute_db("DELETE FROM trips WHERE id = ? AND user_id = ?", (tid, session["user_id"]))
                flash("Trip deleted.", "info")
                return redirect(url_for("public.trip_planner"))

    trip_id = request.args.get("id", type=int)
    share_token = (request.args.get("share") or "").strip()
    user_trips = []
    active_trip = None

    if share_token:
        active_trip = query_one(
            "SELECT t.*, u.name AS creator_name FROM trips t JOIN users u ON t.user_id = u.id WHERE t.share_token = ?",
            (share_token,),
        )
    elif is_logged_in():
        user_trips = query_all("SELECT * FROM trips WHERE user_id = ? ORDER BY created_at DESC", (session["user_id"],))
        if trip_id:
            active_trip = query_one("SELECT * FROM trips WHERE id = ? AND user_id = ?", (trip_id, session["user_id"]))

    if active_trip:
        active_trip["stops"] = query_all(
            """
            SELECT td.*, d.name, d.latitude, d.longitude, d.difficulty_level, d.trek_duration_hours,
                   c.name_en AS category_name, dist.name_en AS district_name
            FROM trip_destinations td
            JOIN destinations d ON td.destination_id = d.id
            JOIN destination_categories c ON d.category_id = c.id
            JOIN districts dist ON d.district_id = dist.id
            WHERE td.trip_id = ?
            ORDER BY td.day_number ASC, td.visit_order ASC
            """,
            (active_trip["id"],),
        )

    return render_template(
        "trip_planner.html",
        all_destinations=all_destinations,
        user_trips=user_trips,
        active_trip=active_trip,
        share_token=share_token,
    )


# ---- My Travel Journey Dashboard ----

@public_bp.route("/my-journey", methods=["GET", "POST"])
@public_bp.route("/my-journey.php", methods=["GET", "POST"])
@login_required
def my_journey():
    uid = session["user_id"]
    if request.method == "POST":
        action = request.form.get("action")
        if not verify_csrf_token(request.form.get("csrf_token")):
            flash("Invalid security token.", "danger")
        elif action == "upload_travel_photo":
            dest_id = request.form.get("destination_id", type=int)
            visited_id = request.form.get("visited_id", type=int)
            caption = (request.form.get("caption") or "").strip()
            photo = request.files.get("photo")
            if dest_id and photo and photo.filename:
                up = save_uploaded_image(photo, "uploads")
                if up["success"]:
                    execute_db(
                        "INSERT INTO travel_photos (user_id, destination_id, visited_id, image_path, caption) VALUES (?, ?, ?, ?, ?)",
                        (uid, dest_id, visited_id, up["path"], caption),
                    )
                    flash("Travel photo uploaded to your memories!", "success")
                    return redirect(url_for("public.my_journey", tab="photos"))
                flash(up["error"], "danger")
            else:
                flash("Please choose a destination and valid image file.", "warning")
        elif action == "edit_visited_entry":
            vid = request.form.get("visited_id", type=int)
            if vid:
                execute_db(
                    "UPDATE visited_places SET visit_date=?, rating=?, experience_notes=?, companion_type=? WHERE id=? AND user_id=?",
                    (
                        request.form.get("visit_date") or datetime.now().strftime("%Y-%m-%d"),
                        request.form.get("rating", default=5, type=int),
                        (request.form.get("experience_notes") or "").strip(),
                        (request.form.get("companion_type") or "Solo").strip(),
                        vid,
                        uid,
                    ),
                )
                flash("Travel memory updated!", "success")
                return redirect(url_for("public.my_journey", tab="visited"))
        elif action == "delete_visited_entry":
            vid = request.form.get("visited_id", type=int)
            if vid:
                execute_db("DELETE FROM visited_places WHERE id=? AND user_id=?", (vid, uid))
                flash("Visited record removed.", "info")
                return redirect(url_for("public.my_journey", tab="visited"))
        elif action == "remove_wishlist":
            wid = request.form.get("wishlist_id", type=int)
            if wid:
                execute_db("DELETE FROM wishlists WHERE id=? AND user_id=?", (wid, uid))
                flash("Removed from wishlist.", "info")
                return redirect(url_for("public.my_journey", tab="wishlist"))

    visited_list = query_all(
        """
        SELECT vp.*, d.name, d.name_mr, d.slug, d.primary_image, d.is_shivaji_fort,
               d.district_id, dist.name_en AS district_name, c.name_en AS category_name
        FROM visited_places vp
        JOIN destinations d ON vp.destination_id = d.id
        JOIN districts dist ON d.district_id = dist.id
        JOIN destination_categories c ON d.category_id = c.id
        WHERE vp.user_id = ?
        ORDER BY vp.visit_date DESC, vp.id DESC
        """,
        (uid,),
    )
    wishlist_list = query_all(
        """
        SELECT w.id AS wishlist_id, w.created_at AS saved_at, d.*, dist.name_en AS district_name, c.name_en AS category_name
        FROM wishlists w
        JOIN destinations d ON w.destination_id = d.id
        JOIN districts dist ON d.district_id = dist.id
        JOIN destination_categories c ON d.category_id = c.id
        WHERE w.user_id = ?
        ORDER BY w.created_at DESC
        """,
        (uid,),
    )
    photos_list = query_all(
        """
        SELECT tp.*, d.name AS dest_name, d.slug AS dest_slug
        FROM travel_photos tp
        JOIN destinations d ON tp.destination_id = d.id
        WHERE tp.user_id = ?
        ORDER BY tp.created_at DESC
        """,
        (uid,),
    )
    achievements = query_all(
        """
        SELECT a.*, ua.awarded_at AS unlocked_at
        FROM achievements a
        LEFT JOIN user_achievements ua ON a.id = ua.achievement_id AND ua.user_id = ?
        ORDER BY a.id ASC
        """,
        (uid,),
    )
    all_destinations = query_all("SELECT id, name FROM destinations ORDER BY is_shivaji_fort DESC, name ASC")

    forts_conquered = sum(1 for v in visited_list if v.get("is_shivaji_fort"))
    districts_visited = len({v["district_id"] for v in visited_list})
    active_tab = request.args.get("tab") or "visited"

    return render_template(
        "my_journey.html",
        visited_list=visited_list,
        wishlist_list=wishlist_list,
        photos_list=photos_list,
        achievements=achievements,
        all_destinations=all_destinations,
        forts_conquered=forts_conquered,
        districts_visited=districts_visited,
        active_tab=active_tab,
    )


# ---- Printable Travel Summary Certificate ----

@public_bp.route("/travel-summary")
@public_bp.route("/travel-summary.php")
@login_required
def travel_summary():
    uid = session["user_id"]
    visited = query_all(
        """
        SELECT vp.*, d.name, d.name_mr, d.altitude_meters, d.is_shivaji_fort, dist.name_en AS district_name
        FROM visited_places vp
        JOIN destinations d ON vp.destination_id = d.id
        JOIN districts dist ON d.district_id = dist.id
        WHERE vp.user_id = ?
        ORDER BY vp.visit_date ASC
        """,
        (uid,),
    )
    achievements = query_all(
        """
        SELECT a.*, ua.awarded_at AS unlocked_at FROM user_achievements ua
        JOIN achievements a ON ua.achievement_id = a.id
        WHERE ua.user_id = ?
        """,
        (uid,),
    )
    forts_count = sum(1 for v in visited if v.get("is_shivaji_fort"))
    districts_count = len({v["district_name"] for v in visited})
    return render_template(
        "travel_summary.html",
        visited=visited,
        achievements=achievements,
        forts_count=forts_count,
        districts_count=districts_count,
    )


# ---- Travel Community Feed & Post Details ----

@public_bp.route("/community", methods=["GET", "POST"])
@public_bp.route("/community.php", methods=["GET", "POST"])
def community():
    if request.method == "POST" and request.form.get("action") == "create_post":
        if not is_logged_in():
            flash("Please sign in to publish a travel story.", "warning")
            return redirect(url_for("public.login", redirect=url_for("public.community")))
        if not verify_csrf_token(request.form.get("csrf_token")):
            flash("Invalid security token.", "danger")
        else:
            title = (request.form.get("title") or "").strip()
            dest_id = request.form.get("destination_id", type=int) or None
            diff = (request.form.get("trek_difficulty") or "Moderate").strip()
            tips = (request.form.get("travel_tips") or "").strip()
            content = (request.form.get("content") or "").strip()
            img_path = None
            photo = request.files.get("post_photo")
            if photo and photo.filename:
                up = save_uploaded_image(photo, "uploads")
                if up["success"]:
                    img_path = up["path"]
            if title and content:
                execute_db(
                    """INSERT INTO community_posts
                       (user_id, destination_id, title, content, image_url, trek_difficulty, travel_tips, status)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 'published')""",
                    (session["user_id"], dest_id, title, content, img_path, diff, tips),
                )
                flash("Your story has been shared with the Sahyadri community!", "success")
                return redirect(url_for("public.community"))
            flash("Please enter both a title and story content.", "warning")

    dest_filter = request.args.get("dest", type=int)
    diff_filter = (request.args.get("diff") or "").strip()
    sort = (request.args.get("sort") or "latest").strip()

    all_destinations = query_all("SELECT id, name, name_mr FROM destinations ORDER BY is_shivaji_fort DESC, name ASC")
    where = ["cp.status = 'published'"]
    params = []
    if dest_filter:
        where.append("cp.destination_id = ?")
        params.append(dest_filter)
    if diff_filter:
        where.append("cp.trek_difficulty = ?")
        params.append(diff_filter)
    order_sql = "cp.likes_count DESC, cp.created_at DESC" if sort == "top" else "cp.created_at DESC"

    posts = query_all(
        f"""
        SELECT cp.*, u.name AS author_name, u.avatar AS author_avatar, u.role AS author_role,
               d.name AS destination_name, d.slug AS destination_slug, d.is_shivaji_fort
        FROM community_posts cp
        JOIN users u ON cp.user_id = u.id
        LEFT JOIN destinations d ON cp.destination_id = d.id
        WHERE {' AND '.join(where)}
        ORDER BY {order_sql}
        LIMIT 30
        """,
        tuple(params),
    )

    liked_ids = set()
    following_ids = set()
    if is_logged_in():
        uid = session["user_id"]
        liked_ids = {r["post_id"] for r in query_all("SELECT post_id FROM community_likes WHERE user_id = ?", (uid,))}
        following_ids = {r["following_id"] for r in query_all("SELECT following_id FROM user_follows WHERE follower_id = ?", (uid,))}

    top_explorers = query_all(
        """
        SELECT u.id, u.name, u.avatar, COUNT(cp.id) AS post_count, COALESCE(SUM(cp.likes_count), 0) AS total_likes
        FROM users u
        JOIN community_posts cp ON u.id = cp.user_id
        WHERE cp.status = 'published'
        GROUP BY u.id
        ORDER BY total_likes DESC, post_count DESC
        LIMIT 5
        """
    )

    return render_template(
        "community.html",
        posts=posts,
        all_destinations=all_destinations,
        top_explorers=top_explorers,
        liked_ids=liked_ids,
        following_ids=following_ids,
        dest_filter=dest_filter,
        diff_filter=diff_filter,
        sort=sort,
    )


@public_bp.route("/community-post")
@public_bp.route("/community-post.php")
def community_post():
    post_id = request.args.get("id", type=int)
    if not post_id:
        return redirect(url_for("public.community"))
    post = query_one(
        """
        SELECT cp.*, u.name AS author_name, u.avatar AS author_avatar, u.home_district,
               d.name AS destination_name, d.slug AS destination_slug
        FROM community_posts cp
        JOIN users u ON cp.user_id = u.id
        LEFT JOIN destinations d ON cp.destination_id = d.id
        WHERE cp.id = ?
        """,
        (post_id,),
    )
    if not post:
        flash("Community story not found.", "warning")
        return redirect(url_for("public.community"))
    comments = query_all(
        """
        SELECT cc.*, u.name AS user_name, u.avatar AS user_avatar
        FROM community_comments cc
        JOIN users u ON cc.user_id = u.id
        WHERE cc.post_id = ?
        ORDER BY cc.created_at ASC
        """,
        (post_id,),
    )
    is_liked = False
    if is_logged_in():
        is_liked = bool(query_one("SELECT id FROM community_likes WHERE post_id=? AND user_id=?", (post_id, session["user_id"])))
    return render_template("community_post.html", post=post, comments=comments, is_liked=is_liked)


# ---- Budget Calculator ----

@public_bp.route("/budget-calculator")
@public_bp.route("/budget-calculator.php")
def budget_calculator():
    destinations = query_all(
        """
        SELECT id, name, name_mr, entry_fees, distance_from_pune_km, distance_from_mumbai_km,
               is_timing_verified, difficulty_level
        FROM destinations
        ORDER BY is_shivaji_fort DESC, name ASC
        """
    )
    return render_template("budget_calculator.html", destinations=destinations)


# ---- Destination Comparison ----

@public_bp.route("/compare")
@public_bp.route("/compare.php")
def compare():
    all_destinations = query_all("SELECT id, name, name_mr, slug FROM destinations ORDER BY is_shivaji_fort DESC, name ASC")
    raw_ids = request.args.get("ids") or ""
    selected_ids = []
    for part in raw_ids.split(","):
        if part.strip().isdigit():
            selected_ids.append(int(part.strip()))
    if not selected_ids:
        defaults = query_all("SELECT id FROM destinations WHERE is_unesco_site = 1 LIMIT 3")
        selected_ids = [d["id"] for d in defaults]
    selected_ids = selected_ids[:4]

    compared = []
    if selected_ids:
        placeholders = ", ".join(["?"] * len(selected_ids))
        compared = query_all(
            f"""
            SELECT d.*, c.name_en AS category_name, dist.name_en AS district_name
            FROM destinations d
            JOIN destination_categories c ON d.category_id = c.id
            JOIN districts dist ON d.district_id = dist.id
            WHERE d.id IN ({placeholders})
            """,
            tuple(selected_ids),
        )
    return render_template("compare.html", all_destinations=all_destinations, compared=compared, selected_ids=selected_ids)


# ---- Trekking Safety Guide ----

@public_bp.route("/trekking-guide")
@public_bp.route("/trekking-guide.php")
def trekking_guide():
    return render_template("trekking_guide.html")


# ---- QR On-Site Heritage Guide ----

@public_bp.route("/qr-guide")
@public_bp.route("/qr-guide.php")
def qr_guide():
    slug = (request.args.get("slug") or "").strip()
    dest_id = request.args.get("id", type=int)
    if not slug and not dest_id:
        return redirect(url_for("public.explore"))
    cond, param = ("d.slug = ?", slug) if slug else ("d.id = ?", dest_id)
    dest = query_one(
        f"""
        SELECT d.*, c.slug AS category_slug, c.name_en AS category_name, c.name_mr AS category_name_mr,
               dist.name_en AS district_name, dist.name_mr AS district_name_mr
        FROM destinations d
        JOIN destination_categories c ON d.category_id = c.id
        JOIN districts dist ON d.district_id = dist.id
        WHERE {cond}
        """,
        (param,),
    )
    if not dest:
        flash("Destination not found.", "danger")
        return redirect(url_for("public.explore"))

    weather = get_destination_weather(dest.get("latitude") or 0, dest.get("longitude") or 0)
    audio_en = dest.get("audio_summary_en") or strip_tags(dest.get("overview") or dest.get("short_description"))
    audio_mr = dest.get("audio_summary_mr") or strip_tags(dest.get("short_description_mr") or dest.get("short_description"))
    audio_hi = dest.get("audio_summary_hi") or strip_tags(dest.get("short_description"))
    return render_template(
        "qr_guide.html",
        dest=dest,
        weather=weather,
        audio_en=audio_en,
        audio_mr=audio_mr,
        audio_hi=audio_hi,
    )


# ---- Auth: Login, Register, Logout, Profile ----

@public_bp.route("/login", methods=["GET", "POST"])
@public_bp.route("/login.php", methods=["GET", "POST"])
def login():
    if is_logged_in():
        return redirect(url_for("public.index"))
    redirect_to = request.args.get("redirect") or request.form.get("redirect") or url_for("public.my_journey")
    email = ""
    if request.method == "POST":
        if not verify_csrf_token(request.form.get("csrf_token")):
            flash("Security validation failed. Please refresh and try again.", "danger")
        else:
            email = (request.form.get("email") or "").strip().lower()
            password = request.form.get("password") or ""
            if not email or not password:
                flash("Please enter both email and password.", "danger")
            else:
                user = query_one("SELECT * FROM users WHERE LOWER(email) = ? LIMIT 1", (email,))
                if user and verify_password(password, user["password_hash"]):
                    login_user(user)
                    flash(f"Welcome back, {user['name']}!", "success")
                    target = redirect_to if redirect_to and not redirect_to.startswith("http") else url_for("public.my_journey")
                    return redirect(target)
                flash("Invalid email or password. Please try again.", "danger")
    return render_template("login.html", email=email, redirect_to=redirect_to)


@public_bp.route("/register", methods=["GET", "POST"])
@public_bp.route("/register.php", methods=["GET", "POST"])
def register():
    if is_logged_in():
        return redirect(url_for("public.my_journey"))
    districts = query_all("SELECT name_en FROM districts ORDER BY name_en ASC")
    if request.method == "POST":
        if not verify_csrf_token(request.form.get("csrf_token")):
            flash("Security validation failed.", "danger")
        else:
            name = (request.form.get("name") or "").strip()
            email = (request.form.get("email") or "").strip().lower()
            password = request.form.get("password") or ""
            confirm = request.form.get("confirm_password") or ""
            home_district = (request.form.get("home_district") or "").strip()
            if not name or not email or not password:
                flash("All required fields must be filled.", "danger")
            elif len(password) < 6:
                flash("Password must be at least 6 characters.", "danger")
            elif password != confirm:
                flash("Passwords do not match.", "danger")
            elif query_one("SELECT id FROM users WHERE LOWER(email) = ?", (email,)):
                flash("An account with this email already exists.", "warning")
            else:
                pw_hash = hash_password(password)
                uid = execute_db(
                    "INSERT INTO users (name, email, password_hash, role, home_district) VALUES (?, ?, ?, 'user', ?)",
                    (name, email, pw_hash, home_district),
                )
                user = query_one("SELECT * FROM users WHERE id = ?", (uid,))
                login_user(user)
                flash(f"Welcome to Fort Explorer, {name}!", "success")
                return redirect(url_for("public.my_journey"))
    return render_template("register.html", districts=districts)


@public_bp.route("/logout")
@public_bp.route("/logout.php")
def logout():
    logout_user()
    flash("You have been signed out safely.", "info")
    return redirect(url_for("public.index"))


@public_bp.route("/profile", methods=["GET", "POST"])
@public_bp.route("/profile.php", methods=["GET", "POST"])
@login_required
def profile():
    uid = session["user_id"]
    districts = query_all("SELECT name_en FROM districts ORDER BY name_en ASC")
    if request.method == "POST":
        if not verify_csrf_token(request.form.get("csrf_token")):
            flash("Invalid security token.", "danger")
        elif request.form.get("action") == "change_password":
            cur_pw = request.form.get("current_password") or ""
            new_pw = request.form.get("new_password") or ""
            user_row = query_one("SELECT password_hash FROM users WHERE id = ?", (uid,))
            if not user_row or not verify_password(cur_pw, user_row["password_hash"]):
                flash("Current password is incorrect.", "danger")
            elif len(new_pw) < 6:
                flash("New password must be at least 6 characters.", "danger")
            else:
                execute_db("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(new_pw), uid))
                flash("Password updated successfully!", "success")
        else:
            name = (request.form.get("name") or "").strip()
            bio = (request.form.get("bio") or "").strip()
            phone = (request.form.get("phone") or "").strip()
            home_district = (request.form.get("home_district") or "").strip()
            if name:
                execute_db(
                    "UPDATE users SET name=?, bio=?, phone=?, home_district=? WHERE id=?",
                    (name, bio, phone, home_district, uid),
                )
                flash("Profile updated successfully!", "success")
                return redirect(url_for("public.profile"))
    stats = {
        "visited": query_one("SELECT COUNT(*) AS c FROM visited_places WHERE user_id = ?", (uid,))["c"],
        "wishlist": query_one("SELECT COUNT(*) AS c FROM wishlists WHERE user_id = ?", (uid,))["c"],
        "reviews": query_one("SELECT COUNT(*) AS c FROM reviews WHERE user_id = ?", (uid,))["c"],
        "badges": query_one("SELECT COUNT(*) AS c FROM user_achievements WHERE user_id = ?", (uid,))["c"],
    }
    return render_template("profile.html", districts=districts, stats=stats)
