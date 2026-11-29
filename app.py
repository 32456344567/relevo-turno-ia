from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime

import streamlit as st
from dotenv import load_dotenv

import auditor
import db
import exporter

load_dotenv()

st.set_page_config(
    page_title="Relevo de turno",
    page_icon=":material/precision_manufacturing:",
    layout="centered",
    initial_sidebar_state="collapsed",
)

db.init_db()
db.seed_defaults_if_empty()


def resolve_secret(name: str) -> str:
    """Read secret from session, Streamlit secrets, or environment."""
    session_val = st.session_state.get(f"secret_{name}")
    if session_val:
        return str(session_val).strip()
    try:
        if name in st.secrets:
            return str(st.secrets[name]).strip()
    except Exception:
        pass
    return os.getenv(name, "").strip()


def detect_current_shift() -> str:
    hour = datetime.now().hour
    return "Día (06:00 - 18:00)" if 6 <= hour < 18 else "Noche (18:00 - 06:00)"


# ---------------- SESSION DEFAULTS (ZERO LOGIN WALL) ----------------
if "turno_sel" not in st.session_state:
    st.session_state["turno_sel"] = detect_current_shift()
if "active_mode" not in st.session_state:
    st.session_state["active_mode"] = "entregar"
if "auth_user" not in st.session_state:
    st.session_state["auth_user"] = {
        "id": 1,
        "nombre": "Ing. Angelo (Turno)",
        "rol": "admin",
    }


# ---------------- SIDEBAR (INFRA, WEBHOOK & OPTIONAL PIN SWITCH) ----------------
with st.sidebar:
    st.subheader("Infraestructura", anchor=False)
    if db.is_postgres():
        st.badge("PostgreSQL (Cloud)", icon=":material/cloud_done:", color="green")
    else:
        st.badge("SQLite (Local)", icon=":material/storage:", color="blue")

    api_key = resolve_secret("GEMINI_API_KEY")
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
        st.session_state["secret_GEMINI_API_KEY"] = manual_key
        api_key = manual_key.strip()

    webhook_input = st.text_input(
        "Webhook alertas (Slack / n8n / Teams)",
        value=resolve_secret("ALERT_WEBHOOK_URL"),
        placeholder="https://hooks.slack.com/...",
    )
    if webhook_input:
        st.session_state["secret_ALERT_WEBHOOK_URL"] = webhook_input

    st.space("small")
    st.subheader("Cambiar supervisor (PIN)", anchor=False)
    sups = db.list_supervisores(only_active=True)
    sel_sup = st.selectbox("Usuario", [s["nombre"] for s in sups], key="sb_sup")
    pin_in = st.text_input("PIN", type="password", placeholder="••••", key="sb_pin")
    if st.button("Validar PIN", icon=":material/login:", width="stretch"):
        verified = db.verify_supervisor_pin(sel_sup, pin_in)
        if verified:
            st.session_state["auth_user"] = verified
            st.toast(f"Sesión: {verified['nombre']}", icon=":material/verified:")
            st.rerun()
        else:
            st.error("PIN incorrecto.")

    if not db.is_postgres():
        st.space("small")
        if st.button(
            "Reiniciar datos demo",
            icon=":material/restart_alt:",
            width="stretch",
        ):
            db.reset_demo_db()
            for k in ("pending_audit", "last_audio_hash", "copilot_answer"):
                st.session_state.pop(k, None)
            st.toast("Datos reiniciados", icon=":material/restart_alt:")
            st.rerun()


# ---------------- DATA LOAD ----------------
auth_user = st.session_state["auth_user"]
api_key = resolve_secret("GEMINI_API_KEY")
webhook_url = resolve_secret("ALERT_WEBHOOK_URL")
catalog = db.list_equipos(only_active=True)
open_events = db.get_open_events()
chronic_alerts = db.get_chronic_alerts(min_occurrences=2)
latest_shift = db.get_latest_shift()
open_count = len(open_events)


# ---------------- COMPACT HEADER ----------------
with st.container(horizontal=True, vertical_alignment="center"):
    st.title("Relevo de turno", anchor=False)
    with st.popover("", icon=":material/tune:", help="Cambiar turno"):
        st.session_state["turno_sel"] = st.selectbox(
            "Turno actual",
            ["Día (06:00 - 18:00)", "Noche (18:00 - 06:00)"],
            index=0 if "Día" in st.session_state["turno_sel"] else 1,
        )

