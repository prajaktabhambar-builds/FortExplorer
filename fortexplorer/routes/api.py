"""FORT EXPLORER - JSON API Blueprint (all 7 endpoints ported from PHP)."""

import re
import requests
from datetime import datetime
from flask import Blueprint, current_app, jsonify, request, session
from fortexplorer.auth import is_logged_in
from fortexplorer.db import execute_db, get_db, query_all, query_one

api_bp = Blueprint("api", __name__, url_prefix="/api")


def _get_json_or_form():
    if request.is_json:
        return request.get_json(silent=True) or {}
    return request.form.to_dict()


@api_bp.route("/ai-chat", methods=["POST"])
@api_bp.route("/ai-chat.php", methods=["POST"])
def ai_chat():
    data = _get_json_or_form()
    user_query = str(data.get("message", "")).strip()
    lang = str(data.get("lang", "en")).strip() or "en"
    session_id = str(data.get("session_id") or session.get("_id") or "anon_sess")
    user_id = session.get("user_id")

    if not user_query:
        return jsonify({
            "status": "error",
            "reply": "Please ask a question about Maharashtra forts or destinations.",
        })

    # Auto-detect Devanagari script for Marathi vs Hindi
    if re.search(r"[\u0900-\u097F]", user_query) and lang == "en":
        if re.search(r"(आहे|सांगा|किल्ला|कधी|कसा|गडावर|महाराज|स्वराज्य)", user_query):
            lang = "mr"
        else:
            lang = "hi"

    tokens = re.split(r"[\s,.\?!;:]+", user_query.lower())
    clean_tokens = [t for t in tokens if len(t) >= 3]

    reply = ""
    related_destination = None
    suggestions: list[str] = []

    # 1. Search AI Knowledge Snippets
    if clean_tokens:
        clauses = []
        params = []
        for tok in clean_tokens[:8]:
            clauses.append("(keywords LIKE ? OR question_pattern LIKE ?)")
            params.extend([f"%{tok}%", f"%{tok}%"])
        snippet = query_one(
            f"SELECT * FROM ai_knowledge_snippets WHERE {' OR '.join(clauses)} LIMIT 1",
            tuple(params),
        )
        if snippet:
            if lang == "mr" and snippet.get("answer_mr"):
                reply = snippet["answer_mr"]
            elif lang == "hi" and snippet.get("answer_hi"):
                reply = snippet["answer_hi"]
            else:
                reply = snippet.get("answer_en") or ""
            if snippet.get("related_destination_id"):
                related_destination = query_one(
                    "SELECT id, name, name_mr, slug FROM destinations WHERE id = ?",
                    (snippet["related_destination_id"],),
                )

    # 2. Search Destinations / Forts table
    if not reply and clean_tokens:
        dest_match = None
        for tok in clean_tokens[:8]:
            like = f"%{tok}%"
            dest_match = query_one(
                """
                SELECT id, name, name_mr, slug, short_description, short_description_mr,
                       historical_significance, historical_significance_mr,
                       shivaji_connection, shivaji_connection_mr,
                       opening_hours, entry_fees, best_season, difficulty_level,
                       altitude_meters, trek_duration_hours, distance_from_pune_km
                FROM destinations
                WHERE LOWER(name) LIKE ? OR name_mr LIKE ? OR LOWER(slug) LIKE ?
                LIMIT 1
                """,
                (like, like, like),
            )
            if dest_match:
                break

        if dest_match:
            related_destination = {
                "id": dest_match["id"],
                "name": dest_match["name"],
                "name_mr": dest_match["name_mr"],
                "slug": dest_match["slug"],
            }
            q_low = user_query.lower()
            is_timing = any(w in q_low for w in ("time", "timing", "hour", "open", "close", "fee", "ticket", "वेळ", "फी", "समय"))
            is_season = any(w in q_low for w in ("season", "best time", "when", "weather", "monsoon", "ऋतू", "कधी", "मौसम"))
            is_history = any(w in q_low for w in ("history", "shivaji", "battle", "built", "इतिहास", "महाराज"))

            if lang == "mr":
                d_name = dest_match["name_mr"] or dest_match["name"]
                if is_history and dest_match.get("shivaji_connection_mr"):
                    reply = f"**{d_name} - ऐतिहासिक महत्त्व**:\n{dest_match['shivaji_connection_mr']}"
                else:
                    reply = (
                        f"**{d_name}**:\n{dest_match['short_description_mr'] or dest_match['short_description']}\n\n"
                        f"• **उत्तम ऋतू**: {dest_match['best_season'] or 'ऑक्टोबर ते फेब्रुवारी'}\n"
                        f"• **काठिण्य पातळी**: {dest_match['difficulty_level'] or 'Moderate'}\n"
                        f"• **उंची**: {dest_match['altitude_meters']} मीटर" if dest_match.get("altitude_meters") else ""
                    )
            else:
                d_name = dest_match["name"]
                if is_timing:
                    reply = (
                        f"**{d_name} - Timings & Entry Permits**:\n"
                        f"• **Hours**: {dest_match.get('opening_hours') or 'Open 24 hours / Daylight trekking recommended'}\n"
                        f"• **Entry Fees**: {dest_match.get('entry_fees') or 'Free entry'}\n"
                        f"• **Trek Duration**: Approx. {dest_match.get('trek_duration_hours') or '2.5'} hours."
                    )
                elif is_season:
                    reply = (
                        f"**{d_name} - Best Season & Trek Overview**:\n"
                        f"• **Best Season**: {dest_match.get('best_season') or 'October to February'}\n"
                        f"• **Difficulty Level**: {dest_match.get('difficulty_level') or 'Moderate'}\n"
                        f"• **Altitude**: {str(dest_match['altitude_meters']) + ' meters' if dest_match.get('altitude_meters') else 'Hill Top'}."
                    )
                elif is_history and dest_match.get("shivaji_connection"):
                    reply = f"**Chhatrapati Shivaji Maharaj & {d_name}**:\n{dest_match['shivaji_connection']}"
                else:
                    dist_info = f"{dest_match['distance_from_pune_km']} km from Pune" if dest_match.get("distance_from_pune_km") else "Accessible via highway"
                    reply = (
                        f"**{d_name} Overview**:\n{dest_match.get('short_description') or ''}\n\n"
                        f"• **Best Season**: {dest_match.get('best_season') or 'October to February'}\n"
                        f"• **Difficulty**: {dest_match.get('difficulty_level') or 'Moderate'}\n"
                        f"• **Distance**: Approx. {dist_info}."
                    )

    # 3. Optional Gemini API fallback
    gemini_key = current_app.config.get("GEMINI_API_KEY", "")
    if not reply and gemini_key:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={gemini_key}"
            prompt = (
                "You are the FortExplorer Heritage AI Assistant for Maharashtra Tourism. "
                "Answer factually, respectfully, and without inventing facts. "
                f"Reply in language: {lang}. User question: {user_query}"
            )
            resp = requests.post(
                url,
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=6,
            )
            if resp.status_code == 200:
                cands = resp.json().get("candidates") or []
                if cands:
                    text = cands[0].get("content", {}).get("parts", [{}])[0].get("text")
                    if text:
                        reply = text.strip()
        except Exception:
            pass

    # 4. Default guided response
    if not reply:
        if lang == "mr":
            reply = "मी महाराष्ट्राचे किल्ले, छत्रपती शिवाजी महाराजांचा इतिहास, प्रवास वेळा आणि पर्यटन माहितीबद्दल मार्गदर्शन करू शकतो. आपण किल्ले रायगड, शिवनेरी, सिंहगड, प्रतापगड किंवा इतर कोणत्याही ठिकाणाबद्दल विचारू शकता!"
            suggestions = ["किल्ले रायगडाचा इतिहास", "शिवनेरीची वेळ", "सिंहगड सर्वोत्तम ऋतू", "प्रतापगडाचे महत्त्व"]
        elif lang == "hi":
            reply = "मैं महाराष्ट्र के किलों, छत्रपति शिवाजी महाराज के इतिहास, यात्रा समय और मौसम के बारे में जानकारी दे सकता हूँ। आप रायगढ़, शिवनेरी, सिंहगढ़ या प्रतापगढ़ के बारे में पूछ सकते हैं!"
            suggestions = ["रायगढ़ किला इतिहास", "शिवनेरी कब जाएं", "सिंहगढ़ का महत्व", "प्रतापगढ़ कैसे पहुंचें"]
        else:
            reply = "I can assist you with the history of Maharashtra forts, Chhatrapati Shivaji Maharaj's legacy, opening hours, best visiting seasons, trek difficulty, and route planning. Try asking about a specific fort like Raigad, Shivneri, Sinhagad, or Pratapgad!"
            suggestions = ["History of Raigad Fort", "Best time to visit Sinhagad", "Shivneri Fort Birthplace", "How to reach Pratapgad"]
    else:
        if lang == "mr":
            suggestions = ["इतर किल्ले दाखवा", "नकाशावर पहा", "सहल नियोजन कसे करावे?"]
        elif lang == "hi":
            suggestions = ["अन्य किले देखें", "मानचित्र पर स्थान", "टूर प्लान कैसे बनाएं?"]
        else:
            suggestions = ["Explore other forts", "View on interactive map", "How to plan a trip?"]

    # 5. Log chat interaction
    try:
        execute_db(
            "INSERT INTO ai_chat_logs (user_id, session_id, user_query, bot_reply, detected_lang) VALUES (?, ?, ?, ?, ?)",
            (user_id, session_id, user_query, reply, lang),
        )
    except Exception:
        pass

    return jsonify({
        "status": "success",
        "reply": reply,
        "language": lang,
        "related_destination": related_destination,
        "suggestions": suggestions,
        "timestamp": datetime.now().strftime("%H:%M"),
    })


