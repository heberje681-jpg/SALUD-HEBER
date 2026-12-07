def compute_physiology(raw, journal=None, chronological_age=23.0):
    journal = journal or {"muscular_rpe": 0, "creatine": 0, "protein": 0, "caffeine_late": 0}
    rpe = int(journal.get("muscular_rpe", 0))
    creatine = int(journal.get("creatine", 0))
    protein = int(journal.get("protein", 0))
    caffeine_late = int(journal.get("caffeine_late", 0))

    has_any_data = raw.get("is_connected") or rpe > 0 or creatine > 0 or protein > 0

    if not has_any_data:
        return {
            "strain": 0.0,
            "cardio_strain": 0.0,
            "muscular_strain": 0.0,
            "recovery": 0,
            "bio_age": 0.0,
            "age_diff": 0.0,
            "pace_of_aging": 1.0,
            "stress_score": 0.0,
            "stress_label": "OFFLINE",
            "target_strain_min": 0.0,
            "target_strain_max": 0.0,
            "sleep_need_hours": 8.0,
            "coach_title": "Esperando conexión con Mi Band",
            "coach_msg": "Configura tus Secrets o registra tu sesión de fuerza en el botón '+' para iniciar."
        }

    # 1. STRAIN DUAL (Cardiovascular por FC + Carga Muscular RPE por pesas en casa)
    base_load = (raw.get("steps", 0) / 1000.0) * 2.4
    workout_load = sum([a["duration"] * (a["avg_hr"] / 100.0) for a in raw.get("activities", [])])
    cardio_strain = round(min(21.0, ((base_load + workout_load) ** 0.5) * 1.2), 1) if (base_load + workout_load) > 0 else 0.0
    
    # Compensación muscular: RPE 1-10 aporta carga mecánica cuando la pulsera no detecta pesas
    muscular_load = (rpe ** 1.45) * 3.8 if rpe > 0 else 0.0
    muscular_strain = round(min(21.0, (muscular_load ** 0.5) * 1.15), 1) if muscular_load > 0 else 0.0
    
    combined_load = base_load + workout_load + muscular_load
    strain = round(min(21.0, (combined_load ** 0.5) * 1.2), 1) if combined_load > 0 else 0.0

    # 2. RECOVERY (0% - 100% con ajuste por suplementación/hábitos del Journal)
    if raw.get("sleep_score", 0) > 0:
        rhr_penalty = max(0.0, (raw["rhr"] - 54) * 1.5) if raw.get("rhr", 0) > 0 else 0.0
        habit_bonus = (2 if creatine else 0) + (2 if protein else 0) - (4 if caffeine_late else 0)
        recovery = max(1, min(100, int(raw["sleep_score"] - rhr_penalty + habit_bonus)))
    else:
        recovery = 0

    # 3. HEALTHSPAN / WHOOP AGE
    if raw.get("rhr", 0) > 0:
        vo2 = raw.get("vo2_max", 47.0) or 47.0
        age_offset = (46.0 - vo2) * 0.18 + (raw["rhr"] - 58) * 0.14 - (len(raw.get("activities", [])) * 0.15)
        bio_age = round(max(17.5, chronological_age + age_offset), 1)
        age_diff = round(chronological_age - bio_age, 1)
        pace = round(max(0.5, min(1.5, 1.0 - (age_diff * 0.05))), 1)
    else:
        bio_age = 0.0
        age_diff = 0.0
        pace = 1.0

    # 4. STRESS MONITOR
    if raw.get("rhr", 0) > 0:
        stress_score = round(min(3.0, max(0.4, (raw["rhr"] - 42) / 18.0 + (strain / 25.0))), 1)
        stress_label = "LOW" if stress_score < 1.2 else ("MEDIUM" if stress_score < 2.2 else "HIGH")
    else:
        stress_score = 0.0
        stress_label = "OFFLINE"

    # 5. PLANNER & COACH
    if recovery >= 67:
        t_min, t_max = 14.0, 18.5
        coach_title = "En Verde • Día de Máximo Rendimiento"
        coach_msg = f"Recuperación al {recovery}% (RHR {raw['rhr']} bpm). Luz verde para intensidad alta o sobrecarga progresiva."
    elif recovery >= 34:
        t_min, t_max = 9.0, 13.9
        coach_title = "En Amarillo • Carga Controlada"
        coach_msg = f"Recuperación al {recovery}%. Cumple tu sesión programada cuidando descansos e hidratación."
    elif recovery > 0:
        t_min, t_max = 0.0, 7.5
        coach_title = "En Rojo • Prioriza Descanso"
        coach_msg = f"Recuperación baja ({recovery}%). Fatiga elevada; opta por movilidad ligera y dormir temprano."
    else:
        t_min, t_max = 10.0, 14.5
        coach_title = "Registro Activo • Falta Sueño"
        coach_msg = "Carga física registrada. Sincroniza el sueño de Mi Fitness para calcular tu porcentaje de recuperación."

    sleep_need = round(7.5 + (strain * 0.08), 1)

    return {
        "strain": strain,
        "cardio_strain": cardio_strain,
        "muscular_strain": muscular_strain,
        "recovery": recovery,
        "bio_age": bio_age,
        "age_diff": age_diff,
        "pace_of_aging": pace,
        "stress_score": stress_score,
        "stress_label": stress_label,
        "target_strain_min": t_min,
        "target_strain_max": t_max,
        "sleep_need_hours": sleep_need,
        "coach_title": coach_title,
        "coach_msg": coach_msg
    }
