# Proyecto OMR - Calificación de Fichas Desglosables Oficiales (Suite Completa con Tiras Ópticas Antifraude)

## 📌 Resumen del Proyecto y Contexto
Sistema integral de grado de producción para el diseño, generación masiva serializada, escaneo, lectura, calificación, conciliación y auditoría visual de **hojas OMR (Optical Mark Recognition)** en exámenes masivos. Cuenta con soporte oficial para fichas de 80 preguntas en proporción 30% / 70%, selección de tema (P, Q, R, S, T, U), DNI de 8 dígitos, códigos de barras Code128 y **tiras ópticas binarias gemelas antifraude** a lo largo de la línea de desglose.

---

## 🔒 Mecanismo de Seguridad Antifraude por Intercambio de Fichas (Tiras Ópticas Gemelas)

### 1. El Problema Resuelto:
Si dos postulantes coludidos intentan intercambiar bajo la mesa sus fichas de respuestas después de que el docente recogió las identificaciones, el sistema neutraliza el intento de fraude de inmediato.

### 2. La Solución Técnica Implementada:
- A lo largo de la línea de corte central ($X = 95\text{ mm}$), se dibujan **dos columnas verticales gemelas de 16 bits ópticos**:
  - Una columna en la ficha de Identificación (borde derecho).
  - Una columna idéntica en la ficha de Respuestas (borde izquierdo).
  - Texto delimitador: *"NO ESCRIBA EN ESTA ÁREA"*.
- **Codificación en bits OMR:**
  - Las burbujas con bit = 1 se pre-rellenan en negro sólido al imprimir.
  - Las burbujas con bit = 0 quedan vacías.
  - Permite codificar hasta $2^{16} = 65,535$ correlativos únicos en bits.
- **Validación Matemática en el Motor (`read_sync_strip`):**
  - El motor lee el número binario de la mitad izquierda (`num_l`).
  - El motor lee el número binario de la mitad derecha (`num_r`).
  - **Condición de Integridad:** $\text{num\_l} == \text{num\_r}$.
  - Si un estudiante intercambia su hoja con otro, sus números binarios no coincidirán y el sistema emitirá la alerta automática: **`FRAUDE (Hojas de Respuestas Intercambiadas)`**.

---

## 🎯 Especificaciones de la Ficha Oficial UNSAAC (`omr_sheet_master.pdf`)

### 1. Dimensiones y Proporción 30% / 70%:
- **Institución:** Universidad Nacional de San Antonio Abad del Cusco (UNSAAC).
- **Identidad Visual:** Escudo oficial centrado en ambas mitades, paleta carmesí / guinda institucional (`#7A1C24`) con acentos en tinte suave (`#F9F1F1`) y bordes redondeados ergonómicos.
- **Formato:** Hoja estándar **A4 Apaisada (297 mm x 210 mm)**.
- **Línea de Desglose / Corte:** Ubicada en **X = 95 mm** (deja ~32% para Identificación y ~68% para Respuestas).
- **Aislamiento Fiduciario:** 4 marcadores de esquina negros aislados en cada mitad con zona de silencio total (0% interferencia).

### 2. Sección de Identificación (Mitad Izquierda - 30%):
- **Encabezado:** Escudo oficial de la UNSAAC y título: `UNIVERSIDAD NACIONAL DE SAN ANTONIO ABAD DEL CUSCO`, seguido del banner `HOJA DE IDENTIFICACIÓN`.
- **Campos Manuscritos:** Casillas redondeadas (`roundRect`) con borde guinda institucional para Apellido Paterno, Apellido Materno y Nombres.
- **Matriz OMR de Código / DNI:** Banner `NÚMERO DE DNI`, casillas redondeadas para escritura manuscrita y 8 columnas $\times$ 10 filas (0 al 9) de burbujas.
- **Cuadro de Instrucciones y Ejemplos:** Banner guinda con recomendaciones de llenado de DNI y ejemplos gráficos (`CORRECTO ●`, `INCORRECTO ✔ ✖ ◐`).
- **Espacio de Firma:** Recuadro redondeado con línea de puntos: `FIRMA DEL POSTULANTE (dentro del cuadro)`.
- **Tira Binaria Antifraude:** 16 bits ópticos pre-rellenados y código vertical correlativo.

### 3. Sección de Respuestas (Mitad Derecha - 70%):
- **Encabezado:** Escudo oficial de la UNSAAC, títulos `UNIVERSIDAD NACIONAL DE SAN ANTONIO ABAD DEL CUSCO` y `HOJA ÓPTICA DE EVALUACIÓN ACADÉMICA`.
- **Badges:** Banner redondeado `HOJA DE RESPUESTAS` y selector de `TIPO DE TEMA` (**P, Q, R, S, T, U**).
- **80 Preguntas con Franjas Alternadas (Zebra Striping):**
  - 4 columnas de 20 preguntas (1-20, 21-40, 41-60, 61-80).
  - Cada fila cuenta con una **franja horizontal delimitadora** alternada (filas pares con tinte tenue `#F9F1F1` y filas impares en blanco) para evitar que la vista del estudiante se desplace a otra fila.
  - Opciones de respuesta `A, B, C, D, E` y numeración en negrita guinda.
