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


# ---------------- SESSION DEFAULTS ----------------
if "turno_sel" not in st.session_state:
    st.session_state["turno_sel"] = detect_current_shift()
if "sup_saliente" not in st.session_state:
    st.session_state["sup_saliente"] = "Ing. Angelo"
if "active_mode" not in st.session_state:
    st.session_state["active_mode"] = "entregar"


# ---------------- SIDEBAR (ADMIN / CONFIG ONLY) ----------------
with st.sidebar:
    st.subheader("Ajustes", anchor=False)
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
        for k in ("pending_audit", "last_audio_hash"):
            st.session_state.pop(k, None)
        st.toast("Datos de ejemplo reiniciados", icon=":material/restart_alt:")
        st.rerun()

    st.caption("Entorno de demostración con datos simulados (NDA-safe).")


# ---------------- DATA LOAD ----------------
api_key = resolve_api_key()
open_events = db.get_open_events()
chronic_alerts = db.get_chronic_alerts(min_occurrences=2)
latest_shift = db.get_latest_shift()
open_count = len(open_events)


# ---------------- COMPACT HEADER ----------------
with st.container(horizontal=True, vertical_alignment="center"):
    st.title("Relevo de turno", anchor=False)
    with st.popover("", icon=":material/tune:", help="Cambiar turno o supervisor"):
        st.session_state["turno_sel"] = st.selectbox(
            "Turno",
            ["Día (06:00 - 18:00)", "Noche (18:00 - 06:00)"],
            index=0 if "Día" in st.session_state["turno_sel"] else 1,
        )
        st.session_state["sup_saliente"] = st.text_input(
            "Supervisor", value=st.session_state["sup_saliente"]
        )

st.caption(f"{st.session_state['turno_sel']} · {st.session_state['sup_saliente']}")


# ---------------- PRIMARY MODE SWITCH (STABLE KEYS) ----------------
def format_mode(option: str) -> str:
    if option == "entregar":
        return ":material/mic: Entregar"
    return (
        f":material/inbox: Recibir ({open_count})"
        if open_count > 0
        else ":material/inbox: Recibir"
    )


mode = st.segmented_control(
    "Modo de relevo",
    options=["entregar", "recibir"],
    format_func=format_mode,
    key="active_mode",
    width="stretch",
    label_visibility="collapsed",
)

st.space("small")

