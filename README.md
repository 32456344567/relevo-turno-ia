# Relevo de Turno IA — Control Operativo por Voz

Aplicación web **Mobile-First** para gestión real de cambios de turno en planta:
- **Acceso por PIN** por supervisor (con roles `supervisor` y `admin`).
- **Catálogo oficial de equipos:** La IA mapea cada audio contra los códigos reales de tu planta para que el detector de fallas crónicas sea exacto.
- **Arrastre obligatorio de riesgos (*Rollover*):** Toda medida temporal queda bloqueada hasta su cierre explícito.
- **Persistencia real en la nube:** Soporta **PostgreSQL (Supabase gratuito)** vía `DATABASE_URL` o SQLite local automático.
- **Exportación a Excel (`.xlsx`):** Reporte de 3 hojas listo para gerencia y auditorías.

## Cómo ejecutarlo en local
```bash
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

## Despliegue permanente gratis ($0) en Streamlit Cloud + Supabase
1. Crea un proyecto gratuito en [supabase.com](https://supabase.com) y copia el **Connection String (URI)** de PostgreSQL (modo *Transaction pooler*, puerto `6543`).
2. En **Streamlit Community Cloud → App Settings → Secrets**, pega:
   ```toml
   GEMINI_API_KEY = "tu-clave-de-google-ai-studio"
   DATABASE_URL = "postgresql://postgres.xxxx:TU_PASSWORD@aws-0-us-east-1.pooler.supabase.com:6543/postgres"
   ```
3. Con eso tus turnos, catálogo de equipos y usuarios con PIN quedan persistentes 24/7 sin costo.
