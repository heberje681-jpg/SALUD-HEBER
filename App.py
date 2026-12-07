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

# Metadatos PWA móvil
components.html("""
<script>
    const doc = window.parent.document;
    const metaTags = [
        { name: "apple-mobile-web-app-capable", content: "yes" },
        { name: "apple-mobile-web-app-status-bar-style", content: "black-translucent" },
        { name: "apple-mobile-web-app-title", content: "WHOOP" },
        { name: "mobile-web-app-capable", content: "yes" },
        { name: "theme-color", content: "#050608" }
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
        background-color: #050608 !important;
    }
    .block-container {
        padding: 0 !important;
        margin: 0 auto !important;
        max-width: 440px !important;
    }
    iframe {
        border: none !important;
        width: 100% !important;
        display: block !important;
    }
    div[data-testid="stExpander"] {
        background-color: #0e1015 !important;
        border: 1px solid rgba(255,255,255,0.08) !important;
        border-radius: 16px !important;
        margin: 0 16px 80px 16px !important;
    }
</style>
""", unsafe_allow_html=True)

def main():
    today_str = datetime.now().strftime("%Y-%m-%d")
    
    # 1. Leer Journal guardado hoy en BD
    saved_journal = get_journal_for_date(today_str, st.secrets)

    # 2. Extraer datos reales (Webhook directo o Google Fit API)
    raw_data = fetch_live_wearable_data(st.secrets, st.query_params)

    # 3. Calcular fisiología completa combinando reloj + Journal RPE
    phys = compute_physiology(raw_data, journal=saved_journal, chronological_age=23.0)
    today_payload = {**raw_data, **phys, **saved_journal}

    # 4. Guardar automáticamente en Neon PostgreSQL / SQLite si hay actividad o conexión
    if raw_data.get("is_connected") or saved_journal.get("muscular_rpe", 0) > 0:
        upsert_daily_record({
            **today_payload,
            "activities_json": json.dumps(raw_data.get("activities", []))
        }, st.secrets)

    # 5. Consultar historial y promedios acumulados
    history_records = get_all_history(st.secrets)
    averages = get_historical_averages(st.secrets)

    full_state = {
        "today": today_payload,
        "journal": saved_journal,
        "history": history_records,
        "averages": averages
    }

    # 6. Renderizar Dashboard Principal
    html_template = Path("templates/whoop_ui.html").read_text(encoding="utf-8")
    rendered_html = html_template.replace("__PAYLOAD_JSON__", json.dumps(full_state))
    components.html(rendered_html, height=840, scrolling=True)

    # 7. Daily Journal Rápido (Para registrar carga muscular de pesas y suplementación)
    with st.expander("➕ Daily Journal • Registrar Pesas (RPE) y Hábitos de Hoy", expanded=False):
        with st.form("journal_form"):
            rpe_val = st.slider("Intensidad Muscular en Pesas (RPE 0 = Descanso, 10 = Al fallo)", 0, 10, saved_journal["muscular_rpe"])
            c1, c2, c3 = st.columns(3)
            with c1:
                cr = st.checkbox("Creatina", value=bool(saved_journal["creatine"]))
            with c2:
                pr = st.checkbox("Proteína", value=bool(saved_journal["protein"]))
            with c3:
                cf = st.checkbox("Cafeína tarde", value=bool(saved_journal["caffeine_late"]))
            if st.form_submit_button("Guardar en Historial", use_container_width=True):
                new_j = {
                    "muscular_rpe": rpe_val,
                    "creatine": int(cr),
                    "protein": int(pr),
                    "caffeine_late": int(cf)
                }
                updated_phys = compute_physiology(raw_data, journal=new_j, chronological_age=23.0)
                upsert_daily_record({
                    **raw_data,
                    **updated_phys,
                    **new_j,
                    "activities_json": json.dumps(raw_data.get("activities", []))
                }, st.secrets)
                st.rerun()

if __name__ == "__main__":
    main()
