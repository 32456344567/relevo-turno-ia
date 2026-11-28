from contextlib import contextmanager
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

DB_PATH = Path(__file__).parent / "relevos.db"


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_db() -> None:
    """Create tables if they do not exist."""
    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS turnos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fecha TEXT NOT NULL,
                turno TEXT NOT NULL,
                supervisor_saliente TEXT NOT NULL,
                supervisor_entrante TEXT,
                resumen_ejecutivo TEXT NOT NULL,
                transcripcion TEXT,
                brechas_json TEXT,
                aceptado_en TEXT,
                creado_en TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS novedades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                turno_id INTEGER NOT NULL,
                equipo TEXT NOT NULL,
                categoria TEXT NOT NULL,
                descripcion TEXT NOT NULL,
                severidad TEXT NOT NULL,
                es_temporal INTEGER NOT NULL DEFAULT 0,
                estado TEXT NOT NULL DEFAULT 'abierto',
                turnos_arrastrados INTEGER NOT NULL DEFAULT 0,
                cerrado_por TEXT,
                cerrado_en TEXT,
                creado_en TEXT NOT NULL,
                FOREIGN KEY (turno_id) REFERENCES turnos(id)
            );
            """
        )


def seed_demo_data_if_empty() -> None:
    """Populate realistic agnostic shift history so the board is never empty on first visit."""
    with get_connection() as conn:
        count = conn.execute("SELECT COUNT(*) FROM turnos").fetchone()[0]
        if count > 0:
            return

        now = datetime.now()
        t1_time = (now - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M")
        t2_time = (now - timedelta(hours=12)).strftime("%Y-%m-%d %H:%M")

        cur1 = conn.execute(
            """
            INSERT INTO turnos (fecha, turno, supervisor_saliente, supervisor_entrante,
                                resumen_ejecutivo, transcripcion, brechas_json, aceptado_en, creado_en)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                (now - timedelta(hours=24)).strftime("%Y-%m-%d"),
                "Día (06:00 - 18:00)",
                "Sup. Turno A",
                "Sup. Turno B",
                "Línea 2 operando con micro-paradas en selladora; bomba dosificadora P-02 sin anomalías.",
                "Dejamos la línea 2 corriendo, pero la selladora vertical tuvo 3 atascos cortos por temperatura.",
                '["No se especificó el setpoint actual de temperatura de la selladora."]',
                t2_time,
                t1_time,
            ),
        )
        t1_id = cur1.lastrowid

        conn.execute(
            """
            INSERT INTO novedades (turno_id, equipo, categoria, descripcion, severidad,
                                   es_temporal, estado, turnos_arrastrados, creado_en)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                t1_id,
                "Selladora Vertical L2",
                "falla_abierta",
                "3 micro-paradas por atasco de lámina; pendiente revisión de mordaza.",
                "media",
                0,
                "abierto",
                1,
                t1_time,
            ),
        )

        cur2 = conn.execute(
            """
            INSERT INTO turnos (fecha, turno, supervisor_saliente, supervisor_entrante,
                                resumen_ejecutivo, transcripcion, brechas_json, aceptado_en, creado_en)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                (now - timedelta(hours=12)).strftime("%Y-%m-%d"),
                "Noche (18:00 - 06:00)",
                "Sup. Turno B",
                None,
                "Bomba P-02 operando en modo manual temporal; persisten micro-paradas en Selladora Vertical L2.",
                "La bomba P-02 dio alarma de caudal y la pasamos a manual al 60% para no parar. La selladora volvió a atascarse dos veces.",
                '["Confirmar con Mantenimiento si ya tienen el repuesto del sensor de caudal de P-02."]',
                None,
                t2_time,
            ),
        )
        t2_id = cur2.lastrowid

        conn.executemany(
            """
            INSERT INTO novedades (turno_id, equipo, categoria, descripcion, severidad,
                                   es_temporal, estado, turnos_arrastrados, creado_en)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    t2_id,
                    "Bomba Dosificadora P-02",
                    "medida_temporal",
                    "Operando en MODO MANUAL al 60% por falla en sensor de caudal.",
                    "alta",
                    1,
                    "abierto",
                    1,
                    t2_time,
                ),
                (
                    t2_id,
                    "Selladora Vertical L2",
                    "falla_abierta",
                    "Persisten atascos intermitentes en mordaza durante el turno nocturno.",
                    "media",
                    0,
                    "abierto",
                    0,
                    t2_time,
                ),
            ],
        )


def reset_demo_db() -> None:
    init_db()
    with get_connection() as conn:
        conn.execute("DELETE FROM novedades")
        conn.execute("DELETE FROM turnos")
        conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('novedades', 'turnos')")
    seed_demo_data_if_empty()


def save_shift_and_events(
    turno: str,
    supervisor_saliente: str,
    resumen_ejecutivo: str,
    transcripcion: str,
    brechas_json: str,
    novedades: list[dict[str, Any]],
) -> int:
    """Save a new shift handover and increment rollover counter on prior open items."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    fecha_str = datetime.now().strftime("%Y-%m-%d")

    with get_connection() as conn:
        # Increment rollover count for any previously open temporary/fault items
        conn.execute(
            """
            UPDATE novedades
            SET turnos_arrastrados = turnos_arrastrados + 1
            WHERE estado = 'abierto' AND categoria IN ('medida_temporal', 'falla_abierta')
            """
        )

        cur = conn.execute(
            """
            INSERT INTO turnos (fecha, turno, supervisor_saliente, resumen_ejecutivo,
                                transcripcion, brechas_json, creado_en)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fecha_str,
                turno,
                supervisor_saliente,
                resumen_ejecutivo,
                transcripcion,
                brechas_json,
                now_str,
            ),
        )
        turno_id = int(cur.lastrowid)

        for item in novedades:
            estado = "cerrado" if item["categoria"] == "resuelto" else "abierto"
            conn.execute(
                """
                INSERT INTO novedades (turno_id, equipo, categoria, descripcion, severidad,
                                       es_temporal, estado, turnos_arrastrados, creado_en)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    turno_id,
                    item["equipo"],
                    item["categoria"],
                    item["descripcion"],
                    item["severidad"],
                    1 if item["es_temporal"] else 0,
                    estado,
                    now_str,
                ),
            )
        return turno_id


