import requests
from datetime import datetime, timezone

ACTIVITY_MAP = {
    8: "Running",
    9: "Aeróbicos",
    25: "Fútbol",
    80: "Fuerza / Pesas",
    97: "HIIT",
    108: "Ciclismo",
    1: "Caminata",
    57: "Atletismo / Sprints",
}


def get_google_fit_token(secrets_dict):
    try:
        if "google_fit" not in secrets_dict:
            return None
        creds = secrets_dict["google_fit"]
        if not creds.get("client_id") or "TU_CLIENT_ID" in creds.get("client_id", ""):
            return None
        resp = requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": creds["client_id"],
                "client_secret": creds["client_secret"],
                "refresh_token": creds["refresh_token"],
                "grant_type": "refresh_token",
            },
            timeout=8,
        )
        if resp.status_code == 200:
            return resp.json().get("access_token")
    except Exception:
        pass
    return None


def parse_webhook_params(query_params, secrets_dict):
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
                "time": datetime.now().strftime("%H:%M"),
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
        "activities": activities,
    }


def fetch_live_wearable_data(secrets_dict, query_params=None):
    if query_params:
        wh_data = parse_webhook_params(query_params, secrets_dict)
        if wh_data:
            return wh_data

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
            "activities": [],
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
            {"dataTypeName": "com.google.heart_rate.bpm"},
        ],
        "bucketByTime": {"durationMillis": max(60000, end_ms - start_ms)},
        "startTimeMillis": start_ms,
        "endTimeMillis": end_ms,
    }

    steps, calories, rhr = 0, 0, 0
    try:
        agg_resp = requests.post(
            "https://www.googleapis.com/fitness/v1/users/me/dataset:aggregate",
            headers=headers,
            json=agg_body,
            timeout=8,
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
                valid_hr = [v for v in hr_vals if v > 32]
                if valid_hr:
                    rhr = int(min(valid_hr))
    except Exception:
        pass

    activities = []
    sleep_minutes = 0
    try:
        sess_resp = requests.get(
            f"https://www.googleapis.com/fitness/v1/users/me/sessions?startTime={start_of_day.isoformat()}&endTime={now.isoformat()}",
            headers=headers,
            timeout=8,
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
                        "time": datetime.fromtimestamp(int(s["startTimeMillis"]) / 1000).strftime("%H:%M"),
                    })
    except Exception:
        pass

    sleep_hours = round(sleep_minutes / 60, 1)
    sleep_score = min(100, int((sleep_hours / 8.0) * 100)) if sleep_hours > 0 else 0
    est_hrv = int(max(35, min(115, 135 - rhr))) if rhr > 0 else 0

    return {
        "date_str": today_str,
        "is_connected": True,
        "source_mode": "Google Fit API",
        "sleep_hours": sleep_hours,
        "sleep_score": sleep_score,
        "rhr": rhr,
        "hrv": est_hrv,
        "steps": steps,
        "calories": calories,
        "vo2_max": 48.5 if (0 < rhr < 58) else (45.0 if rhr > 0 else 0.0),
        "activities": activities,
    }
