"""FORT EXPLORER - Admin Panel Blueprint (Dashboard, Analytics, Fort CRUD, CSV Import/Export, Moderation)."""

import csv
import io
import math
from datetime import datetime
from flask import (
    Blueprint,
    Response,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from fortexplorer.auth import admin_required
from fortexplorer.db import execute_db, get_db, query_all, query_one
from fortexplorer.helpers import save_uploaded_image, slugify, strip_tags, verify_csrf_token

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("/")
@admin_bp.route("/index")
@admin_bp.route("/index.php")
@admin_required
def index():
    stats = {
        "destinations": query_one("SELECT COUNT(*) AS c FROM destinations")["c"],
        "users": query_one("SELECT COUNT(*) AS c FROM users")["c"],
        "reviews": query_one("SELECT COUNT(*) AS c FROM reviews")["c"],
        "visited": query_one("SELECT COUNT(*) AS c FROM visited_places")["c"],
        "forts": query_one("SELECT COUNT(*) AS c FROM forts")["c"],
        "unesco": query_one("SELECT COUNT(*) AS c FROM forts WHERE is_unesco_site = 1")["c"],
        "districts_with_forts": query_one("SELECT COUNT(DISTINCT district_id) AS c FROM forts")["c"],
    }
    recent_reviews = query_all(
        """
        SELECT r.*, d.name AS destination_name, u.name AS user_name
        FROM reviews r
        JOIN destinations d ON r.destination_id = d.id
        JOIN users u ON r.user_id = u.id
        ORDER BY r.created_at DESC
        LIMIT 5
        """
    )
    recent_users = query_all(
        "SELECT id, name, email, role, home_district, created_at FROM users ORDER BY created_at DESC LIMIT 5"
    )
    return render_template("admin/index.html", stats=stats, recent_reviews=recent_reviews, recent_users=recent_users)


@admin_bp.route("/analytics")
@admin_bp.route("/analytics.php")
@admin_required
def analytics():
    totals = {
        "destinations": query_one("SELECT COUNT(*) AS c FROM destinations")["c"],
        "forts": query_one("SELECT COUNT(*) AS c FROM forts")["c"],
        "users": query_one("SELECT COUNT(*) AS c FROM users")["c"],
        "reviews": query_one("SELECT COUNT(*) AS c FROM reviews")["c"],
        "visited": query_one("SELECT COUNT(*) AS c FROM visited_places")["c"],
        "wishlists": query_one("SELECT COUNT(*) AS c FROM wishlists")["c"],
        "community_posts": query_one("SELECT COUNT(*) AS c FROM community_posts")["c"],
        "ai_chats": query_one("SELECT COUNT(*) AS c FROM ai_chat_logs")["c"],
    }
    by_category = query_all(
        """
        SELECT fc.traditional_name AS label, COUNT(f.id) AS count
        FROM fort_categories fc
        LEFT JOIN forts f ON f.category_id = fc.id
        GROUP BY fc.id
        ORDER BY count DESC
        """
    )
    top_districts = query_all(
        """
        SELECT d.name_en AS label, COUNT(f.id) AS count
        FROM districts d
        LEFT JOIN forts f ON f.district_id = d.id
        GROUP BY d.id
        ORDER BY count DESC
        LIMIT 10
        """
    )
    top_visited = query_all(
        """
        SELECT d.name AS label, COUNT(vp.id) AS count
        FROM destinations d
        JOIN visited_places vp ON d.id = vp.destination_id
        GROUP BY d.id
        ORDER BY count DESC
        LIMIT 8
        """
    )
    top_wishlisted = query_all(
        """
        SELECT d.name AS label, COUNT(w.id) AS count
        FROM destinations d
        JOIN wishlists w ON d.id = w.destination_id
        GROUP BY d.id
        ORDER BY count DESC
        LIMIT 8
        """
    )
    rating_breakdown = query_all(
        "SELECT rating, COUNT(*) AS count FROM reviews WHERE status = 'approved' GROUP BY rating ORDER BY rating DESC"
    )
    ai_langs = query_all(
        "SELECT COALESCE(detected_lang, 'en') AS label, COUNT(*) AS count FROM ai_chat_logs GROUP BY detected_lang ORDER BY count DESC"
    )
    return render_template(
        "admin/analytics.html",
        totals=totals,
        by_category=by_category,
        top_districts=top_districts,
        top_visited=top_visited,
        top_wishlisted=top_wishlisted,
        rating_breakdown=rating_breakdown,
        ai_langs=ai_langs,
    )


# ---- Forts Management ----

@admin_bp.route("/forts")
@admin_bp.route("/forts.php")
@admin_required
def forts():
    # Quick toggles
    toggle_verify = request.args.get("toggle_verify", type=int)
    if toggle_verify:
        row = query_one("SELECT verification_status, destination_id FROM forts WHERE id = ?", (toggle_verify,))
        if row:
            new_st = "pending_verification" if row["verification_status"] == "verified" else "verified"
            execute_db("UPDATE forts SET verification_status = ? WHERE id = ?", (new_st, toggle_verify))
            if row.get("destination_id"):
                execute_db("UPDATE destinations SET verification_status = ? WHERE id = ?", (new_st, row["destination_id"]))
            flash(f"Verification status updated to {new_st.replace('_', ' ').title()}.", "success")
        return redirect(url_for("admin.forts"))

    toggle_unesco = request.args.get("toggle_unesco", type=int)
    if toggle_unesco:
        row = query_one("SELECT is_unesco_site, destination_id FROM forts WHERE id = ?", (toggle_unesco,))
        if row:
            new_val = 0 if row["is_unesco_site"] else 1
            execute_db("UPDATE forts SET is_unesco_site = ? WHERE id = ?", (new_val, toggle_unesco))
            if row.get("destination_id"):
                execute_db("UPDATE destinations SET is_unesco_site = ? WHERE id = ?", (new_val, row["destination_id"]))
            flash("UNESCO status updated.", "success")
        return redirect(url_for("admin.forts"))

    search = (request.args.get("q") or "").strip()
    filter_district = request.args.get("district_id", type=int)
    filter_category = request.args.get("category_id", type=int)
    filter_status = (request.args.get("status") or "").strip()
    filter_unesco = request.args.get("unesco") == "1"
    filter_shivaji = request.args.get("shivaji") == "1"
    page = max(1, request.args.get("page", default=1, type=int))
    per_page = 30

    where = ["1=1"]
    params = []
    if search:
        where.append("(f.name LIKE ? OR f.name_mr LIKE ? OR f.taluka LIKE ? OR f.alternate_names LIKE ?)")
        like = f"%{search}%"
        params.extend([like] * 4)
    if filter_district:
        where.append("f.district_id = ?")
        params.append(filter_district)
    if filter_category:
        where.append("f.category_id = ?")
        params.append(filter_category)
    if filter_status in ("verified", "pending_verification", "needs_correction", "unverified"):
        where.append("f.verification_status = ?")
        params.append(filter_status)
    if filter_unesco:
        where.append("f.is_unesco_site = 1")
    if filter_shivaji:
        where.append("f.is_shivaji_fort = 1")

    where_sql = " AND ".join(where)
    total_filtered = query_one(f"SELECT COUNT(*) AS c FROM forts f WHERE {where_sql}", tuple(params))["c"]
    total_pages = max(1, math.ceil(total_filtered / per_page))
    page = min(page, total_pages)
    offset = (page - 1) * per_page

    fort_rows = query_all(
        f"""
        SELECT f.*, dist.name_en AS district_name, dist.name_mr AS district_name_mr,
               fc.name_en AS category_name, fc.traditional_name, fc.badge_color, fc.badge_icon
        FROM forts f
        JOIN districts dist ON f.district_id = dist.id
        LEFT JOIN fort_categories fc ON f.category_id = fc.id
        WHERE {where_sql}
        ORDER BY f.is_unesco_site DESC, f.id ASC
        LIMIT ? OFFSET ?
        """,
        tuple(params) + (per_page, offset),
    )

    stats = {
        "total": query_one("SELECT COUNT(*) AS c FROM forts")["c"],
        "verified": query_one("SELECT COUNT(*) AS c FROM forts WHERE verification_status = 'verified'")["c"],
        "unesco": query_one("SELECT COUNT(*) AS c FROM forts WHERE is_unesco_site = 1")["c"],
        "districts_count": query_one("SELECT COUNT(DISTINCT district_id) AS c FROM forts")["c"],
    }
    districts = query_all("SELECT id, name_en, name_mr FROM districts ORDER BY name_en ASC")
    categories = query_all("SELECT id, code, name_en, traditional_name FROM fort_categories ORDER BY id ASC")

    return render_template(
        "admin/forts.html",
        forts=fort_rows,
        stats=stats,
        districts=districts,
        categories=categories,
        total_filtered=total_filtered,
        total_pages=total_pages,
        page=page,
        search=search,
        filter_district=filter_district,
        filter_category=filter_category,
        filter_status=filter_status,
        filter_unesco=filter_unesco,
        filter_shivaji=filter_shivaji,
    )


@admin_bp.route("/fort-form", methods=["GET", "POST"])
@admin_bp.route("/fort-form.php", methods=["GET", "POST"])
@admin_required
def fort_form():
    fort_id = request.args.get("id", type=int)
    fort = query_one("SELECT * FROM forts WHERE id = ?", (fort_id,)) if fort_id else None
    if fort_id and not fort:
        flash("Fort record not found.", "danger")
        return redirect(url_for("admin.forts"))

    categories = query_all("SELECT * FROM fort_categories ORDER BY id ASC")
    districts = query_all("SELECT * FROM districts ORDER BY name_en ASC")

    if request.method == "POST":
        if not verify_csrf_token(request.form.get("csrf_token")):
            flash("Invalid security token.", "danger")
        else:
            f = request.form
            name = (f.get("name") or "").strip()
            name_mr = (f.get("name_mr") or name).strip()
            slug = (f.get("slug") or "").strip() or slugify(name)
            district_id = int(f.get("district_id") or 1)
            category_id = int(f.get("category_id") or 1)
            lat = float(f["latitude"]) if f.get("latitude") else None
            lng = float(f["longitude"]) if f.get("longitude") else None
            alt = int(float(f["altitude_meters"])) if f.get("altitude_meters") else None
            duration = float(f["trek_duration_hours"]) if f.get("trek_duration_hours") else 2.5
            is_shivaji = 1 if f.get("is_shivaji_fort") else 0
            is_unesco = 1 if f.get("is_unesco_site") else 0
            bg_en = f.get("historical_background") or ""
            bg_mr = f.get("historical_background_mr") or ""
            sh_en = f.get("shivaji_connection") or ""
            sh_mr = f.get("shivaji_connection_mr") or ""

            primary_image = fort["primary_image"] if fort and fort.get("primary_image") else "/assets/images/default-fort.svg"
            if (f.get("primary_image_url") or "").strip():
                primary_image = f["primary_image_url"].strip()
            up_file = request.files.get("primary_image_file")
            if up_file and up_file.filename:
                up = save_uploaded_image(up_file, "uploads")
                if up["success"]:
                    primary_image = up["path"]

            values = (
                name, name_mr, (f.get("alternate_names") or "").strip(), slug,
                district_id, (f.get("taluka") or "").strip(), (f.get("village") or "").strip(),
                lat, lng, alt, category_id, (f.get("sub_category") or "").strip(),
                (f.get("historical_period") or "").strip(), (f.get("dynasties_rulers") or "").strip(),
                bg_en, bg_mr, is_shivaji, sh_en, sh_mr, is_unesco, f.get("unesco_inscription_details") or "",
                (f.get("architecture_type") or "").strip(), f.get("architecture_notes") or "",
                f.get("key_structures") or "", f.get("water_sources") or "",
                (f.get("trekking_difficulty") or "Moderate").strip(), duration,
                (f.get("best_season") or "October to February").strip(),
                f.get("how_to_reach") or "", (f.get("nearest_railway") or "").strip(),
                (f.get("nearest_airport") or "").strip(), (f.get("visitor_facilities") or "").strip(),
                f.get("safety_guidelines") or "", primary_image,
                (f.get("verification_status") or "verified").strip(),
                (f.get("verified_by") or "Heritage Research Archive").strip(),
                (f.get("reference_sources") or "").strip(),
            )

            db = get_db()
            if fort_id:
                db.execute(
                    """UPDATE forts SET
                       name=?, name_mr=?, alternate_names=?, slug=?,
                       district_id=?, taluka=?, village=?,
                       latitude=?, longitude=?, altitude_meters=?, category_id=?, sub_category=?,
                       historical_period=?, dynasties_rulers=?,
                       historical_background=?, historical_background_mr=?,
                       is_shivaji_fort=?, shivaji_connection=?, shivaji_connection_mr=?,
                       is_unesco_site=?, unesco_inscription_details=?,
                       architecture_type=?, architecture_notes=?, key_structures=?, water_sources=?,
                       trekking_difficulty=?, trek_duration_hours=?, best_season=?,
                       how_to_reach=?, nearest_railway=?, nearest_airport=?,
                       visitor_facilities=?, safety_guidelines=?, primary_image=?,
                       verification_status=?, verified_by=?, reference_sources=?,
                       updated_at=CURRENT_TIMESTAMP
                       WHERE id=?""",
                    values + (fort_id,),
                )
                if fort.get("destination_id"):
                    db.execute(
                        """UPDATE destinations SET
                           district_id=?, name=?, name_mr=?, slug=?,
                           short_description=?, short_description_mr=?, overview=?,
                           historical_significance=?, historical_significance_mr=?,
                           shivaji_connection=?, shivaji_connection_mr=?,
                           architecture_notes=?, major_attractions=?,
                           latitude=?, longitude=?, altitude_meters=?, best_season=?,
                           how_to_reach_road=?, how_to_reach_rail=?, facilities=?, safety_tips=?,
                           difficulty_level=?, trek_duration_hours=?, primary_image=?,
                           is_shivaji_fort=?, is_unesco_site=?, taluka=?, village=?,
                           alternate_names=?, historical_period=?, dynasties_rulers=?,
                           fort_category_id=?, verification_status=?, reference_sources=?
                           WHERE id=?""",
                        (
                            district_id, name, name_mr, slug,
                            strip_tags(bg_en)[:240], strip_tags(bg_mr)[:240], bg_en,
                            bg_en, bg_mr, sh_en, sh_mr,
                            f.get("architecture_notes") or "", f.get("key_structures") or "",
                            lat, lng, alt, (f.get("best_season") or "October to February").strip(),
                            f.get("how_to_reach") or "", (f.get("nearest_railway") or "").strip(),
                            (f.get("visitor_facilities") or "").strip(), f.get("safety_guidelines") or "",
                            (f.get("trekking_difficulty") or "Moderate").strip(), duration, primary_image,
                            is_shivaji, is_unesco, (f.get("taluka") or "").strip(), (f.get("village") or "").strip(),
                            (f.get("alternate_names") or "").strip(), (f.get("historical_period") or "").strip(),
                            (f.get("dynasties_rulers") or "").strip(), category_id,
                            (f.get("verification_status") or "verified").strip(),
                            (f.get("reference_sources") or "").strip(), fort["destination_id"],
                        ),
                    )
                flash(f"Fort '{name}' updated successfully.", "success")
            else:
                cur = db.execute(
                    """INSERT INTO forts (
                       name, name_mr, alternate_names, slug, district_id, taluka, village,
                       latitude, longitude, altitude_meters, category_id, sub_category,
                       historical_period, dynasties_rulers, historical_background, historical_background_mr,
                       is_shivaji_fort, shivaji_connection, shivaji_connection_mr,
                       is_unesco_site, unesco_inscription_details, architecture_type, architecture_notes,
                       key_structures, water_sources, trekking_difficulty, trek_duration_hours, best_season,
                       how_to_reach, nearest_railway, nearest_airport, visitor_facilities, safety_guidelines,
                       primary_image, verification_status, verified_by, reference_sources
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    values,
                )
                fort_id = cur.lastrowid
                cur_d = db.execute(
                    """INSERT INTO destinations (
                       category_id, district_id, name, name_mr, slug,
                       short_description, short_description_mr, overview,
                       historical_significance, historical_significance_mr,
                       shivaji_connection, shivaji_connection_mr, architecture_notes, major_attractions,
                       latitude, longitude, altitude_meters, best_season,
                       how_to_reach_road, how_to_reach_rail, facilities, safety_tips,
                       difficulty_level, trek_duration_hours, primary_image, is_featured,
                       is_shivaji_fort, is_unesco_site, taluka, village, alternate_names,
                       historical_period, dynasties_rulers, fort_category_id, verification_status, reference_sources
                    ) VALUES (1,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        district_id, name, name_mr, slug,
                        strip_tags(bg_en)[:240], strip_tags(bg_mr)[:240], bg_en,
                        bg_en, bg_mr, sh_en, sh_mr, f.get("architecture_notes") or "", f.get("key_structures") or "",
                        lat, lng, alt, (f.get("best_season") or "October to February").strip(),
                        f.get("how_to_reach") or "", (f.get("nearest_railway") or "").strip(),
                        (f.get("visitor_facilities") or "").strip(), f.get("safety_guidelines") or "",
                        (f.get("trekking_difficulty") or "Moderate").strip(), duration, primary_image,
                        is_shivaji, is_unesco, (f.get("taluka") or "").strip(), (f.get("village") or "").strip(),
                        (f.get("alternate_names") or "").strip(), (f.get("historical_period") or "").strip(),
                        (f.get("dynasties_rulers") or "").strip(), category_id,
                        (f.get("verification_status") or "verified").strip(),
                        (f.get("reference_sources") or "").strip(),
                    ),
                )
                db.execute("UPDATE forts SET destination_id = ? WHERE id = ?", (cur_d.lastrowid, fort_id))
                flash(f"Fort '{name}' created and synchronized.", "success")

            ref_title = (f.get("ref_title") or "").strip()
            if ref_title:
                db.execute(
                    """INSERT INTO fort_references
                       (fort_id, source_title, source_type, author_or_body, volume_or_page, source_url, verification_date)
                       VALUES (?, ?, ?, ?, ?, ?, DATE('now'))""",
                    (
                        fort_id, ref_title, f.get("ref_type") or "state_gazetteer",
                        (f.get("ref_author") or "").strip(), (f.get("ref_volume") or "").strip(),
                        (f.get("ref_url") or "").strip(),
                    ),
                )
            db.commit()
            return redirect(url_for("admin.forts"))

    references = query_all("SELECT * FROM fort_references WHERE fort_id = ? ORDER BY id ASC", (fort_id,)) if fort_id else []
    return render_template("admin/fort_form.html", fort=fort, categories=categories, districts=districts, references=references)


@admin_bp.route("/fort-delete", methods=["POST"])
@admin_bp.route("/fort-delete.php", methods=["POST"])
@admin_required
def fort_delete():
    if not verify_csrf_token(request.form.get("csrf_token")):
        flash("Invalid security token.", "danger")
        return redirect(url_for("admin.forts"))
    fid = request.form.get("id", type=int)
    if fid:
        row = query_one("SELECT name, destination_id FROM forts WHERE id = ?", (fid,))
        if row:
            execute_db("DELETE FROM forts WHERE id = ?", (fid,))
            if row.get("destination_id"):
                execute_db("DELETE FROM destinations WHERE id = ?", (row["destination_id"],))
            flash(f"Fort '{row['name']}' deleted.", "success")
    return redirect(url_for("admin.forts"))


# ---- CSV Import / Export (UTF-8 BOM for Marathi Excel support) ----

@admin_bp.route("/fort-import-export", methods=["GET", "POST"])
@admin_bp.route("/fort-import-export.php", methods=["GET", "POST"])
@admin_required
def fort_import_export():
    action = request.args.get("action")
    if action == "export":
        rows = query_all(
            """
            SELECT f.*, dist.name_en AS district_name, dist.name_mr AS district_name_mr,
                   fc.code AS cat_code, fc.traditional_name AS cat_trad
            FROM forts f
            JOIN districts dist ON f.district_id = dist.id
            LEFT JOIN fort_categories fc ON f.category_id = fc.id
            ORDER BY f.id ASC
            """
        )
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "ID", "Fort Name (EN)", "Fort Name (MR)", "Alternate Names", "Slug",
            "District (EN)", "District (MR)", "Taluka", "Village",
            "Latitude", "Longitude", "Altitude (m)", "Classification Code", "Traditional Name",
            "Historical Period", "Dynasties Rulers", "Shivaji Fort (1/0)", "UNESCO Site (1/0)",
            "UNESCO Details", "Trekking Difficulty", "Trek Duration (Hours)", "Best Season",
            "Verification Status", "Primary Image URL", "Historical Background (EN)",
            "Historical Background (MR)", "Shivaji Connection (EN)", "Shivaji Connection (MR)",
            "Key Structures", "Water Sources", "How to Reach", "Nearest Railway",
            "Nearest Airport", "Visitor Facilities", "Safety Guidelines", "Reference Sources",
        ])
        for r in rows:
            writer.writerow([
                r.get("id"), r.get("name"), r.get("name_mr"), r.get("alternate_names") or "", r.get("slug"),
                r.get("district_name"), r.get("district_name_mr"), r.get("taluka") or "", r.get("village") or "",
                r.get("latitude") or "", r.get("longitude") or "", r.get("altitude_meters") or "",
                r.get("cat_code") or "", r.get("cat_trad") or "", r.get("historical_period") or "",
                r.get("dynasties_rulers") or "", r.get("is_shivaji_fort") or 0, r.get("is_unesco_site") or 0,
                r.get("unesco_inscription_details") or "", r.get("trekking_difficulty") or "Moderate",
                r.get("trek_duration_hours") or "", r.get("best_season") or "", r.get("verification_status") or "verified",
                r.get("primary_image") or "", r.get("historical_background") or "",
                r.get("historical_background_mr") or "", r.get("shivaji_connection") or "",
                r.get("shivaji_connection_mr") or "", r.get("key_structures") or "",
                r.get("water_sources") or "", r.get("how_to_reach") or "", r.get("nearest_railway") or "",
                r.get("nearest_airport") or "", r.get("visitor_facilities") or "",
                r.get("safety_guidelines") or "", r.get("reference_sources") or "",
            ])
        csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
        fname = f"maharashtra_forts_directory_{datetime.now().strftime('%Y-%m-%d')}.csv"
        return Response(
            csv_bytes,
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )

    if action == "sample_template":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "Fort Name (EN)", "Fort Name (MR)", "Alternate Names", "District (EN)", "Taluka",
            "Village", "Latitude", "Longitude", "Altitude (m)", "Classification Code",
            "Historical Period", "Dynasties Rulers", "Shivaji Fort (1/0)", "UNESCO Site (1/0)",
            "Trekking Difficulty", "Trek Duration (Hours)", "Best Season",
            "Historical Background (EN)", "Historical Background (MR)", "Shivaji Connection (EN)",
            "Key Structures", "Water Sources", "How to Reach", "Nearest Railway",
            "Nearest Airport", "Primary Image URL", "Reference Sources",
        ])
        writer.writerow([
            "Sample Hill Fort", "नमुना गिरिदुर्ग", "Sample Durg", "Pune", "Haveli",
            "Ghera Fort", "18.3664", "73.7558", "1312", "hill_fort",
            "13th - 17th Century", "Maratha Empire", "1", "0",
            "Moderate", "2.5", "October to February",
            "Historical hill fortress in the Western Ghats.",
            "सह्याद्रीच्या डोंगररांगेत वसलेला ऐतिहासिक गिरिदुर्ग.",
            "Strategically significant during Swarajya campaigns.",
            "Maha Darwaja, Bastions", "Rock-cut water cisterns", "Road from Pune",
            "Pune Junction (30 km)", "Pune Airport (40 km)", "/assets/images/default-fort.svg",
            "Maharashtra State Gazetteers",
        ])
        csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
        return Response(
            csv_bytes,
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="fort_import_sample_template.csv"'},
        )

    import_result = None
    if request.method == "POST" and request.form.get("do_import"):
        if not verify_csrf_token(request.form.get("csrf_token")):
            flash("Invalid security token.", "danger")
        else:
            csv_file = request.files.get("csv_file")
            if not csv_file or not csv_file.filename:
                flash("Please choose a valid CSV file.", "danger")
            else:
                text = csv_file.read().decode("utf-8-sig", errors="replace")
                reader = csv.DictReader(io.StringIO(text))
                dist_lookup = {}
                for d in query_all("SELECT id, name_en, name_mr FROM districts"):
                    dist_lookup[d["name_en"].lower()] = d["id"]
                    dist_lookup[d["name_mr"].lower()] = d["id"]
                cat_lookup = {}
                for c in query_all("SELECT id, code, traditional_name, name_en FROM fort_categories"):
                    cat_lookup[c["code"].lower()] = c["id"]
                    cat_lookup[c["traditional_name"].lower()] = c["id"]
                    cat_lookup[c["name_en"].lower()] = c["id"]

                stats = {"processed": 0, "inserted": 0, "updated": 0, "errors": []}
                db = get_db()
                for idx, row in enumerate(reader, start=2):
                    stats["processed"] += 1
                    name = (row.get("Fort Name (EN)") or row.get("name") or "").strip()
                    if not name:
                        stats["errors"].append(f"Row #{idx}: Missing fort name.")
                        continue
                    name_mr = (row.get("Fort Name (MR)") or name).strip()
                    slug = (row.get("Slug") or "").strip() or slugify(name)
                    dist_id = dist_lookup.get((row.get("District (EN)") or "").strip().lower(), 1)
                    cat_id = cat_lookup.get((row.get("Classification Code") or "").strip().lower(), 1)
                    lat = float(row["Latitude"]) if (row.get("Latitude") or "").strip() else None
                    lng = float(row["Longitude"]) if (row.get("Longitude") or "").strip() else None
                    alt = int(float(row["Altitude (m)"])) if (row.get("Altitude (m)") or "").strip() else None
                    is_shivaji = 1 if str(row.get("Shivaji Fort (1/0)") or "0").strip() == "1" else 0
                    is_unesco = 1 if str(row.get("UNESCO Site (1/0)") or "0").strip() == "1" else 0
                    bg_en = row.get("Historical Background (EN)") or ""
                    bg_mr = row.get("Historical Background (MR)") or bg_en
                    existing = query_one("SELECT id FROM forts WHERE slug = ? OR name = ?", (slug, name))
                    try:
                        if existing:
                            db.execute(
                                """UPDATE forts SET name=?, name_mr=?, district_id=?, category_id=?,
                                   latitude=?, longitude=?, altitude_meters=?, is_shivaji_fort=?, is_unesco_site=?,
                                   historical_background=?, historical_background_mr=?, updated_at=CURRENT_TIMESTAMP
                                   WHERE id=?""",
                                (name, name_mr, dist_id, cat_id, lat, lng, alt, is_shivaji, is_unesco, bg_en, bg_mr, existing["id"]),
                            )
                            stats["updated"] += 1
                        else:
                            cur = db.execute(
                                """INSERT INTO forts (name, name_mr, alternate_names, slug, district_id, taluka, village,
                                   latitude, longitude, altitude_meters, category_id, historical_period, dynasties_rulers,
                                   is_shivaji_fort, is_unesco_site, trekking_difficulty, best_season,
                                   historical_background, historical_background_mr, shivaji_connection,
                                   key_structures, water_sources, how_to_reach, nearest_railway, nearest_airport,
                                   primary_image, verification_status, reference_sources)
                                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'verified',?)""",
                                (
                                    name, name_mr, row.get("Alternate Names") or "", slug, dist_id,
                                    row.get("Taluka") or "", row.get("Village") or "", lat, lng, alt, cat_id,
                                    row.get("Historical Period") or "", row.get("Dynasties Rulers") or "",
                                    is_shivaji, is_unesco, row.get("Trekking Difficulty") or "Moderate",
                                    row.get("Best Season") or "October to February", bg_en, bg_mr,
                                    row.get("Shivaji Connection (EN)") or "", row.get("Key Structures") or "",
                                    row.get("Water Sources") or "", row.get("How to Reach") or "",
                                    row.get("Nearest Railway") or "", row.get("Nearest Airport") or "",
                                    row.get("Primary Image URL") or "/assets/images/default-fort.svg",
                                    row.get("Reference Sources") or "",
                                ),
                            )
                            cur_d = db.execute(
                                """INSERT INTO destinations (category_id, district_id, name, name_mr, slug,
                                   short_description, short_description_mr, overview, latitude, longitude,
                                   altitude_meters, primary_image, is_shivaji_fort, is_unesco_site,
                                   fort_category_id, verification_status)
                                   VALUES (1,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'verified')""",
                                (
                                    dist_id, name, name_mr, slug, strip_tags(bg_en)[:240], strip_tags(bg_mr)[:240],
                                    bg_en, lat, lng, alt, row.get("Primary Image URL") or "/assets/images/default-fort.svg",
                                    is_shivaji, is_unesco, cat_id,
                                ),
                            )
                            db.execute("UPDATE forts SET destination_id=? WHERE id=?", (cur_d.lastrowid, cur.lastrowid))
                            stats["inserted"] += 1
                    except Exception as ex:
                        stats["errors"].append(f"Row #{idx} ('{name}'): {ex}")
                db.commit()
                import_result = stats

    total_forts = query_one("SELECT COUNT(*) AS c FROM forts")["c"]
    return render_template("admin/fort_import_export.html", total_forts=total_forts, import_result=import_result)