@api_bp.route("/get-destinations", methods=["GET"])
@api_bp.route("/get-destinations.php", methods=["GET"])
def get_destinations():
    category_slug = request.args.get("category")
    district_id = request.args.get("district", type=int)
    only_forts = request.args.get("forts") == "1"

    sql = """
        SELECT d.id, d.name, d.name_mr, d.slug, d.short_description, d.short_description_mr,
               d.latitude, d.longitude, d.altitude_meters, d.difficulty_level, d.primary_image,
               d.is_shivaji_fort, d.is_featured, d.is_unesco_site,
               c.slug AS category_slug, c.name_en AS category_name, c.name_mr AS category_name_mr,
               dist.name_en AS district_name, dist.name_mr AS district_name_mr
        FROM destinations d
        JOIN destination_categories c ON d.category_id = c.id
        JOIN districts dist ON d.district_id = dist.id
        WHERE 1=1
    """
    params = []
    if only_forts:
        sql += " AND d.is_shivaji_fort = 1"
    if category_slug and category_slug != "all":
        sql += " AND c.slug = ?"
        params.append(category_slug)
    if district_id:
        sql += " AND d.district_id = ?"
        params.append(district_id)
    sql += " ORDER BY d.is_featured DESC, d.name ASC"
    return jsonify(query_all(sql, tuple(params)))