st.caption(f"{st.session_state['turno_sel']} · {auth_user['nombre']}")


# ---------------- PRIMARY MODE SWITCH ----------------
def format_mode(option: str) -> str:
    if option == "entregar":
        return ":material/mic: Entregar"
    if option == "recibir":
        return (
            f":material/inbox: OTs y Recibir ({open_count})"
            if open_count > 0
            else ":material/inbox: OTs y Recibir"
        )
    return ":material/analytics: Gestión"


mode = st.segmented_control(
    "Modo operativo",
    options=["entregar", "recibir", "gestion"],
    format_func=format_mode,
    key="active_mode",
    width="stretch",
    label_visibility="collapsed",
)

st.space("small")


# ==============================================================================
# MODE 1: ENTREGAR TURNO (VOICE -> AUTO OT ROUTING)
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
                with st.spinner("Mapeando equipos y generando OTs..."):
                    res = auditor.audit_audio_with_gemini(
                        audio_bytes, "audio/wav", api_key, catalog=catalog
                    )
                    st.session_state["pending_audit"] = res.model_dump()
                    st.session_state["last_audio_hash"] = audio_hash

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

    if "pending_audit" in st.session_state:
        audit_data = st.session_state["pending_audit"]
        with st.container(border=True):
            st.subheader("Órdenes y relevo listos para confirmar", anchor=False)
            edited_summary = st.text_area(
                "Estado operativo actual",
                value=audit_data["resumen_ejecutivo"],
                height=78,
            )

            st.caption("Acciones enrutadas al catálogo (puedes editar cualquier celda):")
            eq_codes = [""] + [e["codigo"] for e in catalog]
            edited_novedades = st.data_editor(
                audit_data["novedades"],
                width="stretch",
                hide_index=True,
                num_rows="dynamic",
                alt="Novedades y OTs editables",
                column_config={
                    "equipo_codigo": st.column_config.SelectboxColumn(
                        "Código", options=eq_codes, width="small"
                    ),
                    "equipo": st.column_config.TextColumn("Equipo", width="medium"),
                    "area_responsable": st.column_config.SelectboxColumn(
                        "Área",
                        options=["Mantenimiento", "Calidad", "Operación"],
                        width="small",
                    ),
                    "categoria": st.column_config.SelectboxColumn(
                        "Tipo",
                        options=[
                            "medida_temporal",
                            "falla_abierta",
                            "kpi_desvio",
                            "resuelto",
                        ],
                        width="small",
                    ),
                    "descripcion": st.column_config.TextColumn("Detalle", width="large"),
                    "severidad": st.column_config.SelectboxColumn(
                        "Riesgo", options=["alta", "media", "baja"], width="small"
                    ),
                    "es_temporal": st.column_config.CheckboxColumn(
                        "Temporal", width="small"
                    ),
                },
            )

            if audit_data["brechas_detectadas"]:
                st.caption("Puntos por aclarar:")
                for b in audit_data["brechas_detectadas"]:
                    st.markdown(f"- :orange[:material/help:] {b}")

            st.space("small")
            with st.container(horizontal=True):
                if st.button(
                    "Confirmar y generar OTs",
                    icon=":material/send:",
                    type="primary",
                    width="stretch",
                ):
                    clean_items = [
                        row
                        for row in edited_novedades
                        if row.get("equipo") and row.get("descripcion")
                    ]
                    final_summary = (
                        edited_summary.strip() or audit_data["resumen_ejecutivo"]
                    )
                    _, created_ots = db.save_shift_and_events(
                        turno=st.session_state["turno_sel"],
                        supervisor_saliente=auth_user["nombre"],
                        resumen_ejecutivo=final_summary,
                        transcripcion=audit_data["transcripcion"],
                        brechas_json=json.dumps(
                            audit_data["brechas_detectadas"], ensure_ascii=False
                        ),
                        novedades=clean_items,
                    )
                    if webhook_url:
                        auditor.send_webhook_alert(
                            webhook_url,
                            st.session_state["turno_sel"],
                            auth_user["nombre"],
                            final_summary,
                            created_ots,
                            clean_items,
                        )
                    st.session_state.pop("pending_audit", None)
                    st.session_state["active_mode"] = "recibir"
                    ot_msg = (
                        f" · {', '.join(created_ots)}" if created_ots else ""
                    )
                    st.toast(
                        f"Relevo entregado{ot_msg}",
                        icon=":material/check_circle:",
                    )
                    st.rerun()
                if st.button("Descartar", width="content"):
                    st.session_state.pop("pending_audit", None)
                    st.rerun()