# ---- Destinations CRUD ----

@admin_bp.route("/destinations")
@admin_bp.route("/destinations.php")
@admin_required
def destinations():
    toggle_featured = request.args.get("toggle_featured", type=int)
    if toggle_featured:
        row = query_one("SELECT is_featured FROM destinations WHERE id = ?", (toggle_featured,))
        if row:
            execute_db("UPDATE destinations SET is_featured = ? WHERE id = ?", (0 if row["is_featured"] else 1, toggle_featured))
            flash("Featured status updated.", "success")
        return redirect(url_for("admin.destinations"))

    search = (request.args.get("q") or "").strip()
    page = max(1, request.args.get("page", default=1, type=int))
    per_page = 30
    where = "1=1"
    params = []
    if search:
        where = "(d.name LIKE ? OR d.name_mr LIKE ? OR dist.name_en LIKE ?)"
        like = f"%{search}%"
        params = [like, like, like]
    total = query_one(f"SELECT COUNT(*) AS c FROM destinations d JOIN districts dist ON d.district_id = dist.id WHERE {where}", tuple(params))["c"]
    total_pages = max(1, math.ceil(total / per_page))
    rows = query_all(
        f"""
        SELECT d.*, c.name_en AS category_name, dist.name_en AS district_name
        FROM destinations d
        JOIN destination_categories c ON d.category_id = c.id
        JOIN districts dist ON d.district_id = dist.id
        WHERE {where}
        ORDER BY d.is_featured DESC, d.id DESC
        LIMIT ? OFFSET ?
        """,
        tuple(params) + (per_page, (page - 1) * per_page),
    )
    return render_template("admin/destinations.html", destinations=rows, search=search, page=page, total_pages=total_pages, total=total)


