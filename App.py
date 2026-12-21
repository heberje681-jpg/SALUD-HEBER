import streamlit as st
import streamlit.components.v1 as components
import json
from datetime import datetime
from pathlib import Path
from extractor import fetch_live_wearable_data
from analytics import compute_physiology
from database import upsert_daily_record, get_all_history, get_historical_averages, get_journal_for_date

st.set_page_config(
    page_title="WHOOP",
    page_icon="⚡",
    layout="centered",
    initial_sidebar_state="collapsed"
)

components.html("""
<script>
    const doc = window.parent.document;
    const metaTags = [
        { name: "apple-mobile-web-app-capable", content: "yes" },
        { name: "apple-mobile-web-app-status-bar-style", content: "black-translucent" },
        { name: "apple-mobile-web-app-title", content: "WHOOP" },
        { name: "mobile-web-app-capable", content: "yes" },
        { name: "theme-color", content: "#040507" }
    ];
    metaTags.forEach(m => {
        if (!doc.querySelector(`meta[name="${m.name}"]`)) {
            const el = doc.createElement('meta');
            el.name = m.name;
            el.content = m.content;
            doc.head.appendChild(el);
        }
    });
</script>
""", height=0, width=0)

st.markdown("""
<style>
    #MainMenu, footer, header, [data-testid="stToolbar"], [data-testid="stDecoration"] {
        display: none !important;
    }
    .stApp {
        background-color: #040507 !important;
    }
    .block-container {
        padding: 0 !important;
        margin: 0 !important;
        max-width: 100% !important;
    }
    iframe {
        border: none !important;
        width: 100% !important;
        display: block !important;
    }
</style>
""", unsafe_allow_html=True)


def _get_saved_today_record(history_records, today_str):
    """Busca el registro guardado de hoy en Neon PostgreSQL."""
    for rec in (history_records or []):
        if str(rec.get("date", ""))[:10] == today_str:
            return rec
    return {}


def main():
    today_str = datetime.now().strftime("%Y-%m-%d")
    raw_data = fetch_live_wearable_data(st.secrets, st.query_params)
    saved_journal = get_journal_for_date(today_str, st.secrets)
    history_records = get_all_history(st.secrets)
    saved_today = _get_saved_today_record(history_records, today_str)

    # 1. Detectar si esta petición viene del webhook de MacroDroid
    expected_key = st.secrets.get("webhook", {}).get("api_key", "")
    incoming_key = st.query_params.get("key", "")
    is_webhook_call = bool(expected_key and incoming_key == expected_key and "rhr" in st.query_params)

    # 2. Proteger RHR (y pasos/calorías/sueño): si Google Fit manda 0 pero Neon ya tiene un valor real hoy, conservarlo
    if not is_webhook_call:
        if (raw_data.get("rhr", 0) or 0) <= 0 and (saved_today.get("rhr", 0) or 0) > 0:
            raw_data["rhr"] = saved_today["rhr"]
            if not raw_data.get("source") or "Google Fit" in str(raw_data.get("source", "")):
                raw_data["source"] = "Google Fit + Webhook (Neon)"
        if (raw_data.get("steps", 0) or 0) <= 0 and (saved_today.get("steps", 0) or 0) > 0:
            raw_data["steps"] = saved_today["steps"]
        if (raw_data.get("active_calories", 0) or 0) <= 0 and (saved_today.get("active_calories", 0) or 0) > 0:
            raw_data["active_calories"] = saved_today["active_calories"]
        if (raw_data.get("sleep_hours", 0) or 0) <= 0 and (saved_today.get("sleep_hours", 0) or 0) > 0:
            raw_data["sleep_hours"] = saved_today["sleep_hours"]
    else:
        # Si viene de MacroDroid, asegurar que no borre pasos/calorías/sueño que ya estaban hoy en Neon
        if (raw_data.get("steps", 0) or 0) <= 0 and (saved_today.get("steps", 0) or 0) > 0:
            raw_data["steps"] = saved_today["steps"]
        if (raw_data.get("active_calories", 0) or 0) <= 0 and (saved_today.get("active_calories", 0) or 0) > 0:
            raw_data["active_calories"] = saved_today["active_calories"]
        if (raw_data.get("sleep_hours", 0) or 0) <= 0 and (saved_today.get("sleep_hours", 0) or 0) > 0:
            raw_data["sleep_hours"] = saved_today["sleep_hours"]

    # 3. Capturar guardado desde el Bottom-Sheet nativo HTML
    if st.query_params.get("save_journal") == "1":
        new_j = {
            "muscular_rpe": int(st.query_params.get("rpe", 0)),
            "creatine": int(st.query_params.get("cr", 0)),
            "protein": int(st.query_params.get("pr", 0)),
            "caffeine_late": int(st.query_params.get("cf", 0))
        }
        updated_phys = compute_physiology(raw_data, journal=new_j, chronological_age=23.0)
        upsert_daily_record({
            **raw_data,
            **updated_phys,
            **new_j,
            "activities_json": json.dumps(raw_data.get("activities", []))
        }, st.secrets)
        st.query_params.clear()
        st.rerun()

    phys = compute_physiology(raw_data, journal=saved_journal, chronological_age=23.0)
    today_payload = {**raw_data, **phys, **saved_journal}

    # 4. Guardar siempre que haya webhook válido, conexión real o journal capturado
    if is_webhook_call or raw_data.get("is_connected") or saved_journal.get("muscular_rpe", 0) > 0:
        upsert_daily_record({
            **today_payload,
            "activities_json": json.dumps(raw_data.get("activities", []))
        }, st.secrets)
        # Refrescar historial después de guardar el webhook para que el UI muestre el dato al instante
        if is_webhook_call:
            history_records = get_all_history(st.secrets)

    averages = get_historical_averages(st.secrets)

    full_state = {
        "today": today_payload,
        "journal": saved_journal,
        "history": history_records,
        "averages": averages
    }

    html_template = Path("templates/whoop_ui.html").read_text(encoding="utf-8")
    rendered_html = html_template.replace("__PAYLOAD_JSON__", json.dumps(full_state))
    components.html(rendered_html, height=1060, scrolling=True)


if __name__ == "__main__":
    main()