# ==============================================================================
# MODE 2: RECIBIR TURNO, ÓRDENES DE TRABAJO Y CONOCIMIENTO TRIBAL
# ==============================================================================
elif mode == "recibir":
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
                db.accept_handover(latest_shift["id"], auth_user["nombre"])
                st.toast("Relevo aceptado", icon=":material/verified:")
                st.rerun()
    elif latest_shift:
        st.caption(
            f"Último relevo aceptado por {latest_shift['supervisor_entrante']} ({latest_shift['aceptado_en']})."
        )

    if chronic_alerts:
        for al in chronic_alerts:
            code_prefix = f"[{al['equipo_codigo']}] " if al.get("equipo_codigo") else ""
            st.warning(
                f"Falla repetida en **{al['turnos_distintos']} turnos** ({al['total_reportes']} reportes). Requiere análisis causa raíz.",
                title=f"Recurrencia: {code_prefix}{al['equipo']}",
                icon=":material/repeat:",
            )

    # Tribal Knowledge Copilot
    copilot_exp = st.expander(
        "Consultar conocimiento tribal por equipo",
        icon=":material/psychology:",
        expanded=False,
        on_change="rerun",
    )
    if copilot_exp.open:
        eq_options = [f"{e['codigo']} — {e['nombre']}" for e in catalog]
        sel_eq_label = st.selectbox("Equipo", eq_options, key="copilot_eq")
        sel_eq_code = sel_eq_label.split(" — ")[0]
        q_col1, q_col2 = st.columns([3, 1], vertical_alignment="bottom")
        with q_col1:
            q_text = st.text_input(
                "Pregunta al historial del equipo",
                value="¿Qué fallas tuvo recientemente y cómo se solucionaron?",
                key="copilot_q",
            )
        with q_col2:
            if st.button("Consultar", icon=":material/search:", type="primary", width="stretch"):
                hist = db.get_equipment_history(sel_eq_code)
                with st.spinner("Consultando historial..."):
                    st.session_state["copilot_answer"] = auditor.ask_tribal_copilot(
                        q_text, hist, api_key=api_key
                    )
        if st.session_state.get("copilot_answer"):
            st.info(st.session_state["copilot_answer"], icon=":material/history_edu:")

    # Area filter for open work orders / events
    if open_events:
        area_filter = st.pills(
            "Filtrar por área",
            options=["Todas", "Mantenimiento", "Calidad", "Operación"],
            default="Todas",
            label_visibility="collapsed",
        )
        filtered = [
            e
            for e in open_events
            if not area_filter
            or area_filter == "Todas"
            or e.get("area_responsable") == area_filter
        ]
        if not filtered:
            st.caption("Sin pendientes abiertos para esta área.")
        for ev in filtered:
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
                    ot_txt = f"`{ev['ticket_codigo']}` " if ev.get("ticket_codigo") else ""
                    code_txt = f"`{ev['equipo_codigo']}` " if ev.get("equipo_codigo") else ""
                    area_txt = ev.get("area_responsable") or "Operación"
                    rollover = (
                        f"Arrastrado {ev['turnos_arrastrados']} turno(s)"
                        if ev["turnos_arrastrados"] > 0
                        else "Turno reciente"
                    )
                    st.markdown(
                        f"{ot_txt}{code_txt}**{ev['equipo']}** {badge} :gray-badge[{area_txt}]"
                    )
                    st.write(ev["descripcion"])
                    st.caption(f"{rollover} · {ev['supervisor_saliente']}")
                with c_act:
                    if st.button(
                        "Cerrar",
                        icon=":material/check:",
                        key=f"close_{ev['id']}",
                        width="stretch",
                    ):
                        db.close_event(ev["id"], auth_user["nombre"])
                        st.toast(f"{ev['equipo']} cerrado", icon=":material/check:")
                        st.rerun()
    else:
        st.success(
            "No hay órdenes ni medidas temporales abiertas.",
            icon=":material/check_circle:",
        )


