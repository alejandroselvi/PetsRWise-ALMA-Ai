# ALMA Web v0.7 — Diseño PetsRWise

**Estado:** prototipo de orientación animal con IA para consultas sobre mascotas reales. Los archivos de conocimiento veterinario existentes pueden incluir borradores no aprobados clínicamente. ALMA no es veterinaria ni ofrece diagnóstico, prescripciones, tratamientos ni confirmación de citas.

## Qué cambió

- Experiencia inspirada en el mockup aprobado: identidad rosa/blanco, logo oficial original de PetsRWise, menú lateral, cabecera ALMA, avatar ilustrativo y botones de acción rápida.
- Panel derecho: especie, mascota, ubicación escrita manualmente, idioma/voz, velocidad por defecto 1.20×, biblioteca y alertas.
- El chat y las acciones rápidas están disponibles sin completar un cuestionario. La ficha de la mascota se puede completar o editar desde la barra lateral y se comparte localmente entre el chat y el piloto de voz.
- Conversación con memoria de sesión a través de Responses API. Recuperación de múltiples Vector Stores y búsqueda web mediante el backend actual. Las afirmaciones sobre servicios y funciones de PetsRWise deben basarse en fuentes configuradas; si no hay una fuente, ALMA indica que no puede confirmarlas.
- Después de conversar, el usuario puede solicitar un PDF con la ficha básica de la mascota y un borrador de resumen para el veterinario. El resumen usa solo mensajes del usuario, se puede editar y requiere confirmación; el archivo se descarga, no se envía ni se guarda como expediente. No es un diagnóstico.
- Búsqueda de clínicas en pantalla propia; **resultados web no verificados**, sin reservas ni ubicación GPS.
- Micrófono opcional y síntesis de voz por turnos en español latinoamericano e inglés estadounidense.
- Botón «Nueva conversación». Pantallas de explicación y avisos de uso interno.

## Instalación (Mac, VS Code)

### Antes de actualizar

1. Detén Streamlit en Terminal con `Control+C`.
2. En VS Code, abre la carpeta `ALMA beta` que contiene tu `alma_chat.py` y `.env`.
3. Haz una copia de seguridad. En Terminal:

```bash
cd ~/Desktop/"ALMA beta"
mkdir -p respaldos
cp -n app.py respaldos/app_antes_v07.py 2>/dev/null || true
cp -n alma_backend.py respaldos/backend_antes_v07.py 2>/dev/null || true
cp -n alma_voice.py respaldos/voice_antes_v07.py 2>/dev/null || true
```

### Instala v0.7

Descarga `ALMA_Web_v0_7_UX_PetsRWise.zip` a Descargas y ejecuta:

```bash
cd ~/Desktop/"ALMA beta"
unzip -o ~/Downloads/ALMA_Web_v0_7_UX_PetsRWise.zip -d .
source .venv/bin/activate
python -m pip install -r requirements_alma_web.txt
python -m unittest test_alma_backend.py test_vet_report.py test_app.py
python -m streamlit run app.py
```

Si tu entorno se llama `.venx`, utiliza `source .venx/bin/activate`.

Después abre **http://localhost:8501**. Asegúrate de no tener otro Streamlit abierto en ese mismo puerto.

**IMPORTANTE:** Este ZIP deliberadamente **NO** incluye `.env` ni `alma_chat.py`; el comando `unzip -o` actualiza la interfaz y su backend de apoyo, no tus claves ni tu chat terminal. El ZIP se extrae directamente al directorio del proyecto (no hay una carpeta extra en la raíz del ZIP).

### Configuración reutilizada

El proyecto conserva tu `.env` con las variables:

```dotenv
OPENAI_API_KEY=tu_clave_ya_configurada
ALMA_VECTOR_STORE_IDS=vs_primero,vs_segundo,vs_tercero
ALMA_MODEL=gpt-5.4-mini
```

También se admite el formato anterior `ALMA_VECTOR_STORE_ID=vs_unico`.

**Nunca compartas tu `.env` ni la clave API.** En cualquier repositorio, ignora `.env` y `.venv`.

## Prueba rápida

1. Entra en **Hablar con ALMA** y pregunta algo sobre cuidado animal que esté cubierto por la biblioteca. Verifica la respuesta y expande «Fuentes consultadas».
2. Selecciona **Buscar veterinario**, escribe una ciudad (por ejemplo, Miami) y comprueba que haya enlaces reales cuando el motor encuentra resultados.
3. Activa la voz en el panel derecho; haz clic en **Probar voz** (requiere OpenAI API y puede generar costes).
4. Cambia entre **Español** e **English**. Cambiar el perfil reinicia la conversación para evitar mezclar especies/casos.

## Piloto de voz en vivo

