import requests
import pandas as pd
from datetime import datetime, timezone
import io
import zipfile

ACTIVITY_MAP = {
    8: "Running", 9: "Aeróbicos", 25: "Fútbol", 80: "Fuerza / Pesas",
    97: "HIIT", 108: "Ciclismo", 1: "Caminata", 57: "Atletismo / Sprints"
}

def get_google_fit_token(secrets_dict):
    if "google_fit" not in secrets_dict:
        return None
    creds = secrets_dict["google_fit"]
    if not creds.get("client_id") or "TU_CLIENT_ID" in creds.get("client_id", ""):
        return None
    try:
        resp = requests.post("https://oauth2.googleapis.com/token", data={
            "client_id": creds["client_id"],
            "client_secret": creds["client_secret"],
            "refresh_token": creds["refresh_token"],
            "grant_type": "refresh_token"
        }, timeout=10)
        if resp.status_code == 200:
            return resp.json().get("access_token")
    except Exception:
        pass
    return None

def fetch_from_google_fit(secrets_dict):
    """Extrae métricas reales sincronizadas desde Mi Fitness / Zepp Life hacia Google Fit."""
    token = get_google_fit_token(secrets_dict)
    if not token:
        return None

    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    now = datetime.now(timezone.utc)
    start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    
    start_ms = int(start_of_day.timestamp() * 1000)
    end_ms = int(now.timestamp() * 1000)

    agg_body = {
        "aggregateBy": [
            {"dataTypeName": "com.google.step_count.delta"},
            {"dataTypeName": "com.google.calories.expended"},
            {"dataTypeName": "com.google.heart_rate.bpm"}
        ],
        "bucketByTime": {"durationMillis": max(60000, end_ms - start_ms)},
        "startTimeMillis": start_ms,
        "endTimeMillis": end_ms
    }

    steps, calories, rhr = 0, 0, 0
    try:
        agg_resp = requests.post(
            "https://www.googleapis.com/fitness/v1/users/me/dataset:aggregate",
            headers=headers, json=agg_body, timeout=10
        )
        if agg_resp.status_code == 200:
            buckets = agg_resp.json().get("bucket", [])
            if buckets:
                datasets = buckets[0].get("dataset", [])
                for p in datasets[0].get("point", []):
                    steps += p["value"][0].get("intVal", 0)
                for p in datasets[1].get("point", []):
                    calories += int(p["value"][0].get("fpVal", 0))
                hr_vals = [p["value"][0].get("fpVal", 0) for p in datasets[2].get("point", [])]
                if hr_vals:
                    rhr = int(min([v for v in hr_vals if v > 30] or [0]))
    except Exception:
        pass

    activities = []
    sleep_minutes = 0
    try:
        sess_resp = requests.get(
            f"https://www.googleapis.com/fitness/v1/users/me/sessions?startTime={start_of_day.isoformat()}&endTime={now.isoformat()}",
            headers=headers, timeout=10
        )
        if sess_resp.status_code == 200:
            for s in sess_resp.json().get("session", []):
                act_type = s.get("activityType", 0)
                dur_min = int((int(s["endTimeMillis"]) - int(s["startTimeMillis"])) / 60000)
                if dur_min <= 0:
                    continue
                if act_type == 72:
                    sleep_minutes += dur_min
                else:
                    name = s.get("name") or ACTIVITY_MAP.get(act_type, "Entrenamiento")
                    est_hr = 155 if act_type in [8, 25, 97, 57] else 128
                    act_strain = round(min(21.0, ((dur_min * (est_hr / 100)) ** 0.5) * 1.15), 1)
                    activities.append({
                        "name": name,
                        "duration": dur_min,
                        "avg_hr": est_hr,
                        "strain": act_strain,
                        "time": datetime.fromtimestamp(int(s["startTimeMillis"])/1000).strftime("%H:%M")
                    })
    except Exception:
        pass

    sleep_hours = round(sleep_minutes / 60, 1)
    sleep_score = min(100, int((sleep_hours / 8.0) * 100)) if sleep_hours > 0 else 0

    return {
        "source": "Google Fit / Mi Fitness Sync",
        "is_connected": True,
        "sleep_hours": sleep_hours,
        "sleep_score": sleep_score,
        "rhr": rhr,
        "steps": steps,
        "calories": calories,
        "vo2_max": 48.0 if rhr > 0 and rhr < 60 else 44.0,
        "activities": activities
    }

