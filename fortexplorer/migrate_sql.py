"""Convert MariaDB/MySQL dump (database_production_dump.sql) into a SQLite database."""

import os
import re
import sqlite3
from pathlib import Path


def _read_sql_file(dump_path: str) -> str:
    raw = Path(dump_path).read_bytes()
    # Handle UTF-16 BOM produced by PowerShell redirection on Windows
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _split_mysql_statements(sql_text: str) -> list[str]:
    """Split SQL text into top-level statements respecting quoted strings and comments."""
    statements: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(sql_text)
    in_single = False
    in_double = False
    in_backtick = False

    while i < n:
        ch = sql_text[i]
        nxt = sql_text[i + 1] if i + 1 < n else ""

        # Line comments
        if not in_single and not in_double and not in_backtick:
            if ch == "-" and nxt == "-":
                nl = sql_text.find("\n", i)
                if nl == -1:
                    break
                i = nl + 1
                continue
            if ch == "/" and nxt == "*":
                end = sql_text.find("*/", i + 2)
                if end == -1:
                    break
                i = end + 2
                continue

        if in_single:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(sql_text[i + 1])
                i += 2
                continue
            if ch == "'":
                if nxt == "'":
                    buf.append(nxt)
                    i += 2
                    continue
                in_single = False
            i += 1
            continue

        if in_double:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(sql_text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_double = False
            i += 1
            continue

        if in_backtick:
            buf.append(ch)
            if ch == "`":
                in_backtick = False
            i += 1
            continue

        if ch == "'":
            in_single = True
            buf.append(ch)
        elif ch == '"':
            in_double = True
            buf.append(ch)
        elif ch == "`":
            in_backtick = True
            buf.append(ch)
        elif ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                statements.append(stmt)
            buf = []
        else:
            buf.append(ch)
        i += 1

    leftover = "".join(buf).strip()
    if leftover:
        statements.append(leftover)
    return statements


def _mysql_type_to_sqlite(col_type: str) -> str:
    t = col_type.lower()
    if "int" in t:
        return "INTEGER"
    if any(k in t for k in ("decimal", "numeric", "float", "double")):
        return "REAL"
    if any(k in t for k in ("blob", "binary")):
        return "BLOB"
    return "TEXT"


def _convert_create_table(stmt: str) -> str | None:
    m = re.match(r"CREATE\s+TABLE\s+`?(\w+)`?\s*\((.*)\)\s*ENGINE=", stmt, re.S | re.I)
    if not m:
        return None
    table_name = m.group(1)
    body = m.group(2)

    # Split body by commas at depth 0
    parts: list[str] = []
    cur: list[str] = []
    depth = 0
    in_sq = False
    for i, ch in enumerate(body):
        if ch == "'" and (i == 0 or body[i - 1] != "\\"):
            in_sq = not in_sq
        elif not in_sq:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif ch == "," and depth == 0:
                parts.append("".join(cur).strip())
                cur = []
                continue
        cur.append(ch)
    if cur:
        parts.append("".join(cur).strip())

    # Detect single-column primary key
    pk_col = None
    for p in parts:
        pm = re.match(r"PRIMARY\s+KEY\s*\(`?(\w+)`?\)", p, re.I)
        if pm:
            pk_col = pm.group(1)

    col_defs: list[str] = []
    unique_constraints: list[str] = []
    for p in parts:
        upper = p.upper()
        if upper.startswith(("PRIMARY KEY", "KEY ", "INDEX ", "CONSTRAINT ", "FULLTEXT ", "SPATIAL ")):
            continue
        if upper.startswith("UNIQUE KEY"):
            um = re.search(r"\(([^)]+)\)", p)
            if um:
                cols = um.group(1)
                unique_constraints.append(f"UNIQUE ({cols})")
            continue

        cm = re.match(r"`(\w+)`\s+(\w+(?:\([^)]*\))?)(.*)", p, re.S)
        if not cm:
            continue
        col_name, col_type, rest = cm.group(1), cm.group(2), cm.group(3)
        sqlite_type = _mysql_type_to_sqlite(col_type)

        if "AUTO_INCREMENT" in rest.upper() and col_name == pk_col:
            col_defs.append(f"`{col_name}` INTEGER PRIMARY KEY AUTOINCREMENT")
            continue

        pieces = [f"`{col_name}`", sqlite_type]
        if col_name == pk_col and "AUTO_INCREMENT" not in rest.upper():
            pieces.append("PRIMARY KEY")
        if "NOT NULL" in rest.upper():
            pieces.append("NOT NULL")

        dm = re.search(r"DEFAULT\s+((?:'(?:\\.|''|[^'])*')|current_timestamp\(\)|CURRENT_TIMESTAMP|NULL|-?\d+(?:\.\d+)?)", rest, re.I)
        if dm:
            dval = dm.group(1)
            if dval.lower().startswith("current_timestamp"):
                pieces.append("DEFAULT CURRENT_TIMESTAMP")
            else:
                pieces.append(f"DEFAULT {dval}")

        col_defs.append(" ".join(pieces))

    all_defs = col_defs + unique_constraints
    return f"CREATE TABLE IF NOT EXISTS `{table_name}` (\n  " + ",\n  ".join(all_defs) + "\n);"


def _unescape_mysql_string(raw: str) -> str:
    """Decode a MySQL single-quoted string literal payload (without surrounding quotes)."""
    out: list[str] = []
    i = 0
    n = len(raw)
    escape_map = {
        "n": "\n",
        "r": "\r",
        "t": "\t",
        "0": "\0",
        "b": "\b",
        "Z": "\x1a",
        "'": "'",
        '"': '"',
        "\\": "\\",
    }
    while i < n:
        ch = raw[i]
        if ch == "\\" and i + 1 < n:
            nxt = raw[i + 1]
            out.append(escape_map.get(nxt, nxt))
            i += 2
        elif ch == "'" and i + 1 < n and raw[i + 1] == "'":
            out.append("'")
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _parse_insert_values(values_str: str) -> list[list]:
    """Parse MySQL INSERT VALUES (...),(...) into Python tuples."""
    rows: list[list] = []
    i = 0
    n = len(values_str)
    while i < n:
        # Find start of tuple
        while i < n and values_str[i] != "(":
            i += 1
        if i >= n:
            break
        i += 1  # skip '('
        row = []
        while i < n:
            while i < n and values_str[i].isspace():
                i += 1
            if i >= n:
                break
            ch = values_str[i]
            if ch == ")":
                i += 1
                break
            if ch == ",":
                i += 1
                continue
            if ch == "'":
                i += 1
                start = i
                buf = []
                while i < n:
                    c = values_str[i]
                    if c == "\\" and i + 1 < n:
                        buf.append(values_str[i : i + 2])
                        i += 2
                    elif c == "'":
                        if i + 1 < n and values_str[i + 1] == "'":
                            buf.append("''")
                            i += 2
                        else:
                            i += 1
                            break
                    else:
                        buf.append(c)
                        i += 1
                row.append(_unescape_mysql_string("".join(buf)))
            else:
                start = i
                while i < n and values_str[i] not in (",", ")"):
                    i += 1
                token = values_str[start:i].strip()
                if token.upper() == "NULL":
                    row.append(None)
                elif re.fullmatch(r"-?\d+", token):
                    row.append(int(token))
                elif re.fullmatch(r"-?\d+\.\d+", token):
                    row.append(float(token))
                else:
                    row.append(token)
        rows.append(row)
    return rows


def migrate_mysql_dump_to_sqlite(dump_path: str, db_path: str) -> dict[str, int]:
    """Build a fresh SQLite database from a MariaDB/MySQL dump file."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    tmp_path = db_path + ".tmp"
    if os.path.exists(tmp_path):
        os.remove(tmp_path)

    sql_text = _read_sql_file(dump_path)
    statements = _split_mysql_statements(sql_text)

    conn = sqlite3.connect(tmp_path)
    conn.execute("PRAGMA foreign_keys = OFF;")
    conn.execute("PRAGMA synchronous = OFF;")

    row_counts: dict[str, int] = {}

    for stmt in statements:
        upper = stmt.lstrip().upper()
        if upper.startswith("CREATE TABLE"):
            create_sql = _convert_create_table(stmt)
            if create_sql:
                conn.execute(create_sql)
        elif upper.startswith("INSERT INTO"):
            m = re.match(
                r"INSERT\s+INTO\s+`?(\w+)`?(?:\s*\(([^)]+)\))?\s*VALUES\s*(.*)",
                stmt,
                re.S | re.I,
            )
            if not m:
                continue
            table_name = m.group(1)
            cols_clause = m.group(2)
            values_str = m.group(3)
            rows = _parse_insert_values(values_str)
            if not rows:
                continue
            ncols = len(rows[0])
            placeholders = ", ".join(["?"] * ncols)
            if cols_clause:
                insert_sql = f"INSERT OR REPLACE INTO `{table_name}` ({cols_clause}) VALUES ({placeholders})"
            else:
                insert_sql = f"INSERT OR REPLACE INTO `{table_name}` VALUES ({placeholders})"
            conn.executemany(insert_sql, rows)
            row_counts[table_name] = row_counts.get(table_name, 0) + len(rows)

    # Helpful indexes matching the MySQL schema
    indexes = [
        "CREATE INDEX IF NOT EXISTS idx_dest_slug ON destinations(slug)",
        "CREATE INDEX IF NOT EXISTS idx_dest_district ON destinations(district_id)",
        "CREATE INDEX IF NOT EXISTS idx_dest_cat ON destinations(category_id)",
        "CREATE INDEX IF NOT EXISTS idx_fort_slug ON forts(slug)",
        "CREATE INDEX IF NOT EXISTS idx_fort_district ON forts(district_id)",
        "CREATE INDEX IF NOT EXISTS idx_fort_cat ON forts(category_id)",
        "CREATE INDEX IF NOT EXISTS idx_fort_unesco ON forts(is_unesco_site)",
        "CREATE INDEX IF NOT EXISTS idx_fort_shivaji ON forts(is_shivaji_fort)",
        "CREATE INDEX IF NOT EXISTS idx_fr_fort ON fort_references(fort_id)",
        "CREATE INDEX IF NOT EXISTS idx_reviews_dest ON reviews(destination_id)",
        "CREATE INDEX IF NOT EXISTS idx_visited_user ON visited_places(user_id)",
        "CREATE INDEX IF NOT EXISTS idx_wishlist_user ON wishlists(user_id)",
    ]
    for idx_sql in indexes:
        try:
            conn.execute(idx_sql)
        except sqlite3.Error:
            pass

    conn.commit()
    conn.close()

    if os.path.exists(db_path):
        os.remove(db_path)
    os.replace(tmp_path, db_path)
    return row_counts


if __name__ == "__main__":
    base = Path(__file__).resolve().parent.parent
    dump = str(base / "database_production_dump.sql")
    out = str(base / "data" / "fort_explorer.db")
    counts = migrate_mysql_dump_to_sqlite(dump, out)
    print(f"Migrated {len(counts)} populated tables to {out}:")
    for tbl, cnt in sorted(counts.items()):
        print(f"  {tbl}: {cnt}")
