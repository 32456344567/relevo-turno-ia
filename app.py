from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime

import streamlit as st
from dotenv import load_dotenv

import auditor
import db

load_dotenv()

st.set_page_config(
    page_title="Relevo de turno",
    page_icon=":material/mic:",
    layout="centered",
    initial_sidebar_state="collapsed",
)

db.init_db()
db.seed_demo_data_if_empty()


def resolve_api_key() -> str:
    """Read API key from session, Streamlit secrets, or environment."""
    if st.session_state.get("user_api_key"):
        return st.session_state["user_api_key"].strip()
    try:
        if "GEMINI_API_KEY" in st.secrets:
            return str(st.secrets["GEMINI_API_KEY"]).strip()
    except Exception:
        pass
    return os.getenv("GEMINI_API_KEY", "").strip()


def detect_current_shift() -> str:
    hour = datetime.now().hour
    return "Día (06:00 - 18:00)" if 6 <= hour < 18 else "Noche (18:00 - 06:00)"


# ---------------- SIDEBAR (ADMIN / CONFIG ONLY) ----------------
with st.sidebar:
    st.subheader("Ajustes técnicos", anchor=False)
    api_key = resolve_api_key()
    if api_key:
        st.badge("Gemini conectado", icon=":material/check_circle:", color="green")
    else:
        st.badge("Sin API key", icon=":material/key:", color="orange")

    manual_key = st.text_input(
        "GEMINI_API_KEY",
        type="password",
        placeholder="AIza...",
        help="Opcional en sesión. En Streamlit Cloud se guarda en Secrets.",
    )
    if manual_key:
        st.session_state["user_api_key"] = manual_key
        api_key = manual_key.strip()

    st.space("small")
    if st.button(
        "Reiniciar datos de ejemplo",
        icon=":material/restart_alt:",
        width="stretch",
    ):
        db.reset_demo_db()
        for k in ("pending_audit", "pending_source", "last_audio_hash"):
            st.session_state.pop(k, None)
        st.rerun()

    st.caption("Datos 100% simulados (NDA-safe).")


# ---------------- HEADER (MOBILE-FIRST) ----------------
api_key = resolve_api_key()
auto_shift = detect_current_shift()

head_left, head_right = st.columns([2.2, 1], vertical_alignment="center")
with head_left:
    st.title("Relevo de turno", anchor=False)
with head_right:
    demo_mode = st.toggle("Modo demo", value=False, help="Simula audios con 1 clic")

with st.popover(
    f":material/schedule: {auto_shift} · Sup. en turno",
    width="stretch",
):
    turno_sel = st.selectbox(
        "Turno saliente",
        ["Día (06:00 - 18:00)", "Noche (18:00 - 06:00)"],
        index=0 if "Día" in auto_shift else 1,
    )
    sup_saliente = st.text_input("Tu nombre", value="Ing. Angelo")

# ---------------- 1. CAPTURE (ZERO FRICTION) ----------------
if not demo_mode:
    audio_val = st.audio_input(
        "Dicta tu relevo en 30 seg (sin orden, habla natural)",
        key="live_audio_input",
    )
    if audio_val is not None:
        audio_bytes = audio_val.getvalue()
        audio_hash = hashlib.sha256(audio_bytes).hexdigest()
        if st.session_state.get("last_audio_hash") != audio_hash:
            if not api_key:
                st.warning(
                    "Configura tu `GEMINI_API_KEY` en el menú lateral para procesar voz en vivo, o activa **Modo demo** arriba.",
                    icon=":material/key:",
                )
            else:
                with st.spinner("Auditando audio..."):
                    res = auditor.audit_audio_with_gemini(audio_bytes, "audio/wav", api_key)
                    st.session_state["pending_audit"] = res.model_dump()
                    st.session_state["pending_source"] = "Audio en vivo"
                    st.session_state["last_audio_hash"] = audio_hash
else:
    with st.container(border=True):
        st.caption("Prueba instantánea sin micrófono (elige un escenario):")
        for idx, (label, sc) in enumerate(auditor.DEMO_SCENARIOS.items()):
            if st.button(
                label,
                icon=":material/play_arrow:",
                key=f"demo_btn_{idx}",
                width="stretch",
            ):
                st.session_state["pending_audit"] = sc["offline_result"].model_dump()
                st.session_state["pending_source"] = "Simulación 1 clic"

