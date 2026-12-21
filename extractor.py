import requests
from datetime import datetime, timezone

ACTIVITY_MAP = {
    8: "Running", 9: "Aeróbicos", 25: "Fútbol", 80: "Fuerza / Pesas",
    97: "HIIT", 108: "Ciclismo", 1: "Caminata", 57: "Atletismo / Sprints"
}

def get_google_fit_token(secrets_dict):
    try:
        if "google_fit" not in secrets_dict:
            return None
        creds = secrets_dict["google_fit"]
        if not creds.get("client_id") or "TU_CLIENT_ID" in creds.get("client_id", ""):
            return None
        resp = requests.post("https://oauth2.googleapis.com/token", data={
            "client_id": creds["client_id"],
            "client_secret": creds["client_secret"],
            "refresh_token": creds["refresh_token"],
            "grant_type": "refresh_token"
        }, timeout=8)
        if resp.status_code == 200:
            return resp.json().get("access_token")
    except Exception:
        pass
    return None

def parse_webhook_params(query_params, secrets_dict):
    """
    Permite enviar datos directo desde el celular (Health Connect + Tasker / MacroDroid / Atajos)
    usando URL: https://tu-app.streamlit.app/?key=TU_KEY&steps=8500&cal=2200&rhr=52&sleep=7.5
    """
    if "key" not in query_params:
        return None
    expected_key = ""
    if "webhook" in secrets_dict:
        expected_key = secrets_dict["webhook"].get("api_key", "")
    if not expected_key or query_params.get("key") != expected_key:
        return None

    def _to_int(val):
        try:
            return int(float(str(val).strip().replace(",", ".")))
        except (ValueError, TypeError):
            return 0

    def _to_float(val):
        try:
            return float(str(val).strip().replace(",", "."))
        except (ValueError, TypeError):
            return 0.0

    today_str = datetime.now().strftime("%Y-%m-%d")
    steps = _to_int(query_params.get("steps", 0))
    calories = _to_int(query_params.get("cal", 0))
    rhr = _to_int(query_params.get("rhr", 0))
    sleep_hours = _to_float(query_params.get("sleep", 0.0))
    sleep_score = min(100, int((sleep_hours / 8.0) * 100)) if sleep_hours > 0 else 0
    est_hrv = int(max(35, min(115, 135 - rhr))) if rhr > 0 else 0

    activities = []
    if "workout" in query_params and "dur" in query_params:
        dur = _to_int(query_params.get("dur", 0))
        hr = _to_int(query_params.get("hr", 140)) or 140
        if dur > 0:
            st_val = round(min(21.0, ((dur * (hr / 100)) ** 0.5) * 1.15), 1)
            activities.append({
                "name": str(query_params.get("workout")),
                "duration": dur,
                "avg_hr": hr,
                "strain": st_val,
                "time": datetime.now().strftime("%H:%M")
            })

    return {
        "date_str": today_str,
        "is_connected": True,
        "source_mode": "Health Connect Webhook",
        "sleep_hours": sleep_hours,
        "sleep_score": sleep_score,
        "rhr": rhr,
        "hrv": est_hrv,
        "steps": steps,
        "calories": calories,
        "vo2_max": 48.5 if (0 < rhr < 58) else (45.0 if rhr > 0 else 0.0),
        "activities": activities
    }

def fetch_live_wearable_data(secrets_dict, query_params=None):
    # 1. Prioridad: Webhook directo desde celular si viene en la URL
    if query_params:
        wh_data = parse_webhook_params(query_params, secrets_dict)
        if wh_data:
            return wh_data

    # 2. Segunda vía: API REST de Google Fit
    today_str = datetime.now().strftime("%Y-%m-%d")
    token = get_google_fit_token(secrets_dict)
    
    if not token:
        return {
            "date_str": today_str,
            "is_connected": False,
            "source_mode": "Offline",
            "sleep_hours": 0.0,
            "sleep_score": 0,
            "rhr": 0,
            "hrv": 0,
            "steps": 0,
            "calories": 0,
            "vo2_max": 0.0,
            "activities": []
        }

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
            headers=headers, json=agg_body, timeout=8
        )
        if agg_resp.status_code == 200:
            buckets = agg_resp.json().get("bucket", [])
            if buckets:
