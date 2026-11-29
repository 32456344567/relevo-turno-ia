from __future__ import annotations

from contextlib import contextmanager
import hashlib
import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

import psycopg
from psycopg.rows import dict_row

DB_PATH = Path(__file__).parent / "relevos.db"


def get_database_url() -> str:
    """Return PostgreSQL URL (Supabase) if configured, else empty string for SQLite."""
    url = os.getenv("DATABASE_URL", "").strip()
    if url:
        return url
    try:
        import streamlit as st

        if "DATABASE_URL" in st.secrets:
            return str(st.secrets["DATABASE_URL"]).strip()
    except Exception:
        pass
    return ""


def is_postgres() -> bool:
    url = get_database_url()
    return url.startswith("postgres://") or url.startswith("postgresql://")


def _hash_pin(pin: str) -> str:
    return hashlib.sha256(f"relevo-turno-pin-v1:{pin.strip()}".encode()).hexdigest()


def _q(query: str, pg: bool) -> str:
    return query.replace("?", "%s") if pg else query


@contextmanager
def get_connection() -> Iterator[tuple[Any, bool]]:
    """Yield (conn, is_pg) and deterministically close the connection."""
    db_url = get_database_url()
    if db_url.startswith("postgres://") or db_url.startswith("postgresql://"):
        conn = psycopg.connect(db_url, row_factory=dict_row)
        try:
            with conn:
                yield conn, True
        finally:
            conn.close()
    else:
        conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn, False
        finally:
            conn.close()


def init_db() -> None:
    """Create tables for both SQLite and PostgreSQL, migrating older local schemas safely."""
    with get_connection() as (conn, pg):
        pk = "SERIAL PRIMARY KEY" if pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS equipos (
                id {pk},
                codigo TEXT NOT NULL UNIQUE,
                nombre TEXT NOT NULL,
                area TEXT NOT NULL,
                activo INTEGER NOT NULL DEFAULT 1
            )
            """
        )
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS supervisores (
                id {pk},
                nombre TEXT NOT NULL UNIQUE,
                pin_hash TEXT NOT NULL,
                rol TEXT NOT NULL DEFAULT 'supervisor',
                activo INTEGER NOT NULL DEFAULT 1
            )
            """
        )
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS turnos (
                id {pk},
                fecha TEXT NOT NULL,
                turno TEXT NOT NULL,
                supervisor_saliente TEXT NOT NULL,
                supervisor_entrante TEXT,
                resumen_ejecutivo TEXT NOT NULL,
                transcripcion TEXT,
                brechas_json TEXT,
                aceptado_en TEXT,
                creado_en TEXT NOT NULL
            )
            """
        )
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS novedades (
                id {pk},
                turno_id INTEGER NOT NULL REFERENCES turnos(id),
                ticket_codigo TEXT NOT NULL DEFAULT '',
                equipo_codigo TEXT NOT NULL DEFAULT '',
                equipo TEXT NOT NULL,
                area_responsable TEXT NOT NULL DEFAULT 'Operación',
                categoria TEXT NOT NULL,
                descripcion TEXT NOT NULL,
                severidad TEXT NOT NULL,
                es_temporal INTEGER NOT NULL DEFAULT 0,
                estado TEXT NOT NULL DEFAULT 'abierto',
                turnos_arrastrados INTEGER NOT NULL DEFAULT 0,
                cerrado_por TEXT,
                cerrado_en TEXT,
                creado_en TEXT NOT NULL
            )
            """
        )
        if not pg:
            cols = [
                r["name"]
                for r in conn.execute("PRAGMA table_info(novedades)").fetchall()
            ]
            for col_name, col_def in [
                ("equipo_codigo", "TEXT NOT NULL DEFAULT ''"),
                ("ticket_codigo", "TEXT NOT NULL DEFAULT ''"),
                ("area_responsable", "TEXT NOT NULL DEFAULT 'Operación'"),
            ]:
                if col_name not in cols:
                    conn.execute(
                        f"ALTER TABLE novedades ADD COLUMN {col_name} {col_def}"
                    )


