import os
import sqlite3
import json
from datetime import datetime
from pathlib import Path

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
    HAS_PG = True
except ImportError:
    HAS_PG = False

SQLITE_PATH = Path("health_history.db")

def _get_pg_url(secrets_dict=None):
    if secrets_dict and "neon" in secrets_dict:
        url = secrets_dict["neon"].get("database_url", "")
        if url and "ep-xxx" not in url:
            return url
    return os.environ.get("DATABASE_URL", "")

def get_connection(secrets_dict=None):
    pg_url = _get_pg_url(secrets_dict)
    if pg_url and HAS_PG:
        return psycopg2.connect(pg_url), "postgres"
    return sqlite3.connect(SQLITE_PATH), "sqlite"

def init_db(secrets_dict=None):
    conn, db_type = get_connection(secrets_dict)
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS daily_metrics (
            date_str TEXT PRIMARY KEY,
            sleep_score INTEGER DEFAULT 0,
            sleep_hours REAL DEFAULT 0.0,
            recovery INTEGER DEFAULT 0,
            strain REAL DEFAULT 0.0,
            rhr INTEGER DEFAULT 0,
            hrv INTEGER DEFAULT 0,
            steps INTEGER DEFAULT 0,
            calories INTEGER DEFAULT 0,
            bio_age REAL DEFAULT 0.0,
            stress_score REAL DEFAULT 0.0,
            muscular_rpe INTEGER DEFAULT 0,
            creatine INTEGER DEFAULT 0,
            protein INTEGER DEFAULT 0,
            caffeine_late INTEGER DEFAULT 0,
            activities_json TEXT DEFAULT '[]',
            updated_at TEXT
        )
    ''')
    # Migración segura por si la tabla ya existía sin las columnas del Journal
    extra_cols = [
        ("muscular_rpe", "INTEGER DEFAULT 0"),
        ("creatine", "INTEGER DEFAULT 0"),
        ("protein", "INTEGER DEFAULT 0"),
        ("caffeine_late", "INTEGER DEFAULT 0")
    ]
    for col_name, col_def in extra_cols:
        try:
            c.execute(f"ALTER TABLE daily_metrics ADD COLUMN {col_name} {col_def}")
            conn.commit()
        except Exception:
            conn.rollback()
    conn.commit()
    conn.close()

def upsert_daily_record(record: dict, secrets_dict=None):
    init_db(secrets_dict)
    conn, db_type = get_connection(secrets_dict)
    c = conn.cursor()
    ph = "%s" if db_type == "postgres" else "?"
    
    sql = f'''
        INSERT INTO daily_metrics (
            date_str, sleep_score, sleep_hours, recovery, strain,
            rhr, hrv, steps, calories, bio_age, stress_score,
            muscular_rpe, creatine, protein, caffeine_late,
            activities_json, updated_at
        ) VALUES ({", ".join([ph]*17)})
        ON CONFLICT(date_str) DO UPDATE SET
            sleep_score=excluded.sleep_score,
            sleep_hours=excluded.sleep_hours,
            recovery=excluded.recovery,
            strain=excluded.strain,
            rhr=excluded.rhr,
            hrv=excluded.hrv,
            steps=excluded.steps,
            calories=excluded.calories,
            bio_age=excluded.bio_age,
            stress_score=excluded.stress_score,
            muscular_rpe=excluded.muscular_rpe,
            creatine=excluded.creatine,
            protein=excluded.protein,
            caffeine_late=excluded.caffeine_late,
            activities_json=excluded.activities_json,
            updated_at=excluded.updated_at
    '''
    c.execute(sql, (
        record["date_str"],
        int(record.get("sleep_score", 0)),
        float(record.get("sleep_hours", 0.0)),
        int(record.get("recovery", 0)),
        float(record.get("strain", 0.0)),
        int(record.get("rhr", 0)),
        int(record.get("hrv", 0)),
        int(record.get("steps", 0)),
        int(record.get("calories", 0)),
        float(record.get("bio_age", 0.0)),
        float(record.get("stress_score", 0.0)),
        int(record.get("muscular_rpe", 0)),
        int(record.get("creatine", 0)),
        int(record.get("protein", 0)),
        int(record.get("caffeine_late", 0)),
        record.get("activities_json", "[]"),
        datetime.now().isoformat()
    ))
    conn.commit()
    conn.close()

def get_journal_for_date(date_str: str, secrets_dict=None):
    init_db(secrets_dict)
    conn, db_type = get_connection(secrets_dict)
    ph = "%s" if db_type == "postgres" else "?"
    c = conn.cursor()
    c.execute(f"SELECT muscular_rpe, creatine, protein, caffeine_late FROM daily_metrics WHERE date_str = {ph}", (date_str,))
    row = c.fetchone()
    conn.close()
    if row:
        return {
            "muscular_rpe": int(row[0] or 0),
            "creatine": int(row[1] or 0),
            "protein": int(row[2] or 0),
            "caffeine_late": int(row[3] or 0)
        }
    return {"muscular_rpe": 0, "creatine": 0, "protein": 0, "caffeine_late": 0}

def get_all_history(secrets_dict=None):
    init_db(secrets_dict)
    conn, db_type = get_connection(secrets_dict)
    if db_type == "postgres":
        c = conn.cursor(cursor_factory=RealDictCursor)
    else:
        conn.row_factory = sqlite3.Row
        c = conn.cursor()
    c.execute("SELECT * FROM daily_metrics ORDER BY date_str DESC LIMIT 60")
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows

def get_historical_averages(secrets_dict=None):
    init_db(secrets_dict)
    conn, db_type = get_connection(secrets_dict)
    c = conn.cursor()
    c.execute('''
        SELECT 
            COUNT(*) as days_count,
            COALESCE(AVG(NULLIF(sleep_score, 0)), 0) as avg_sleep,
            COALESCE(AVG(NULLIF(recovery, 0)), 0) as avg_recovery,
            COALESCE(AVG(NULLIF(strain, 0)), 0) as avg_strain,
            COALESCE(AVG(NULLIF(rhr, 0)), 0) as avg_rhr,
            COALESCE(AVG(NULLIF(steps, 0)), 0) as avg_steps,
            COALESCE(AVG(NULLIF(calories, 0)), 0) as avg_calories,
            COALESCE(AVG(NULLIF(bio_age, 0)), 0) as avg_bio_age,
            COALESCE(AVG(CASE WHEN creatine = 1 AND recovery > 0 THEN recovery END), 0) as rec_with_creatine,
            COALESCE(AVG(CASE WHEN creatine = 0 AND recovery > 0 THEN recovery END), 0) as rec_no_creatine
        FROM daily_metrics
        WHERE rhr > 0 OR steps > 0 OR sleep_score > 0 OR muscular_rpe > 0
    ''')
    row = c.fetchone()
    conn.close()
    return {
        "days_count": int(row[0]),
        "avg_sleep": round(float(row[1]), 0),
        "avg_recovery": round(float(row[2]), 0),
        "avg_strain": round(float(row[3]), 1),
        "avg_rhr": round(float(row[4]), 0),
        "avg_steps": int(row[5]),
        "avg_calories": int(row[6]),
        "avg_bio_age": round(float(row[7]), 1),
        "rec_with_creatine": round(float(row[8]), 0),
        "rec_no_creatine": round(float(row[9]), 0),
        "db_engine": "Neon PostgreSQL" if db_type == "postgres" else "SQLite Local"
    }