def parse_mi_fitness_export(uploaded_file):
    """
    Procesa directamente el archivo ZIP o CSV exportado desde la app Mi Fitness / Zepp Life
    (Perfil -> Privacidad -> Exportar datos) o desde Gadgetbridge.
    """
    data = {
        "source": "Mi Fitness Direct Export",
        "is_connected": True,
        "sleep_hours": 0.0,
        "sleep_score": 0,
        "rhr": 0,
        "steps": 0,
        "calories": 0,
        "vo2_max": 47.5,
        "activities": []
    }
    
    filename = uploaded_file.name.lower()
    dfs = {}

    if filename.endswith(".zip"):
        with zipfile.ZipFile(uploaded_file, "r") as z:
            for name in z.namelist():
                if name.endswith(".csv"):
                    with z.open(name) as f:
                        try:
                            dfs[name.lower()] = pd.read_csv(f)
                        except Exception:
                            pass
    elif filename.endswith(".csv"):
        dfs[filename] = pd.read_csv(uploaded_file)

    for fname, df in dfs.items():
        cols = [c.lower() for c in df.columns]
        df.columns = cols
        # Detectar tabla de actividad diaria (pasos / calorías)
        if "steps" in cols or "step" in cols:
            step_col = "steps" if "steps" in cols else "step"
            data["steps"] = int(pd.to_numeric(df[step_col], errors="coerce").dropna().iloc[-1])
        if "calories" in cols or "calorie" in cols:
            cal_col = "calories" if "calories" in cols else "calorie"
            data["calories"] = int(pd.to_numeric(df[cal_col], errors="coerce").dropna().iloc[-1])
        # Detectar tabla de sueño
        if "deepsleeptime" in cols or "sleep_score" in cols or "totalsleeptime" in cols:
            if "sleep_score" in cols:
                data["sleep_score"] = int(pd.to_numeric(df["sleep_score"], errors="coerce").dropna().iloc[-1])
            if "totalsleeptime" in cols:
                mins = float(pd.to_numeric(df["totalsleeptime"], errors="coerce").dropna().iloc[-1])
                data["sleep_hours"] = round(mins / 60.0, 1)
                if data["sleep_score"] == 0:
                    data["sleep_score"] = min(100, int((data["sleep_hours"] / 8.0) * 100))
        # Detectar ritmo cardíaco
        if "rhr" in cols or "resting_hr" in cols or "heart_rate" in cols:
            hr_col = "rhr" if "rhr" in cols else ("resting_hr" if "resting_hr" in cols else "heart_rate")
            vals = pd.to_numeric(df[hr_col], errors="coerce").dropna()
            if not vals.empty:
                data["rhr"] = int(vals.min() if hr_col == "heart_rate" else vals.iloc[-1])
        # Detectar entrenamientos (sport / workout)
        if "sport_type" in cols or "workout_type" in cols or "duration" in cols:
            if "duration" in cols and ("avg_hr" in cols or "average_hr" in cols):
                hr_c = "avg_hr" if "avg_hr" in cols else "average_hr"
                for _, row in df.tail(4).iterrows():
                    dur = int(float(row.get("duration", 0)))
                    if dur > 600: # viene en segundos
                        dur = int(dur / 60)
                    hr = int(float(row.get(hr_c, 135)))
                    if dur > 0:
                        st_val = round(min(21.0, ((dur * (hr / 100)) ** 0.5) * 1.15), 1)
                        data["activities"].append({
                            "name": str(row.get("sport_type", row.get("workout_type", "Entrenamiento"))).upper(),
                            "duration": dur,
                            "avg_hr": hr,
                            "strain": st_val,
                            "time": "Hoy"
                        })

    return data

def get_empty_state():
    return {
        "source": "Sin vincular",
        "is_connected": False,
        "sleep_hours": 0.0,
        "sleep_score": 0,
        "rhr": 0,
        "steps": 0,
        "calories": 0,
        "vo2_max": 0.0,
        "activities": []
    }
