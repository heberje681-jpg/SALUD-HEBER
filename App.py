import streamlit as st
import streamlit.components.v1 as components
import json
from pathlib import Path
from extractor import fetch_from_google_fit, parse_mi_fitness_export, get_empty_state
from analytics import compute_physiology

st.set_page_config(
    page_title="WHOOP AI",
    page_icon="⚡",
    layout="centered",
    initial_sidebar_state="collapsed"
)

# Metadatos PWA para instalar como App nativa en Android/iOS sin barra de navegador
components.html("""
<script>
    const doc = window.parent.document;
    const tags = [
        { name: "apple-mobile-web-app-capable", content: "yes" },
        { name: "apple-mobile-web-app-status-bar-style", content: "black-translucent" },
        { name: "apple-mobile-web-app-title", content: "WHOOP" },
        { name: "mobile-web-app-capable", content: "yes" },
        { name: "theme-color", content: "#060709" }
    ];
    tags.forEach(t => {
        if (!doc.querySelector(`meta[name="${t.name}"]`)) {
            const el = doc.createElement('meta');
            el.name = t.name;
            el.content = t.content;
            doc.head.appendChild(el);
        }
    });
</script>
""", height=0, width=0)

# Ocultar márgenes y barras de Streamlit
st.markdown("""
<style>
    #MainMenu, footer, header { visibility: hidden; }
    .stApp { background-color: #060709; }
    .block-container { padding: 0 !important; max-width: 100% !important; }
    iframe { border: none !important; }
</style>
""", unsafe_allow_html=True)

def main():
    # 1. Intentar extracción automática desde Google Fit API (sincronizado con Mi Fitness)
    raw_data = fetch_from_google_fit(st.secrets)

    # 2. Si no hay API configurada aún, iniciar en ceros y permitir subir export de Mi Fitness
    if not raw_data:
        raw_data = get_empty_state()

    # Permitir carga directa de archivo exportado de Mi Fitness / Zepp Life desde un discreto expander
    with st.expander("⚙️ Sincronización Mi Fitness / Xiaomi (Opcional si aún no configuras API)", expanded=False):
        uploaded = st.file_uploader("Sube el ZIP o CSV exportado desde Mi Fitness / Zepp Life", type=["zip", "csv"])
        if uploaded is not None:
            raw_data = parse_mi_fitness_export(uploaded)

    # 3. Calcular fisiología completa
    phys = compute_physiology(raw_data, chronological_age=23.0)

    # 4. Combinar payload y renderizar la UI HTML/JS idéntica a Whoop
    payload = {**raw_data, **phys}
    html_template = Path("templates/whoop_ui.html").read_text(encoding="utf-8")
    rendered_html = html_template.replace("__PAYLOAD_JSON__", json.dumps(payload))

    components.html(rendered_html, height=1120, scrolling=True)

if __name__ == "__main__":
    main()