def seed_defaults_if_empty() -> None:
    """Seed initial equipment catalog, default PIN users, and sample shifts if empty."""
    with get_connection() as (conn, pg):
        sup_count = conn.execute("SELECT COUNT(*) AS c FROM supervisores").fetchone()
        c_sup = sup_count["c"] if pg else sup_count[0]
        if c_sup == 0:
            users = [
                ("Ing. Angelo (Admin)", _hash_pin("1234"), "admin"),
                ("Sup. Turno A", _hash_pin("1111"), "supervisor"),
                ("Sup. Turno B", _hash_pin("2222"), "supervisor"),
            ]
            for nombre, pin_h, rol in users:
                conn.execute(
                    _q(
                        "INSERT INTO supervisores (nombre, pin_hash, rol, activo) VALUES (?, ?, ?, 1)",
                        pg,
                    ),
                    (nombre, pin_h, rol),
                )

        eq_count = conn.execute("SELECT COUNT(*) AS c FROM equipos").fetchone()
        c_eq = eq_count["c"] if pg else eq_count[0]
        if c_eq == 0:
            equipos = [
                ("EMP-SEL-02", "Selladora Vertical L2", "Empaque"),
                ("PTAR-BOM-02", "Bomba Dosificadora P-02", "PTAR"),
                ("PTAR-SOP-02", "Soplador de Respaldo B-02", "PTAR"),
                ("PTAR-EFL-01", "Efluente Final PTAR", "PTAR"),
                ("EMP-LIN-02", "Línea de Empaque 2", "Empaque"),
                ("FRIO-COM-01", "Compresor Amoníaco C-01", "Cuarto de Máquinas"),
            ]
            for cod, nom, area in equipos:
                conn.execute(
                    _q(
                        "INSERT INTO equipos (codigo, nombre, area, activo) VALUES (?, ?, ?, 1)",
                        pg,
                    ),
                    (cod, nom, area),
                )

        t_count = conn.execute("SELECT COUNT(*) AS c FROM turnos").fetchone()
        c_t = t_count["c"] if pg else t_count[0]
        if c_t == 0:
            now = datetime.now()
            t1_time = (now - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M")
            t2_time = (now - timedelta(hours=12)).strftime("%Y-%m-%d %H:%M")

            t1_sql = (
                "INSERT INTO turnos (fecha, turno, supervisor_saliente, supervisor_entrante, "
                "resumen_ejecutivo, transcripcion, brechas_json, aceptado_en, creado_en) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
            )
            if pg:
                t1_id = conn.execute(
                    _q(t1_sql + " RETURNING id", pg),
                    (
                        (now - timedelta(hours=24)).strftime("%Y-%m-%d"),
                        "Día (06:00 - 18:00)",
                        "Sup. Turno A",
                        "Sup. Turno B",
                        "Línea 2 operando con micro-paradas en EMP-SEL-02; PTAR-BOM-02 sin anomalías.",
                        "Dejamos la línea 2 corriendo, pero la selladora vertical tuvo 3 atascos cortos por temperatura.",
                        '["No se especificó el setpoint actual de temperatura de EMP-SEL-02."]',
                        t2_time,
                        t1_time,
                    ),
                ).fetchone()["id"]
            else:
                t1_id = conn.execute(
                    t1_sql,
                    (
                        (now - timedelta(hours=24)).strftime("%Y-%m-%d"),
                        "Día (06:00 - 18:00)",
                        "Sup. Turno A",
                        "Sup. Turno B",
                        "Línea 2 operando con micro-paradas en EMP-SEL-02; PTAR-BOM-02 sin anomalías.",
                        "Dejamos la línea 2 corriendo, pero la selladora vertical tuvo 3 atascos cortos por temperatura.",
                        '["No se especificó el setpoint actual de temperatura de EMP-SEL-02."]',
                        t2_time,
                        t1_time,
                    ),
                ).lastrowid

            conn.execute(
                _q(
                    """
                    INSERT INTO novedades (turno_id, ticket_codigo, equipo_codigo, equipo, area_responsable,
                                           categoria, descripcion, severidad, es_temporal, estado, turnos_arrastrados, creado_en)
                    VALUES (?, 'OT-0001', ?, ?, 'Mantenimiento', ?, ?, ?, ?, 'abierto', ?, ?)
                    """,
                    pg,
                ),
                (
                    t1_id,
                    "EMP-SEL-02",
                    "Selladora Vertical L2",
                    "falla_abierta",
                    "3 micro-paradas por atasco de lámina; limpiamos mordaza a 175°C y siguió operando.",
                    "media",
                    0,
                    1,
                    t1_time,
                ),
            )

            t2_sql = (
                "INSERT INTO turnos (fecha, turno, supervisor_saliente, supervisor_entrante, "
                "resumen_ejecutivo, transcripcion, brechas_json, aceptado_en, creado_en) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
            )
            if pg:
                t2_id = conn.execute(
                    _q(t2_sql + " RETURNING id", pg),
                    (
                        (now - timedelta(hours=12)).strftime("%Y-%m-%d"),
                        "Noche (18:00 - 06:00)",
                        "Sup. Turno B",
                        None,
                        "PTAR-BOM-02 operando en modo manual temporal; persisten micro-paradas en EMP-SEL-02.",
                        "La bomba P-02 dio alarma de caudal y la pasamos a manual al 60% para no parar. La selladora volvió a atascarse dos veces.",
                        '["Confirmar con Mantenimiento si ya tienen el repuesto del sensor de caudal de PTAR-BOM-02."]',
                        None,
                        t2_time,
                    ),
                ).fetchone()["id"]
            else:
                t2_id = conn.execute(
                    t2_sql,
                    (
                        (now - timedelta(hours=12)).strftime("%Y-%m-%d"),
                        "Noche (18:00 - 06:00)",
                        "Sup. Turno B",
                        None,
                        "PTAR-BOM-02 operando en modo manual temporal; persisten micro-paradas en EMP-SEL-02.",
                        "La bomba P-02 dio alarma de caudal y la pasamos a manual al 60% para no parar. La selladora volvió a atascarse dos veces.",
                        '["Confirmar con Mantenimiento si ya tienen el repuesto del sensor de caudal de PTAR-BOM-02."]',
                        None,
                        t2_time,
                    ),
                ).lastrowid

            for ot, cod, eq, area_r, cat, desc, sev, temp, arr in [
                (
                    "OT-0002",
                    "PTAR-BOM-02",
                    "Bomba Dosificadora P-02",
                    "Mantenimiento",
                    "medida_temporal",
                    "Operando en MODO MANUAL al 60% por falla en sensor de caudal.",
                    "alta",
                    1,
                    1,
                ),
                (
                    "OT-0003",
                    "EMP-SEL-02",
                    "Selladora Vertical L2",
                    "Mantenimiento",
                    "falla_abierta",
                    "Persisten atascos intermitentes en mordaza durante el turno nocturno; revisar termopar.",
                    "media",
                    0,
                    0,
                ),
            ]:
                conn.execute(
                    _q(
                        """
                        INSERT INTO novedades (turno_id, ticket_codigo, equipo_codigo, equipo, area_responsable,
                                               categoria, descripcion, severidad, es_temporal, estado, turnos_arrastrados, creado_en)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'abierto', ?, ?)
                        """,
                        pg,
                    ),
                    (t2_id, ot, cod, eq, area_r, cat, desc, sev, temp, arr, t2_time),
                )


def reset_demo_db() -> None:
    init_db()
    with get_connection() as (conn, pg):
        conn.execute("DELETE FROM novedades")
        conn.execute("DELETE FROM turnos")
        if not pg:
            conn.execute(
                "DELETE FROM sqlite_sequence WHERE name IN ('novedades', 'turnos')"
            )
    seed_defaults_if_empty()


# ---------------- AUTH / SUPERVISORES ----------------
def list_supervisores(only_active: bool = True) -> list[dict[str, Any]]:
    with get_connection() as (conn, pg):
        sql = "SELECT id, nombre, rol, activo FROM supervisores"
        if only_active:
            sql += " WHERE activo = 1"
        sql += " ORDER BY id"
        rows = conn.execute(sql).fetchall()
        return [dict(r) for r in rows]


def verify_supervisor_pin(nombre: str, pin: str) -> dict[str, Any] | None:
    with get_connection() as (conn, pg):
        row = conn.execute(
            _q(
                "SELECT id, nombre, rol FROM supervisores WHERE nombre = ? AND pin_hash = ? AND activo = 1",
                pg,
            ),
            (nombre, _hash_pin(pin)),
        ).fetchone()
        return dict(row) if row else None


def add_supervisor(nombre: str, pin: str, rol: str = "supervisor") -> None:
    with get_connection() as (conn, pg):
        conn.execute(
            _q(
                "INSERT INTO supervisores (nombre, pin_hash, rol, activo) VALUES (?, ?, ?, 1)",
                pg,
            ),
            (nombre.strip(), _hash_pin(pin), rol),
        )


# ---------------- CATÁLOGO DE EQUIPOS ----------------
def list_equipos(only_active: bool = True) -> list[dict[str, Any]]:
    with get_connection() as (conn, pg):
        sql = "SELECT id, codigo, nombre, area, activo FROM equipos"
        if only_active:
            sql += " WHERE activo = 1"
        sql += " ORDER BY area, codigo"
        rows = conn.execute(sql).fetchall()
        return [dict(r) for r in rows]


def add_equipo(codigo: str, nombre: str, area: str) -> None:
    with get_connection() as (conn, pg):
        conn.execute(
            _q(
                "INSERT INTO equipos (codigo, nombre, area, activo) VALUES (?, ?, ?, 1)",
                pg,
            ),
            (codigo.strip().upper(), nombre.strip(), area.strip()),
        )


# ---------------- TURNOS, OTs & CONOCIMIENTO TRIBAL ----------------
def save_shift_and_events(
    turno: str,
    supervisor_saliente: str,
    resumen_ejecutivo: str,
    transcripcion: str,
    brechas_json: str,
    novedades: list[dict[str, Any]],
) -> tuple[int, list[str]]:
    """Save shift and generate OT-XXXX work-order codes for open faults/temporal measures."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    fecha_str = datetime.now().strftime("%Y-%m-%d")

    with get_connection() as (conn, pg):
        conn.execute(
            """
            UPDATE novedades
            SET turnos_arrastrados = turnos_arrastrados + 1
            WHERE estado = 'abierto' AND categoria IN ('medida_temporal', 'falla_abierta')
            """
        )

        max_row = conn.execute("SELECT COALESCE(MAX(id), 0) AS m FROM novedades").fetchone()
        next_num = int(max_row["m"] if pg else max_row[0]) + 1

        insert_sql = (
            "INSERT INTO turnos (fecha, turno, supervisor_saliente, resumen_ejecutivo, "
            "transcripcion, brechas_json, creado_en) VALUES (?, ?, ?, ?, ?, ?, ?)"
        )
        if pg:
            turno_id = int(
                conn.execute(
                    _q(insert_sql + " RETURNING id", pg),
                    (
                        fecha_str,
                        turno,
                        supervisor_saliente,
                        resumen_ejecutivo,
                        transcripcion,
                        brechas_json,
                        now_str,
                    ),
                ).fetchone()["id"]
            )
        else:
            turno_id = int(
                conn.execute(
                    insert_sql,
                    (
                        fecha_str,
                        turno,
                        supervisor_saliente,
                        resumen_ejecutivo,
                        transcripcion,
                        brechas_json,
                        now_str,
                    ),
                ).lastrowid
            )

        created_ots: list[str] = []
        for item in novedades:
            cat = item["categoria"]
            estado = "cerrado" if cat == "resuelto" else "abierto"
            needs_ot = cat in ("medida_temporal", "falla_abierta")
            ticket_codigo = f"OT-{next_num:04d}" if needs_ot else ""
            if needs_ot:
                created_ots.append(ticket_codigo)
            next_num += 1

            conn.execute(
                _q(
                    """
                    INSERT INTO novedades (turno_id, ticket_codigo, equipo_codigo, equipo, area_responsable,
                                           categoria, descripcion, severidad, es_temporal, estado,
                                           turnos_arrastrados, creado_en)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    pg,
                ),
                (
                    turno_id,
                    ticket_codigo,
                    (item.get("equipo_codigo") or "").strip().upper(),
                    item["equipo"],
                    item.get("area_responsable") or "Operación",
                    cat,
                    item["descripcion"],
                    item["severidad"],
                    1 if item["es_temporal"] else 0,
                    estado,
                    now_str,
                ),
            )
        return turno_id, created_ots