- **Banner Inferior de Instrucciones Oficiales:** 6 reglas numeradas según el modelo oficial de examen y guía de `USE SÓLO LÁPIZ 2B` con ejemplos de marcado.
- **Tira Binaria Antifraude:** Idéntica y gemela a la de identificación.

---

## ⚖️ Sistema de Puntuación Institucional y Escala Vigesimal (0 a 20)
- **Buena:** +5.0 puntos.
- **Mala:** 0.0 puntos.
- **En Blanco:** +1.0 punto.
- **Doble Marca:** 0.0 puntos (anulada).
- **Escala Vigesimal:** $\text{Nota} = (\text{Puntaje Bruto} / 400.0) \times 20.0$.

---

## 💻 Aplicación de Escritorio Interactiva (`app_gui.py`)
Ejecutable en desarrollo mediante `iniciar_sistema.bat` o:
```cmd
cd /d "Scan OMR UNSAAC"
python app_gui.py
```
En producción Windows se distribuye como instalador oficial (`Scan_OMR_UNSAAC_Setup_vX.Y.Z.exe` generado con PyInstaller + Inno Setup 6), almacenando su base de datos (`omr_production.db`), respaldos, imágenes alineadas y licencia activa (`license.lic`) en `%LOCALAPPDATA%\Scan OMR UNSAAC\data\`.

---

## ✅ Historial de Evolución (Serie Desktop v1.0.0 → v1.3.0)

### 1. Flujo Guiado en 4 Pasos (`app_gui.py`)
- **Paso 1 (Reglas y Claves):**
  - Administración de claves por **Área (`A`–`D`) y Tema (`P`–`U`)** desde Excel/CSV o escaneando Hojas Clave OMR.
  - **Matriz visual 4×6** interactiva (doble clic para carga directa con *Drag & Drop* de PDF/imagen y vista previa de las 80 respuestas `Q01:A ...`).
  - **Visor de Auditoría para Veedores (`open_selected_key_omr_auditor`):** zoom, rotación de 90° (`↺ -90°` / `↻ +90°`), ajuste al ancho y comparación lado a lado.
- **Paso 2 (Padrón Oficial):**
  - Soporte de Excel y CSV (`UTF-8` y `Windows-1252` con `Ñ` y tildes, separador `;` o `,`), buscador, filtros y estadísticas por Área/Escuela.
  - Validación estricta por `codigo_carrera` contra `unsaac_schools.json` (51 escuelas activas) y **vista previa obligatoria** antes de guardar.
- **Paso 3 (Cuadro de Vacantes):**
  - Plantilla precargada con las 51 escuelas activas, vista previa persistente tras la carga y **nota mínima reglamentaria (`9.0`)** en `batch_processor.py`.
- **Paso 4 (Escaneo por Tandas y Resultados):**
  - **Modal Gestor de PDFs (`open_pdf_queue_modal`):** cola multi-archivo con *Drag & Drop*, detección de archivos ya procesados por nombre y SHA-256, conteo de páginas y vista previa de página 1.
  - Auto-orientación inteligente (`0° / 90° / 180° / 270°`) para hojas completas y desglosadas.
  - **Buscador/Filtro**, **Incidencias de escaneo**, **Auditor Visual interactivo** (Respuestas e Identificación/DNI), **Bitácora legal (`audit_log`)**, **Detector psicométrico de claves erróneas** y **Exportación Excel multipestaña**.

### 2. Mejoras v1.1.x – v1.3.0
- **v1.0.x – v1.1.x (Empaquetado, UI y Auto-Actualizador):**
  - Instalador Windows automático (`build_installer.py` + `installer.iss`) compilado y publicado en GitHub Releases vía GitHub Actions (`.github/workflows/release.yml` al subir etiquetas `v*`).
  - Auto-actualizador silencioso (`updater.py`) al iniciar o bajo demanda desde la barra superior.
  - Splash screen institucional, notificaciones *toast* y diálogos modernos (`ui_notifications.py`).
- **v1.2.x (Precisión Óptica entre Pasadas de Escáner):**
  - **Micro-centrado por bloque/fila (`_estimate_answers_micro_shifts` en `omr_core.py`):** alinea cada fila contra los anillos impresos de las burbujas para compensar curvatura/estiramiento del alimentador ADF al escanear hojas invertidas (`90°` vs `270°`).
  - Estabilización `P60` (`>= 0.115`) tanto en lectura como en `generate_audit_overlay`. Verificado sobre 109 fichas reales (8,720 preguntas): **99.977 % de coincidencia** entre pasadas físicas.
- **v1.3.0 (Licenciamiento Offline Ed25519 y EULA):**
  - Verificación criptográfica asimétrica (`licensing.py`) amarrada al **ID de Equipo (`OMR-XXXX-XXXX-XXXX`)** o modalidad Multi-Equipo (`*`), con vigencia perpetua o por fecha y protección anti-retroceso de reloj.
  - Ventana modal de activación al arranque, detalle/renovación desde la cabecera (`🔑`) y acuerdo **EULA** (`EULA_Licencia.txt`) integrado en el instalador.
  - 11 suites de pruebas automatizadas en `tests/` (`test_licensing.py`, `test_updater.py`, `test_pipeline.py`, etc.).

---

## 🔐 Guía del Autor: Trabajo desde Casa, Cambio de PC y Llaves Privadas

### 1. Qué se descarga desde GitHub vs. qué debes respaldar aparte
- **Desde GitHub (`jhonatanalex-lang/omr-scanner`):** mediante `git clone` descargas **el 100 % del código fuente**, pruebas, scripts de compilación y flujo CI/CD de Windows Installer.
- **Fuera de GitHub (por seguridad — NUNCA subir al repo):** tu carpeta privada de emisión de licencias (**`LICENCIAS_OMR_PRIVADO/`**), que contiene:
  - `author_private.pem`: **llave privada Ed25519** única del autor (indispensable para firmar nuevas licencias compatibles con las instalaciones existentes; resguárdala en USB/nube privada).
  - `generador_licencias_gui.py` y `abrir_generador_licencias.bat`: interfaz gráfica para generar claves `OMRLIC1...` y archivos `.lic`.
  - `issued_licenses_log.jsonl`: registro local de licencias emitidas.

### 2. Cómo trabajar en el proyecto desde casa u otra PC
1. Instalar **Python 3.11** y **Git for Windows**.
2. Clonar tu repositorio (`git@github.com:jhonatanalex-lang/omr-scanner.git`) y copiar en tu PC personal tu carpeta respaldada `LICENCIAS_OMR_PRIVADO/`.
3. Instalar dependencias:
   ```powershell
   pip install -r "Scan OMR UNSAAC/requirements.txt" pyinstaller
   ```
4. Ejecutar las pruebas locales:
   ```powershell
   cd "Scan OMR UNSAAC"
   python tests/test_licensing.py
   ```
5. **Activar tu PC de casa:** abrir `abrir_generador_licencias.bat`, pulsar **`Usar ID de esta PC`**, generar una licencia perpetua y pegarla al abrir `Scan OMR UNSAAC`.
6. **Publicar nuevas versiones desde casa:** generar una llave SSH en tu PC personal (`ssh-keygen -t ed25519`), registrar la llave `.pub` en tu cuenta `jhonatanalex-lang` en GitHub y subir cambios + tag (`git push origin main --tags`) para que GitHub Actions compile y publique el instalador automáticamente.

### 3. Protocolo si dejas de usar la PC de la oficina / institución
1. En **GitHub → Settings → SSH and GPG keys**, **revocar/eliminar la llave SSH de la PC anterior** (ej. `PC Admision UNSAAC`).
2. **Eliminar** la carpeta privada de llaves (`LICENCIAS_OMR_PRIVADO/`) y el código fuente local de la máquina compartida (tras verificar tu respaldo).
3. Si en el futuro deseas ocultar el código fuente por completo, pasa el repositorio principal a **Privado** y configura un segundo repositorio público vacío de código solo para alojar los `.exe` en GitHub Releases (apuntando `GITHUB_REPO` en `version.py`).

---

## 🚀 Roadmap Futuro: Servidor Institucional (`omr.unsaac.edu.pe`)

### Versión 2.0 — Servicio Web / API para Docentes
- **Objetivo:** Exponer el motor (`omr_core.py`) como **API REST (FastAPI)** en el servidor del campus para que los docentes califiquen exámenes desde **Web (PWA)** o **APK Android** (cámara o PDF) definiendo sus propias claves y pesos.
- **Stack recomendado:** `FastAPI` + `OpenCV` + `PyMuPDF` + `pyzbar` + `Redis/Celery` (cola para PDFs) + `PostgreSQL` + `Nginx (HTTPS)`, empaquetado en **Docker Compose**.

### Versión 3.0 — Admisión Distribuida (Sede Central + Filiales)
- **Objetivo:** Reutilizar la misma API y servidor bajo una ruta/módulo protegido (ej. `omr.unsaac.edu.pe/admision`), con **roles por sede**:
  - Operadores de filiales suben únicamente sus tandas de PDFs escaneados.
  - La Comisión Central en Cusco consolida todas las sedes, carga claves oficiales, audita incidencias, califica en bloque y publica resultados.

### Requerimientos Solicitados a RCU (Infraestructura)
- **SO:** Ubuntu Server 22.04 / 24.04 LTS.
- **Recursos:** 8 vCPU, 16 GB RAM, 150 GB SSD (piloto mínimo: 4 vCPU, 8 GB RAM, 60 GB SSD). **No requiere GPU.**
- **Red y Despliegue:** Subdominio `omr.unsaac.edu.pe` con SSL (puertos `80`/`443`, o puerto interno detrás de Nginx institucional), **Docker + Docker Compose**, y actualización vía **SSH/SFTP** (o paquete Docker `.tar` cerrado si el servidor no tiene acceso a GitHub).
