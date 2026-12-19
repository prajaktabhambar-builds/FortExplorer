# FORT EXPLORER (फोर्ट एक्सप्लोरर) — Python Flask Edition
### *Discover History. Explore Heritage. Create Memories.*

A full-stack **Python (Flask + Jinja2 + SQLite)** tourism and heritage exploration platform featuring **367 verified Maharashtra forts** across all **36 districts**, the **11 UNESCO Maratha Military Landscapes** components, interactive Leaflet maps, a trilingual AI Heritage Assistant, smart route planning, travel community, explorer badges, and a full admin management suite.

---

## 🛠️ Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Backend** | Python 3.12+, Flask 3.1, Gunicorn, bcrypt (compatible with migrated `$2y$` hashes) |
| **Database** | SQLite (`data/fort_explorer.db`), auto-migrated from `database_production_dump.sql` |
| **Frontend** | Jinja2 Templates, HTML5, CSS3, Bootstrap 5.3, Font Awesome 6.5, Chart.js 4.4 |
| **Maps & Routing** | Leaflet.js 1.9.4 + OpenStreetMap + Haversine TSP Route Optimizer |
| **Weather** | Open-Meteo API with 30-minute local temp caching |
| **AI & Voice** | Local DB knowledge base + optional Gemini 1.5 Flash (`GEMINI_API_KEY`) + Web Speech API |
| **PWA** | `manifest.json`, `sw.js`, `offline.html` |

---

## 📁 Project Structure

```text
FortExplorer/
├── app.py                        # Flask app factory & entry point
├── config.py                     # Configuration & environment variables
├── requirements.txt              # Python dependencies
├── Procfile                      # Gunicorn process file
├── Dockerfile                    # Python 3.12 + Gunicorn container
├── render.yaml                   # Render free deployment blueprint
├── vercel.json                   # Vercel Python serverless config
├── data/
│   └── fort_explorer.db          # SQLite DB (367 forts, 36 districts, 30 tables)
├── fortexplorer/
│   ├── db.py                     # SQLite connection & query helpers
│   ├── migrate_sql.py            # MariaDB dump -> SQLite converter
│   ├── auth.py                   # bcrypt auth, sessions & decorators
│   ├── i18n.py                   # English / Marathi localization
│   ├── helpers.py                # CSRF, uploads, badges, formatting
│   ├── weather.py                # Open-Meteo weather & advisories
│   └── routes/
│       ├── public.py             # Public & user journey routes
│       ├── api.py                # 7 JSON API endpoints
│       └── admin.py              # Admin panel & CSV import/export
├── templates/                    # Jinja2 HTML templates (public + admin/)
├── assets/                       # CSS, JS, images & uploads
└── database_production_dump.sql  # Source SQL dump (preserved)
```

---

## 🚀 Run Locally (Zero XAMPP Needed!)

```bash
pip install -r requirements.txt
python app.py
```

Open **`http://127.0.0.1:8000`** in your browser.

*(The SQLite database `data/fort_explorer.db` is automatically created and seeded from `database_production_dump.sql` on first run if missing.)*

To rebuild the SQLite database manually:
```bash
python -m fortexplorer.migrate_sql
```

---

## 🔑 Demo Login Credentials

- **Admin Panel** (`/admin/`):
  - Email: `admin@fortexplorer.com`
  - Password: `Admin@FortExplorer2026!`
- **Explorer Account**:
  - Email: `explorer@fortexplorer.com`
  - Password: `Explorer@2026!`

---

## ☁️ Free Cloud Deployment

- **Render**: Push to GitHub and deploy using `render.yaml` (`pip install -r requirements.txt && python -m fortexplorer.migrate_sql` → `gunicorn app:app`).
- **Vercel**: Import the repo on Vercel; `vercel.json` runs `app.py` with `@vercel/python`.
- **Docker**:
  ```bash
  docker build -t fortexplorer-py .
  docker run -p 8000:8000 fortexplorer-py
  ```

---

## ⚙️ Optional Environment Variables

| Variable | Description | Default |
| :--- | :--- | :--- |
| `SECRET_KEY` | Flask session secret key | Built-in dev key |
| `DATABASE_PATH` | Path to SQLite database file | `data/fort_explorer.db` |
| `GEMINI_API_KEY` | Optional Gemini API key for AI chat fallback | *(empty — uses local DB)* |

*Jai Bhavani, Jai Shivaji! 🚩*
