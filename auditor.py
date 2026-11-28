from __future__ import annotations

import os
from typing import Literal

from google import genai
from google.genai import types
from pydantic import BaseModel, Field


class NovedadExtraida(BaseModel):
    equipo_codigo: str = Field(
        default="",
        description="Código oficial del equipo del catálogo si coincide (ej. 'EMP-SEL-02'). Vacío si no está en catálogo.",
    )
    equipo: str = Field(
        description="Nombre estandarizado del equipo o área (usa el nombre oficial del catálogo cuando exista)."
    )
    categoria: Literal["medida_temporal", "falla_abierta", "kpi_desvio", "resuelto"] = Field(
        description=(
            "medida_temporal: puenteo, modo manual, ajuste provisional o equipo 'aguantando'. "
            "falla_abierta: avería o micro-parada sin solución definitiva. "
            "kpi_desvio: merma, bajo rendimiento, lote retenido o parámetro fuera de rango. "
            "resuelto: problema cerrado definitivamente."
        )
    )
    descripcion: str = Field(
        description="Descripción técnica concisa y accionable para el turno entrante (máximo 18 palabras)."
    )
    severidad: Literal["alta", "media", "baja"] = Field(
        description="alta si compromete seguridad, calidad o parada inminente; media si afecta rendimiento; baja si es informativa."
    )
    es_temporal: bool = Field(
        description="True si es una solución provisional, puenteo o modo manual que debe arrastrarse al siguiente turno."
    )


class RelevoAuditResult(BaseModel):
    transcripcion: str = Field(
        description="Transcripción literal y limpia del audio recibido."
    )
    resumen_ejecutivo: str = Field(
        description="Resumen de 1 a 2 líneas enfocado exclusivamente en el estado operativo actual (no narrativa cronológica)."
    )
    novedades: list[NovedadExtraida] = Field(
        description="Lista estructurada de novedades, riesgos temporales, fallas y desvíos."
    )
    brechas_detectadas: list[str] = Field(
        description="Ambigüedades o datos críticos faltantes que el supervisor omitió confirmar."
    )


def build_system_prompt(catalog: list[dict] | None = None) -> str:
    catalog_block = ""
    if catalog:
        lines = [f"- {e['codigo']} | {e['nombre']} ({e['area']})" for e in catalog]
        catalog_block = (
            "\nCATÁLOGO OFICIAL DE EQUIPOS (mapea SIEMPRE al código y nombre exacto si corresponde):\n"
            + "\n".join(lines)
            + "\n"
        )

    return f"""
Eres un Auditor Senior de Cambio de Turno Industrial.
Tu trabajo NO es hacer un resumen cronológico bonito, sino evitar accidentes, paradas repetitivas y pérdidas de calidad al cambiar de turno.
{catalog_block}
Reglas estrictas de auditoría:
1. Ignora la narrativa cronológica ("primero pasó X, luego fui a comer..."). Extrae únicamente ESTADO ACTUAL Y ACCIONABLE.
2. Caza MEDIDAS TEMPORALES ocultas: frases como "lo dejé en manual", "le subimos un poco la temperatura para que aguante", "quedó puenteado", "ahí está trabajando pero con ruido" DEBEN clasificarse como `medida_temporal` con `es_temporal=True` y `severidad="alta"`.
3. Si el audio menciona un equipo del CATÁLOGO OFICIAL, asigna exactamente su `equipo_codigo` y `equipo`.
4. Detecta BRECHAS DE INFORMACIÓN: si el supervisor dice algo vago ("la selladora quedó medio rara", "el pH estuvo bajo en la madrugada") sin aclarar cómo quedó al final del turno, anótalo en `brechas_detectadas` como pregunta concreta para el turno entrante.
5. Responde siempre en español técnico claro.
"""