# ==============================================================================
# MODE 3: GESTIÓN, EXPORTACIÓN EXCEL & CATÁLOGO REAL
# ==============================================================================
else:
    all_shifts = db.get_recent_shifts(limit=50)
    all_events = db.get_all_events(limit=200)
    accepted_count = sum(1 for s in all_shifts if s.get("aceptado_en"))
    pct_accepted = round((accepted_count / len(all_shifts)) * 100) if all_shifts else 0

    m1, m2, m3 = st.columns(3)
    m1.metric("Relevos registrados", len(all_shifts), border=True, height="stretch")
    m2.metric("Relevos aceptados", f"{pct_accepted}%", border=True, height="stretch")
    m3.metric("Equipos en catálogo", len(catalog), border=True, height="stretch")

    st.space("small")
    excel_bytes = exporter.build_excel_report(all_shifts, all_events, chronic_alerts)
    st.download_button(
        "Descargar reporte de auditoría (.xlsx)",
        data=excel_bytes,
        file_name=f"relevo_turnos_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        icon=":material/download:",
        type="primary",
        width="stretch",
    )

    tab_hist, tab_cat, tab_users = st.tabs(
        ["Historial", "Catálogo de equipos", "Supervisores (PIN)"]
    )

    with tab_hist:
        st.dataframe(
            [
                {
                    "Fecha": s["fecha"],
                    "Turno": s["turno"],
                    "Saliente": s["supervisor_saliente"],
                    "Entrante": s["supervisor_entrante"] or "Pendiente",
                    "Aceptado": s["aceptado_en"] or "—",
                    "Resumen": s["resumen_ejecutivo"],
                }
                for s in all_shifts
            ],
            width="stretch",
            hide_index=True,
            alt="Historial de relevos de turno",
        )

    with tab_cat:
        st.caption(
            "La IA mapea automáticamente los audios contra estos códigos oficiales para evitar duplicados."
        )
        st.dataframe(
            [
                {
                    "Código": e["codigo"],
                    "Equipo": e["nombre"],
                    "Área": e["area"],
                }
                for e in catalog
            ],
            width="stretch",
            hide_index=True,
            alt="Catálogo oficial de equipos de planta",
        )
        with st.form("add_equipo_form", clear_on_submit=True):
            st.markdown("**Agregar equipo al catálogo**")
            f1, f2, f3 = st.columns([1, 1.8, 1.2])
            new_cod = f1.text_input("Código", placeholder="EMP-ETI-01")
            new_nom = f2.text_input("Nombre", placeholder="Etiquetadora Línea 1")
            new_area = f3.text_input("Área", placeholder="Empaque")
            if st.form_submit_button("Guardar equipo", icon=":material/add:"):
                if new_cod.strip() and new_nom.strip() and new_area.strip():
                    try:
                        db.add_equipo(new_cod, new_nom, new_area)
                        st.toast("Equipo agregado al catálogo", icon=":material/check:")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"No se pudo guardar: {exc}")
                else:
                    st.warning("Completa código, nombre y área.")

    with tab_users:
        sups = db.list_supervisores(only_active=False)
        st.dataframe(
            [
                {
                    "Nombre": u["nombre"],
                    "Rol": u["rol"],
                    "Estado": "Activo" if u["activo"] else "Inactivo",
                }
                for u in sups
            ],
            width="stretch",
            hide_index=True,
            alt="Supervisores autorizados",
        )
        if auth_user["rol"] == "admin":
            with st.form("add_sup_form", clear_on_submit=True):
                st.markdown("**Registrar nuevo supervisor**")
                u1, u2, u3 = st.columns([1.8, 1, 1])
                new_sup = u1.text_input("Nombre", placeholder="Ing. María López")
                new_pin = u2.text_input("PIN", type="password", placeholder="4567")
                new_rol = u3.selectbox("Rol", ["supervisor", "admin"])
                if st.form_submit_button("Crear acceso", icon=":material/person_add:"):
                    if new_sup.strip() and len(new_pin.strip()) >= 4:
                        try:
                            db.add_supervisor(new_sup, new_pin, new_rol)
                            st.toast("Supervisor creado", icon=":material/check:")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Error al crear: {exc}")
                    else:
                        st.warning("Ingresa nombre y un PIN de al menos 4 dígitos.")
        else:
            st.caption("Solo un usuario con rol `admin` puede crear nuevos accesos.")