# ==============================================================================
# MODE 1: ENTREGAR TURNO (VOICE FIRST + INSTANT 1-TAP EXAMPLES + EDITABLE PREVIEW)
# ==============================================================================
if mode == "entregar":
    audio_val = st.audio_input(
        "Dicta tu nota de salida (30–45 seg, habla natural)",
        key="live_audio_input",
    )
    if audio_val is not None:
        audio_bytes = audio_val.getvalue()
        audio_hash = hashlib.sha256(audio_bytes).hexdigest()
        if st.session_state.get("last_audio_hash") != audio_hash:
            if not api_key:
                st.warning(
                    "Agrega tu `GEMINI_API_KEY` en el menú lateral para procesar voz en vivo, o prueba un ejemplo abajo.",
                    icon=":material/key:",
                )
            else:
                with st.spinner("Estructurando relevo..."):
                    res = auditor.audit_audio_with_gemini(
                        audio_bytes, "audio/wav", api_key
                    )
                    st.session_state["pending_audit"] = res.model_dump()
                    st.session_state["last_audio_hash"] = audio_hash

    # Discreet 1-tap sample scenarios right below the mic
    st.caption("O prueba al instante con un audio simulado:")
    demo_keys = list(auditor.DEMO_SCENARIOS.keys())
    with st.container(horizontal=True):
        short_labels = ["Ejemplo: Turno noche", "Ejemplo: PTAR"]
        for idx, sc_key in enumerate(demo_keys):
            btn_label = short_labels[idx] if idx < len(short_labels) else sc_key
            if st.button(
                btn_label,
                icon=":material/play_arrow:",
                key=f"demo_quick_{idx}",
                width="content",
            ):
                st.session_state["pending_audit"] = auditor.DEMO_SCENARIOS[sc_key][
                    "offline_result"
                ].model_dump()

    # Editable Audit Preview Card
    if "pending_audit" in st.session_state:
        audit_data = st.session_state["pending_audit"]
        with st.container(border=True):
            st.subheader("Revisa antes de entregar", anchor=False)
            edited_summary = st.text_area(
                "Estado operativo actual",
                value=audit_data["resumen_ejecutivo"],
                height=78,
            )

            st.caption("Novedades detectadas (puedes corregir cualquier celda):")
            edited_novedades = st.data_editor(
                audit_data["novedades"],
                width="stretch",
                hide_index=True,
                num_rows="dynamic",
                alt="Novedades extraídas editables",
                column_config={
                    "equipo": st.column_config.TextColumn("Equipo", width="medium"),
                    "categoria": st.column_config.SelectboxColumn(
                        "Tipo",
                        options=["medida_temporal", "falla_abierta", "kpi_desvio", "resuelto"],
                        width="small",
                    ),
                    "descripcion": st.column_config.TextColumn("Detalle", width="large"),
                    "severidad": st.column_config.SelectboxColumn(
                        "Riesgo", options=["alta", "media", "baja"], width="small"
                    ),
                    "es_temporal": st.column_config.CheckboxColumn("Temporal", width="small"),
                },
            )

            if audit_data["brechas_detectadas"]:
                st.caption("Puntos por aclarar:")
                for b in audit_data["brechas_detectadas"]:
                    st.markdown(f"- :orange[:material/help:] {b}")

            st.space("small")
            with st.container(horizontal=True):
                if st.button(
                    "Confirmar entrega",
                    icon=":material/send:",
                    type="primary",
                    width="stretch",
                ):
                    clean_items = [
                        row for row in edited_novedades if row.get("equipo") and row.get("descripcion")
                    ]
                    db.save_shift_and_events(
                        turno=st.session_state["turno_sel"],
                        supervisor_saliente=st.session_state["sup_saliente"],
                        resumen_ejecutivo=edited_summary.strip() or audit_data["resumen_ejecutivo"],
                        transcripcion=audit_data["transcripcion"],
                        brechas_json=json.dumps(
                            audit_data["brechas_detectadas"], ensure_ascii=False
                        ),
                        novedades=clean_items,
                    )
                    st.session_state.pop("pending_audit", None)
                    st.session_state["active_mode"] = "recibir"
                    st.toast("Relevo entregado al tablero", icon=":material/check_circle:")
                    st.rerun()
                if st.button("Descartar", width="content"):
                    st.session_state.pop("pending_audit", None)
                    st.rerun()

# ==============================================================================
# MODE 2: RECIBIR TURNO (INHERITED RISKS + SIGN-OFF + HISTORY)
# ==============================================================================
else:
    if latest_shift and not latest_shift["aceptado_en"]:
        with st.container(border=True):
            with st.container(horizontal=True, vertical_alignment="center"):
                st.caption(
                    f"Relevo entrante · {latest_shift['turno']} ({latest_shift['supervisor_saliente']})"
                )
                if latest_shift.get("transcripcion"):
                    with st.popover("Dictado", icon=":material/subject:"):
                        st.write(latest_shift["transcripcion"])
            st.write(latest_shift["resumen_ejecutivo"])
            if st.button(
                "Aceptar relevo",
                icon=":material/verified:",
                type="primary",
                width="stretch",
            ):
                db.accept_handover(
                    latest_shift["id"], st.session_state["sup_saliente"]
                )
                st.toast("Relevo aceptado", icon=":material/verified:")
                st.rerun()
    elif latest_shift:
        st.caption(
            f"Último relevo aceptado por {latest_shift['supervisor_entrante']} ({latest_shift['aceptado_en']})."
        )

    if chronic_alerts:
        for al in chronic_alerts:
            st.warning(
                f"Falla repetida en **{al['turnos_distintos']} turnos** ({al['total_reportes']} reportes). Requiere análisis causa raíz.",
                title=f"Recurrencia: {al['equipo']}",
                icon=":material/repeat:",
            )

    if not open_events:
        st.success(
            "No hay medidas temporales ni fallas abiertas.",
            icon=":material/check_circle:",
        )
    else:
        for ev in open_events:
            with st.container(border=True):
                c_txt, c_act = st.columns([3.4, 1], vertical_alignment="center")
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
                        else "Turno reciente"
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
                        db.close_event(ev["id"], st.session_state["sup_saliente"])
                        st.toast(f"{ev['equipo']} cerrado", icon=":material/check:")
                        st.rerun()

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
