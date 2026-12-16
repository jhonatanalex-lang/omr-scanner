"""
Pruebas de Integración - Paso 1 (Áreas A/B/C/D + Temas P..U + Padrón + Incidencias):
  1. Plantilla multipestaña de Claves (Area A..D) e importación + persistencia en SQLite.
  2. Lectura de Hoja Clave física OMR para un Área específica (Área B - Tema R).
  3. Carga de Padrón Oficial con columna Área y cruce automático (DNI -> Área -> Clave correcta).
  4. Regla de seguridad estricta cuando falta la clave de una combinación (Área, Tema).
  5. Detección de incidencias de escaneo y exportación Excel multipestaña por Área e Incidencias.
"""

import os
import sys
import json
import cv2
import numpy as np
import openpyxl

APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if APP_ROOT not in sys.path:
    sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)

from batch_processor import OMRBatchProcessor


def run_step1_tests():
    db_path = "test_step1.db"
    keys_xlsx = "test_claves_step1.xlsx"
    roster_xlsx = "test_padron_step1.xlsx"
    omr_key_img = "test_hoja_clave_B_R.png"
    blank_img = "test_pagina_blanca.png"
    out_excel = "test_resultados_step1.xlsx"

    for f in [db_path, keys_xlsx, roster_xlsx, omr_key_img, blank_img, out_excel]:
        if os.path.exists(f):
            os.remove(f)

    proc = OMRBatchProcessor(db_path=db_path, template_json="template_coords.json")

    print("1. Probando plantilla multipestaña (Area A..D) e importación Excel...")
    proc.export_keys_template_excel(keys_xlsx)
    wb = openpyxl.load_workbook(keys_xlsx)
    assert "Area A" in wb.sheetnames and "Area D" in wb.sheetnames
    ws_a = wb["Area A"]
    ws_b = wb["Area B"]
    for r in range(2, 82):
        ws_a.cell(row=r, column=2, value="A")  # Area A - Tema P todo A
        ws_b.cell(row=r, column=2, value="B")  # Area B - Tema P todo B (distinta!)
    wb.save(keys_xlsx)

    loaded_keys, summary = proc.import_keys_from_excel(keys_xlsx)
    assert loaded_keys["A"]["P"]["Q01"] == "A"
    assert loaded_keys["B"]["P"]["Q01"] == "B"
    persisted = proc.load_answer_keys()
    assert persisted["A"]["P"]["Q80"] == "A" and persisted["B"]["P"]["Q80"] == "B"
    print(f"   ✅ Claves Excel por Área OK: {summary}")

    print("2. Probando escaneo de Hoja Clave física OMR para Área B - Tema R...")
    master_bgr = proc.rasterize_pdf_page("omr_sheet_master.pdf", page_num=0, dpi=300)
    h, w = master_bgr.shape[:2]
    with open("template_coords.json", "r", encoding="utf-8") as f:
        tpl = json.load(f)

    right_x0 = ((99.0 + 3.75) / 297.0) * w
    right_y0 = ((8.0 + 3.75) / 210.0) * h
    right_ref_w = ((289.0 - 3.75 - 99.0 - 3.75) / 297.0) * w
    right_ref_h = ((202.0 - 3.75 - 8.0 - 3.75) / 210.0) * h

    for tb in tpl["sections"]["answers"]["theme_bubbles"]:
        if tb["theme"] == "R":
            bx = int(right_x0 + tb["norm_x"] * right_ref_w)
            by = int(h - (right_y0 + tb["norm_y"] * right_ref_h))
            cv2.circle(master_bgr, (bx, by), int(w * 0.0055), (25, 25, 25), -1)

    expected_r = {f"Q{q:02d}": ["A", "B", "C", "D", "E"][(q - 1) % 5] for q in range(1, 81)}
    for b in tpl["sections"]["answers"]["bubbles"]:
        qk = f"Q{b['question']:02d}"
        if expected_r[qk] == b["option"]:
            bx = int(right_x0 + b["norm_x"] * right_ref_w)
            by = int(h - (right_y0 + b["norm_y"] * right_ref_h))
            cv2.circle(master_bgr, (bx, by), int(w * 0.0055), (25, 25, 25), -1)

    cv2.imwrite(omr_key_img, master_bgr)
    all_keys, imported_omr, warns = proc.import_keys_from_omr(omr_key_img, target_area="B")
    assert "R" in imported_omr and len(imported_omr["R"]) == 80, f"Fallo hoja clave B-R: {warns}"
    assert all_keys["B"]["R"]["Q01"] == "A" and all_keys["B"]["R"]["Q05"] == "E"
    print(f"   ✅ Hoja Clave OMR Área B - Tema R leída: {len(imported_omr['R'])}/80 preguntas")

    print("3. Probando carga de Padrón con Área y calificación diferenciada...")
    proc.export_applicants_template_excel(roster_xlsx)
    wb_p = openpyxl.load_workbook(roster_xlsx)
    ws_p = wb_p["Padron"]
    # Agregar postulante de Área C (sin clave cargada para C-P)
    ws_p.append(["12345678", "APAZA CONDORI LUIS", "305", "DERECHO", "DE", "", "", "", "C", "C-301"])
    wb_p.save(roster_xlsx)

    count = proc.import_applicants_from_excel(roster_xlsx)
    assert count == 3

    proc.reset_database()
    assert proc.get_applicants_count() == 3
    assert proc.load_answer_keys() is not None

    # Alumno 1: Área A, Tema P, marca todo A -> 20.0
    ans_all_a = {"_THEME_": "P", **{f"Q{i:02d}": "A" for i in range(1, 81)}}
    proc.register_identification("OMR-2026-0010", "47773611", sync_id=10)
    proc.register_answers("OMR-2026-0010", ans_all_a, sync_id=10)

    # Alumno 2: Área B, Tema P, marca todo B -> 20.0 (mismo tema P, distinta Área!)
    ans_all_b = {"_THEME_": "P", **{f"Q{i:02d}": "B" for i in range(1, 81)}}
    proc.register_identification("OMR-2026-0011", "72910483", sync_id=11)
    proc.register_answers("OMR-2026-0011", ans_all_b, sync_id=11)

    # Alumno 3: Área C, Tema P -> no hay clave C-P cargada, debe quedar OBSERVADO (no usar A ni B!)
    proc.register_identification("OMR-2026-0012", "12345678", sync_id=12)
    proc.register_answers("OMR-2026-0012", ans_all_a, sync_id=12)

    results = proc.reconcile_and_grade(proc.load_answer_keys(), batch_area="AUTO")
    by_code = {r["sheet_code"]: r for r in results}

    assert by_code["OMR-2026-0010"]["area"] == "A" and by_code["OMR-2026-0010"]["final_score"] == 20.0
    assert by_code["OMR-2026-0011"]["area"] == "B" and by_code["OMR-2026-0011"]["final_score"] == 20.0
    assert "OBSERVADO" in by_code["OMR-2026-0012"]["status"] and "Falta clave Área C - Tema P" in by_code["OMR-2026-0012"]["status"]
    print("   ✅ Calificación diferenciada por Área (A/B) y bloqueo si falta clave (C) OK")

    print("4. Probando Incidencias y exportación Excel multipestaña por Área...")
    white = np.ones((1200, 1600, 3), dtype=np.uint8) * 255
    cv2.imwrite(blank_img, white)
    proc.process_scanned_pdf(blank_img)
    incidents = proc.get_scan_incidents()
    assert len(incidents) >= 1

    proc.export_to_excel(out_excel)
    wb_out = openpyxl.load_workbook(out_excel)
    try:
        for expected_tab in ["Resultados OMR", "Resultados Area A", "Resultados Area B", "Resultados Area C", "Incidencias Escaneo"]:
            assert expected_tab in wb_out.sheetnames, f"Falta pestaña {expected_tab} en {wb_out.sheetnames}"
        print(f"   ✅ Excel exportado con pestañas: {wb_out.sheetnames}")
    finally:
        wb_out.close()

    for f in [db_path, keys_xlsx, roster_xlsx, omr_key_img, blank_img, out_excel]:
        if os.path.exists(f):
            os.remove(f)
    for inc in incidents:
        if inc.get("preview_path") and os.path.exists(inc["preview_path"]):
            os.remove(inc["preview_path"])

    print("\n✅ TODAS LAS PRUEBAS DEL PASO 1 (CON ÁREAS A-D) PASARON AL 100%!")


if __name__ == "__main__":
    run_step1_tests()