def get_open_events() -> list[dict[str, Any]]:
    with get_connection() as (conn, pg):
        rows = conn.execute(
            """
            SELECT n.*, t.turno AS turno_origen, t.supervisor_saliente
            FROM novedades n
            JOIN turnos t ON n.turno_id = t.id
            WHERE n.estado = 'abierto'
            ORDER BY n.es_temporal DESC,
                     CASE n.severidad WHEN 'alta' THEN 1 WHEN 'media' THEN 2 ELSE 3 END,
                     n.id DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]


def get_chronic_alerts(min_occurrences: int = 2) -> list[dict[str, Any]]:
    with get_connection() as (conn, pg):
        rows = conn.execute(
            _q(
                """
                SELECT
                    COALESCE(NULLIF(equipo_codigo, ''), equipo) AS clave_equipo,
                    MAX(equipo) AS equipo,
                    MAX(equipo_codigo) AS equipo_codigo,
                    COUNT(*) AS total_reportes,
                    COUNT(DISTINCT turno_id) AS turnos_distintos,
                    MAX(creado_en) AS ultimo_reporte
                FROM novedades
                WHERE categoria IN ('medida_temporal', 'falla_abierta')
                GROUP BY COALESCE(NULLIF(equipo_codigo, ''), LOWER(TRIM(equipo)))
                HAVING COUNT(DISTINCT turno_id) >= ?
                ORDER BY turnos_distintos DESC, total_reportes DESC
                """,
                pg,
            ),
            (min_occurrences,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_equipment_history(equipo_codigo: str, limit: int = 15) -> list[dict[str, Any]]:
    """Return chronological history of a specific equipment for tribal-knowledge lookup."""
    with get_connection() as (conn, pg):
        rows = conn.execute(
            _q(
                """
                SELECT n.*, t.fecha, t.turno, t.supervisor_saliente
                FROM novedades n
                JOIN turnos t ON n.turno_id = t.id
                WHERE UPPER(n.equipo_codigo) = UPPER(?) OR LOWER(n.equipo) LIKE LOWER(?)
                ORDER BY n.id DESC
                LIMIT ?
                """,
                pg,
            ),
            (equipo_codigo.strip(), f"%{equipo_codigo.strip()}%", limit),
        ).fetchall()
        return [dict(r) for r in rows]


def close_event(event_id: int, closed_by: str) -> None:
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    with get_connection() as (conn, pg):
        conn.execute(
            _q(
                """
                UPDATE novedades
                SET estado = 'cerrado', cerrado_por = ?, cerrado_en = ?
                WHERE id = ?
                """,
                pg,
            ),
            (closed_by or "Supervisor Entrante", now_str, event_id),
        )


def get_latest_shift() -> dict[str, Any] | None:
    with get_connection() as (conn, pg):
        row = conn.execute(
            "SELECT * FROM turnos ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return dict(row) if row else None


def accept_handover(shift_id: int, incoming_supervisor: str) -> None:
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    with get_connection() as (conn, pg):
        conn.execute(
            _q(
                """
                UPDATE turnos
                SET supervisor_entrante = ?, aceptado_en = ?
                WHERE id = ?
                """,
                pg,
            ),
            (incoming_supervisor or "Supervisor Entrante", now_str, shift_id),
        )


def get_recent_shifts(limit: int = 50) -> list[dict[str, Any]]:
    with get_connection() as (conn, pg):
        rows = conn.execute(
            _q("SELECT * FROM turnos ORDER BY id DESC LIMIT ?", pg),
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_all_events(limit: int = 200) -> list[dict[str, Any]]:
    with get_connection() as (conn, pg):
        rows = conn.execute(
            _q(
                """
                SELECT n.*, t.fecha, t.turno, t.supervisor_saliente
                FROM novedades n
                JOIN turnos t ON n.turno_id = t.id
                ORDER BY n.id DESC
                LIMIT ?
                """,
                pg,
            ),
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