# ---------------- 2. AUDIT RESULT & 1-TAP PUBLISH ----------------
if "pending_audit" in st.session_state:
    audit_data = st.session_state["pending_audit"]
    with st.container(border=True):
        st.markdown("**Resumen listo para entregar**")
        st.info(audit_data["resumen_ejecutivo"], icon=":material/fact_check:")

        for item in audit_data["novedades"]:
            if item["es_temporal"]:
                badge = ":red-badge[Temporal]"
            elif item["categoria"] == "falla_abierta":
                badge = ":orange-badge[Falla]"
            else:
                badge = ":blue-badge[KPI]"
            st.markdown(f"- **{item['equipo']}** {badge} — {item['descripcion']}")

        if audit_data["brechas_detectadas"]:
            st.caption("Dudas detectadas antes de entregar:")
            for b in audit_data["brechas_detectadas"]:
                st.warning(b, icon=":material/help:")

        act_c1, act_c2 = st.columns([2.2, 1])
        with act_c1:
            if st.button(
                "Confirmar y entregar turno",
                icon=":material/send:",
                type="primary",
                width="stretch",
            ):
                db.save_shift_and_events(
                    turno=turno_sel,
                    supervisor_saliente=sup_saliente,
                    resumen_ejecutivo=audit_data["resumen_ejecutivo"],
                    transcripcion=audit_data["transcripcion"],
                    brechas_json=json.dumps(
                        audit_data["brechas_detectadas"], ensure_ascii=False
                    ),
                    novedades=audit_data["novedades"],
                )
                for k in ("pending_audit", "pending_source"):
                    st.session_state.pop(k, None)
                st.rerun()
        with act_c2:
            if st.button("Descartar", width="stretch"):
                for k in ("pending_audit", "pending_source"):
                    st.session_state.pop(k, None)
                st.rerun()


# ---------------- 3. INHERITED URGENT STATE ----------------
open_events = db.get_open_events()
chronic_alerts = db.get_chronic_alerts(min_occurrences=2)
latest_shift = db.get_latest_shift()

st.space("small")
st.subheader("Recibido del turno anterior", anchor=False)

if chronic_alerts:
    for al in chronic_alerts:
        st.warning(
            f"Falla repetida en **{al['turnos_distintos']} turnos** ({al['total_reportes']} reportes). Escalar a Mantenimiento.",
            title=f"Falla crónica: {al['equipo']}",
            icon=":material/repeat:",
        )

if not open_events:
    st.success(
        "Sin medidas temporales ni pendientes abiertos.",
        icon=":material/check_circle:",
    )
else:
    for ev in open_events:
        with st.container(border=True):
            c_txt, c_act = st.columns([3.2, 1], vertical_alignment="center")
            with c_txt:
                badge = (
                    ":red-badge[Medida temporal]"
                    if ev["es_temporal"]
                    else (
                        ":blue-badge[KPI]"
                        if ev["categoria"] == "kpi_desvio"
                        else ":orange-badge[Falla]"
                    )
                )
                rollover = (
                    f"Arrastrado {ev['turnos_arrastrados']} turno(s)"
                    if ev["turnos_arrastrados"] > 0
                    else "Último turno"
                )
                st.markdown(f"**{ev['equipo']}** {badge}")
                st.write(ev["descripcion"])
                st.caption(f"{rollover} · {ev['supervisor_saliente']}")
            with c_act:
                if st.button(
                    "Cerrar",
                    icon=":material/check:",
                    key=f"close_{ev['id']}",
                    width="stretch",
                ):
                    db.close_event(ev["id"], "Supervisor entrante")
                    st.rerun()

if latest_shift and not latest_shift["aceptado_en"]:
    with st.container(border=True):
        st.caption(f"Último relevo ({latest_shift['turno']}) pendiente de confirmación")
        st.write(latest_shift["resumen_ejecutivo"])
        if st.button(
            "Aceptar relevo",
            icon=":material/verified:",
            width="stretch",
        ):
            db.accept_handover(latest_shift["id"], sup_saliente)
            st.rerun()
elif latest_shift:
    st.caption(
        f"Último relevo aceptado por {latest_shift['supervisor_entrante']} ({latest_shift['aceptado_en']})."
    )


# ---------------- 4. HISTORY (LAZY LOADED) ----------------
history_exp = st.expander("Historial reciente", expanded=False, on_change="rerun")
if history_exp.open:
    shifts = db.get_recent_shifts(limit=10)
    st.dataframe(
        [
            {
                "Fecha": s["fecha"],
                "Turno": s["turno"],
                "Saliente": s["supervisor_saliente"],
                "Estado": s["aceptado_en"] or "Pendiente",
                "Resumen": s["resumen_ejecutivo"],
            }
            for s in shifts
        ],
        width="stretch",
        hide_index=True,
        alt="Historial reciente de relevos de turno",
    )