@admin_bp.route("/destination-delete", methods=["POST"])
@admin_bp.route("/destination-delete.php", methods=["POST"])
@admin_required
def destination_delete():
    if verify_csrf_token(request.form.get("csrf_token")):
        did = request.form.get("id", type=int)
        if did:
            execute_db("DELETE FROM destinations WHERE id = ?", (did,))
            flash("Destination deleted.", "success")
    return redirect(url_for("admin.destinations"))


@admin_bp.route("/destination-form", methods=["GET", "POST"])
@admin_bp.route("/destination-form.php", methods=["GET", "POST"])
@admin_required
def destination_form():
    did = request.args.get("id", type=int)
    dest = query_one("SELECT * FROM destinations WHERE id = ?", (did,)) if did else None
    categories = query_all("SELECT * FROM destination_categories ORDER BY name_en ASC")
    districts = query_all("SELECT * FROM districts ORDER BY name_en ASC")
    if request.method == "POST" and verify_csrf_token(request.form.get("csrf_token")):
        f = request.form
        name = (f.get("name") or "").strip()
        name_mr = (f.get("name_mr") or name).strip()
        slug = (f.get("slug") or "").strip() or slugify(name)
        img = (f.get("primary_image_url") or "").strip() or (dest["primary_image"] if dest else "/assets/images/default-fort.svg")
        up_file = request.files.get("primary_image_file")
        if up_file and up_file.filename:
            up = save_uploaded_image(up_file, "uploads")
            if up["success"]:
                img = up["path"]
        vals = (
            int(f.get("category_id") or 1), int(f.get("district_id") or 1), name, name_mr, slug,
            f.get("short_description") or "", f.get("short_description_mr") or "", f.get("overview") or "",
            f.get("historical_significance") or "", f.get("shivaji_connection") or "",
            float(f["latitude"]) if f.get("latitude") else None,
            float(f["longitude"]) if f.get("longitude") else None,
            int(float(f["altitude_meters"])) if f.get("altitude_meters") else None,
            f.get("best_season") or "October to February",
            f.get("opening_hours") or "Open 24 hours",
            f.get("entry_fees") or "Free entry",
            f.get("difficulty_level") or "Moderate",
            img,
            1 if f.get("is_featured") else 0,
            1 if f.get("is_shivaji_fort") else 0,
        )
        if did:
            execute_db(
                """UPDATE destinations SET category_id=?, district_id=?, name=?, name_mr=?, slug=?,
                   short_description=?, short_description_mr=?, overview=?, historical_significance=?,
                   shivaji_connection=?, latitude=?, longitude=?, altitude_meters=?, best_season=?,
                   opening_hours=?, entry_fees=?, difficulty_level=?, primary_image=?, is_featured=?,
                   is_shivaji_fort=? WHERE id=?""",
                vals + (did,),
            )
            flash("Destination updated.", "success")
        else:
            execute_db(
                """INSERT INTO destinations (category_id, district_id, name, name_mr, slug,
                   short_description, short_description_mr, overview, historical_significance,
                   shivaji_connection, latitude, longitude, altitude_meters, best_season,
                   opening_hours, entry_fees, difficulty_level, primary_image, is_featured, is_shivaji_fort)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                vals,
            )
            flash("Destination added.", "success")
        return redirect(url_for("admin.destinations"))
    return render_template("admin/destination_form.html", dest=dest, categories=categories, districts=districts)


# ---- Categories, Districts, Timeline, Community, Reviews, Users ----

@admin_bp.route("/categories", methods=["GET", "POST"])
@admin_bp.route("/categories.php", methods=["GET", "POST"])
@admin_required
def categories():
    if request.method == "POST" and verify_csrf_token(request.form.get("csrf_token")):
        name_en = (request.form.get("name_en") or "").strip()
        name_mr = (request.form.get("name_mr") or name_en).strip()
        slug = slugify(name_en)
        icon = (request.form.get("icon_class") or "fa-map-pin").strip()
        if name_en:
            execute_db(
                "INSERT INTO destination_categories (slug, name_en, name_mr, icon_class) VALUES (?, ?, ?, ?)",
                (slug, name_en, name_mr, icon),
            )
            flash("Category added.", "success")
        return redirect(url_for("admin.categories"))
    cats = query_all(
        """SELECT c.*, COUNT(d.id) AS dest_count FROM destination_categories c
           LEFT JOIN destinations d ON d.category_id = c.id GROUP BY c.id ORDER BY c.id ASC"""
    )
    return render_template("admin/categories.html", categories=cats)


@admin_bp.route("/districts")
@admin_bp.route("/districts.php")
@admin_required
def districts():
    rows = query_all(
        """SELECT dist.*, COUNT(f.id) AS fort_count,
                  (SELECT COUNT(*) FROM destinations d WHERE d.district_id = dist.id) AS dest_count
           FROM districts dist
           LEFT JOIN forts f ON f.district_id = dist.id
           GROUP BY dist.id
           ORDER BY dist.division ASC, dist.name_en ASC"""
    )
    return render_template("admin/districts.html", districts=rows)


@admin_bp.route("/historical-events", methods=["GET", "POST"])
@admin_bp.route("/historical-events.php", methods=["GET", "POST"])
@admin_required
def historical_events():
    if request.method == "POST" and verify_csrf_token(request.form.get("csrf_token")):
        action = request.form.get("action")
        if action == "delete":
            execute_db("DELETE FROM historical_events WHERE id = ?", (request.form.get("id", type=int),))
            flash("Event deleted.", "info")
        else:
            execute_db(
                """INSERT INTO historical_events (event_year, date_formatted, title_en, title_mr,
                   description_en, description_mr, importance_level, icon_name)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    request.form.get("event_year", type=int) or 1674,
                    (request.form.get("date_formatted") or "").strip(),
                    (request.form.get("title_en") or "").strip(),
                    (request.form.get("title_mr") or "").strip(),
                    (request.form.get("description_en") or "").strip(),
                    (request.form.get("description_mr") or "").strip(),
                    (request.form.get("importance_level") or "Strategic").strip(),
                    (request.form.get("icon_name") or "fa-landmark").strip(),
                ),
            )
            flash("Timeline event added.", "success")
        return redirect(url_for("admin.historical_events"))
    events = query_all("SELECT * FROM historical_events ORDER BY event_year ASC, id ASC")
    return render_template("admin/historical_events.html", events=events)


