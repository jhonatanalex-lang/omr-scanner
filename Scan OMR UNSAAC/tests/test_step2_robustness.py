"""
Pruebas de Robustez y Auditoría - Paso 2:
  1. Reconstrucción geométrica de 4.º marcador fiduciario cuando 1 esquina está tapada/dañada.
  2. Lectura bajo sombra lateral intensa (gradiente 40%-100%) + cero falsos positivos en hoja en blanco.
  3. Corrección auditada (DNI, Tema, Pregunta), bitácora audit_log y pestaña 'Auditoria Cambios' en Excel.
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


def run_step2_tests():
    db_path = "test_step2.db"
    out_excel = "test_resultados_step2.xlsx"
    roster_xlsx = "test_padron_step2.xlsx"

    for f in [db_path, out_excel, roster_xlsx]:
        if os.path.exists(f):
            os.remove(f)

    proc = OMRBatchProcessor(db_path=db_path, template_json="template_coords.json")
    engine = proc.engine

    with open("template_coords.json", "r", encoding="utf-8") as f:
        tpl = json.load(f)

    print("1. Probando cero falsos positivos en DNI sobre hoja completamente en blanco...")
    blank_master = proc.rasterize_pdf_page("omr_sheet_master.pdf", page_num=0, dpi=300)
    h, w = blank_master.shape[:2]
    cut_x = int((95.0 / 297.0) * w)

    left_blank = blank_master[:, :cut_x]
    ml_b = engine.find_fiducial_markers(left_blank)
    al_l_blank, _ = engine.align_quad(left_blank, [(m[0], m[1]) for m in ml_b], 800, 1500)
    blank_dni = engine.read_identification_section(al_l_blank)
    assert blank_dni == "????????", f"Hoja en blanco dio falso positivo DNI: {blank_dni}"
    print(f"   ✅ Hoja en blanco DNI = '{blank_dni}' (0 falsos positivos)")

    print("2. Probando reconstrucción de esquina fiduciaria dañada + sombra lateral extrema...")
    sim = blank_master.copy()
    left_x0 = ((8.0 + 3.75) / 297.0) * w
    left_y0 = ((8.0 + 3.75) / 210.0) * h
    left_ref_w = ((91.0 - 3.75 - 8.0 - 3.75) / 297.0) * w
    left_ref_h = ((202.0 - 3.75 - 8.0 - 3.75) / 210.0) * h

    target_dni = "72910483"
    for idx, ch in enumerate(target_dni):
        for b in tpl["sections"]["identification"]["bubbles"]:
            if b["digit_index"] == idx and b["value"] == int(ch):
                bx = int(left_x0 + b["norm_x"] * left_ref_w)
                by = int(h - (left_y0 + b["norm_y"] * left_ref_h))
                cv2.circle(sim, (bx, by), int(w * 0.0055), (30, 30, 30), -1)

    right_x0 = ((99.0 + 3.75) / 297.0) * w
    right_y0 = ((8.0 + 3.75) / 210.0) * h
    right_ref_w = ((289.0 - 3.75 - 99.0 - 3.75) / 297.0) * w
    right_ref_h = ((202.0 - 3.75 - 8.0 - 3.75) / 210.0) * h

    for tb in tpl["sections"]["answers"]["theme_bubbles"]:
        if tb["theme"] == "P":
            bx = int(right_x0 + tb["norm_x"] * right_ref_w)
            by = int(h - (right_y0 + tb["norm_y"] * right_ref_h))
            cv2.circle(sim, (bx, by), int(w * 0.0055), (30, 30, 30), -1)

    expected_ans = {f"Q{q:02d}": ["A", "B", "C", "D", "E"][(q - 1) % 5] for q in range(1, 81)}
    for b in tpl["sections"]["answers"]["bubbles"]:
        if expected_ans[f"Q{b['question']:02d}"] == b["option"]:
            bx = int(right_x0 + b["norm_x"] * right_ref_w)
            by = int(h - (right_y0 + b["norm_y"] * right_ref_h))
            cv2.circle(sim, (bx, by), int(w * 0.0055), (30, 30, 30), -1)

    # Aplicar sombra lateral fuerte (oscuro al 40% en izquierda -> 100% en derecha)
    grad = np.linspace(0.40, 1.0, w)[None, :, None]
    shadowed = np.clip(sim.astype(np.float32) * grad, 0, 255).astype(np.uint8)

    # Tapar deliberadamente el marcador inferior derecho de la sección de Respuestas
    rh_damaged = shadowed[:, cut_x:].copy()
    rh_h, rh_w = rh_damaged.shape[:2]
    cv2.rectangle(rh_damaged, (int(rh_w * 0.85), int(rh_h * 0.85)), (rh_w, rh_h), (245, 245, 245), -1)

    mr_rec = engine.find_fiducial_markers(rh_damaged)
    assert len(mr_rec) == 4 and engine.last_markers_recovered, "Debió reconstruir la 4.ª esquina faltante"
    al_r, _ = engine.align_quad(rh_damaged, [(m[0], m[1]) for m in mr_rec], 1500, 1500)
    ans_read = engine.read_answers_section(al_r)
    hits = sum(1 for q in range(1, 81) if ans_read.get(f"Q{q:02d}") == expected_ans[f"Q{q:02d}"])
    assert hits == 80 and ans_read.get("_THEME_") == "P", f"Lectura dañada/sombreada falló: {hits}/80, tema={ans_read.get('_THEME_')}"

    lh_shadow = shadowed[:, :cut_x]
    ml_sh = engine.find_fiducial_markers(lh_shadow)
    al_l_sh, _ = engine.align_quad(lh_shadow, [(m[0], m[1]) for m in ml_sh], 800, 1500)
    dni_sh = engine.read_identification_section(al_l_sh)
    assert dni_sh == target_dni, f"DNI con sombra falló: {dni_sh}"
    print(f"   ✅ Esquina reconstruida + Sombra extrema OK: DNI={dni_sh}, Tema=P, {hits}/80 respuestas")

    print("3. Probando Corrección Auditada, Bitácora Legal y Excel...")
    proc.export_applicants_template_excel(roster_xlsx)
    proc.import_applicants_from_excel(roster_xlsx)
    keys = {"A": {"P": expected_ans}}
    proc.save_answer_keys(keys)

    # Registrar hoja observada con DNI dudoso, SIN_TEMA y doble marca en Q01
    bad_ans = dict(expected_ans)
    bad_ans["_THEME_"] = "SIN_TEMA"
    bad_ans["Q01"] = "MULTIPLE_MARK"
    proc.register_identification("OMR-2026-0099", "4777?611", sync_id=99)
    proc.register_answers("OMR-2026-0099", bad_ans, sync_id=99)

    res_before = proc.reconcile_and_grade(keys, batch_area="AUTO")
    assert "OBSERVADO" in res_before[0]["status"]
    assert res_before[0]["applicant_status"] == "SUGERENCIA_DNI (47773611)"

    n_chg = proc.apply_audit_correction(
        sheet_code="OMR-2026-0099",
        new_dni="47773611",
        new_theme="P",
        question_updates={"Q01": "A"},
        reason="Confirmado con acta física de aula",
        operator="Ing. Jhonatan"
    )
    assert n_chg == 3, f"Esperados 3 cambios, fueron {n_chg}"

    res_after = proc.reconcile_and_grade(keys, batch_area="AUTO")
    assert res_after[0]["status"] == "MATCHED (Calificada)"
    assert res_after[0]["final_score"] == 20.0

    logs = proc.get_audit_log("OMR-2026-0099")
    assert len(logs) == 3
    proc.export_to_excel(out_excel)
    wb = openpyxl.load_workbook(out_excel)
    try:
        assert "Auditoria Cambios" in wb.sheetnames, f"Falta pestaña Auditoria Cambios en {wb.sheetnames}"
    finally:
        wb.close()
    print("   ✅ Corrección auditada (3 cambios), recalificación a 20.0 y pestaña 'Auditoria Cambios' OK")

    for f in [db_path, out_excel, roster_xlsx]:
        if os.path.exists(f):
            os.remove(f)

    print("\n✅ TODAS LAS PRUEBAS DEL PASO 2 PASARON AL 100%!")


if __name__ == "__main__":
    run_step2_tests()
