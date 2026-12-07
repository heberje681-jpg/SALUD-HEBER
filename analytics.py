def compute_physiology(raw, chronological_age=23.0):
    if not raw.get("is_connected"):
        return {
            "strain": 0.0,
            "recovery": 0,
            "bio_age": 0.0,
            "age_diff": 0.0,
            "pace_of_aging": 1.0,
            "stress_score": 0.0,
            "stress_label": "SIN DATOS",
            "coach_title": "Esperando sincronización de Mi Band",
            "coach_msg": "Conecta tu API de Google Fit en Secrets o sube el archivo exportado de Mi Fitness para calcular tus métricas reales."
        }

    # 1. STRAIN (Escala logarítmica 0.0 - 21.0)
    base_load = (raw["steps"] / 1000.0) * 2.4
    workout_load = sum([a["duration"] * (a["avg_hr"] / 100.0) for a in raw["activities"]])
    total_load = base_load + workout_load
    strain = round(min(21.0, (total_load ** 0.5) * 1.2), 1) if total_load > 0 else 0.0

    # 2. RECOVERY (0% - 100%)
    if raw["sleep_score"] > 0:
        rhr_penalty = max(0.0, (raw["rhr"] - 54) * 1.5) if raw["rhr"] > 0 else 0.0
        recovery = max(1, min(100, int(raw["sleep_score"] - rhr_penalty)))
    else:
        recovery = 0

    # 3. HEALTHSPAN / WHOOP AGE (Edad Biológica)
    if raw["rhr"] > 0:
        vo2 = raw.get("vo2_max", 47.0) or 47.0
        age_offset = (46.0 - vo2) * 0.18 + (raw["rhr"] - 58) * 0.14 - (len(raw["activities"]) * 0.15)
        bio_age = round(max(17.5, chronological_age + age_offset), 1)
        age_diff = round(chronological_age - bio_age, 1)
        pace = round(max(0.5, min(1.5, 1.0 - (age_diff * 0.05))), 1)
    else:
        bio_age = 0.0
        age_diff = 0.0
        pace = 1.0

    # 4. STRESS MONITOR (0.0 - 3.0)
    if raw["rhr"] > 0:
        stress_score = round(min(3.0, max(0.4, (raw["rhr"] - 42) / 18.0 + (strain / 25.0))), 1)
        stress_label = "LOW" if stress_score < 1.2 else ("MEDIUM" if stress_score < 2.2 else "HIGH")
    else:
        stress_score = 0.0
        stress_label = "OFFLINE"

    # 5. COACH / DAILY OUTLOOK
    if recovery == 0:
        coach_title = "Sincronización parcial detectada"
        coach_msg = "Se detectaron pasos/actividad, pero falta el registro de sueño de anoche en Mi Fitness."
    elif recovery >= 67:
        coach_title = "En Verde • Óptimo para Rendir"
        coach_msg = f"Recuperación al {recovery}% con RHR en {raw['rhr']} bpm. Tu sistema nervioso está listo para máxima intensidad."
    elif recovery >= 34:
        coach_title = "En Amarillo • Esfuerzo Moderado"
        coach_msg = f"Recuperación al {recovery}%. Puedes entrenar fuerte, pero respeta los tiempos de descanso y prioriza hidratación."
    else:
        coach_title = "En Rojo • Prioriza Recuperación"
        coach_msg = f"Recuperación baja ({recovery}%). El esfuerzo acumulado requiere descanso activo y dormir al menos 8 horas hoy."

    return {
        "strain": strain,
        "recovery": recovery,
        "bio_age": bio_age,
        "age_diff": age_diff,
        "pace_of_aging": pace,
        "stress_score": stress_score,
        "stress_label": stress_label,
        "coach_title": coach_title,
        "coach_msg": coach_msg
    }