DEMO_SCENARIOS: dict[str, dict] = {
    "Turno noche — Bomba en manual + Selladora con atascos": {
        "turno": "Noche (18:00 - 06:00)",
        "transcript": (
            "Bueno, saliendo del turno de noche. A las 11 tuvimos un problema con la Bomba Dosificadora P-02, "
            "empezó a dar alarma de bajo caudal, así que para no parar la línea la pasamos a modo manual al 65% "
            "y ahí aguantó toda la madrugada. La Selladora Vertical L2 volvió a atascarse dos veces en la mordaza "
            "como a las 3 de la mañana, la limpiamos y siguió, pero quedó medio rara. Ah, y la merma de empaque "
            "cerró en 3.8%, un poco arriba de la meta de 2.5%. El resto todo normal."
        ),
        "offline_result": RelevoAuditResult(
            transcripcion=(
                "Bueno, saliendo del turno de noche. A las 11 tuvimos un problema con la Bomba Dosificadora P-02, "
                "empezó a dar alarma de bajo caudal, así que para no parar la línea la pasamos a modo manual al 65% "
                "y ahí aguantó toda la madrugada. La Selladora Vertical L2 volvió a atascarse dos veces en la mordaza "
                "como a las 3 de la mañana, la limpiamos y siguió, pero quedó medio rara. Ah, y la merma de empaque "
                "cerró en 3.8%, un poco arriba de la meta de 2.5%. El resto todo normal."
            ),
            resumen_ejecutivo=(
                "PTAR-BOM-02 operando en modo manual provisional (65%) tras alarma de caudal; "
                "EMP-SEL-02 con atascos recurrentes y merma de empaque sobre meta (3.8% vs 2.5%)."
            ),
            novedades=[
                NovedadExtraida(
                    equipo_codigo="PTAR-BOM-02",
                    equipo="Bomba Dosificadora P-02",
                    categoria="medida_temporal",
                    descripcion="Operando en MODO MANUAL al 65% por alarma de bajo caudal; sin reparación definitiva.",
                    severidad="alta",
                    es_temporal=True,
                ),
                NovedadExtraida(
                    equipo_codigo="EMP-SEL-02",
                    equipo="Selladora Vertical L2",
                    categoria="falla_abierta",
                    descripcion="Dos atascos nuevos en mordaza durante madrugada; operó tras limpieza pero con comportamiento irregular.",
                    severidad="media",
                    es_temporal=False,
                ),
                NovedadExtraida(
                    equipo_codigo="EMP-LIN-02",
                    equipo="Línea de Empaque 2",
                    categoria="kpi_desvio",
                    descripcion="Merma de empaque cerró en 3.8% (meta: 2.5%, desvío de +1.3 pp).",
                    severidad="media",
                    es_temporal=False,
                ),
            ],
            brechas_detectadas=[
                "¿Qué significa 'quedó medio rara' en EMP-SEL-02? Confirmar temperatura de mordaza y presión antes de subir velocidad.",
                "Confirmar dosis química real (ppm) mientras PTAR-BOM-02 siga en manual al 65%.",
            ],
        ),
    },
    "Turno día — PTAR choque de carga + parámetro al límite": {
        "turno": "Día (06:00 - 18:00)",
        "transcript": (
            "Reporte rápido de PTAR. En la tarde entró agua con bastante carga orgánica y se nos cayó el oxígeno "
            "disuelto en el reactor biológico a 0.9 mg/L. Encendimos el soplador de respaldo B-02 de forma manual "
            "y ahorita ya subió a 1.6. También notamos que el pH de salida estuvo oscilando cerca de 8.7, casi en "
            "el límite de descarga. Dejamos 2 sacos de coagulante listos junto al tanque de preparación."
        ),
        "offline_result": RelevoAuditResult(
            transcripcion=(
                "Reporte rápido de PTAR. En la tarde entró agua con bastante carga orgánica y se nos cayó el oxígeno "
                "disuelto en el reactor biológico a 0.9 mg/L. Encendimos el soplador de respaldo B-02 de forma manual "
                "y ahorita ya subió a 1.6. También notamos que el pH de salida estuvo oscilando cerca de 8.7, casi en "
                "el límite de descarga. Dejamos 2 sacos de coagulante listos junto al tanque de preparación."
            ),
            resumen_ejecutivo=(
                "Reactor recuperando OD (1.6 mg/L) con PTAR-SOP-02 encendido manualmente; "
                "pH de efluente oscilando cerca del límite normativo (8.7)."
            ),
            novedades=[
                NovedadExtraida(
                    equipo_codigo="PTAR-SOP-02",
                    equipo="Soplador de Respaldo B-02",
                    categoria="medida_temporal",
                    descripcion="Encendido en MODO MANUAL para compensar caída de OD a 0.9 mg/L en reactor.",
                    severidad="alta",
                    es_temporal=True,
                ),
                NovedadExtraida(
                    equipo_codigo="PTAR-EFL-01",
                    equipo="Efluente Final PTAR",
                    categoria="kpi_desvio",
                    descripcion="pH de salida oscilando en 8.7 (cerca del límite permisible); vigilar neutralización.",
                    severidad="alta",
                    es_temporal=False,
                ),
            ],
            brechas_detectadas=[
                "Confirmar si PTAR-SOP-02 debe quedar encendido toda la noche o apagarse al alcanzar OD >= 2.0 mg/L.",
                "No se reportó lectura de DQO/turbidez de entrada tras el choque de carga.",
            ],
        ),
    },
}


def _call_gemini(
    contents: list, api_key: str, catalog: list[dict] | None = None
) -> RelevoAuditResult:
    client = genai.Client(api_key=api_key)
    preferred_models = [
        os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
        "gemini-3.6-flash",
        "gemini-3.5-flash",
    ]
    sys_prompt = build_system_prompt(catalog)
    last_error: Exception | None = None
    for model_name in dict.fromkeys(preferred_models):
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=sys_prompt,
                    response_mime_type="application/json",
                    response_schema=RelevoAuditResult,
                    temperature=0.1,
                ),
            )
            if response.parsed is not None:
                return response.parsed
            return RelevoAuditResult.model_validate_json(response.text)
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            continue
    raise RuntimeError(f"No se pudo procesar con Gemini: {last_error}")


def audit_audio_with_gemini(
    audio_bytes: bytes,
    mime_type: str,
    api_key: str,
    catalog: list[dict] | None = None,
) -> RelevoAuditResult:
    contents = [
        types.Part.from_bytes(data=audio_bytes, mime_type=mime_type),
        "Escucha este audio de cambio de turno industrial y realiza la auditoría estructurada.",
    ]
    return _call_gemini(contents, api_key, catalog=catalog)


def audit_text_with_gemini(
    transcript: str,
    api_key: str,
    catalog: list[dict] | None = None,
) -> RelevoAuditResult:
    contents = [
        f"Transcripción del audio de cambio de turno:\n\n{transcript}\n\nRealiza la auditoría estructurada."
    ]
    return _call_gemini(contents, api_key, catalog=catalog)