def get_open_events() -> list[dict[str, Any]]:
    with get_connection() as conn:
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
    """Detect equipment that appears repeatedly across shifts."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT equipo,
                   COUNT(*) AS total_reportes,
                   COUNT(DISTINCT turno_id) AS turnos_distintos,
                   MAX(creado_en) AS ultimo_reporte
            FROM novedades
            WHERE categoria IN ('medida_temporal', 'falla_abierta')
            GROUP BY LOWER(TRIM(equipo))
            HAVING COUNT(DISTINCT turno_id) >= ?
            ORDER BY turnos_distintos DESC, total_reportes DESC
            """,
            (min_occurrences,),
        ).fetchall()
        return [dict(r) for r in rows]


def close_event(event_id: int, closed_by: str) -> None:
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE novedades
            SET estado = 'cerrado', cerrado_por = ?, cerrado_en = ?
            WHERE id = ?
            """,
            (closed_by or "Supervisor Entrante", now_str, event_id),
        )


def get_latest_shift() -> dict[str, Any] | None:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM turnos ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return dict(row) if row else None


def accept_handover(shift_id: int, incoming_supervisor: str) -> None:
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE turnos
            SET supervisor_entrante = ?, aceptado_en = ?
            WHERE id = ?
            """,
            (incoming_supervisor or "Supervisor Entrante", now_str, shift_id),
        )


def get_recent_shifts(limit: int = 8) -> list[dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM turnos ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]
