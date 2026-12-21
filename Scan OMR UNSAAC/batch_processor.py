"""
Sistema de Conciliación y Calificación por Lotes (Batch OMR Processor)
Utiliza:
  - Base de datos SQLite para persistencia relacional.
  - Conciliación de fichas de Identificación y Respuestas mediante código correlativo.
  - Calificación automatizada contra una clave de respuestas.
"""

import sqlite3
import json
import hashlib
import os
import re
import shutil
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import fitz # PyMuPDF
import cv2
import numpy as np
import pandas as pd
from omr_core import OMREngine
from version import get_resource_path

class OMRBatchProcessor:
    REGULATORY_MIN_SCORE = 9.0

    def __init__(self, db_path="omr_results.db", template_json="template_coords.json", schools_json="unsaac_schools.json"):
        self.db_path = db_path
        self._db_lock = threading.Lock()
        self.engine = OMREngine(template_json)
        self.schools_list = []
        self.schools_by_code = {}
        self.schools_by_name = {}
        resolved_schools = schools_json if (schools_json and os.path.exists(schools_json)) else get_resource_path(schools_json or "unsaac_schools.json")
        self._load_schools_catalog(resolved_schools)
        self.init_db()

    @staticmethod
    def _norm_text(s):
        if not s:
            return ""
        nfkd = unicodedata.normalize("NFKD", str(s).strip().upper())
        return "".join(c for c in nfkd if not unicodedata.combining(c))

    def _load_schools_catalog(self, schools_json):
        """Carga el catálogo oficial de escuelas (código, nombre, siglas, área) exportado de Supabase."""
        if not schools_json or not os.path.exists(schools_json):
            return
        with open(schools_json, "r", encoding="utf-8") as f:
            rows = json.load(f)
        self.schools_list = rows
        for row in rows:
            code = str(row.get("codigo_carrera") or "").strip().upper()
            name = str(row.get("nombre") or "").strip().upper()
            if code:
                self.schools_by_code[code] = row
            if name:
                self.schools_by_name[self._norm_text(name)] = row

    def _resolve_school(self, code="", name="", siglas="", area=""):
        """Resuelve y autocompleta (codigo, nombre, siglas, area) usando el catálogo oficial."""
        c = str(code or "").strip().upper()
        if c.endswith(".0"):
            c = c[:-2]
        n = str(name or "").strip().upper()
        sg = str(siglas or "").strip().upper()
        ar = self._normalize_area(area) if area else ""

        match = self.schools_by_code.get(c) if c else None
        if not match and n:
            match = self.schools_by_name.get(self._norm_text(n))

        if match:
            m_code = str(match.get("codigo_carrera") or "").strip().upper()
            m_name = str(match.get("nombre") or "").strip().upper()
            m_sg = str(match.get("siglas") or "").strip().upper()
            m_ar = self._normalize_area(match.get("area") or "")
            return m_code or c, n or m_name, sg or m_sg, ar or m_ar

        return c, n, sg, ar

    def init_db(self):
        """Inicializa las tablas de SQLite para el enlace de fichas desglosadas."""
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        
        # Tabla de Identificación
        cur.execute("""
            CREATE TABLE IF NOT EXISTS identification_sheets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sheet_code TEXT UNIQUE,
                student_id TEXT,
                aligned_image_path TEXT DEFAULT '',
                sync_id INTEGER,
                scan_timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)
        for col_def in ["sync_id INTEGER", "aligned_image_path TEXT DEFAULT ''", "source_file TEXT DEFAULT ''", "source_page INTEGER DEFAULT 0", "sheet_format TEXT DEFAULT 'standard'"]:
            try:
                cur.execute(f"ALTER TABLE identification_sheets ADD COLUMN {col_def}")
            except sqlite3.OperationalError:
                pass
        
        # Tabla de Respuestas
        cur.execute("""
            CREATE TABLE IF NOT EXISTS answer_sheets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sheet_code TEXT UNIQUE,
                answers_json TEXT,
                aligned_image_path TEXT,
                sync_id INTEGER,
                source_file TEXT DEFAULT '',
                source_page INTEGER DEFAULT 0,
                sheet_format TEXT DEFAULT 'standard',
                scan_timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)
        for col_def in ["aligned_image_path TEXT", "sync_id INTEGER", "source_file TEXT DEFAULT ''", "source_page INTEGER DEFAULT 0", "sheet_format TEXT DEFAULT 'standard'"]:
            try:
                cur.execute(f"ALTER TABLE answer_sheets ADD COLUMN {col_def}")
            except sqlite3.OperationalError:
                pass
        
        # Tabla de Calificaciones Consolidadas
        cur.execute("""
            CREATE TABLE IF NOT EXISTS graded_results (
                sheet_code TEXT PRIMARY KEY,
                student_id TEXT,
                theme TEXT,
                correct_count INTEGER,
                incorrect_count INTEGER,
                blank_count INTEGER,
                multiple_count INTEGER,
                raw_score REAL,
                final_score REAL,
                status TEXT,
                sync_status TEXT,
                sync_id_left INTEGER,
                sync_id_right INTEGER
            )
        """)
        # Migración de columnas adicionales
        for col_def in [
            "multiple_count INTEGER DEFAULT 0",
            "raw_score REAL DEFAULT 0.0",
            "sync_status TEXT DEFAULT 'SIN_TIRA'",
            "sync_id_left INTEGER",
            "sync_id_right INTEGER",
            "student_name TEXT DEFAULT ''",
            "career TEXT DEFAULT ''",
            "career_code TEXT DEFAULT ''",
            "career_2 TEXT DEFAULT ''",
            "career_code_2 TEXT DEFAULT ''",
            "area TEXT DEFAULT ''",
            "applicant_status TEXT DEFAULT ''",
            "source_info TEXT DEFAULT ''",
            "admission_result TEXT DEFAULT ''"
        ]:
            try:
                cur.execute(f"ALTER TABLE graded_results ADD COLUMN {col_def}")
            except sqlite3.OperationalError:
                pass

        # Tabla de Claves Oficiales por Área (A, B, C, D) y Tema (P, Q, R, S, T, U)
        cur.execute("PRAGMA table_info(answer_keys)")
        ak_cols = [r[1] for r in cur.fetchall()]
        if ak_cols and "area" not in ak_cols:
            # Migrar tabla antigua (solo theme) a esquema (area, theme)
            cur.execute("ALTER TABLE answer_keys RENAME TO answer_keys_legacy")
            cur.execute("""
                CREATE TABLE answer_keys (
                    area TEXT NOT NULL,
                    theme TEXT NOT NULL,
                    keys_json TEXT,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (area, theme)
                )
            """)
            cur.execute("""
                INSERT INTO answer_keys (area, theme, keys_json, updated_at)
                SELECT 'A', theme, keys_json, updated_at FROM answer_keys_legacy
            """)
            cur.execute("DROP TABLE answer_keys_legacy")
        else:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS answer_keys (
                    area TEXT NOT NULL,
                    theme TEXT NOT NULL,
                    keys_json TEXT,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (area, theme)
                )
            """)

        # Tabla de Padrón Oficial de Postulantes
        cur.execute("""
            CREATE TABLE IF NOT EXISTS applicants (
                dni TEXT PRIMARY KEY,
                full_name TEXT,
                career TEXT,
                career_code TEXT DEFAULT '',
                career_abbr TEXT DEFAULT '',
                career_2 TEXT DEFAULT '',
                career_code_2 TEXT DEFAULT '',
                career_abbr_2 TEXT DEFAULT '',
                area TEXT DEFAULT '',
                classroom TEXT
            )
        """)
        for col_def in [
            "area TEXT DEFAULT ''",
            "career_code TEXT DEFAULT ''",
            "career_abbr TEXT DEFAULT ''",
            "career_2 TEXT DEFAULT ''",
            "career_code_2 TEXT DEFAULT ''",
            "career_abbr_2 TEXT DEFAULT ''"
        ]:
            try:
                cur.execute(f"ALTER TABLE applicants ADD COLUMN {col_def}")
            except sqlite3.OperationalError:
                pass

        # Tabla de Incidencias de Escaneo (páginas no leídas o con error)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS scan_incidents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                page_num INTEGER,
                section TEXT,
                reason TEXT,
                preview_path TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Tabla de Bitácora Legal de Auditoría (cambios manuales supervisados)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sheet_code TEXT,
                field_name TEXT,
                old_value TEXT,
                new_value TEXT,
                reason TEXT,
                operator TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Tabla de Cuadro de Vacantes por Escuela Profesional
        cur.execute("""
            CREATE TABLE IF NOT EXISTS vacancies (
                career TEXT PRIMARY KEY,
                career_code TEXT DEFAULT '',
                career_abbr TEXT DEFAULT '',
                area TEXT DEFAULT '',
                seats INTEGER DEFAULT 0,
                min_score REAL DEFAULT 0.0
            )
        """)
        for col_def in ["career_code TEXT DEFAULT ''", "career_abbr TEXT DEFAULT ''"]:
            try:
                cur.execute(f"ALTER TABLE vacancies ADD COLUMN {col_def}")
            except sqlite3.OperationalError:
                pass

        # Tabla de Historial de Archivos PDF/Imagen ya procesados (para auditoría y detección de duplicados)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS processed_files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_name TEXT NOT NULL,
                file_hash TEXT DEFAULT '',
                scan_mode TEXT DEFAULT 'auto',
                total_pages INTEGER DEFAULT 0,
                sheets_registered INTEGER DEFAULT 0,
                processed_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conn.commit()
        conn.close()

    def reset_database(self):
        """Limpia los registros del lote actual sin borrar el padrón ni las claves guardadas."""
        with self._db_lock:
            conn = sqlite3.connect(self.db_path)
            cur = conn.cursor()
            cur.execute("DELETE FROM identification_sheets")
            cur.execute("DELETE FROM answer_sheets")
            cur.execute("DELETE FROM graded_results")
            cur.execute("DELETE FROM scan_incidents")
            cur.execute("DELETE FROM audit_log")
            cur.execute("DELETE FROM processed_files")
            conn.commit()
            conn.close()
        print("🧹 Base de datos de lote reiniciada (padrón y claves conservados).")

    def reset_all_exam_data(self, create_backup=True):
        """
        Reinicia por completo el sistema para iniciar un nuevo examen desde cero:
        crea un respaldo automático en backups/ antes de limpiar Claves, Padrón,
        Vacantes, Lote, Resultados, Incidencias, Bitácora y recortes temporales.
        """
        backup_path = None
        if create_backup and self.db_path and os.path.exists(self.db_path) and os.path.getsize(self.db_path) > 0:
            db_dir = os.path.dirname(os.path.abspath(self.db_path))
            backups_dir = os.path.join(db_dir, "backups")
            os.makedirs(backups_dir, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup_path = os.path.join(backups_dir, f"omr_backup_{stamp}.db")
            shutil.copy2(self.db_path, backup_path)

        with self._db_lock:
            conn = sqlite3.connect(self.db_path)
            cur = conn.cursor()
            for tbl in (
                "identification_sheets",
                "answer_sheets",
                "graded_results",
                "scan_incidents",
                "audit_log",
                "processed_files",
                "answer_keys",
                "applicants",
                "vacancies",
            ):
                cur.execute(f"DELETE FROM {tbl}")
            conn.commit()
            conn.close()

        for folder in ("scanned_alignments", "scan_incidents", "temp_preview"):
            if os.path.isdir(folder):
                shutil.rmtree(folder, ignore_errors=True)

        print("🧹 Examen completo reiniciado desde cero (Claves, Padrón, Vacantes y Lote limpiados).")
        return backup_path

    # ------------------------------------------------------------------
    # HISTORIAL DE PDFs PROCESADOS Y DETECCIÓN DE ARCHIVOS DUPLICADOS
    # ------------------------------------------------------------------

    @staticmethod
    def compute_file_sha256(file_path):
        """Calcula huella SHA-256 por bloques de 256 KB (rápido y bajo consumo de RAM)."""
        if not file_path or not os.path.exists(file_path):
            return ""
        h = hashlib.sha256()
        with open(file_path, "rb") as fh:
            while True:
                chunk = fh.read(262144)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()

    def register_processed_file(self, file_path, scan_mode="auto", total_pages=0, sheets_registered=0, file_hash=None):
        """Registra en el historial un archivo PDF/imagen que ya fue procesado en el lote."""
        fname = os.path.basename(file_path)
        fhash = file_hash if file_hash is not None else self.compute_file_sha256(file_path)
        with self._db_lock:
            conn = sqlite3.connect(self.db_path)
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO processed_files (file_name, file_hash, scan_mode, total_pages, sheets_registered)
                VALUES (?, ?, ?, ?, ?)
            """, (fname, fhash, (scan_mode or "auto").lower(), int(total_pages or 0), int(sheets_registered or 0)))
            conn.commit()
            conn.close()

    def get_processed_files(self):
        """Devuelve el historial de PDFs/imágenes ya procesados en el lote actual."""
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("""
            SELECT id, file_name, file_hash, scan_mode, total_pages, sheets_registered, processed_at
            FROM processed_files
            ORDER BY id DESC
        """)
        rows = cur.fetchall()
        conn.close()
        return [
            {
                "id": r[0],
                "file_name": r[1] or "",
                "file_hash": r[2] or "",
                "scan_mode": r[3] or "auto",
                "total_pages": int(r[4] or 0),
                "sheets_registered": int(r[5] or 0),
                "processed_at": r[6] or "",
            }
            for r in rows
        ]

    def get_processed_files_summary(self):
        """Retorna (cantidad_archivos_procesados, total_paginas_procesadas)."""
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*), COALESCE(SUM(total_pages), 0) FROM processed_files")
        cnt, pgs = cur.fetchone()
        conn.close()
        return int(cnt or 0), int(pgs or 0)

    def check_file_already_processed(self, file_path):
        """
        Verifica si un archivo ya fue procesado anteriormente en el lote actual,
        comparando primero por contenido exacto (SHA-256) y luego por nombre de archivo.
        Retorna dict con los datos del procesamiento previo o None si es nuevo.
        """
        fname = os.path.basename(file_path or "").strip()
        if not fname:
            return None
        fhash = self.compute_file_sha256(file_path) if os.path.exists(file_path) else ""
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        row = None
        match_reason = ""
        if fhash:
            cur.execute("""
                SELECT id, file_name, file_hash, scan_mode, total_pages, sheets_registered, processed_at
                FROM processed_files
                WHERE file_hash = ?
                ORDER BY id DESC LIMIT 1
            """, (fhash,))
            row = cur.fetchone()
            if row:
                match_reason = "contenido_identico"
        if not row:
            cur.execute("""
                SELECT id, file_name, file_hash, scan_mode, total_pages, sheets_registered, processed_at
                FROM processed_files
                WHERE LOWER(file_name) = LOWER(?)
                ORDER BY id DESC LIMIT 1
            """, (fname,))
            row = cur.fetchone()
            if row:
                match_reason = "mismo_nombre"
        conn.close()
        if not row:
            return None
        return {
            "id": row[0],
            "file_name": row[1] or "",
            "file_hash": row[2] or "",
            "scan_mode": row[3] or "auto",
            "total_pages": int(row[4] or 0),
            "sheets_registered": int(row[5] or 0),
            "processed_at": row[6] or "",
            "match_reason": match_reason,
        }

    def load_saved_results(self):
        """Recupera los resultados ya calificados y guardados en SQLite para restaurar la sesión al abrir."""
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("""
            SELECT sheet_code, student_id, student_name, career, career_code,
                   career_2, career_code_2, area, applicant_status, theme,
                   sync_status, correct_count, incorrect_count, blank_count,
                   multiple_count, raw_score, final_score, admission_result,
                   source_info, status
            FROM graded_results
            ORDER BY final_score DESC, raw_score DESC, sheet_code ASC
        """)
        rows = cur.fetchall()
        conn.close()
        results = []
        for r in rows:
            results.append({
                "sheet_code": r[0] or "",
                "student_id": r[1] or "",
                "student_name": r[2] or "",
                "career": r[3] or "",
                "career_code": r[4] or "",
                "career_2": r[5] or "",
                "career_code_2": r[6] or "",
                "area": r[7] or "",
                "applicant_status": r[8] or "",
                "theme": r[9] or "N/A",
                "sync_status": r[10] or "SIN_TIRA",
                "correct": int(r[11] or 0),
                "incorrect": int(r[12] or 0),
                "blank": int(r[13] or 0),
                "multiple": int(r[14] or 0),
                "raw_score": float(r[15] or 0.0),
                "final_score": float(r[16] or 0.0),
                "admission_result": r[17] or "",
                "source_info": r[18] or "",
                "status": r[19] or "",
            })
        return results

    # ------------------------------------------------------------------
    # GESTIÓN DE CLAVES POR ÁREA (A, B, C, D) Y TEMA (P, Q, R, S, T, U)
    # ------------------------------------------------------------------

    VALID_AREAS = ["A", "B", "C", "D"]
    VALID_THEMES = ["P", "Q", "R", "S", "T", "U"]

    @classmethod
    def _normalize_area(cls, raw_val):
        if raw_val is None or (isinstance(raw_val, float) and np.isnan(raw_val)):
            return ""
        s = str(raw_val).strip().upper()
        for prefix in ["ÁREA", "AREA", "GRUPO"]:
            if s.startswith(prefix):
                s = s[len(prefix):].strip()
        s = re.sub(r"[^A-Z]", "", s)
        if s in cls.VALID_AREAS:
            return s
        return ""

    def save_answer_keys(self, keys_dict):
        """
        Persiste el diccionario de claves en SQLite.
        Soporta formato jerárquico {area: {theme: {Q01: 'A'}}} y formato plano {theme: {Q01: 'A'}} (asignado a Área A).
        """
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()

        # Normalizar a {area: {theme: {Q01: opt}}}
        is_area_map = any(str(k).upper() in self.VALID_AREAS for k in keys_dict.keys())
        normalized = keys_dict if is_area_map else {"A": keys_dict}

        for area, themes_map in normalized.items():
            norm_area = self._normalize_area(area) or "A"
            if not isinstance(themes_map, dict):
                continue
            for theme, q_map in themes_map.items():
                norm_theme = str(theme).strip().upper()
                if norm_theme not in self.VALID_THEMES or not isinstance(q_map, dict):
                    continue
                clean_map = {
                    k.upper(): v.upper()
                    for k, v in q_map.items()
                    if not k.startswith("_") and str(v).upper() in ["A", "B", "C", "D", "E"]
                }
                cur.execute("""
                    INSERT OR REPLACE INTO answer_keys (area, theme, keys_json, updated_at)
                    VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                """, (norm_area, norm_theme, json.dumps(clean_map)))
        conn.commit()
        conn.close()

    def load_answer_keys(self):
        """Carga las claves guardadas como {area: {theme: {Q01: 'A'}}}. Devuelve None si no existen."""
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("SELECT area, theme, keys_json FROM answer_keys ORDER BY area, theme")
        rows = cur.fetchall()
        conn.close()
        if not rows:
            return None
        res = {}
        for area, theme, kjson in rows:
            res.setdefault(area, {})[theme] = json.loads(kjson)
        return res

    @staticmethod
    def _normalize_question_key(raw_q):
        """Normaliza '1', '01', 'Q1', 'P01' a formato estándar 'Q01'."""
        m = re.search(r"(\d+)", str(raw_q))
        if not m:
            return None
        num = int(m.group(1))
        if 1 <= num <= 200:
            return f"Q{num:02d}"
        return None

    def export_keys_template_excel(self, output_path="plantilla_claves_unsaac.xlsx"):
        """Genera un libro Excel con 4 pestañas (Area A, Area B, Area C, Area D) y temas P..U."""
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment

        wb = openpyxl.Workbook()
        header_fill = PatternFill(start_color="7A1C24", end_color="7A1C24", fill_type="solid")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")

        for idx, area in enumerate(self.VALID_AREAS):
            ws = wb.active if idx == 0 else wb.create_sheet(f"Area {area}")
            ws.title = f"Area {area}"
            headers = ["Pregunta", "P", "Q", "R", "S", "T", "U"]
            ws.append(headers)
            for col_idx in range(1, len(headers) + 1):
                c = ws.cell(row=1, column=col_idx)
                c.fill = header_fill
                c.font = header_font
                c.alignment = Alignment(horizontal="center")
            for i in range(1, 81):
                ws.append([f"Q{i:02d}", "", "", "", "", "", ""])

        wb.save(output_path)
        return output_path

    def _parse_keys_dataframe(self, df, default_area="A"):
        """Extrae {area: {theme: {Qxx: opt}}} desde un DataFrame de claves."""
        df = df.copy()
        df.columns = [str(c).strip() for c in df.columns]
        col_lower = {c.lower(): c for c in df.columns}
        valid_opts = {"A", "B", "C", "D", "E"}

        area_col = next((col_lower[k] for k in ["area", "área", "grupo"] if k in col_lower), None)
        tema_col = next((col_lower[k] for k in ["tema", "theme", "tipo"] if k in col_lower), None)
        preg_col = next((col_lower[k] for k in ["pregunta", "nro", "item", "question", "q"] if k in col_lower), None)
        resp_col = next((col_lower[k] for k in ["respuesta", "clave", "key", "opcion", "answer"] if k in col_lower), None)

        parsed = {}
        if tema_col and preg_col and resp_col:
            for _, row in df.iterrows():
                ar = self._normalize_area(row.get(area_col)) if area_col else default_area
                ar = ar or default_area
                t = str(row.get(tema_col, "")).strip().upper()
                qk = self._normalize_question_key(row.get(preg_col, ""))
                ans = str(row.get(resp_col, "")).strip().upper()
                if t in self.VALID_THEMES and qk and ans in valid_opts:
                    parsed.setdefault(ar, {}).setdefault(t, {})[qk] = ans
            return parsed

        theme_cols = {}
        for c in df.columns:
            cu = c.upper().replace("TEMA", "").strip()
            if cu in self.VALID_THEMES:
                theme_cols[cu] = c

        if not theme_cols:
            return {}

        for row_idx, row in df.iterrows():
            ar = self._normalize_area(row.get(area_col)) if area_col else default_area
            ar = ar or default_area
            qk = self._normalize_question_key(row.get(preg_col, "")) if preg_col else (self._normalize_question_key(row.iloc[0]) or f"Q{row_idx + 1:02d}")
            if not qk:
                continue
            for t, col_name in theme_cols.items():
                val = str(row.get(col_name, "")).strip().upper()
                if val in valid_opts:
                    parsed.setdefault(ar, {}).setdefault(t, {})[qk] = val
        return parsed

    @staticmethod
    def _read_tabular_file(file_path):
        """Lee Excel (.xlsx/.xls) o CSV soportando codificaciones UTF-8/CP1252/Latin-1 y separadores ',' o ';'."""
        ext = os.path.splitext(file_path)[1].lower()
        if ext != ".csv":
            return pd.read_excel(file_path, dtype=str)

        last_err = None
        for enc in ["utf-8-sig", "utf-8", "cp1252", "latin-1"]:
            try:
                with open(file_path, "r", encoding=enc) as f:
                    sample = f.read(4096)
                sep = ";" if sample.count(";") > sample.count(",") else ","
                return pd.read_csv(file_path, dtype=str, encoding=enc, sep=sep)
            except Exception as err:
                last_err = err
        raise ValueError(f"No se pudo leer el archivo CSV (codificación/formato inválido): {last_err}")

    def import_keys_from_excel(self, file_path, default_area="A"):
        """
        Importa claves desde Excel (.xlsx/.xls) o CSV.
        Soporta libros multipestaña ('Area A', 'Area B', 'Area C', 'Area D')
        y hojas únicas con columna Área o asignadas a `default_area`.
        """
        ext = os.path.splitext(file_path)[1].lower()
        imported = {}

        if ext == ".csv":
            df = self._read_tabular_file(file_path)
            imported = self._parse_keys_dataframe(df, default_area=default_area)
        else:
            with pd.ExcelFile(file_path) as xl:
                for sheet_name in xl.sheet_names:
                    sheet_area = self._normalize_area(sheet_name) or default_area
                    df = xl.parse(sheet_name, dtype=str)
                    if df.empty:
                        continue
                    sheet_parsed = self._parse_keys_dataframe(df, default_area=sheet_area)
                    for ar, t_map in sheet_parsed.items():
                        for t, q_map in t_map.items():
                            imported.setdefault(ar, {}).setdefault(t, {}).update(q_map)

        if not imported:
            raise ValueError("No se encontraron claves válidas (Áreas A-D, Temas P-U, Opciones A-E) en el archivo.")

        existing = self.load_answer_keys() or {}
        for ar, t_map in imported.items():
            existing.setdefault(ar, {}).update(t_map)
        self.save_answer_keys(existing)

        parts = []
        for ar in sorted(imported.keys()):
            t_list = ", ".join(f"{t}({len(v)})" for t, v in sorted(imported[ar].items()))
            parts.append(f"Área {ar}: {t_list}")
        return existing, " | ".join(parts)

    def import_keys_from_omr(self, file_path, target_area="A"):
        """
        Lee una o varias Hojas Clave físicas escaneadas (PDF o imagen) para un Área específica,
        detecta el Tema marcado (P-U) y extrae las 80 respuestas válidas (A-E).
        """
        norm_area = self._normalize_area(target_area) or "A"
        ext = os.path.splitext(file_path)[1].lower()
        is_img = ext in ['.png', '.jpg', '.jpeg', '.bmp', '.tiff', '.webp']
        doc = None if is_img else fitz.open(file_path)
        total_pages = 1 if is_img else len(doc)

        imported = {}
        warnings = []

        for page_idx in range(total_pages):
            raw_img = self.rasterize_pdf_page(file_path, page_num=page_idx, dpi=300)
            img_bgr, sheet_type = self.auto_orient_page(raw_img)
            h, w = img_bgr.shape[:2]

            aligned_r = None
            key_fmt = "standard"
            if sheet_type == "single_half":
                markers = self.engine.find_fiducial_markers(img_bgr)
                if len(markers) == 4:
                    pts = [(m[0], m[1]) for m in markers]
                    aligned_r, _ = self.engine.align_quad(img_bgr, pts, out_w=1500, out_h=1500)
            elif sheet_type == "full_sheet":
                cut_x = int((95.0 / 297.0) * w)
                right_half = img_bgr[:, cut_x:]
                m_right = self.engine.find_fiducial_markers(right_half)
                if len(m_right) == 4:
                    pts_r = [(m[0], m[1]) for m in m_right]
                    aligned_r, _ = self.engine.align_quad(right_half, pts_r, out_w=1500, out_h=1500)
            elif sheet_type == "full_sheet_500001":
                cut_x = int(w * 0.382)
                aligned_r, _ = self.engine.align_500001_half(img_bgr[:, cut_x:], is_id=False)
                key_fmt = "500001"
            elif sheet_type == "single_ans_500001":
                aligned_r, _ = self.engine.align_500001_half(img_bgr, is_id=False)
                key_fmt = "500001"

            if aligned_r is None:
                warnings.append(f"Página {page_idx + 1}: No se detectaron marcadores/anclajes válidos en la sección de respuestas.")
                continue

            answers = self.engine.read_answers_section(aligned_r, sheet_format=key_fmt)
            theme = answers.get("_THEME_", "SIN_TEMA")
            if theme not in self.VALID_THEMES:
                warnings.append(f"Página {page_idx + 1}: Tema inválido o no marcado ({theme}).")
                continue

            clean_ans = {
                k: v for k, v in answers.items()
                if not k.startswith("_") and v in ["A", "B", "C", "D", "E"]
            }
            if not clean_ans:
                warnings.append(f"Página {page_idx + 1} (Área {norm_area} - Tema {theme}): No se detectaron burbujas marcadas.")
                continue

            imported[theme] = clean_ans

        if doc is not None:
            doc.close()

        if imported:
            existing = self.load_answer_keys() or {}
            existing.setdefault(norm_area, {}).update(imported)
            self.save_answer_keys(existing)
            return existing, imported, warnings

        return self.load_answer_keys() or {}, {}, warnings

    def preview_single_key_from_omr(self, file_path, target_area="A", target_theme="P"):
        """
        Lee una Hoja Clave física escaneada (PDF o imagen) para previsualizarla ANTES de guardar
        en una celda específica (Área, Tema). No modifica la base de datos.
        """
        norm_area = self._normalize_area(target_area) or "A"
        norm_theme = str(target_theme or "P").strip().upper()
        ext = os.path.splitext(file_path)[1].lower()
        is_img = ext in ['.png', '.jpg', '.jpeg', '.bmp', '.tiff', '.webp']
        doc = None if is_img else fitz.open(file_path)
        total_pages = 1 if is_img else len(doc)

        candidates = []
        warnings = []

        try:
            for page_idx in range(total_pages):
                raw_img = self.rasterize_pdf_page(file_path, page_num=page_idx, dpi=300)
                img_bgr, sheet_type = self.auto_orient_page(raw_img)
                h, w = img_bgr.shape[:2]

                aligned_r = None
                key_fmt = "standard"
                if sheet_type == "single_half":
                    markers = self.engine.find_fiducial_markers(img_bgr)
                    if len(markers) == 4:
                        pts = [(m[0], m[1]) for m in markers]
                        aligned_r, _ = self.engine.align_quad(img_bgr, pts, out_w=1500, out_h=1500)
                elif sheet_type == "full_sheet":
                    cut_x = int((95.0 / 297.0) * w)
                    right_half = img_bgr[:, cut_x:]
                    m_right = self.engine.find_fiducial_markers(right_half)
                    if len(m_right) == 4:
                        pts_r = [(m[0], m[1]) for m in m_right]
                        aligned_r, _ = self.engine.align_quad(right_half, pts_r, out_w=1500, out_h=1500)
                elif sheet_type == "full_sheet_500001":
                    cut_x = int(w * 0.382)
                    aligned_r, _ = self.engine.align_500001_half(img_bgr[:, cut_x:], is_id=False)
                    key_fmt = "500001"
                elif sheet_type == "single_ans_500001":
                    aligned_r, _ = self.engine.align_500001_half(img_bgr, is_id=False)
                    key_fmt = "500001"

                if aligned_r is None:
                    warnings.append(f"Página {page_idx + 1}: No se detectaron marcadores/anclajes válidos en la sección de respuestas.")
                    continue

                raw_ans = self.engine.read_answers_section(aligned_r, sheet_format=key_fmt)
                detected_theme = raw_ans.get("_THEME_", "SIN_TEMA")
                clean_ans = {}
                blank_qs = []
                multiple_qs = []
                for qn in range(1, 81):
                    qk = f"Q{qn:02d}"
                    val = raw_ans.get(qk, "BLANK")
                    if val in ("A", "B", "C", "D", "E"):
                        clean_ans[qk] = val
                    elif val == "MULTIPLE_MARK":
                        multiple_qs.append(qk)
                    else:
                        blank_qs.append(qk)

                candidates.append({
                    "page_num": page_idx + 1,
                    "detected_theme": detected_theme,
                    "answers": clean_ans,
                    "raw_answers": raw_ans,
                    "valid_count": len(clean_ans),
                    "blank_questions": blank_qs,
                    "multiple_questions": multiple_qs,
                })
        finally:
            if doc is not None:
                doc.close()

        if not candidates:
            return {
                "ok": False,
                "target_area": norm_area,
                "target_theme": norm_theme,
                "detected_theme": "NO_DETECTADO",
                "theme_mismatch": False,
                "page_num": 1,
                "total_pages": total_pages,
                "answers": {},
                "valid_count": 0,
                "total_questions": 80,
                "blank_questions": [f"Q{i:02d}" for i in range(1, 81)],
                "multiple_questions": [],
                "warnings": warnings or ["No se pudo leer ninguna hoja OMR válida en el archivo."],
            }

        # Si el PDF tiene varias páginas, priorizar la que coincide con el tema seleccionado
        chosen = next((c for c in candidates if c["detected_theme"] == norm_theme), candidates[0])
        det_theme = chosen["detected_theme"]
        mismatch = (det_theme != norm_theme)
        if det_theme in ("SIN_TEMA", "MULTIPLE_THEME"):
            warnings.append(f"Tema en la hoja física: {det_theme}. Si confirmas, se guardará en Área {norm_area} · Tema {norm_theme}.")
        elif mismatch:
            warnings.append(f"La hoja física marca Tema '{det_theme}', pero seleccionaste Tema '{norm_theme}'. Verifica antes de guardar.")
        if chosen["multiple_questions"]:
            warnings.append(f"Doble marca detectada en {len(chosen['multiple_questions'])} pregunta(s): {', '.join(chosen['multiple_questions'][:10])}.")
        if chosen["blank_questions"]:
            warnings.append(f"{len(chosen['blank_questions'])} pregunta(s) sin marca válida: {', '.join(chosen['blank_questions'][:10])}.")

        return {
            "ok": chosen["valid_count"] > 0,
            "target_area": norm_area,
            "target_theme": norm_theme,
            "detected_theme": det_theme,
            "theme_mismatch": mismatch,
            "page_num": chosen["page_num"],
            "total_pages": total_pages,
            "answers": chosen["answers"],
            "valid_count": chosen["valid_count"],
            "total_questions": 80,
            "blank_questions": chosen["blank_questions"],
            "multiple_questions": chosen["multiple_questions"],
            "warnings": warnings,
        }

    # ------------------------------------------------------------------
    # GESTIÓN DE PADRÓN OFICIAL DE POSTULANTES
    # ------------------------------------------------------------------

    @staticmethod
    def _clean_dni(raw_val):
        if raw_val is None or (isinstance(raw_val, float) and np.isnan(raw_val)):
            return ""
        s = str(raw_val).strip()
        if s.endswith(".0"):
            s = s[:-2]
        s = re.sub(r"\s+", "", s)
        if s.isdigit() and len(s) < 8:
            s = s.zfill(8)
        return s

    def export_applicants_template_excel(self, output_path="plantilla_padron_postulantes.xlsx"):
        """Genera una plantilla Excel con Código, Abreviatura, 1.ª y 2.ª Opción, más el Catálogo de Escuelas."""
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Padron"
        headers = [
            "DNI", "Apellidos y Nombres",
            "Codigo Opción 1", "Escuela Opción 1", "Abreviatura 1",
            "Codigo Opción 2", "Escuela Opción 2", "Abreviatura 2",
            "Área", "Aula"
        ]
        ws.append(headers)

        header_fill = PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        for col_idx in range(1, len(headers) + 1):
            c = ws.cell(row=1, column=col_idx)
            c.fill = header_fill
            c.font = header_font
            c.alignment = Alignment(horizontal="center")

        ws.append(["47773611", "QUISPE MAMANI JUAN CARLOS", "112", "INGENIERIA INFORMATICA Y DE SISTEMAS", "IN", "111", "MATEMATICA", "ME", "A", "A-101"])
        ws.append(["72910483", "CCAHUANA LOPEZ MARIA ELENA", "205", "MEDICINA HUMANA", "MD", "203", "ENFERMERIA", "EN", "B", "B-204"])

        if self.schools_list:
            ws_cat = wb.create_sheet("Catalogo Escuelas")
            cat_headers = ["Código", "Escuela Profesional", "Abreviatura", "Área", "Filial"]
            ws_cat.append(cat_headers)
            for c_idx in range(1, len(cat_headers) + 1):
                c = ws_cat.cell(row=1, column=c_idx)
                c.fill = PatternFill(start_color="7A1C24", end_color="7A1C24", fill_type="solid")
                c.font = header_font
                c.alignment = Alignment(horizontal="center")
            for s in self.schools_list:
                if not s.get("is_hidden"):
                    ws_cat.append([s.get("codigo_carrera", ""), s.get("nombre", ""), s.get("siglas", ""), s.get("area", ""), s.get("filial", "")])

        wb.save(output_path)
        return output_path

    def preview_applicants_import(self, file_path, strict_codes=True):
        """
        Analiza un Padrón (Excel/CSV) antes de guardarlo en BD:
        - Detecta DNIs duplicados y DNIs con longitud distinta a 8 dígitos.
        - Valida estrictamente los códigos de carrera contra unsaac_schools.json.
        - Valida que la 2.ª opción pertenezca a la misma Área que la 1.ª opción.
        """
        df = self._read_tabular_file(file_path)
        df.columns = [str(c).strip() for c in df.columns]
        col_lower = {self._norm_text(c).replace("_", " "): c for c in df.columns}

        def find_col(candidates):
            for cand in candidates:
                nc = self._norm_text(cand).replace("_", " ")
                if nc in col_lower:
                    return col_lower[nc]
            return None

        dni_col = find_col(["dni", "documento", "nro_doc", "nro documento", "codigo postulante", "identificacion"])
        if not dni_col:
            raise ValueError("El archivo debe contener una columna llamada 'DNI' (o 'Documento').")

        full_col = find_col(["apellidos y nombres", "nombre_completo", "nombres completos", "postulante", "estudiante", "nombre"])
        pat_col = find_col(["apellido paterno", "apellido_paterno", "paterno"])
        mat_col = find_col(["apellido materno", "apellido_materno", "materno"])
        nom_col = find_col(["nombres"])

        code1_col = find_col(["codigo opcion 1", "codigo carrera", "codigo_carrera", "cod_1", "codigo 1", "cod opcion 1", "codigo escuela", "codigo"])
        car1_col = find_col(["escuela opcion 1", "escuela profesional", "escuela", "carrera", "programa", "especialidad", "opcion 1"])
        abbr1_col = find_col(["abreviatura 1", "siglas 1", "siglas opcion 1", "abreviatura", "siglas"])

        code2_col = find_col(["codigo opcion 2", "codigo_2", "cod_2", "codigo 2", "cod opcion 2"])
        car2_col = find_col(["escuela opcion 2", "segunda opcion", "opcion 2", "carrera 2", "escuela 2"])
        abbr2_col = find_col(["abreviatura 2", "siglas 2", "siglas opcion 2"])

        area_col = find_col(["area", "grupo", "area academica"])
        room_col = find_col(["aula", "salon", "ambiente"])

        def clean_cell(val):
            s = str(val or "").strip()
            return "" if s.lower() == "nan" else s

        records = []
        seen_dnis = {}
        duplicates = []
        errors = []
        warnings = []
        by_area = {"A": 0, "B": 0, "C": 0, "D": 0, "SIN_AREA": 0}
        with_opt2 = 0

        for idx, row in df.iterrows():
            excel_row = idx + 2
            dni = self._clean_dni(row.get(dni_col))
            if not dni or dni.lower() == "nan":
                continue

            if not (dni.isdigit() and len(dni) == 8):
                warnings.append(f"Fila {excel_row}: DNI '{dni}' no tiene 8 dígitos numéricos.")

            seen_dnis.setdefault(dni, []).append(excel_row)

            if full_col:
                full_name = clean_cell(row.get(full_col))
            else:
                parts = [clean_cell(row.get(c)) for c in [pat_col, mat_col, nom_col] if c]
                full_name = " ".join(p for p in parts if p).strip()

            raw_c1 = clean_cell(row.get(code1_col)) if code1_col else ""
            raw_n1 = clean_cell(row.get(car1_col)) if car1_col else ""
            raw_s1 = clean_cell(row.get(abbr1_col)) if abbr1_col else ""
            raw_a1 = clean_cell(row.get(area_col)) if area_col else ""

            c1, n1, s1, a1 = self._resolve_school(code=raw_c1, name=raw_n1, siglas=raw_s1, area=raw_a1)
            if strict_codes and self.schools_by_code:
                if not c1 or c1 not in self.schools_by_code:
                    errors.append(f"Fila {excel_row} (DNI {dni}): Código 1.ª opción '{raw_c1 or raw_n1}' no existe en catálogo UNSAAC.")

            raw_c2 = clean_cell(row.get(code2_col)) if code2_col else ""
            raw_n2 = clean_cell(row.get(car2_col)) if car2_col else ""
            raw_s2 = clean_cell(row.get(abbr2_col)) if abbr2_col else ""
            c2, n2, s2, a2 = self._resolve_school(code=raw_c2, name=raw_n2, siglas=raw_s2)

            if (raw_c2 or raw_n2) and strict_codes and self.schools_by_code:
                if not c2 or c2 not in self.schools_by_code:
                    errors.append(f"Fila {excel_row} (DNI {dni}): Código 2.ª opción '{raw_c2 or raw_n2}' no existe en catálogo UNSAAC.")
                elif a1 and a2 and a2 != a1:
                    errors.append(f"Fila {excel_row} (DNI {dni}): 2.ª opción '{c2} - {n2}' es Área {a2}, debe ser del mismo Área {a1}.")

            # Si 2.ª opción está vacía, es igual a la 1.ª o es de distinta área, anular 2.ª opción
            if (c2 and c1 and c2 == c1) or (n2 and n1 and self._norm_text(n2) == self._norm_text(n1)):
                warnings.append(f"Fila {excel_row} (DNI {dni}): 2.ª opción igual a la 1.ª opción ({c1}); se omite.")
                c2, n2, s2 = "", "", ""
            elif (not c2 and not n2) or (a1 and a2 and a2 != a1):
                c2, n2, s2 = "", "", ""
            else:
                with_opt2 += 1

            classroom = clean_cell(row.get(room_col)) if room_col else ""
            by_area[a1 if a1 in ("A", "B", "C", "D") else "SIN_AREA"] += 1
            records.append((dni, full_name.upper(), n1, c1, s1, n2, c2, s2, a1, classroom.upper()))

        for dni_val, r_list in seen_dnis.items():
            if len(r_list) > 1:
                duplicates.append(f"DNI {dni_val} repetido en filas: {', '.join(map(str, r_list))}")

        if not records:
            raise ValueError("No se encontraron registros válidos con DNI en el archivo.")

        return {
            "records": records,
            "duplicates": duplicates,
            "errors": errors,
            "warnings": warnings,
            "summary": {
                "total": len(records),
                "by_area": by_area,
                "with_opt2": with_opt2
            }
        }

    def commit_applicants_records(self, records, replace_existing=True):
        """Guarda en SQLite la lista validada de postulantes."""
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        if replace_existing:
            cur.execute("DELETE FROM applicants")
        cur.executemany("""
            INSERT OR REPLACE INTO applicants
            (dni, full_name, career, career_code, career_abbr, career_2, career_code_2, career_abbr_2, area, classroom)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, records)
        conn.commit()
        conn.close()
        return len(records)

    def import_applicants_from_excel(self, file_path, replace_existing=True):
        """Importa el padrón oficial con soporte de código de carrera, abreviatura y 2.ª opción."""
        preview = self.preview_applicants_import(file_path, strict_codes=False)
        return self.commit_applicants_records(preview["records"], replace_existing=replace_existing)

    def get_applicants_summary_by_area(self):
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("SELECT area, COUNT(*) FROM applicants GROUP BY area")
        rows = cur.fetchall()
        conn.close()
        return {r[0] or "SIN_AREA": r[1] for r in rows}

    def get_applicants_count(self):
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM applicants")
        cnt = cur.fetchone()[0]
        conn.close()
        return cnt

    def get_all_applicants(self):
        """Retorna la lista completa de postulantes cargados en el padrón oficial."""
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("""
            SELECT dni, full_name, area, career_code, career, career_abbr,
                   career_code_2, career_2, career_abbr_2, classroom
            FROM applicants
            ORDER BY area ASC, career ASC, full_name ASC
        """)
        rows = cur.fetchall()
        conn.close()
        return [
            {
                "dni": r[0] or "",
                "full_name": r[1] or "",
                "area": r[2] or "",
                "career_code": r[3] or "",
                "career": r[4] or "",
                "career_abbr": r[5] or "",
                "career_code_2": r[6] or "",
                "career_2": r[7] or "",
                "career_abbr_2": r[8] or "",
                "classroom": r[9] or "",
            }
            for r in rows
        ]

    def get_applicants_statistics(self):
        """Calcula estadísticas detalladas del padrón: total, por área, por escuela y 2.ª opción."""
        applicants = self.get_all_applicants()
        total = len(applicants)
        by_area = {"A": 0, "B": 0, "C": 0, "D": 0}
        other_area = 0
        with_opt2 = 0
        school_stats = {}

        for a in applicants:
            ar = (a["area"] or "").strip().upper()
            if ar in by_area:
                by_area[ar] += 1
            else:
                other_area += 1

            c1_code = (a["career_code"] or "").strip().upper()
            c1_name = (a["career"] or "SIN ESCUELA").strip()
            k1 = (ar, c1_code, c1_name)
            if k1 not in school_stats:
                school_stats[k1] = {
                    "area": ar,
                    "career_code": c1_code,
                    "career": c1_name,
                    "count_opt1": 0,
                    "count_opt2": 0,
                }
            school_stats[k1]["count_opt1"] += 1

            c2_code = (a["career_code_2"] or "").strip().upper()
            c2_name = (a["career_2"] or "").strip()
            if c2_name or c2_code:
                with_opt2 += 1
                k2 = (ar, c2_code, c2_name or c2_code)
                if k2 not in school_stats:
                    school_stats[k2] = {
                        "area": ar,
                        "career_code": c2_code,
                        "career": c2_name or c2_code,
                        "count_opt1": 0,
                        "count_opt2": 0,
                    }
                school_stats[k2]["count_opt2"] += 1

        by_school = sorted(
            school_stats.values(),
            key=lambda x: (-x["count_opt1"], x["area"], x["career"]),
        )
        return {
            "total": total,
            "with_second_option": with_opt2,
            "without_second_option": max(0, total - with_opt2),
            "by_area": by_area,
            "other_area": other_area,
            "by_school": by_school,
            "schools_count": sum(1 for s in by_school if s["count_opt1"] > 0),
        }

    def clear_applicants(self):
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("DELETE FROM applicants")
        conn.commit()
        conn.close()

    def lookup_applicant(self, student_id, cur):
        """
        Busca al postulante en el padrón oficial.
        Devuelve diccionario con datos completos (incluyendo código y 2.ª opción) y estado_padron.
        """
        empty = {
            "full_name": "", "career": "", "career_code": "", "career_abbr": "",
            "career_2": "", "career_code_2": "", "career_abbr_2": "",
            "area": "", "status": "SIN_PADRON"
        }
        cur.execute("SELECT COUNT(*) FROM applicants")
        if cur.fetchone()[0] == 0:
            return empty

        if not student_id or student_id in ("UNKNOWN", "DESCONOCIDO"):
            empty["status"] = "DNI_NO_LEIDO"
            return empty

        cols = "full_name, career, career_code, career_abbr, career_2, career_code_2, career_abbr_2, area"
        cur.execute(f"SELECT {cols} FROM applicants WHERE dni = ?", (student_id,))
        exact = cur.fetchone()
        if exact:
            return {
                "full_name": exact[0] or "", "career": exact[1] or "", "career_code": exact[2] or "",
                "career_abbr": exact[3] or "", "career_2": exact[4] or "", "career_code_2": exact[5] or "",
                "career_abbr_2": exact[6] or "", "area": exact[7] or "", "status": "VERIFICADO_PADRON"
            }

        if "?" in student_id:
            like_pattern = student_id.replace("?", "_")
            cur.execute(f"SELECT dni, {cols} FROM applicants WHERE dni LIKE ? LIMIT 5", (like_pattern,))
            matches = cur.fetchall()
            if len(matches) == 1:
                m = matches[0]
                return {
                    "full_name": m[1] or "", "career": m[2] or "", "career_code": m[3] or "",
                    "career_abbr": m[4] or "", "career_2": m[5] or "", "career_code_2": m[6] or "",
                    "career_abbr_2": m[7] or "", "area": m[8] or "", "status": f"SUGERENCIA_DNI ({m[0]})"
                }
            elif len(matches) > 1:
                empty["status"] = f"DNI_DUDOSO ({len(matches)} coincidencias)"
                return empty
            empty["status"] = "DNI_ILEGIBLE_NO_HALLADO"
            return empty

        empty["status"] = "NO_EN_PADRON"
        return empty

    # ------------------------------------------------------------------
    # REGISTRO DE INCIDENCIAS DE ESCANEO
    # ------------------------------------------------------------------

    def register_incident(self, page_num, section, reason, preview_img=None):
        """Registra una página o mitad que no pudo ser leída para revisión del operador."""
        preview_path = ""
        if preview_img is not None:
            os.makedirs("scan_incidents", exist_ok=True)
            safe_sec = re.sub(r"[^a-zA-Z0-9_-]", "_", section)
            preview_path = os.path.join("scan_incidents", f"inc_pag{page_num}_{safe_sec}.png")
            h, w = preview_img.shape[:2]
            max_w = 1000
            if w > max_w:
                scale = max_w / float(w)
                save_img = cv2.resize(preview_img, (max_w, int(h * scale)))
            else:
                save_img = preview_img
            cv2.imwrite(preview_path, save_img)

        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO scan_incidents (page_num, section, reason, preview_path)
            VALUES (?, ?, ?, ?)
        """, (page_num, section, reason, preview_path))
        conn.commit()
        conn.close()

    def get_scan_incidents(self):
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("""
            SELECT id, page_num, section, reason, preview_path, created_at
            FROM scan_incidents
            ORDER BY page_num ASC, id ASC
        """)
        rows = cur.fetchall()
        conn.close()
        return [
            {
                "id": r[0],
                "page_num": r[1],
                "section": r[2],
                "reason": r[3],
                "preview_path": r[4],
                "created_at": r[5]
            }
            for r in rows
        ]

    def register_identification(self, sheet_code, student_id, sync_id=None, aligned_img_path=None, source_file="", source_page=0, sheet_format="standard"):
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("""
            INSERT OR REPLACE INTO identification_sheets (sheet_code, student_id, aligned_image_path, sync_id, source_file, source_page, sheet_format)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (sheet_code, student_id, aligned_img_path or "", sync_id, source_file or "", int(source_page or 0), sheet_format or "standard"))
        conn.commit()
        conn.close()

    # ------------------------------------------------------------------
    # GESTIÓN DE CUADRO DE VACANTES (CON ARRASTRE EN EMPATES)
    # ------------------------------------------------------------------

    def export_vacancies_template_excel(self, output_path="plantilla_cuadro_vacantes.xlsx"):
        """
        Genera una plantilla Excel de Cuadro de Vacantes precargada con TODAS las escuelas
        oficiales activas de Supabase (código, nombre, abreviatura, área y filial).
        """
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Vacantes"
        headers = ["Código", "Escuela Profesional", "Abreviatura", "Área", "Filial", "Vacantes"]
        ws.append(headers)

        header_fill = PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        for c_idx in range(1, len(headers) + 1):
            c = ws.cell(row=1, column=c_idx)
            c.fill = header_fill
            c.font = header_font
            c.alignment = Alignment(horizontal="center")

        active_schools = [s for s in self.schools_list if not s.get("is_hidden")]
        if active_schools:
            for s in active_schools:
                ws.append([
                    s.get("codigo_carrera", ""),
                    s.get("nombre", ""),
                    s.get("siglas", ""),
                    s.get("area", ""),
                    s.get("filial", ""),
                    0
                ])
        else:
            ws.append(["112", "INGENIERIA INFORMATICA Y DE SISTEMAS", "IN", "A", "CUSCO", 30])
            ws.append(["205", "MEDICINA HUMANA", "MD", "B", "CUSCO", 20])

        for col in ws.columns:
            max_len = max(len(str(cell.value or '')) for cell in col)
            col_letter = openpyxl.utils.get_column_letter(col[0].column)
            ws.column_dimensions[col_letter].width = max(max_len + 3, 12)

        wb.save(output_path)
        return output_path

    def preview_vacancies_import(self, file_path, strict_codes=True):
        """Analiza el Cuadro de Vacantes (códigos duplicados, códigos válidos y cruce con padrón)."""
        df = self._read_tabular_file(file_path)
        df.columns = [str(c).strip() for c in df.columns]
        col_lower = {self._norm_text(c).replace("_", " "): c for c in df.columns}

        def find_col(candidates):
            for cand in candidates:
                nc = self._norm_text(cand).replace("_", " ")
                if nc in col_lower:
                    return col_lower[nc]
            return None

        code_col = find_col(["codigo", "codigo_carrera", "cod", "codigo escuela", "codigo carrera"])
        car_col = find_col(["escuela profesional", "escuela", "carrera", "programa", "especialidad"])
        abbr_col = find_col(["abreviatura", "siglas", "abrev"])
        seats_col = find_col(["vacantes", "cupos", "plazas", "seats"])
        area_col = find_col(["area", "grupo"])
        min_col = find_col(["puntaje minimo", "minimo", "nota minima", "min_score"])

        if (not car_col and not code_col) or not seats_col:
            raise ValueError("El archivo debe incluir 'Vacantes' y 'Código' o 'Escuela Profesional'.")

        def clean_cell(val):
            s = str(val or "").strip()
            return "" if s.lower() == "nan" else s

        records = []
        seen_codes = {}
        duplicates = []
        errors = []
        warnings = []
        total_seats = 0
        seats_by_area = {"A": 0, "B": 0, "C": 0, "D": 0}
        seats_by_code = {}

        for idx, row in df.iterrows():
            excel_row = idx + 2
            raw_code = clean_cell(row.get(code_col)) if code_col else ""
            raw_car = clean_cell(row.get(car_col)) if car_col else ""
            raw_abbr = clean_cell(row.get(abbr_col)) if abbr_col else ""
            raw_area = clean_cell(row.get(area_col)) if area_col else ""

            c_code, c_name, c_abbr, c_area = self._resolve_school(raw_code, raw_car, raw_abbr, raw_area)
            if not c_name and not c_code:
                continue

            if strict_codes and self.schools_by_code and (not c_code or c_code not in self.schools_by_code):
                errors.append(f"Fila {excel_row}: Código '{raw_code or raw_car}' no existe en catálogo UNSAAC.")

            key_dup = c_code or c_name
            seen_codes.setdefault(key_dup, []).append(excel_row)

            try:
                seats = int(float(clean_cell(row.get(seats_col)) or "0"))
            except ValueError:
                seats = 0
            try:
                # Nota mínima reglamentaria incrustada (9.0) si el cuadro no especifica otra columna
                min_sc = float(clean_cell(row.get(min_col)) or "9.0") if min_col else 9.0
            except ValueError:
                min_sc = 9.0

            seats = max(0, seats)
            total_seats += seats
            if c_area in seats_by_area:
                seats_by_area[c_area] += seats
            if c_code:
                seats_by_code[c_code] = seats
            records.append((c_name or c_code, c_code, c_abbr, c_area, seats, max(0.0, min_sc)))

        for k_dup, r_list in seen_codes.items():
            if len(r_list) > 1:
                duplicates.append(f"Escuela/Código '{k_dup}' repetido en filas: {', '.join(map(str, r_list))}")

        # Cruce preventivo con el padrón cargado
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("SELECT career_code, career, COUNT(*) FROM applicants WHERE career_code != '' GROUP BY career_code")
        roster_schools = cur.fetchall()
        conn.close()
        for r_code, r_name, r_cnt in roster_schools:
            if r_code not in seats_by_code:
                warnings.append(f"El Padrón tiene {r_cnt} postulante(s) en [{r_code}] {r_name}, pero no aparece en el cuadro.")
            elif seats_by_code[r_code] == 0:
                warnings.append(f"[{r_code}] {r_name} tiene {r_cnt} postulante(s) en el Padrón, pero 0 vacantes.")

        if not records:
            raise ValueError("No se encontraron filas válidas en el cuadro de vacantes.")

        return {
            "records": records,
            "duplicates": duplicates,
            "errors": errors,
            "warnings": warnings,
            "summary": {
                "schools": len(records),
                "total_seats": total_seats,
                "by_area": seats_by_area
            }
        }

    def commit_vacancies_records(self, records, replace_existing=True):
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        if replace_existing:
            cur.execute("DELETE FROM vacancies")
        cur.executemany("""
            INSERT OR REPLACE INTO vacancies (career, career_code, career_abbr, area, seats, min_score)
            VALUES (?, ?, ?, ?, ?, ?)
        """, records)
        conn.commit()
        conn.close()
        return len(records)

    def import_vacancies_from_excel(self, file_path, replace_existing=True):
        """Importa el cuadro de vacantes desde Excel (.xlsx/.xls) o CSV con Código y Abreviatura opcional."""
        preview = self.preview_vacancies_import(file_path, strict_codes=False)
        return self.commit_vacancies_records(preview["records"], replace_existing=replace_existing)

    def get_vacancies_summary(self):
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*), COALESCE(SUM(seats), 0) FROM vacancies")
        cnt, tot = cur.fetchone()
        conn.close()
        return int(cnt or 0), int(tot or 0)

    def get_vacancies_count(self):
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM vacancies")
        cnt = cur.fetchone()[0]
        conn.close()
        return cnt

    def get_all_vacancies(self):
        """Retorna todas las vacantes cargadas ordenadas por Área y Escuela Profesional."""
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("""
            SELECT area, career_code, career_abbr, career, seats, min_score
            FROM vacancies
            ORDER BY area ASC, career ASC
        """)
        rows = cur.fetchall()
        conn.close()
        return [
            {
                "area": r[0] or "",
                "career_code": r[1] or "",
                "career_abbr": r[2] or "",
                "career": r[3] or "",
                "seats": int(r[4] or 0),
                "min_score": float(r[5] if r[5] is not None else self.REGULATORY_MIN_SCORE),
            }
            for r in rows
        ]

    def clear_vacancies(self):
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("DELETE FROM vacancies")
        conn.commit()
        conn.close()

    def get_vacancies_map(self):
        """Devuelve diccionario indexado por clave unificada (career_code o nombre normalizado)."""
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("SELECT career, career_code, career_abbr, area, seats, min_score FROM vacancies")
        rows = cur.fetchall()
        conn.close()
        vmap = {}
        for car, code, abbr, area, seats, min_sc in rows:
            entry = {
                "career": car, "career_code": code or "", "career_abbr": abbr or "",
                "area": area or "", "seats": seats, "min_score": min_sc
            }
            if code:
                vmap[f"CODE:{code.upper()}"] = entry
            if car:
                vmap[f"NAME:{self._norm_text(car)}"] = entry
        return vmap

    def get_sheet_audit_data(self, sheet_code):
        """Obtiene los datos e imágenes alineadas de Identificación y Respuestas para el Auditor Visual."""
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("SELECT student_id, aligned_image_path, sheet_format FROM identification_sheets WHERE sheet_code = ?", (sheet_code,))
        id_row = cur.fetchone()
        cur.execute("SELECT answers_json, aligned_image_path, sheet_format FROM answer_sheets WHERE sheet_code = ?", (sheet_code,))
        ans_row = cur.fetchone()
        conn.close()

        sheet_fmt = (ans_row[2] if ans_row and len(ans_row) > 2 and ans_row[2] else None) or (
            id_row[2] if id_row and len(id_row) > 2 and id_row[2] else "standard"
        )
        return {
            "sheet_code": sheet_code,
            "student_id": id_row[0] if id_row else "",
            "id_image_path": id_row[1] if id_row and len(id_row) > 1 else "",
            "answers_dict": json.loads(ans_row[0]) if ans_row and ans_row[0] else {},
            "ans_image_path": ans_row[1] if ans_row and len(ans_row) > 1 else "",
            "sheet_format": sheet_fmt,
        }

    def apply_audit_correction(self, sheet_code, new_dni=None, new_theme=None, question_updates=None, reason="", operator="Operador"):
        """
        Aplica correcciones supervisadas sobre una ficha y registra cada cambio en la bitácora audit_log.
        Devuelve la cantidad de campos modificados.
        """
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        changes = []

        # 1. Corrección de DNI
        if new_dni is not None:
            clean_new_dni = self._clean_dni(new_dni)
            cur.execute("SELECT student_id FROM identification_sheets WHERE sheet_code = ?", (sheet_code,))
            row = cur.fetchone()
            old_dni = row[0] if row else ""
            if clean_new_dni and clean_new_dni != old_dni:
                if row:
                    cur.execute("UPDATE identification_sheets SET student_id = ? WHERE sheet_code = ?", (clean_new_dni, sheet_code))
                else:
                    cur.execute("INSERT INTO identification_sheets (sheet_code, student_id) VALUES (?, ?)", (sheet_code, clean_new_dni))
                changes.append(("DNI", old_dni, clean_new_dni))

        # 2. Corrección de Tema o Preguntas
        cur.execute("SELECT answers_json FROM answer_sheets WHERE sheet_code = ?", (sheet_code,))
        ans_row = cur.fetchone()
        if ans_row and ans_row[0]:
            answers = json.loads(ans_row[0])
            ans_changed = False

            if new_theme is not None:
                nt = str(new_theme).strip().upper()
                old_theme = answers.get("_THEME_", "SIN_TEMA")
                if nt in self.VALID_THEMES and nt != old_theme:
                    answers["_THEME_"] = nt
                    changes.append(("TEMA", old_theme, nt))
                    ans_changed = True

            if isinstance(question_updates, dict):
                for q_key, new_val in question_updates.items():
                    qk = self._normalize_question_key(q_key)
                    nv = str(new_val).strip().upper()
                    if qk and nv in ["A", "B", "C", "D", "E", "BLANK", "MULTIPLE_MARK"]:
                        old_val = answers.get(qk, "BLANK")
                        if nv != old_val:
                            answers[qk] = nv
                            changes.append((qk, old_val, nv))
                            ans_changed = True

            if ans_changed:
                cur.execute("UPDATE answer_sheets SET answers_json = ? WHERE sheet_code = ?", (json.dumps(answers), sheet_code))

        for field_name, old_v, new_v in changes:
            cur.execute("""
                INSERT INTO audit_log (sheet_code, field_name, old_value, new_value, reason, operator)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (sheet_code, field_name, str(old_v), str(new_v), reason.strip(), operator.strip() or "Operador"))

        conn.commit()
        conn.close()
        return len(changes)

    def get_audit_log(self, sheet_code=None):
        """Devuelve el historial de cambios auditados."""
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        if sheet_code:
            cur.execute("""
                SELECT id, sheet_code, field_name, old_value, new_value, reason, operator, created_at
                FROM audit_log WHERE sheet_code = ? ORDER BY id DESC
            """, (sheet_code,))
        else:
            cur.execute("""
                SELECT id, sheet_code, field_name, old_value, new_value, reason, operator, created_at
                FROM audit_log ORDER BY id DESC
            """)
        rows = cur.fetchall()
        conn.close()
        return [
            {
                "id": r[0], "sheet_code": r[1], "field_name": r[2],
                "old_value": r[3], "new_value": r[4], "reason": r[5],
                "operator": r[6], "created_at": r[7]
            }
            for r in rows
        ]

    def register_answers(self, sheet_code, answers_dict, aligned_img_path=None, sync_id=None, source_file="", source_page=0, sheet_format="standard"):
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("""
            INSERT OR REPLACE INTO answer_sheets (sheet_code, answers_json, aligned_image_path, sync_id, source_file, source_page, sheet_format)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (sheet_code, json.dumps(answers_dict), aligned_img_path, sync_id, source_file or "", int(source_page or 0), sheet_format or "standard"))
        conn.commit()
        conn.close()

    def _resolve_target_key(self, answer_keys, resolved_area, theme):
        """
        Obtiene la clave exacta para (Área, Tema) cuando se usa estructura por áreas,
        o mantiene compatibilidad con diccionarios de un solo nivel {tema: ...} o {Q01: ...}.
        """
        if not isinstance(answer_keys, dict) or not answer_keys:
            return None, "Sin claves configuradas"

        is_area_map = any(str(k).upper() in self.VALID_AREAS for k in answer_keys.keys())
        if is_area_map:
            if not resolved_area or resolved_area not in self.VALID_AREAS:
                return None, "Falta asignar Área (A/B/C/D)"
            area_keys = answer_keys.get(resolved_area)
            if not area_keys or theme not in area_keys or not area_keys[theme]:
                return None, f"Falta clave Área {resolved_area} - Tema {theme}"
            return area_keys[theme], ""

        if any(k in self.VALID_THEMES for k in answer_keys.keys()):
            if theme not in answer_keys:
                return None, f"Falta clave Tema {theme}"
            return answer_keys[theme], ""

        return answer_keys, ""

    def reconcile_and_grade(self, answer_keys, score_correct=5.0, score_incorrect=0.0, score_blank=1.0, score_multiple=0.0, batch_area="AUTO"):
        """
        Realiza el JOIN relacional entre Identificación, Respuestas y Padrón Oficial,
        seleccionando la clave exacta según (Área, Tema) y calificando en escala vigesimal (0-20).
        `batch_area`: 'AUTO' (toma el Área del padrón por DNI) o 'A'|'B'|'C'|'D' (fuerza esa Área).
        """
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        forced_area = self._normalize_area(batch_area) if batch_area and batch_area != "AUTO" else ""

        query = """
            SELECT 
                COALESCE(a.sheet_code, i.sheet_code) AS sheet_code,
                i.student_id,
                a.answers_json,
                i.sync_id AS id_sync,
                a.sync_id AS ans_sync,
                COALESCE(NULLIF(a.source_file, ''), i.source_file, '') AS src_file,
                COALESCE(CASE WHEN a.source_page > 0 THEN a.source_page ELSE NULL END, i.source_page, 0) AS src_page
            FROM answer_sheets a
            LEFT JOIN identification_sheets i ON a.sheet_code = i.sheet_code
            UNION
            SELECT 
                COALESCE(a.sheet_code, i.sheet_code) AS sheet_code,
                i.student_id,
                a.answers_json,
                i.sync_id AS id_sync,
                a.sync_id AS ans_sync,
                COALESCE(NULLIF(a.source_file, ''), i.source_file, '') AS src_file,
                COALESCE(CASE WHEN a.source_page > 0 THEN a.source_page ELSE NULL END, i.source_page, 0) AS src_page
            FROM identification_sheets i
            LEFT JOIN answer_sheets a ON i.sheet_code = a.sheet_code
        """
        cur.execute(query)
        rows = cur.fetchall()

        results = []
        present_dnis = set()
        dni_counts = {}
        for _sc, sid, *_rest in rows:
            sid_s = str(sid or "").strip()
            if sid_s and "?" not in sid_s and sid_s.isdigit() and len(sid_s) == 8:
                dni_counts[sid_s] = dni_counts.get(sid_s, 0) + 1

        for sheet_code, student_id, answers_json, id_sync, ans_sync, src_file, src_page in rows:
            if student_id:
                present_dnis.add(student_id)
            source_info = ""
            if src_page and int(src_page) > 0:
                source_info = f"{src_file} | Pág. {src_page}" if src_file else f"Pág. {src_page}"
            elif src_file:
                source_info = src_file
            app_info = self.lookup_applicant(student_id, cur)
            student_name = app_info["full_name"]
            career = app_info["career"]
            career_code = app_info["career_code"]
            career_2 = app_info["career_2"]
            career_code_2 = app_info["career_code_2"]
            roster_area = app_info["area"]
            applicant_status = app_info["status"]
            if student_id and dni_counts.get(str(student_id).strip(), 0) > 1:
                applicant_status = f"DNI_DUPLICADO ({dni_counts[str(student_id).strip()]} fichas)"
            resolved_area = forced_area or roster_area

            if forced_area and roster_area and forced_area != roster_area:
                applicant_status = f"AREA_DISTINTA (Padrón: {roster_area})"

            # 1. Comprobación Antifraude por Tiras Binarias
            is_fraud = False
            if id_sync is not None and ans_sync is not None:
                if id_sync != ans_sync:
                    is_fraud = True
                    sync_status = f"FRAUDE_DETECTADO (ID #{id_sync} != Resp #{ans_sync})"
                else:
                    sync_status = f"VERIFICADO_OK (#{id_sync})"
            elif id_sync is not None:
                sync_status = f"SOLO_ID (#{id_sync})"
            elif ans_sync is not None:
                sync_status = f"SOLO_RESP (#{ans_sync})"
            else:
                sync_status = "SIN_TIRA"

            if not student_id:
                status = "ORPHAN_ANSWERS (Falta ficha de datos)"
                theme = "N/A"
                correct, incorrect, blank, multiple, raw_score, final_score = 0, 0, 0, 0, 0.0, 0.0
            elif not answers_json:
                status = "ORPHAN_IDENTIFICATION (Falta ficha de respuestas)"
                theme = "N/A"
                correct, incorrect, blank, multiple, raw_score, final_score = 0, 0, 0, 0, 0.0, 0.0
            elif is_fraud:
                status = f"ALERTA FRAUDE: Hoja intercambiada (ID #{id_sync} vs Resp #{ans_sync})"
                theme = json.loads(answers_json).get("_THEME_", "SIN_TEMA")
                correct, incorrect, blank, multiple, raw_score, final_score = 0, 0, 0, 0, 0.0, 0.0
            else:
                answers = json.loads(answers_json)
                theme = answers.get("_THEME_", "SIN_TEMA")

                if theme in ["SIN_TEMA", "MULTIPLE_THEME"]:
                    status = f"OBSERVADO ({theme} - Falta asignar tema)"
                    correct, incorrect, blank, multiple, raw_score, final_score = 0, 0, 0, 0, 0.0, 0.0
                else:
                    target_key, key_err = self._resolve_target_key(answer_keys, resolved_area, theme)
                    if not target_key:
                        status = f"OBSERVADO ({key_err})"
                        correct, incorrect, blank, multiple, raw_score, final_score = 0, 0, 0, 0, 0.0, 0.0
                    else:
                        status = "MATCHED (Calificada)"
                        correct, incorrect, blank, multiple = 0, 0, 0, 0
                        total_questions = 0

                        for q_key, correct_val in target_key.items():
                            if q_key.startswith("_"):
                                continue
                            total_questions += 1
                            student_val = answers.get(q_key, "BLANK")

                            if student_val == "MULTIPLE_MARK":
                                multiple += 1
                            elif student_val == "BLANK":
                                blank += 1
                            elif student_val == correct_val:
                                correct += 1
                            else:
                                incorrect += 1

                        raw_score = (correct * score_correct) + (incorrect * score_incorrect) + (blank * score_blank) + (multiple * score_multiple)
                        raw_score = max(0.0, raw_score)
                        max_possible = total_questions * score_correct if total_questions > 0 else 1.0
                        final_score = round((raw_score / max_possible) * 20.0, 2)

            results.append({
                "sheet_code": sheet_code,
                "student_id": student_id or "DESCONOCIDO",
                "student_name": student_name,
                "career": career,
                "career_code": career_code,
                "career_abbr": app_info["career_abbr"],
                "career_2": career_2,
                "career_code_2": career_code_2,
                "career_abbr_2": app_info["career_abbr_2"],
                "area": resolved_area,
                "applicant_status": applicant_status,
                "theme": theme,
                "status": status,
                "sync_status": sync_status,
                "sync_id_left": id_sync,
                "sync_id_right": ans_sync,
                "correct": correct,
                "incorrect": incorrect,
                "blank": blank,
                "multiple": multiple,
                "raw_score": raw_score,
                "final_score": final_score,
                "source_info": source_info,
                "admission_result": ""
            })

        # 2. Asignación de Cuadro de Vacantes: Ronda 1 (1.ª Opción + Arrastre) y Ronda 2 (2.ª Opción sobrantes)
        vacancies_map = self.get_vacancies_map()
        if vacancies_map:
            def find_vac(code, name):
                if code and f"CODE:{code.upper()}" in vacancies_map:
                    return vacancies_map[f"CODE:{code.upper()}"]
                if name and f"NAME:{self._norm_text(name)}" in vacancies_map:
                    return vacancies_map[f"NAME:{self._norm_text(name)}"]
                return None

            def assign_seats(group, seats, min_sc, lbl_ok, lbl_arrastre):
                group.sort(key=lambda x: (-x["final_score"], -x["raw_score"]))
                eligible = []
                for item in group:
                    if min_sc > 0 and item["final_score"] < min_sc:
                        if not item["admission_result"]:
                            item["admission_result"] = "DESAPROBADO"
                    else:
                        eligible.append(item)

                admitted_count = 0
                if seats <= 0:
                    for item in eligible:
                        if not item["admission_result"]:
                            item["admission_result"] = "NO ALCANZÓ VACANTE"
                else:
                    cutoff_score = None
                    cutoff_raw = None
                    if len(eligible) >= seats:
                        cutoff_score = eligible[seats - 1]["final_score"]
                        cutoff_raw = eligible[seats - 1]["raw_score"]

                    for idx, item in enumerate(eligible):
                        if idx < seats:
                            item["admission_result"] = lbl_ok
                            admitted_count += 1
                        elif cutoff_score is not None and item["final_score"] == cutoff_score and item["raw_score"] == cutoff_raw:
                            item["admission_result"] = lbl_arrastre
                            admitted_count += 1
                        else:
                            if not item["admission_result"]:
                                item["admission_result"] = "NO ALCANZÓ VACANTE"
                return max(0, seats - admitted_count)

            # Ronda 1: Primera Opción
            by_vac1 = {}
            for r in results:
                if r["status"] == "MATCHED (Calificada)":
                    vac = find_vac(r["career_code"], r["career"])
                    if vac:
                        by_vac1.setdefault(id(vac), (vac, []))[1].append(r)

            remaining_by_vac = {}
            for vac_id, (vac, group) in by_vac1.items():
                rem = assign_seats(group, vac["seats"], vac["min_score"], "INGRESÓ", "INGRESÓ (Por Arrastre)")
                remaining_by_vac[vac_id] = rem

            # Escuelas con vacantes sin postulantes en 1.ª opción tienen todas sus vacantes sobrantes
            seen_vacs = set()
            for vac in vacancies_map.values():
                if id(vac) not in remaining_by_vac:
                    remaining_by_vac[id(vac)] = vac["seats"]

            # Ronda 2: Segunda Opción (solo para NO ingresantes con 2.ª opción válida y distinta)
            by_vac2 = {}
            for r in results:
                if r["status"] == "MATCHED (Calificada)" and r["admission_result"] == "NO ALCANZÓ VACANTE":
                    vac2 = find_vac(r["career_code_2"], r["career_2"])
                    vac1 = find_vac(r["career_code"], r["career"])
                    if vac2 and (vac1 is None or id(vac2) != id(vac1)):
                        rem2 = remaining_by_vac.get(id(vac2), 0)
                        if rem2 > 0:
                            by_vac2.setdefault(id(vac2), (vac2, rem2, []))[2].append(r)

            for vac_id, (vac2, rem2, group2) in by_vac2.items():
                if vac_id in seen_vacs:
                    continue
                seen_vacs.add(vac_id)
                tag2 = vac2["career_abbr"] or vac2["career"]
                assign_seats(
                    group2, rem2, vac2["min_score"],
                    f"INGRESÓ (2.ª Opción: {tag2})",
                    f"INGRESÓ (2.ª Opción - Arrastre: {tag2})"
                )

        # 3. Agregar ausentes (NSP - No Se Presentó) desde el Padrón Oficial
        cur.execute("SELECT dni, full_name, career, career_code, career_2, career_code_2, area FROM applicants")
        all_applicants = cur.fetchall()
        for app_dni, app_name, app_car, app_code, app_car2, app_code2, app_area in all_applicants:
            if app_dni not in present_dnis:
                results.append({
                    "sheet_code": f"NSP-{app_dni}",
                    "student_id": app_dni,
                    "student_name": app_name or "",
                    "career": app_car or "",
                    "career_code": app_code or "",
                    "career_abbr": "",
                    "career_2": app_car2 or "",
                    "career_code_2": app_code2 or "",
                    "career_abbr_2": "",
                    "area": app_area or "",
                    "applicant_status": "NSP",
                    "theme": "N/A",
                    "status": "NSP (No se presentó)",
                    "sync_status": "NSP",
                    "sync_id_left": None,
                    "sync_id_right": None,
                    "correct": 0,
                    "incorrect": 0,
                    "blank": 0,
                    "multiple": 0,
                    "raw_score": 0.0,
                    "final_score": 0.0,
                    "source_info": "",
                    "admission_result": "NSP"
                })

        # Persistir todos los resultados consolidados
        cur.execute("DELETE FROM graded_results")
        for r in results:
            cur.execute("""
                INSERT OR REPLACE INTO graded_results 
                (sheet_code, student_id, theme, correct_count, incorrect_count, blank_count, multiple_count, raw_score, final_score, status, sync_status, sync_id_left, sync_id_right, student_name, career, career_code, career_2, career_code_2, area, applicant_status, source_info, admission_result)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                r["sheet_code"],
                "UNKNOWN" if r["student_id"] == "DESCONOCIDO" else r["student_id"],
                r["theme"], r["correct"], r["incorrect"], r["blank"], r["multiple"],
                r["raw_score"], r["final_score"], r["status"], r["sync_status"],
                r["sync_id_left"], r["sync_id_right"], r["student_name"], r["career"],
                r["career_code"], r["career_2"], r["career_code_2"],
                r["area"], r["applicant_status"], r["source_info"], r["admission_result"]
            ))

        conn.commit()
        conn.close()
        return results

    def compute_psychometrics(self, answer_keys, batch_area="AUTO"):
        """
        Analiza estadísticamente las respuestas ya escaneadas por (Área, Tema)
        para detectar posibles claves mal digitadas o preguntas sin aciertos.
        """
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        forced_area = self._normalize_area(batch_area) if batch_area and batch_area != "AUTO" else ""

        cur.execute("""
            SELECT a.answers_json, i.student_id
            FROM answer_sheets a
            LEFT JOIN identification_sheets i ON a.sheet_code = i.sheet_code
        """)
        rows = cur.fetchall()

        grouped = {}
        for ans_json, student_id in rows:
            if not ans_json:
                continue
            answers = json.loads(ans_json)
            theme = answers.get("_THEME_", "SIN_TEMA")
            if theme not in self.VALID_THEMES:
                continue
            roster_area = self.lookup_applicant(student_id, cur)["area"]
            resolved_area = forced_area or roster_area or "A"
            grouped.setdefault((resolved_area, theme), []).append(answers)

        conn.close()

        report = []
        for (area, theme), sheet_list in sorted(grouped.items()):
            target_key, _ = self._resolve_target_key(answer_keys, area, theme)
            if not target_key:
                continue
            n = len(sheet_list)
            for q_key, key_opt in sorted(target_key.items()):
                if q_key.startswith("_"):
                    continue
                counts = {opt: 0 for opt in ["A", "B", "C", "D", "E", "BLANK", "MULTIPLE_MARK"]}
                for ans in sheet_list:
                    val = ans.get(q_key, "BLANK")
                    counts[val if val in counts else "BLANK"] += 1

                pct = {k: round((v / n) * 100.0, 1) for k, v in counts.items()}
                pct_correct = pct.get(key_opt, 0.0)
                best_opt = max(["A", "B", "C", "D", "E"], key=lambda o: pct[o])
                best_pct = pct[best_opt]

                alert = "OK"
                if n >= 3 and pct_correct < 15.0 and best_opt != key_opt and best_pct >= 45.0:
                    alert = f"POSIBLE CLAVE ERRÓNEA (Mayoría marcó {best_opt}: {best_pct}%)"
                elif n >= 3 and pct_correct == 0.0:
                    alert = "ALERTA: 0% ACIERTOS"

                report.append({
                    "area": area,
                    "theme": theme,
                    "question": q_key,
                    "key": key_opt,
                    "n_sheets": n,
                    "pct_correct": pct_correct,
                    "pct_A": pct["A"],
                    "pct_B": pct["B"],
                    "pct_C": pct["C"],
                    "pct_D": pct["D"],
                    "pct_E": pct["E"],
                    "pct_blank": pct["BLANK"],
                    "pct_multiple": pct["MULTIPLE_MARK"],
                    "top_option": best_opt,
                    "top_pct": best_pct,
                    "alert": alert
                })
        return report

    @staticmethod
    def _write_results_worksheet(ws, rows):
        """Escribe y da formato tabular a una hoja de resultados de mérito."""
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

        header_fill = PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        center_align = Alignment(horizontal="center", vertical="center")
        left_align = Alignment(horizontal="left", vertical="center")
        thin_border = Border(
            left=Side(style='thin', color='D9D9D9'),
            right=Side(style='thin', color='D9D9D9'),
            top=Side(style='thin', color='D9D9D9'),
            bottom=Side(style='thin', color='D9D9D9')
        )
        fraud_fill = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")
        fraud_font = Font(name="Calibri", size=10, bold=True, color="9C0006")
        ok_fill = PatternFill(start_color="C6EFCE", end_color="C6EFCE", fill_type="solid")
        ok_font = Font(name="Calibri", size=10, bold=False, color="006100")

        headers = [
            "Puesto", "Código Hoja", "DNI / Estudiante", "Apellidos y Nombres",
            "Cód. 1.ª", "Escuela 1.ª Opción", "Cód. 2.ª", "Escuela 2.ª Opción",
            "Área", "Validación Padrón", "Tema", "Seguridad Antifraude",
            "Buenas", "Malas", "Blancas", "Dobles", "Puntaje Bruto", "Nota (0-20)",
            "Resultado Admisión", "Origen (Pág.)", "Estado"
        ]
        ws.append(headers)

        for col_num in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_num)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = center_align
            cell.border = thin_border

        for idx, row in enumerate(rows, start=1):
            sheet_code, student_id, student_name, car_code, career, car_code2, career2, area, app_status, theme, sync_status, correct, incorrect, blank, multiple, raw_sc, final_sc, admission_res, src_info, status = row
            data_row = [
                idx, sheet_code, student_id, student_name or "",
                car_code or "", career or "", car_code2 or "", career2 or "",
                area or "", app_status or "", theme or "N/A", sync_status or "SIN_TIRA",
                correct, incorrect, blank, multiple, raw_sc, final_sc,
                admission_res or "", src_info or "", status
            ]
            ws.append(data_row)

            row_num = idx + 1
            for col_num in range(1, len(data_row) + 1):
                cell = ws.cell(row=row_num, column=col_num)
                cell.alignment = left_align if col_num in (4, 6, 8) else center_align
                cell.border = thin_border

                if col_num == 12:
                    if "FRAUDE" in str(sync_status):
                        cell.fill = fraud_fill
                        cell.font = fraud_font
                    elif "VERIFICADO_OK" in str(sync_status):
                        cell.fill = ok_fill
                        cell.font = ok_font

                if col_num == 19 and "INGRESÓ" in str(admission_res):
                    cell.fill = ok_fill
                    cell.font = Font(name="Calibri", size=10, bold=True, color="006100")

                if col_num in [17, 18]:
                    cell.font = Font(bold=True)
                    if "FRAUDE" in str(status):
                        cell.font = Font(bold=True, color="9C0006")

        import openpyxl
        for col in ws.columns:
            max_len = max(len(str(cell.value or '')) for cell in col)
            col_letter = openpyxl.utils.get_column_letter(col[0].column)
            ws.column_dimensions[col_letter].width = max(max_len + 4, 12)

    def export_to_excel(self, output_excel="resultados_examen.xlsx"):
        """Exporta los resultados generales, pestañas por Área (A-D), NSP, incidencias y auditoría a Excel (.xlsx)."""
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment

        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("""
            SELECT sheet_code, student_id, student_name, career_code, career, career_code_2, career_2,
                   area, applicant_status, theme, sync_status,
                   correct_count, incorrect_count, blank_count, multiple_count, raw_score, final_score,
                   admission_result, source_info, status
            FROM graded_results
            WHERE status NOT LIKE 'NSP%'
            ORDER BY final_score DESC, raw_score DESC
        """)
        rows = cur.fetchall()
        cur.execute("""
            SELECT student_id, student_name, career_code, career, area
            FROM graded_results
            WHERE status LIKE 'NSP%'
            ORDER BY area ASC, career ASC, student_name ASC
        """)
        nsp_rows = cur.fetchall()
        conn.close()

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Resultados OMR"
        self._write_results_worksheet(ws, rows)

        # Pestañas por cada Área (A, B, C, D) presente
        for area in self.VALID_AREAS:
            area_rows = [r for r in rows if (r[7] or "") == area]
            if area_rows:
                ws_area = wb.create_sheet(f"Resultados Area {area}")
                self._write_results_worksheet(ws_area, area_rows)

        # Pestaña Resumen por Escuela Profesional (para Acta / Control de Vacantes)
        vacs_list = self.get_all_vacancies()
        if vacs_list or rows:
            ws_res = wb.create_sheet("Resumen por Escuela")
            res_headers = [
                "Área", "Código", "Escuela Profesional", "Vacantes",
                "Postulantes 1.ª Opción", "Ingresaron 1.ª Opción",
                "Ingresaron 2.ª Opción", "Total Ingresantes",
                "Vacantes Sobrantes", "Nota Mín. Ingreso", "Nota Máx. Ingreso"
            ]
            ws_res.append(res_headers)
            header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
            center_align = Alignment(horizontal="center", vertical="center")
            for c_idx in range(1, len(res_headers) + 1):
                c = ws_res.cell(row=1, column=c_idx)
                c.fill = PatternFill(start_color="0F2942", end_color="0F2942", fill_type="solid")
                c.font = header_font
                c.alignment = center_align

            school_acc = {}
            for v in vacs_list:
                key = (v["career_code"] or self._norm_text(v["career"])).upper()
                school_acc[key] = {
                    "area": v["area"],
                    "code": v["career_code"],
                    "career": v["career"],
                    "seats": int(v["seats"] or 0),
                    "post_opt1": 0,
                    "ing_opt1": 0,
                    "ing_opt2": 0,
                    "scores": [],
                }

            for r in rows:
                c1_code, c1_name = (r[3] or "").strip().upper(), (r[4] or "").strip()
                c2_code, c2_name = (r[5] or "").strip().upper(), (r[6] or "").strip()
                area_v = (r[7] or "").strip()
                score_v = float(r[16] or 0.0)
                adm_v = (r[17] or "")
                st_v = (r[19] or "")

                k1 = c1_code or self._norm_text(c1_name)
                if k1:
                    if k1 not in school_acc:
                        school_acc[k1] = {
                            "area": area_v, "code": c1_code, "career": c1_name or c1_code,
                            "seats": 0, "post_opt1": 0, "ing_opt1": 0, "ing_opt2": 0, "scores": [],
                        }
                    if st_v == "MATCHED (Calificada)":
                        school_acc[k1]["post_opt1"] += 1
                    if adm_v.startswith("INGRESÓ") and "2.ª Opción" not in adm_v:
                        school_acc[k1]["ing_opt1"] += 1
                        school_acc[k1]["scores"].append(score_v)

                if "2.ª Opción" in adm_v and adm_v.startswith("INGRESÓ"):
                    k2 = c2_code or self._norm_text(c2_name)
                    if k2:
                        if k2 not in school_acc:
                            school_acc[k2] = {
                                "area": area_v, "code": c2_code, "career": c2_name or c2_code,
                                "seats": 0, "post_opt1": 0, "ing_opt1": 0, "ing_opt2": 0, "scores": [],
                            }
                        school_acc[k2]["ing_opt2"] += 1
                        school_acc[k2]["scores"].append(score_v)

            sorted_schools = sorted(school_acc.values(), key=lambda x: (x["area"], x["career"]))
            for sc in sorted_schools:
                tot_ing = sc["ing_opt1"] + sc["ing_opt2"]
                rem_seats = max(0, sc["seats"] - tot_ing) if sc["seats"] > 0 else 0
                min_s = round(min(sc["scores"]), 2) if sc["scores"] else "-"
                max_s = round(max(sc["scores"]), 2) if sc["scores"] else "-"
                ws_res.append([
                    sc["area"], sc["code"], sc["career"], sc["seats"],
                    sc["post_opt1"], sc["ing_opt1"], sc["ing_opt2"], tot_ing,
                    rem_seats, min_s, max_s
                ])

            for col in ws_res.columns:
                max_len = max(len(str(cell.value or '')) for cell in col)
                col_letter = openpyxl.utils.get_column_letter(col[0].column)
                ws_res.column_dimensions[col_letter].width = max(max_len + 4, 14)

        # Pestaña de Ausentes (NSP) si existen
        if nsp_rows:
            ws_nsp = wb.create_sheet("NSP (Ausentes)")
            nsp_headers = ["Nro", "DNI", "Apellidos y Nombres", "Código", "Escuela Profesional", "Área", "Condición"]
            ws_nsp.append(nsp_headers)
            header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
            center_align = Alignment(horizontal="center", vertical="center")
            for c_idx in range(1, len(nsp_headers) + 1):
                c = ws_nsp.cell(row=1, column=c_idx)
                c.fill = PatternFill(start_color="595959", end_color="595959", fill_type="solid")
                c.font = header_font
                c.alignment = center_align
            for idx, (dni, name, c_code, car, ar) in enumerate(nsp_rows, start=1):
                ws_nsp.append([idx, dni, name or "", c_code or "", car or "", ar or "", "NSP (No se presentó)"])
            for col in ws_nsp.columns:
                max_len = max(len(str(cell.value or '')) for cell in col)
                col_letter = openpyxl.utils.get_column_letter(col[0].column)
                ws_nsp.column_dimensions[col_letter].width = max(max_len + 4, 14)

        # Hoja adicional si existen incidencias de escaneo
        incidents = self.get_scan_incidents()
        if incidents:
            ws_inc = wb.create_sheet("Incidencias Escaneo")
            inc_headers = ["Nro", "Página PDF", "Sección", "Motivo del Error", "Imagen Referencia", "Fecha"]
            ws_inc.append(inc_headers)
            header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
            center_align = Alignment(horizontal="center", vertical="center")
            for c_idx in range(1, len(inc_headers) + 1):
                c = ws_inc.cell(row=1, column=c_idx)
                c.fill = PatternFill(start_color="9C0006", end_color="9C0006", fill_type="solid")
                c.font = header_font
                c.alignment = center_align
            for i_idx, inc in enumerate(incidents, start=1):
                ws_inc.append([i_idx, inc["page_num"], inc["section"], inc["reason"], inc["preview_path"], inc["created_at"]])
            for col in ws_inc.columns:
                max_len = max(len(str(cell.value or '')) for cell in col)
                col_letter = openpyxl.utils.get_column_letter(col[0].column)
                ws_inc.column_dimensions[col_letter].width = max(max_len + 4, 14)

        # Hoja adicional de Bitácora Legal de Auditoría si hubo correcciones manuales
        audit_entries = self.get_audit_log()
        if audit_entries:
            ws_aud = wb.create_sheet("Auditoria Cambios")
            aud_headers = ["ID", "Código Hoja", "Campo", "Valor Original", "Valor Corregido", "Motivo", "Responsable", "Fecha y Hora"]
            ws_aud.append(aud_headers)
            header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
            center_align = Alignment(horizontal="center", vertical="center")
            for c_idx in range(1, len(aud_headers) + 1):
                c = ws_aud.cell(row=1, column=c_idx)
                c.fill = PatternFill(start_color="7A1C24", end_color="7A1C24", fill_type="solid")
                c.font = header_font
                c.alignment = center_align
            for a in audit_entries:
                ws_aud.append([a["id"], a["sheet_code"], a["field_name"], a["old_value"], a["new_value"], a["reason"], a["operator"], a["created_at"]])
            for col in ws_aud.columns:
                max_len = max(len(str(cell.value or '')) for cell in col)
                col_letter = openpyxl.utils.get_column_letter(col[0].column)
                ws_aud.column_dimensions[col_letter].width = max(max_len + 4, 14)

        wb.save(output_excel)
        print(f"✅ Resultados exportados exitosamente a: {output_excel}")
        return output_excel

    def rasterize_pdf_page(self, pdf_path, page_num=0, dpi=300, doc=None):
        """
        Convierte una página de PDF o archivo de imagen a imagen OpenCV (numpy array).
        Si se pasa un fitz.Document ya abierto en 'doc', evita reabrir el PDF en cada página.
        """
        if doc is None:
            ext = os.path.splitext(pdf_path)[1].lower()
            if ext in ['.png', '.jpg', '.jpeg', '.bmp', '.tiff', '.webp']:
                img = cv2.imread(pdf_path)
                if img is not None:
                    return img
            local_doc = fitz.open(pdf_path)
            should_close = True
        else:
            local_doc = doc
            should_close = False

        try:
            page = local_doc.load_page(page_num)
            zoom = dpi / 72.0
            mat = fitz.Matrix(zoom, zoom)
            pix = page.get_pixmap(matrix=mat)
            img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n).copy()
            if pix.n == 4:
                img = cv2.cvtColor(img, cv2.COLOR_RGBA2BGR)
            elif pix.n == 3:
                img = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
            return img
        finally:
            if should_close:
                local_doc.close()

    @staticmethod
    def _markers_bbox(markers):
        pts = [(m[0], m[1]) for m in markers]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (max(xs) - min(xs)), (max(ys) - min(ys)), pts

    @staticmethod
    def _score_id_upright(aligned_bgr):
        """
        Evalúa qué tan derecha (0° vs 180°) está una mitad de Identificación alineada (800x1500).
        En 0°:
          - El encabezado superior (escudo + títulos + banners) es mucho más denso que el cuadro de firma inferior.
          - La tira óptica antifraude + texto corre por el borde DERECHO (en 180° pasa al borde izquierdo).
        """
        gray = cv2.cvtColor(aligned_bgr, cv2.COLOR_BGR2GRAY)
        dark = (gray < 185).astype(np.float32)
        ah, aw = dark.shape
        top_band = float(dark[int(ah * 0.02):int(ah * 0.18), int(aw * 0.15):int(aw * 0.85)].mean())
        bot_band = float(dark[int(ah * 0.82):int(ah * 0.98), int(aw * 0.15):int(aw * 0.85)].mean())
        left_edge = float(dark[int(ah * 0.15):int(ah * 0.85), int(aw * 0.02):int(aw * 0.10)].mean())
        right_edge = float(dark[int(ah * 0.15):int(ah * 0.85), int(aw * 0.90):int(aw * 0.98)].mean())
        return (top_band - bot_band) * 1.5 + (right_edge - left_edge) * 2.0

    @staticmethod
    def _score_answers_upright(aligned_bgr):
        """
        Evalúa qué tan derecha (0° vs 90°/180°/270°) está una mitad de Respuestas alineada (1500x1500).
        En 0°:
          - Existen 3 callejones verticales casi totalmente blancos entre las 4 columnas de preguntas.
          - El margen izquierdo interno (x=0.02..0.09) es blanco, mientras el lado derecho (x=0.88..0.97) tiene la col. 4.
          - El bloque de instrucciones inferior-izquierdo es mucho más denso que la zona superior-derecha de Tema.
        """
        gray = cv2.cvtColor(aligned_bgr, cv2.COLOR_BGR2GRAY)
        dark = (gray < 185).astype(np.float32)
        ah, aw = dark.shape
        left_margin = float(dark[int(ah * 0.15):int(ah * 0.85), int(aw * 0.02):int(aw * 0.09)].mean())
        right_col4 = float(dark[int(ah * 0.15):int(ah * 0.85), int(aw * 0.88):int(aw * 0.97)].mean())
        top_hdr = float(dark[int(ah * 0.02):int(ah * 0.14), int(aw * 0.12):int(aw * 0.95)].mean())
        bot_ftr = float(dark[int(ah * 0.88):int(ah * 0.98), int(aw * 0.12):int(aw * 0.95)].mean())
        y1, y2 = int(ah * 0.16), int(ah * 0.83)
        alley1 = float(dark[y1:y2, int(aw * 0.29):int(aw * 0.32)].mean())
        alley2 = float(dark[y1:y2, int(aw * 0.52):int(aw * 0.55)].mean())
        alley3 = float(dark[y1:y2, int(aw * 0.75):int(aw * 0.78)].mean())
        alleys = (alley1 + alley2 + alley3) / 3.0
        theme_tr = float(dark[int(ah * 0.07):int(ah * 0.13), int(aw * 0.65):int(aw * 0.96)].mean())
        instr_bl = float(dark[int(ah * 0.87):int(ah * 0.93), int(aw * 0.04):int(aw * 0.35)].mean())
        return (
            (right_col4 - left_margin) * 2.0
            + (instr_bl - theme_tr) * 1.2
            + (top_hdr - bot_ftr) * 0.8
            - alleys * 2.5
        )

    def auto_orient_page(self, img_bgr, expected_kind="auto"):
        """
        Detecta y corrige la orientación de una página escaneada en los 4 ángulos (0°, 90°, 180°, 270°):
          - Hoja completa (A4 30/70): queda horizontal con Identificación a la izquierda y Respuestas a la derecha.
          - Mitad de Identificación desglosada: queda vertical y derecha (escudo arriba, tira antifraude a la derecha).
          - Mitad de Respuestas desglosada: queda derecha (escudo arriba, 4 columnas verticales).
        """
        h, w = img_bgr.shape[:2]
        rotations = [
            (0, lambda img: img),
            (90, lambda img: cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)),
            (180, lambda img: cv2.rotate(img, cv2.ROTATE_180)),
            (270, lambda img: cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)),
        ]

        # Si la imagen viene en vertical (h > w), priorizar 90° y 270° al buscar hoja completa apaisada
        full_rotations = [rotations[1], rotations[3], rotations[0], rotations[2]] if h > w else rotations

        # 1. Probar si es una ficha completa (solo cuando no se especificó explícitamente ficha desglosada)
        if expected_kind not in ("id", "answers"):
            for deg, rot_fn in full_rotations:
                cand = rot_fn(img_bgr)
                ch, cw = cand.shape[:2]
                aspect_wh = cw / max(ch, 1)
                if 1.15 <= aspect_wh <= 1.75:
                    cut_x = int((95.0 / 297.0) * cw)
                    left_half = cand[:, :cut_x]
                    right_half = cand[:, cut_x:]
                    m_left = self.engine.find_fiducial_markers(left_half)
                    rec_left = getattr(self.engine, "last_markers_recovered", False)
                    m_right = self.engine.find_fiducial_markers(right_half)
                    rec_right = getattr(self.engine, "last_markers_recovered", False)
                    if len(m_left) == 4 and len(m_right) == 4 and not (rec_left and rec_right):
                        lbw, lbh, _ = self._markers_bbox(m_left)
                        rbw, rbh, _ = self._markers_bbox(m_right)
                        rw = cw - cut_x
                        if (
                            lbw < lbh * 0.70
                            and rbw >= rbh * 0.70
                            and lbh >= ch * 0.60
                            and rbh >= ch * 0.60
                            and lbw >= cut_x * 0.50
                            and rbw >= rw * 0.60
                        ):
                            ol = self.engine.order_points(np.array([(m[0], m[1]) for m in m_left], dtype="float32"))
                            orr = self.engine.order_points(np.array([(m[0], m[1]) for m in m_right], dtype="float32"))
                            skew_ok = (
                                abs(ol[1][1] - ol[0][1]) <= ch * 0.15
                                and abs(ol[2][1] - ol[3][1]) <= ch * 0.15
                                and abs(orr[1][1] - orr[0][1]) <= ch * 0.15
                                and abs(orr[2][1] - orr[3][1]) <= ch * 0.15
                            )
                            if not skew_ok:
                                continue
                            al_r_chk, _ = self.engine.align_quad(right_half, [(m[0], m[1]) for m in m_right], out_w=1500, out_h=1500)
                            if self._score_answers_upright(al_r_chk) <= 0.0:
                                continue
                            if deg != 0:
                                print(f"   [Auto-Orientación] Hoja completa reorientada automáticamente ({deg}°).")
                            return cand, "full_sheet"

        # 2. Mitad individual desglosada (Identificación o Respuestas en 0°, 90°, 180° o 270°)
        base_markers = self.engine.find_fiducial_markers(img_bgr)
        if len(base_markers) != 4:
            # Reintentar en 90° por si la geometría favoreció otra rotación
            for deg, rot_fn in rotations[1:]:
                cand_m = self.engine.find_fiducial_markers(rot_fn(img_bgr))
                if len(cand_m) == 4:
                    base_markers = cand_m
                    break

        if len(base_markers) == 4:
            bw0, bh0, _ = self._markers_bbox(base_markers)
            min_side = min(bw0, bh0)
            max_side = max(bw0, bh0, 1)
            is_id_half = (min_side / max_side) < 0.70

            best_deg = 0
            best_cand = None
            best_score = -1e9

            for deg, rot_fn in rotations:
                cand = rot_fn(img_bgr)
                ms = self.engine.find_fiducial_markers(cand)
                if len(ms) != 4:
                    continue
                bw, bh, pts = self._markers_bbox(ms)
                if is_id_half:
                    # Identificación siempre debe quedar vertical (alto > ancho)
                    if bw >= bh:
                        continue
                    aligned, _ = self.engine.align_quad(cand, pts, out_w=800, out_h=1500)
                    sc = self._score_id_upright(aligned)
                else:
                    aligned, _ = self.engine.align_quad(cand, pts, out_w=1500, out_h=1500)
                    sc = self._score_answers_upright(aligned)

                if sc > best_score:
                    best_score = sc
                    best_deg = deg
                    best_cand = cand

            if best_cand is not None:
                if best_deg != 0:
                    kind_lbl = "Identificación" if is_id_half else "Respuestas"
                    print(f"   [Auto-Orientación] Ficha individual ({kind_lbl}) reorientada automáticamente ({best_deg}°).")
                return best_cand, "single_half"

        # 3. Detección Híbrida Automática: FORMATO OMR 500001 (Timing Tracks laterales + Tira Litográfica)
        if getattr(self.engine, "template_500001", None) is not None:
            # 3a. Hoja completa 500001 (A4 apaisada: Identificación izquierda + Respuestas derecha)
            if expected_kind not in ("id", "answers"):
                for deg, rot_fn in full_rotations:
                    cand = rot_fn(img_bgr)
                    ch, cw = cand.shape[:2]
                    aspect_wh = cw / max(ch, 1)
                    if 1.15 <= aspect_wh <= 1.75:
                        cut_x = int(cw * 0.382)
                        q_id = self.engine.detect_500001_half_quad(cand[:, :cut_x], is_id=True)
                        if q_id is None:
                            continue
                        q_ans = self.engine.detect_500001_half_quad(cand[:, cut_x:], is_id=False)
                        if q_ans is not None:
                            if deg != 0:
                                print(f"   [Auto-Orientación] Hoja completa Formato 500001 reorientada automáticamente ({deg}°).")
                            return cand, "full_sheet_500001"

            # 3b. Mitad individual desglosada Formato 500001 (Identificación o Respuestas en 0°/90°/180°/270°)
            check_order = [False, True] if expected_kind == "answers" else [True, False]
            for deg, rot_fn in rotations:
                cand = rot_fn(img_bgr)
                for is_id_chk in check_order:
                    if self.engine.detect_500001_half_quad(cand, is_id=is_id_chk) is not None:
                        kind_lbl = "Identificación" if is_id_chk else "Respuestas"
                        if deg != 0:
                            print(f"   [Auto-Orientación] Ficha individual Formato 500001 ({kind_lbl}) reorientada ({deg}°).")
                        return cand, ("single_id_500001" if is_id_chk else "single_ans_500001")

        return img_bgr, "unknown"

    def _decode_barcode(self, img):
        """
        Intenta decodificar código de barras con pyzbar o OpenCV BarcodeDetector de forma segura.
        No arroja excepciones si pyzbar o sus librerías nativas de C no están presentes.
        """
        if img is None:
            return None
        # 1. Intentar con pyzbar si está disponible
        try:
            import pyzbar.pyzbar as pyzbar
            barcodes = pyzbar.decode(img)
            if barcodes:
                return barcodes[0].data.decode('utf-8', errors='ignore')
        except Exception:
            pass
        # 2. Fallback con OpenCV nativo (no requiere librerías C externas)
        try:
            detector = cv2.barcode.BarcodeDetector()
            ok, decoded_info, _, _ = detector.detectAndDecode(img)
            if ok and decoded_info:
                val = decoded_info[0] if isinstance(decoded_info, (list, tuple)) else decoded_info
                if val:
                    return str(val)
        except Exception:
            pass
        return None

    def _process_id_region(self, img_region, markers, page_num, section_label="Identificación", source_file=""):
        """Alinea y registra una sección de Identificación, reportando incidencia si falla."""
        if len(markers) != 4:
            self.register_incident(
                page_num, section_label,
                f"Se detectaron {len(markers)} de 4 marcadores fiduciarios.", img_region
            )
            return False

        pts_l = [(m[0], m[1]) for m in markers]
        aligned_l, _ = self.engine.align_quad(img_region, pts_l, out_w=800, out_h=1500)
        student_id = self.engine.read_identification_section(aligned_l)
        sync_id_left = self.engine.read_sync_strip(aligned_l, section_name="identification")

        code_id = self._decode_barcode(img_region) or self._decode_barcode(aligned_l)
        if not code_id and sync_id_left is not None:
            code_id = f"OMR-2026-{sync_id_left:04d}"

        if code_id and student_id:
            os.makedirs("scanned_alignments", exist_ok=True)
            safe_name = code_id.replace("/", "_").replace("\\", "_")
            save_id_path = os.path.join("scanned_alignments", f"{safe_name}_id.jpg")
            gray_id = cv2.cvtColor(aligned_l, cv2.COLOR_BGR2GRAY) if len(aligned_l.shape) == 3 else aligned_l
            cv2.imwrite(save_id_path, gray_id, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
            with self._db_lock:
                self.register_identification(
                    code_id, student_id, sync_id=sync_id_left,
                    aligned_img_path=save_id_path, source_file=source_file, source_page=page_num
                )
            print(f"   [Pág {page_num}] {section_label} registrada: {code_id} -> DNI: {student_id} (Sync: {sync_id_left})")
            return True

        with self._db_lock:
            self.register_incident(
                page_num, section_label,
                "No se pudo leer el código de ficha o la matriz de DNI.", aligned_l
            )
        return False

    def _process_answers_region(self, img_region, markers, page_num, section_label="Respuestas", source_file=""):
        """Alinea y registra una sección de Respuestas, reportando incidencia si falla."""
        if len(markers) != 4:
            with self._db_lock:
                self.register_incident(
                    page_num, section_label,
                    f"Se detectaron {len(markers)} de 4 marcadores fiduciarios.", img_region
                )
            return False

        pts_r = [(m[0], m[1]) for m in markers]
        aligned_r, _ = self.engine.align_quad(img_region, pts_r, out_w=1500, out_h=1500)
        answers = self.engine.read_answers_section(aligned_r)
        sync_id_right = self.engine.read_sync_strip(aligned_r, section_name="answers")

        code_ans = self._decode_barcode(img_region) or self._decode_barcode(aligned_r)
        if not code_ans and sync_id_right is not None:
            code_ans = f"OMR-2026-{sync_id_right:04d}"

        if code_ans and answers:
            os.makedirs("scanned_alignments", exist_ok=True)
            safe_name = code_ans.replace("/", "_").replace("\\", "_")
            save_align_path = os.path.join("scanned_alignments", f"{safe_name}.jpg")
            gray_ans = cv2.cvtColor(aligned_r, cv2.COLOR_BGR2GRAY) if len(aligned_r.shape) == 3 else aligned_r
            cv2.imwrite(save_align_path, gray_ans, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
            with self._db_lock:
                self.register_answers(
                    code_ans, answers, aligned_img_path=save_align_path,
                    sync_id=sync_id_right, source_file=source_file, source_page=page_num
                )
            theme = answers.get("_THEME_", "SIN_TEMA")
            print(f"   [Pág {page_num}] {section_label} registradas: {code_ans} -> Tema: {theme} (Sync: {sync_id_right})")
            return True

        with self._db_lock:
            self.register_incident(
                page_num, section_label,
                "No se pudo leer el código de ficha o las respuestas.", aligned_r
            )
        return False

    def _process_id_500001(self, img_region, page_num, section_label="Identificación (500001)", source_file=""):
        """Alinea y registra una mitad de Identificación en Formato 500001 usando su tira litográfica gemela."""
        aligned_l, _ = self.engine.align_500001_half(img_region, is_id=True)
        if aligned_l is None:
            with self._db_lock:
                self.register_incident(
                    page_num, section_label,
                    "No se detectaron las barras de sincronización o anclajes del Formato 500001 (Identificación).",
                    img_region,
                )
            return False

        student_id = self.engine.read_identification_section(aligned_l, sheet_format="500001")
        sync_id_left, code_id = self.engine.read_500001_litho_strip(aligned_l, section_name="identification")

        if code_id and student_id:
            os.makedirs("scanned_alignments", exist_ok=True)
            safe_name = code_id.replace("/", "_").replace("\\", "_")
            save_id_path = os.path.join("scanned_alignments", f"{safe_name}_id.jpg")
            cv2.imwrite(save_id_path, aligned_l, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
            with self._db_lock:
                self.register_identification(
                    code_id, student_id, sync_id=sync_id_left,
                    aligned_img_path=save_id_path, source_file=source_file,
                    source_page=page_num, sheet_format="500001",
                )
            print(f"   [Pág {page_num}] {section_label} registrada: {code_id} -> DNI: {student_id}")
            return True

        with self._db_lock:
            self.register_incident(
                page_num, section_label,
                "No se pudo leer la tira litográfica o la matriz de DNI (Formato 500001).",
                aligned_l,
            )
        return False

    def _process_answers_500001(self, img_region, page_num, section_label="Respuestas (500001)", source_file=""):
        """Alinea y registra una mitad de Respuestas en Formato 500001 (Q01..Q80 + tira litográfica)."""
        aligned_r, _ = self.engine.align_500001_half(img_region, is_id=False)
        if aligned_r is None:
            with self._db_lock:
                self.register_incident(
                    page_num, section_label,
                    "No se detectaron las barras de sincronización o anclajes del Formato 500001 (Respuestas).",
                    img_region,
                )
            return False

        answers = self.engine.read_answers_section(aligned_r, sheet_format="500001")
        sync_id_right, code_ans = self.engine.read_500001_litho_strip(aligned_r, section_name="answers")

        if code_ans and answers:
            os.makedirs("scanned_alignments", exist_ok=True)
            safe_name = code_ans.replace("/", "_").replace("\\", "_")
            save_align_path = os.path.join("scanned_alignments", f"{safe_name}.jpg")
            cv2.imwrite(save_align_path, aligned_r, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
            with self._db_lock:
                self.register_answers(
                    code_ans, answers, aligned_img_path=save_align_path,
                    sync_id=sync_id_right, source_file=source_file,
                    source_page=page_num, sheet_format="500001",
                )
            theme = answers.get("_THEME_", "SIN_TEMA")
            print(f"   [Pág {page_num}] {section_label} registradas: {code_ans} -> Tema: {theme}")
            return True

        with self._db_lock:
            self.register_incident(
                page_num, section_label,
                "No se pudo leer la tira litográfica o las respuestas (Formato 500001).",
                aligned_r,
            )
        return False

    def get_batch_match_summary(self):
        """
        Retorna el resumen en tiempo real de fichas escaneadas y su emparejamiento (Match):
        Identificaciones, Respuestas, cruce con Padrón, emparejadas, sueltas y alertas de fraude.
        """
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()

        cur.execute("SELECT sheet_code, student_id, sync_id FROM identification_sheets")
        id_rows = cur.fetchall()
        cur.execute("SELECT sheet_code, answers_json, sync_id FROM answer_sheets")
        ans_rows = cur.fetchall()
        cur.execute("SELECT COUNT(*) FROM applicants")
        has_roster = int(cur.fetchone()[0] or 0) > 0

        id_map = {r[0]: (r[1] or "", r[2]) for r in id_rows}
        ans_map = {}
        for sc, ajson, sync in ans_rows:
            try:
                tm = (json.loads(ajson or "{}") or {}).get("_THEME_", "SIN_TEMA")
            except Exception:
                tm = "SIN_TEMA"
            ans_map[sc] = (tm or "SIN_TEMA", sync)

        id_in_roster = 0
        id_dni_issues = 0
        for _sc, sid, _sync in id_rows:
            sid_s = str(sid or "").strip()
            if not sid_s or "?" in sid_s or len(sid_s) != 8 or not sid_s.isdigit():
                id_dni_issues += 1
            elif has_roster:
                info = self.lookup_applicant(sid_s, cur)
                if info.get("applicant_status") == "MATCH_OK":
                    id_in_roster += 1
                else:
                    id_dni_issues += 1

        ans_no_theme = sum(
            1 for tm, _sync in ans_map.values()
            if tm not in self.VALID_THEMES
        )

        id_codes = set(id_map.keys())
        ans_codes = set(ans_map.keys())
        matched_codes = id_codes & ans_codes
        only_id = id_codes - ans_codes
        only_ans = ans_codes - id_codes

        fraud_count = 0
        for sc in matched_codes:
            s_l = id_map[sc][1]
            s_r = ans_map[sc][1]
            if s_l is not None and s_r is not None and s_l != s_r:
                fraud_count += 1

        conn.close()
        return {
            "id_count": len(id_rows),
            "id_in_roster": id_in_roster,
            "id_dni_issues": id_dni_issues,
            "has_roster": has_roster,
            "ans_count": len(ans_rows),
            "ans_no_theme": ans_no_theme,
            "matched_count": len(matched_codes),
            "only_id_count": len(only_id),
            "only_ans_count": len(only_ans),
            "fraud_count": fraud_count,
        }

    def _process_single_page_image(self, raw_img, page_num, kind, source_name):
        """Procesa una página ya rasterizada con tolerancia a errores por página."""
        registered = 0
        try:
            img_bgr, sheet_type = self.auto_orient_page(raw_img, expected_kind=kind)
            h, w = img_bgr.shape[:2]

            if sheet_type == "unknown":
                with self._db_lock:
                    self.register_incident(
                        page_num, "Página Completa",
                        "No se detectaron los 4 marcadores fiduciarios en ninguna orientación (hoja en blanco, muy dañada o recortada).",
                        raw_img
                    )
                print(f"   ⚠️ [Pág {page_num}] Incidencia registrada: No se detectaron marcadores fiduciarios.")
            elif sheet_type == "single_id_500001":
                if kind == "answers":
                    with self._db_lock:
                        self.register_incident(
                            page_num, "Respuestas Individuales (500001)",
                            f"Se esperaba ficha de Respuestas, pero la pág. {page_num} de {source_name} corresponde a Identificación Formato 500001.",
                            img_bgr
                        )
                elif self._process_id_500001(img_bgr, page_num, "Identificación Individual (500001)", source_file=source_name):
                    registered += 1
            elif sheet_type == "single_ans_500001":
                if kind == "id":
                    with self._db_lock:
                        self.register_incident(
                            page_num, "Identificación Individual (500001)",
                            f"Se esperaba ficha de Identificación, pero la pág. {page_num} de {source_name} corresponde a Respuestas Formato 500001.",
                            img_bgr
                        )
                elif self._process_answers_500001(img_bgr, page_num, "Respuestas Individuales (500001)", source_file=source_name):
                    registered += 1
            elif sheet_type == "full_sheet_500001":
                cut_x = int(w * 0.382)
                left_half = img_bgr[:, :cut_x]
                right_half = img_bgr[:, cut_x:]
                if kind == "id":
                    if self._process_id_500001(left_half, page_num, "Mitad Identificación (500001)", source_file=source_name):
                        registered += 1
                elif kind == "answers":
                    if self._process_answers_500001(right_half, page_num, "Mitad Respuestas (500001)", source_file=source_name):
                        registered += 1
                else:
                    ok_l = self._process_id_500001(left_half, page_num, "Mitad Identificación (500001)", source_file=source_name)
                    ok_r = self._process_answers_500001(right_half, page_num, "Mitad Respuestas (500001)", source_file=source_name)
                    if ok_l or ok_r:
                        registered += 1
            elif sheet_type == "single_half":
                markers = self.engine.find_fiducial_markers(img_bgr)
                bw, bh, _ = self._markers_bbox(markers)
                is_id_page = (bw < bh * 0.70)

                if kind == "id" and not is_id_page:
                    with self._db_lock:
                        self.register_incident(
                            page_num, "Identificación Individual",
                            f"Se esperaba ficha de Identificación, pero la pág. {page_num} de {source_name} corresponde a Respuestas (revisa el lote).",
                            img_bgr
                        )
                    print(f"   ⚠️ [Pág {page_num}] Tipo incorrecto: se esperaba Identificación y llegó Respuestas.")
                elif kind == "answers" and is_id_page:
                    with self._db_lock:
                        self.register_incident(
                            page_num, "Respuestas Individuales",
                            f"Se esperaba ficha de Respuestas, pero la pág. {page_num} de {source_name} corresponde a Identificación (revisa el lote).",
                            img_bgr
                        )
                    print(f"   ⚠️ [Pág {page_num}] Tipo incorrecto: se esperaba Respuestas y llegó Identificación.")
                elif is_id_page:
                    if self._process_id_region(img_bgr, markers, page_num, "Identificación Individual", source_file=source_name):
                        registered += 1
                else:
                    if self._process_answers_region(img_bgr, markers, page_num, "Respuestas Individuales", source_file=source_name):
                        registered += 1
            else:
                cut_x = int((95.0 / 297.0) * w)
                left_half = img_bgr[:, :cut_x]
                right_half = img_bgr[:, cut_x:]

                if kind == "id":
                    m_left = self.engine.find_fiducial_markers(left_half)
                    if self._process_id_region(left_half, m_left, page_num, "Mitad Identificación", source_file=source_name):
                        registered += 1
                elif kind == "answers":
                    m_right = self.engine.find_fiducial_markers(right_half)
                    if self._process_answers_region(right_half, m_right, page_num, "Mitad Respuestas", source_file=source_name):
                        registered += 1
                else:
                    m_left = self.engine.find_fiducial_markers(left_half)
                    ok_l = self._process_id_region(left_half, m_left, page_num, "Mitad Identificación", source_file=source_name)
                    m_right = self.engine.find_fiducial_markers(right_half)
                    ok_r = self._process_answers_region(right_half, m_right, page_num, "Mitad Respuestas", source_file=source_name)
                    if ok_l or ok_r:
                        registered += 1
        except Exception as exc:
            with self._db_lock:
                self.register_incident(
                    page_num, "Error de Página",
                    f"Error inesperado procesando pág. {page_num} de {source_name}: {exc}",
                    raw_img if isinstance(raw_img, np.ndarray) else None
                )
            print(f"   ⚠️ [Pág {page_num}] Error aislado en página (continuando lote): {exc}")
        return registered

    def process_scanned_pdf(self, pdf_path, progress_callback=None, expected_kind="auto", stop_event=None):
        """
        Procesa un archivo PDF o imagen escaneada (de 1 a 5,000+ páginas) con alto rendimiento:
          - Abre el PDF una sola vez (evita 5,000 reaperturas).
          - Procesa por bloques en paralelo (ThreadPoolExecutor aprovechando OpenCV/NumPy multinúcleo)
            con memoria acotada.
          - Tolerancia a fallos por página + cancelación limpia vía stop_event.
          - Registra el archivo en processed_files con su huella SHA-256.
        """
        kind = (expected_kind or "auto").strip().lower()
        source_name = os.path.basename(pdf_path)
        file_hash = self.compute_file_sha256(pdf_path)
        ext = os.path.splitext(pdf_path)[1].lower()
        is_image_file = ext in ['.png', '.jpg', '.jpeg', '.bmp', '.tiff', '.webp']
        if is_image_file:
            total_pages = 1
            doc = None
        else:
            doc = fitz.open(pdf_path)
            total_pages = len(doc)

        print(f"Iniciando procesamiento ({kind}) de archivo escaneado: {pdf_path} ({total_pages} página(s))...")
        processed_pages = 0
        total_registered = 0
        cancelled = False

        workers = min(6, max(2, (os.cpu_count() or 4) // 2))
        chunk_size = max(workers * 2, 8)

        try:
            if total_pages <= 2:
                for page_idx in range(total_pages):
                    if stop_event is not None and stop_event.is_set():
                        cancelled = True
                        break
                    page_num = page_idx + 1
                    raw_img = self.rasterize_pdf_page(pdf_path, page_num=page_idx, dpi=300, doc=doc)
                    total_registered += self._process_single_page_image(raw_img, page_num, kind, source_name)
                    processed_pages += 1
                    if progress_callback:
                        progress_callback(processed_pages, total_pages)
            else:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    for start_idx in range(0, total_pages, chunk_size):
                        if stop_event is not None and stop_event.is_set():
                            cancelled = True
                            break
                        end_idx = min(total_pages, start_idx + chunk_size)
                        futures = []
                        for page_idx in range(start_idx, end_idx):
                            if stop_event is not None and stop_event.is_set():
                                cancelled = True
                                break
                            page_num = page_idx + 1
                            try:
                                raw_img = self.rasterize_pdf_page(pdf_path, page_num=page_idx, dpi=300, doc=doc)
                            except Exception as r_err:
                                with self._db_lock:
                                    self.register_incident(page_num, "Error Rasterización", f"No se pudo renderizar pág. {page_num}: {r_err}", None)
                                processed_pages += 1
                                if progress_callback:
                                    progress_callback(processed_pages, total_pages)
                                continue
                            futures.append(pool.submit(self._process_single_page_image, raw_img, page_num, kind, source_name))

                        for fut in futures:
                            total_registered += fut.result()
                            processed_pages += 1
                            if progress_callback:
                                progress_callback(processed_pages, total_pages)
                        if cancelled:
                            break
        finally:
            if doc is not None:
                doc.close()

        if processed_pages > 0 and not cancelled:
            self.register_processed_file(
                pdf_path,
                scan_mode=kind,
                total_pages=processed_pages,
                sheets_registered=total_registered,
                file_hash=file_hash,
            )
        if cancelled:
            print(f"⏹ Procesamiento detenido por el operador en pág. {processed_pages}/{total_pages}.")
        else:
            print("✅ Procesamiento de páginas finalizado.")
        return {"processed_pages": processed_pages, "total_pages": total_pages, "registered": total_registered, "cancelled": cancelled}