@admin_bp.route("/community", methods=["GET", "POST"])
@admin_bp.route("/community.php", methods=["GET", "POST"])
@admin_required
def community():
    if request.method == "POST" and verify_csrf_token(request.form.get("csrf_token")):
        pid = request.form.get("post_id", type=int)
        action = request.form.get("action")
        if pid and action == "delete":
            execute_db("DELETE FROM community_posts WHERE id = ?", (pid,))
            flash("Community post deleted.", "info")
        elif pid and action in ("published", "hidden"):
            execute_db("UPDATE community_posts SET status = ? WHERE id = ?", (action, pid))
            flash(f"Post status set to {action}.", "success")
        return redirect(url_for("admin.community"))
    posts = query_all(
        """SELECT cp.*, u.name AS author_name, d.name AS dest_name
           FROM community_posts cp
           JOIN users u ON cp.user_id = u.id
           LEFT JOIN destinations d ON cp.destination_id = d.id
           ORDER BY cp.created_at DESC"""
    )
    return render_template("admin/community.html", posts=posts)


@admin_bp.route("/reviews", methods=["GET", "POST"])
@admin_bp.route("/reviews.php", methods=["GET", "POST"])
@admin_required
def reviews():
    if request.method == "POST" and verify_csrf_token(request.form.get("csrf_token")):
        rid = request.form.get("review_id", type=int)
        action = request.form.get("action")
        if rid and action == "delete":
            execute_db("DELETE FROM reviews WHERE id = ?", (rid,))
            flash("Review deleted.", "info")
        elif rid and action in ("approved", "pending", "rejected"):
            execute_db("UPDATE reviews SET status = ? WHERE id = ?", (action, rid))
            flash(f"Review marked as {action}.", "success")
        return redirect(url_for("admin.reviews"))
    rows = query_all(
        """SELECT r.*, d.name AS destination_name, u.name AS user_name
           FROM reviews r
           JOIN destinations d ON r.destination_id = d.id
           JOIN users u ON r.user_id = u.id
           ORDER BY r.created_at DESC"""
    )
    return render_template("admin/reviews.html", reviews=rows)


@admin_bp.route("/users", methods=["GET", "POST"])
@admin_bp.route("/users.php", methods=["GET", "POST"])
@admin_required
def users():
    if request.method == "POST" and verify_csrf_token(request.form.get("csrf_token")):
        uid = request.form.get("user_id", type=int)
        new_role = request.form.get("role")
        if uid and new_role in ("user", "admin"):
            execute_db("UPDATE users SET role = ? WHERE id = ?", (new_role, uid))
            flash("User role updated.", "success")
        return redirect(url_for("admin.users"))
    rows = query_all(
        """SELECT u.id, u.name, u.email, u.role, u.home_district, u.created_at,
                  (SELECT COUNT(*) FROM visited_places vp WHERE vp.user_id = u.id) AS visited_count,
                  (SELECT COUNT(*) FROM reviews r WHERE r.user_id = u.id) AS review_count
           FROM users u ORDER BY u.created_at DESC"""
    )
    return render_template("admin/users.html", users=rows)