@api_bp.route("/search-autocomplete", methods=["GET"])
@api_bp.route("/search-autocomplete.php", methods=["GET"])
def search_autocomplete():
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return jsonify({"results": []})
    like = f"%{q}%"
    items = query_all(
        """
        SELECT d.id, d.name, d.name_mr, d.slug, d.primary_image, d.is_shivaji_fort, d.difficulty_level,
               c.name_en AS category_name, dist.name_en AS district_name
        FROM destinations d
        JOIN destination_categories c ON d.category_id = c.id
        JOIN districts dist ON d.district_id = dist.id
        WHERE d.name LIKE ? OR d.name_mr LIKE ? OR dist.name_en LIKE ? OR c.name_en LIKE ?
        ORDER BY d.is_shivaji_fort DESC, d.name ASC
        LIMIT 6
        """,
        (like, like, like, like),
    )
    results = [
        {
            "id": int(it["id"]),
            "title": it["name"],
            "title_mr": it["name_mr"],
            "slug": it["slug"],
            "url": f"/destination?slug={it['slug']}",
            "image": it["primary_image"],
            "subtitle": f"{it['district_name']} • {it['category_name']}",
            "is_fort": bool(it["is_shivaji_fort"]),
            "difficulty": it["difficulty_level"],
        }
        for it in items
    ]
    return jsonify({"results": results})


