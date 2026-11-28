# 🏭 Relevo de Turno IA — Auditor Operativo de Voz a Tablero Vivo

Prototipo funcional que reemplaza los audios perdidos en WhatsApp y las bitácoras en papel por un **Tablero Vivo de Relevo** impulsado por IA multimodal (`Gemini Flash`) + validación estricta (`Pydantic`) + persistencia (`SQLite`).

## ¿Por qué NO es un simple transcriptor de audio?
Tras aplicar **Análisis Causa Raíz** a los fallos reales de cambio de turno en planta, el problema nunca es "escribir rápido", sino:
1. **Medidas temporales ocultas (*Workarounds*):** Ajustes en manual o parámetros puenteados que se entierran en un párrafo. Aquí se bloquean en rojo y **se arrastran turno tras turno** hasta que alguien los cierre.
2. **Narrativa cronológica vs. Estado accionable:** Convierte un audio desordenado de 45 segundos en estado actual puro + **detección automática de brechas** (qué olvidó confirmar el supervisor).
3. **Fallas crónicas huérfanas:** Cruza el historial en SQLite para alertar cuando un mismo equipo falla en ≥2 turnos seguidos.

## Stack Técnico
- **Python 3.11+** + **Streamlit** (`st.audio_input` nativo)
- **Google GenAI SDK (`google-genai`)** — Audio multimodal directo + *Structured Outputs*
- **Pydantic** — Contrato estricto JSON
- **SQLite** — Persistencia ligera y detección de recurrencia

## Cómo ejecutarlo en local
```bash
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

Para usar audio en vivo, crea `.streamlit/secrets.toml` (puedes copiar `.streamlit/secrets.toml.example`) con tu `GEMINI_API_KEY`. Sin clave, el **Modo Demo 1-Clic** funciona de forma instantánea.

## Despliegue gratuito en Streamlit Community Cloud
1. Sube esta carpeta a un repositorio de GitHub.
2. Ve a [share.streamlit.io](https://share.streamlit.io) y conecta el repositorio apuntando a `app.py`.
3. En **App Settings → Secrets**, pega:
   ```toml
   GEMINI_API_KEY = "tu-clave-aqui"
   ```