El piloto vive en `voice_pilot/` y ofrece orientación veterinaria general con IA para consultas reales sobre mascotas. Para preguntas de salud animal o sobre PetsRWise, consulta del lado del servidor los vector stores configurados en `ALMA_VECTOR_STORE_IDS` (o `ALMA_VECTOR_STORE_ID`); no accede al historial del chat. Si se solicitan clínicas, puede buscar en la web y leer recomendaciones breves en voz alta. Para ZIP de EE. UU. usa un radio objetivo de 5 millas; para ciudad, 10 millas. Los ratings y reseñas solo se presentan como verificados cuando hay una fuente directa de Google Maps que los respalde. La búsqueda web de OpenAI no garantiza que encuentre reseñas de Google ni que el radio o las distancias sean exactos; confirma los datos con la clínica.

ALMA no es veterinaria y no diagnostica, prescribe, calcula dosis, recomienda tratamientos ni evalúa gravedad. Los documentos clínicos pueden ser borradores no aprobados. El audio, las consultas, las ubicaciones solicitadas y el perfil se envían a OpenAI y pueden generar costes. La interfaz representa una llamada telefónica, permite silenciar e interrumpir a ALMA, y libera el micrófono al terminar o ante un error.

### Prueba local

El servidor lee `OPENAI_API_KEY` del `.env` del proyecto o del entorno local; la clave no se envía al navegador ni se escribe en los logs. El perfil se comparte localmente con el chat mediante `.streamlit/pet_profile.sqlite3`.

Desde la carpeta del proyecto, en una terminal inicia el servidor local de voz:

```bash
python3 voice_pilot/server.py
```

Desde la misma carpeta, en otra terminal inicia Streamlit con el botón habilitado:

```bash
ALMA_LOCAL_LIVE_VOICE=1 python3 -m streamlit run app.py --server.address 127.0.0.1
```

Abre http://localhost:8501 y pulsa **🎙️ Hablar con Alma en vivo** en la barra lateral; el piloto abrirá http://localhost:8765 en otra pestaña. El servidor de voz se enlaza únicamente a `127.0.0.1`; no expongas el puerto. Sin `ALMA_LOCAL_LIVE_VOICE=1`, el botón permanece desactivado.

### Habilitar en Streamlit Cloud (acceso público)

La app de Streamlit Cloud no puede usar el servidor local de tu Mac. `localhost` en una página alojada es el dispositivo de cada visitante, así que la voz alojada necesita un backend HTTPS separado. El blueprint [render.yaml](./render.yaml) configura el piloto en Render con un disco persistente para los límites de uso. Render Starter y OpenAI pueden generar cargos.

1. En Render, crea un **Blueprint** desde este repositorio y despliega `alma-live-voice`.
2. En la configuración del servicio Render, agrega `OPENAI_API_KEY` y `ALMA_VECTOR_STORE_IDS` como secretos. No pongas la clave en GitHub ni en Streamlit.
3. En los **Secrets** de la app de Streamlit Cloud, agrega el origen HTTPS asignado por Render:

   ```toml
   ALMA_LIVE_VOICE_URL = "https://<tu-servicio>.onrender.com"
   ```

4. Reinicia/redeploy la app de Streamlit Cloud. El botón abre el backend de Render. No configures `ALMA_LOCAL_LIVE_VOICE=1` en Cloud.

El piloto alojado es anónimo y público, pero el servidor limita las sesiones a 5 minutos (terminación también solicitada al API de Realtime), 3 sesiones por IP por hora y 20 sesiones globales por día. Las búsquedas de biblioteca y de clínicas comparten límites de 20 por IP/hora y 100 globales/día. Los contadores se guardan en el disco persistente y solo guardan un HMAC de la IP, no la IP original. El perfil de voz se conserva en el navegador de cada visitante y **no se sincroniza** con el chat ni con otros visitantes; sí se envía a OpenAI para dar contexto a la respuesta. La clave de OpenAI permanece en los secretos del backend.

Estos límites reducen el abuso, pero no equivalen a un presupuesto monetario fijo; configura también alertas de uso en el proyecto de OpenAI.

## Material visual

Los logos en `assets/petsrwise_logo_original.png` y `assets/petsrwise_icon.png` provienen de los archivos que proporcionó PetsRWise. El retrato de ALMA y las imágenes pequeñas de tarjetas son recortes del **mockup generado y aprobado**; no representan a una veterinaria real ni una conexión LiveAvatar. No existe sincronización labial en v0.7.

## Seguridad y próximos pasos

- No incluir datos personales de contacto. El PDF es una ayuda de comunicación revisada por el tutor, no un expediente médico ni un diagnóstico; no usar la app para retrasar atención veterinaria.
- La detección por frases es solo una demostración, no un sistema de triaje validado.
- Los nombres/direcciones de clínicas vienen de búsqueda web y pueden estar desactualizados; confirmar antes de acudir.
- Para producción: revisión clínica de expertos por especie y jurisdicción, controles independientes de urgencias, protección de datos, sistema de clínicas verificadas, evaluación y aprobaciones.

## Comprobaciones realizadas

- Sintaxis de Python comprobada y pruebas unitarias offline ejecutadas.
- No se ejecutó Streamlit contra tu cuenta de OpenAI ni se generó voz real desde este entorno. Debes probarlo en tu Mac.
