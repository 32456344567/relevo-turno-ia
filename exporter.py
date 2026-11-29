from __future__ import annotations

from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill


def build_excel_report(
    shifts: list[dict[str, Any]],
    events: list[dict[str, Any]],
    chronic: list[dict[str, Any]],
) -> bytes:
    """Build a 3-sheet Excel audit workbook in memory."""
    wb = Workbook()

    header_fill = PatternFill(start_color="0F62FE", end_color="0F62FE", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    ws_ev = wb.active
    ws_ev.title = "Novedades_y_OTs"
    ev_headers = [
        "Ticket OT",
        "Fecha",
        "Turno",
        "Código Equipo",
        "Equipo",
        "Área Responsable",
        "Categoría",
        "Severidad",
        "Temporal",
        "Estado",
        "Turnos Arrastrados",
        "Descripción",
        "Reportado Por",
        "Cerrado Por",
        "Cerrado En",
    ]
    ws_ev.append(ev_headers)
    for cell in ws_ev[1]:
        cell.fill = header_fill
        cell.font = header_font

    for e in events:
        ws_ev.append(
            [
                e.get("ticket_codigo") or "",
                e.get("fecha"),
                e.get("turno"),
                e.get("equipo_codigo") or "",
                e.get("equipo"),
                e.get("area_responsable") or "Operación",
                e.get("categoria"),
                e.get("severidad"),
                "SÍ" if e.get("es_temporal") else "NO",
                e.get("estado"),
                e.get("turnos_arrastrados", 0),
                e.get("descripcion"),
                e.get("supervisor_saliente"),
                e.get("cerrado_por") or "",
                e.get("cerrado_en") or "",
            ]
        )

    ws_sh = wb.create_sheet("Resumen_Turnos")
    sh_headers = [
        "ID",
        "Fecha",
        "Turno",
        "Supervisor Saliente",
        "Supervisor Entrante",
        "Aceptado En",
        "Resumen Operativo",
    ]
    ws_sh.append(sh_headers)
    for cell in ws_sh[1]:
        cell.fill = header_fill
        cell.font = header_font

    for s in shifts:
        ws_sh.append(
            [
                s.get("id"),
                s.get("fecha"),
                s.get("turno"),
                s.get("supervisor_saliente"),
                s.get("supervisor_entrante") or "Pendiente",
                s.get("aceptado_en") or "",
                s.get("resumen_ejecutivo"),
            ]
        )

    ws_ch = wb.create_sheet("Fallas_Cronicas")
    ch_headers = ["Código", "Equipo", "Turnos Distintos", "Total Reportes", "Último Reporte"]
    ws_ch.append(ch_headers)
    for cell in ws_ch[1]:
        cell.fill = header_fill
        cell.font = header_font

    for c in chronic:
        ws_ch.append(
            [
                c.get("equipo_codigo") or "",
                c.get("equipo"),
                c.get("turnos_distintos"),
                c.get("total_reportes"),
                c.get("ultimo_reporte"),
            ]
        )

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
