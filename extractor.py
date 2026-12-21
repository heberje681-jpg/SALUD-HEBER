import requests
from datetime import datetime, timedelta, timezone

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

    # Hora local Sinaloa (UTC-7)
    local_tz = timezone(timedelta(hours=-7))
    now_local = datetime.now(local_tz)
    today_str = now_local.strftime("%Y-%m-%d")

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
    now_utc = datetime.now(timezone.utc)
    start_of_day_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    start_ms = int(start_of_day_local.astimezone(timezone.utc).timestamp() * 1000)
    end_ms = int(now_utc.timestamp() * 1000)

    # 1. Pasos, calorías y pulso del día de hoy (hora local)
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
            timeout=10,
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

    # 1B. Si hoy no llegaron lecturas de pulso, buscar el RHR en las últimas 24h
    if rhr == 0:
        try:
            hr_start_ms = int((now_local - timedelta(hours=24)).astimezone(timezone.utc).timestamp() * 1000)
            hr_body = {
                "aggregateBy": [{"dataTypeName": "com.google.heart_rate.bpm"}],
                "bucketByTime": {"durationMillis": max(60000, end_ms - hr_start_ms)},
                "startTimeMillis": hr_start_ms,
                "endTimeMillis": end_ms,
            }
            hr_resp = requests.post(
                "https://www.googleapis.com/fitness/v1/users/me/dataset:aggregate",
                headers=headers,
                json=hr_body,
                timeout=10,
            )
            if hr_resp.status_code == 200:
                buckets = hr_resp.json().get("bucket", [])
                if buckets:
                    pts = buckets[0].get("dataset", [{}])[0].get("point", [])
                    hr_vals = [p["value"][0].get("fpVal", 0) for p in pts]
                    valid_hr = [v for v in hr_vals if v > 32]
                    if valid_hr:
                        rhr = int(min(valid_hr))
        except Exception:
            pass

    # 2. Sueño y entrenamientos (lee sessions y com.google.sleep.segment)
    activities = []
    sleep_minutes = 0
    sleep_start_utc = (now_local - timedelta(hours=30)).astimezone(timezone.utc)
    sleep_start_ms = int(sleep_start_utc.timestamp() * 1000)

    # 2A. Intentar por sessions (activityType == 72)
    try:
        sess_resp = requests.get(
            f"https://www.googleapis.com/fitness/v1/users/me/sessions?startTime={sleep_start_utc.isoformat()}&endTime={now_utc.isoformat()}",
            headers=headers,
            timeout=10,
        )
        if sess_resp.status_code == 200:
            for s in sess_resp.json().get("session", []):
                act_type = s.get("activityType", 0)
                s_start_ms = int(s["startTimeMillis"])
                s_end_ms = int(s["endTimeMillis"])
                dur_min = int((s_end_ms - s_start_ms) / 60000)
                if dur_min <= 0:
                    continue
                if act_type == 72:
                    end_local = datetime.fromtimestamp(s_end_ms / 1000, tz=local_tz)
                    if end_local.date() == now_local.date():
                        sleep_minutes += dur_min
                else:
                    if s_start_ms >= start_ms:
                        name = s.get("name") or ACTIVITY_MAP.get(act_type, "Entrenamiento")
                        est_hr = 155 if act_type in [8, 25, 97, 57] else 128
                        act_strain = round(min(21.0, ((dur_min * (est_hr / 100)) ** 0.5) * 1.15), 1)
                        activities.append({
                            "name": name,
                            "duration": dur_min,
                            "avg_hr": est_hr,
                            "strain": act_strain,
                            "time": datetime.fromtimestamp(s_start_ms / 1000, tz=local_tz).strftime("%H:%M"),
                        })
    except Exception:
        pass

    # 2B. Si sessions dio 0, leer directamente com.google.sleep.segment
    if sleep_minutes == 0:
        try:
            sleep_body = {
                "aggregateBy": [{"dataTypeName": "com.google.sleep.segment"}],
                "startTimeMillis": sleep_start_ms,
                "endTimeMillis": end_ms,
            }
            sl_resp = requests.post(
                "https://www.googleapis.com/fitness/v1/users/me/dataset:aggregate",
                headers=headers,
                json=sleep_body,
                timeout=10,
            )
            if sl_resp.status_code == 200:
                for b in sl_resp.json().get("bucket", []):
                    for ds in b.get("dataset", []):
                        for p in ds.get("point", []):
                            val = p.get("value", [{}])[0].get("intVal", 0)
                            if val in (2, 4, 5, 6):
                                s_ns = int(p.get("startTimeNanos", 0))
                                e_ns = int(p.get("endTimeNanos", 0))
                                dur_m = (e_ns - s_ns) / 60000000000
                                end_local = datetime.fromtimestamp(e_ns / 1e9, tz=local_tz)
                                if end_local.date() == now_local.date() and dur_m > 0:
                                    sleep_minutes += int(dur_m)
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
