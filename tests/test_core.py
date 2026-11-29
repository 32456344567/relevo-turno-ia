from io import BytesIO
import sys
from pathlib import Path

from openpyxl import load_workbook
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import auditor
import db
import exporter


@pytest.fixture()
def temp_sqlite_db(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test_relevos.db")
    db.init_db()
    db.seed_defaults_if_empty()
    return db


def test_pin_authentication(temp_sqlite_db):
    ok = temp_sqlite_db.verify_supervisor_pin("Ing. Angelo (Admin)", "1234")
    assert ok is not None
    assert ok["rol"] == "admin"

    bad = temp_sqlite_db.verify_supervisor_pin("Ing. Angelo (Admin)", "9999")
    assert bad is None


def test_equipment_catalog_and_chronic_detection(temp_sqlite_db):
    temp_sqlite_db.add_equipo("CAL-01", "Caldera Principal", "Servicios")
    codes = [e["codigo"] for e in temp_sqlite_db.list_equipos()]
    assert "CAL-01" in codes

    chronic = temp_sqlite_db.get_chronic_alerts(min_occurrences=2)
    assert any(c["equipo_codigo"] == "EMP-SEL-02" for c in chronic)


def test_rollover_ot_generation_and_tribal_history(temp_sqlite_db):
    _, created_ots = temp_sqlite_db.save_shift_and_events(
        turno="Día (06:00 - 18:00)",
        supervisor_saliente="Sup. Turno A",
        resumen_ejecutivo="Prueba de OT y conocimiento tribal",
        transcripcion="Válvula en manual en CAL-01",
        brechas_json="[]",
        novedades=[
            {
                "equipo_codigo": "CAL-01",
                "equipo": "Caldera Principal",
                "area_responsable": "Mantenimiento",
                "categoria": "medida_temporal",
                "descripcion": "Válvula de purga en manual.",
                "severidad": "alta",
                "es_temporal": True,
            }
        ],
    )
    assert len(created_ots) == 1
    assert created_ots[0].startswith("OT-")

    hist = temp_sqlite_db.get_equipment_history("CAL-01")
    assert len(hist) == 1
    assert hist[0]["area_responsable"] == "Mantenimiento"

    answer = auditor.ask_tribal_copilot("¿Qué pasó?", hist, api_key="")
    assert "Válvula de purga en manual" in answer

    temp_sqlite_db.close_event(hist[0]["id"], "Ing. Angelo (Admin)")
    remaining_codes = [e["equipo_codigo"] for e in temp_sqlite_db.get_open_events()]
    assert "CAL-01" not in remaining_codes


def test_excel_report_generation(temp_sqlite_db):
    shifts = temp_sqlite_db.get_recent_shifts()
    events = temp_sqlite_db.get_all_events()
    chronic = temp_sqlite_db.get_chronic_alerts()

    xlsx_bytes = exporter.build_excel_report(shifts, events, chronic)
    wb = load_workbook(BytesIO(xlsx_bytes))
    assert wb.sheetnames == ["Novedades_y_OTs", "Resumen_Turnos", "Fallas_Cronicas"]
    assert wb["Novedades_y_OTs"].max_row >= 2


def test_system_prompt_includes_catalog():
    prompt = auditor.build_system_prompt(
        [{"codigo": "CAL-01", "nombre": "Caldera Principal", "area": "Servicios"}]
    )
    assert "CAL-01" in prompt
    assert "Caldera Principal" in prompt