@api_bp.route("/toggle-wishlist", methods=["POST"])
@api_bp.route("/toggle-wishlist.php", methods=["POST"])
def toggle_wishlist():
    if not is_logged_in():
        return jsonify({"status": "unauthorized", "message": "Please sign in to save destinations to your wishlist."})
    data = _get_json_or_form()
    try:
        dest_id = int(data.get("destination_id", 0))
    except (TypeError, ValueError):
        dest_id = 0
    if not dest_id:
        return jsonify({"status": "error", "message": "Invalid destination ID."})

    user_id = session["user_id"]
    existing = query_one(
        "SELECT id FROM wishlists WHERE user_id = ? AND destination_id = ?",
        (user_id, dest_id),
    )
    if existing:
        execute_db("DELETE FROM wishlists WHERE id = ?", (existing["id"],))
        return jsonify({"status": "success", "action": "removed", "message": "Removed from your Wishlist."})
    execute_db("INSERT INTO wishlists (user_id, destination_id) VALUES (?, ?)", (user_id, dest_id))
    return jsonify({"status": "success", "action": "added", "message": "Successfully saved to your Wishlist!"})


@api_bp.route("/mark-visited", methods=["POST"])
@api_bp.route("/mark-visited.php", methods=["POST"])
def mark_visited():
    if not is_logged_in():
        return jsonify({"status": "unauthorized", "message": "Please sign in to record your visited destinations."})
    data = _get_json_or_form()
    try:
        dest_id = int(data.get("destination_id", 0))
    except (TypeError, ValueError):
        dest_id = 0
    if not dest_id:
        return jsonify({"status": "error", "message": "Invalid destination ID."})

    visit_date = str(data.get("visit_date") or datetime.now().strftime("%Y-%m-%d")).strip()
    try:
        rating = max(1, min(5, int(data.get("rating", 5))))
    except (TypeError, ValueError):
        rating = 5
    notes = str(data.get("experience_notes") or "").strip()
    companion = str(data.get("companion_type") or "Solo").strip()
    experience = str(data.get("trek_experience") or "Pleasant").strip()
    user_id = session["user_id"]

    existing = query_one(
        "SELECT id FROM visited_places WHERE user_id = ? AND destination_id = ?",
        (user_id, dest_id),
    )
    if existing:
        execute_db(
            """UPDATE visited_places
               SET visit_date = ?, rating = ?, experience_notes = ?, companion_type = ?, trek_experience = ?
               WHERE id = ?""",
            (visit_date, rating, notes, companion, experience, existing["id"]),
        )
        action = "updated"
    else:
        execute_db(
            """INSERT INTO visited_places
               (user_id, destination_id, visit_date, rating, experience_notes, companion_type, trek_experience)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (user_id, dest_id, visit_date, rating, notes, companion, experience),
        )
        action = "created"

    # Auto-award achievements
    total_visits = query_one("SELECT COUNT(*) AS c FROM visited_places WHERE user_id = ?", (user_id,))["c"]
    total_forts = query_one(
        """SELECT COUNT(*) AS c FROM visited_places vp
           JOIN destinations d ON vp.destination_id = d.id
           WHERE vp.user_id = ? AND d.is_shivaji_fort = 1""",
        (user_id,),
    )["c"]
    total_districts = query_one(
        """SELECT COUNT(DISTINCT d.district_id) AS c FROM visited_places vp
           JOIN destinations d ON vp.destination_id = d.id
           WHERE vp.user_id = ?""",
        (user_id,),
    )["c"]

    criteria = [
        (1, total_visits >= 1),
        (2, total_forts >= 3),
        (3, total_forts >= 5),
        (4, total_forts >= 10),
        (5, total_forts >= 20),
        (6, total_visits >= 5),
        (7, total_districts >= 3),
    ]
    new_badges = []
    db = get_db()
    for ach_id, earned in criteria:
        if not earned:
            continue
        has_it = query_one(
            "SELECT id FROM user_achievements WHERE user_id = ? AND achievement_id = ?",
            (user_id, ach_id),
        )
        if not has_it:
            db.execute(
                "INSERT OR IGNORE INTO user_achievements (user_id, achievement_id) VALUES (?, ?)",
                (user_id, ach_id),
            )
            info = query_one("SELECT title_en FROM achievements WHERE id = ?", (ach_id,))
            if info:
                new_badges.append(info["title_en"])
    db.commit()

    msg = "Updated your visited journey record!" if action == "updated" else "Congratulations! Added to your Visited Journey records."
    if new_badges:
        msg += f" You unlocked new badge(s): {', '.join(new_badges)}!"

    return jsonify({"status": "success", "action": action, "new_badges": new_badges, "message": msg})


@api_bp.route("/review-helpful", methods=["POST"])
@api_bp.route("/review-helpful.php", methods=["POST"])
def review_helpful():
    if not is_logged_in():
        return jsonify({"status": "unauthorized", "message": "Please sign in to vote or report reviews."})
    data = _get_json_or_form()
    action = str(data.get("action") or "vote_helpful").strip()
    try:
        review_id = int(data.get("review_id", 0))
    except (TypeError, ValueError):
        review_id = 0
    if not review_id:
        return jsonify({"status": "error", "message": "Invalid review ID."})

    user_id = session["user_id"]
    if action == "vote_helpful":
        existing = query_one(
            "SELECT id FROM review_helpful_votes WHERE review_id = ? AND user_id = ?",
            (review_id, user_id),
        )
        if existing:
            execute_db("DELETE FROM review_helpful_votes WHERE id = ?", (existing["id"],))
            execute_db("UPDATE reviews SET helpful_votes = MAX(0, COALESCE(helpful_votes, 0) - 1) WHERE id = ?", (review_id,))
            cnt = query_one("SELECT helpful_votes FROM reviews WHERE id = ?", (review_id,))
            return jsonify({"status": "success", "voted": False, "count": int(cnt["helpful_votes"] or 0) if cnt else 0, "message": "Vote removed."})
        execute_db("INSERT INTO review_helpful_votes (review_id, user_id) VALUES (?, ?)", (review_id, user_id))
        execute_db("UPDATE reviews SET helpful_votes = COALESCE(helpful_votes, 0) + 1 WHERE id = ?", (review_id,))
        cnt = query_one("SELECT helpful_votes FROM reviews WHERE id = ?", (review_id,))
        return jsonify({"status": "success", "voted": True, "count": int(cnt["helpful_votes"] or 0) if cnt else 0, "message": "Marked review as helpful!"})

    reason = str(data.get("reason") or "Inappropriate content").strip()
    if query_one("SELECT id FROM review_reports WHERE review_id = ? AND reporter_id = ?", (review_id, user_id)):
        return jsonify({"status": "info", "message": "You have already reported this review. Our team will review it."})
    execute_db("INSERT INTO review_reports (review_id, reporter_id, reason) VALUES (?, ?, ?)", (review_id, user_id, reason))
    return jsonify({"status": "success", "message": "Thank you! Review reported to moderators."})


@api_bp.route("/community-actions", methods=["POST"])
@api_bp.route("/community-actions.php", methods=["POST"])
def community_actions():
    if not is_logged_in():
        return jsonify({"status": "unauthorized", "message": "Please sign in to participate in the travel community."})
    data = _get_json_or_form()
    action = str(data.get("action") or "").strip()
    user_id = session["user_id"]

    if action == "like_post":
        post_id = int(data.get("post_id") or 0)
        if not post_id:
            return jsonify({"status": "error", "message": "Invalid post ID."})
        existing = query_one("SELECT id FROM community_likes WHERE post_id = ? AND user_id = ?", (post_id, user_id))
        if existing:
            execute_db("DELETE FROM community_likes WHERE id = ?", (existing["id"],))
            execute_db("UPDATE community_posts SET likes_count = MAX(0, COALESCE(likes_count, 0) - 1) WHERE id = ?", (post_id,))
            cnt = query_one("SELECT likes_count FROM community_posts WHERE id = ?", (post_id,))
            return jsonify({"status": "success", "liked": False, "count": int(cnt["likes_count"] or 0) if cnt else 0, "message": "Post unliked."})
        execute_db("INSERT INTO community_likes (post_id, user_id) VALUES (?, ?)", (post_id, user_id))
        execute_db("UPDATE community_posts SET likes_count = COALESCE(likes_count, 0) + 1 WHERE id = ?", (post_id,))
        cnt = query_one("SELECT likes_count FROM community_posts WHERE id = ?", (post_id,))
        return jsonify({"status": "success", "liked": True, "count": int(cnt["likes_count"] or 0) if cnt else 0, "message": "Post liked!"})

    if action == "add_comment":
        post_id = int(data.get("post_id") or 0)
        text = str(data.get("comment_text") or "").strip()
        parent_id = int(data["parent_id"]) if str(data.get("parent_id") or "").isdigit() else None
        if not post_id or not text:
            return jsonify({"status": "error", "message": "Please provide a valid comment text."})
        new_id = execute_db(
            "INSERT INTO community_comments (post_id, user_id, parent_id, comment_text) VALUES (?, ?, ?, ?)",
            (post_id, user_id, parent_id, text),
        )
        execute_db("UPDATE community_posts SET comments_count = COALESCE(comments_count, 0) + 1 WHERE id = ?", (post_id,))
        u = query_one("SELECT name FROM users WHERE id = ?", (user_id,))
        return jsonify({
            "status": "success",
            "message": "Comment posted successfully!",
            "comment": {
                "id": new_id,
                "user_name": u["name"] if u else "Explorer",
                "text": text,
                "created_at": datetime.now().strftime("%d %b %Y, %I:%M %p"),
            },
        })

    if action == "toggle_follow":
        target_id = int(data.get("target_user_id") or 0)
        if not target_id or target_id == user_id:
            return jsonify({"status": "error", "message": "Cannot follow this user."})
        existing = query_one("SELECT id FROM user_follows WHERE follower_id = ? AND following_id = ?", (user_id, target_id))
        if existing:
            execute_db("DELETE FROM user_follows WHERE id = ?", (existing["id"],))
            return jsonify({"status": "success", "following": False, "message": "Unfollowed user."})
        execute_db("INSERT INTO user_follows (follower_id, following_id) VALUES (?, ?)", (user_id, target_id))
        return jsonify({"status": "success", "following": True, "message": "Now following this explorer!"})

    if action == "report_post":
        post_id = int(data.get("post_id") or 0)
        reason = str(data.get("reason") or "Inappropriate or spam").strip()
        details = str(data.get("details") or "").strip()
        if not post_id:
            return jsonify({"status": "error", "message": "Invalid post ID."})
        if query_one("SELECT id FROM community_reports WHERE post_id = ? AND reporter_id = ?", (post_id, user_id)):
            return jsonify({"status": "info", "message": "You have already reported this post. Our moderators are on it."})
        execute_db(
            "INSERT INTO community_reports (reporter_id, post_id, reason, details) VALUES (?, ?, ?, ?)",
            (user_id, post_id, reason, details),
        )
        return jsonify({"status": "success", "message": "Thank you for helping keep the community respectful. Post reported to administrators."})

    return jsonify({"status": "error", "message": "Unknown action requested."})
