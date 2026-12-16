"""
Pruebas de Integración - Paso 4 (Catálogo Supabase + Códigos/Siglas + Segunda Opción):
  1. Plantilla de Cuadro de Vacantes precargada con todas las escuelas activas de unsaac_schools.json.
  2. Plantilla de Padrón con 1.ª/2.ª Opción y pestaña 'Catalogo Escuelas'.
  3. Autocompletado desde código de escuela (sin repetir abreviaturas).
  4. Reglas de 2.ª Opción:
     - Solo aplica cuando el postulante NO ingresa en 1.ª opción y sobran vacantes en la 2.ª.
     - Si 2.ª opción está vacía o es igual a la 1.ª, no se mueve.
     - Aplica arrastre si empatan en la última vacante sobrante de 2.ª opción.
"""

import os
import sys
import openpyxl

APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if APP_ROOT not in sys.path:
    sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)

from batch_processor import OMRBatchProcessor


def run_step4_tests():
    db_path = "test_step4.db"
    vac_tpl = "test_tpl_vac_step4.xlsx"
    pad_tpl = "test_tpl_pad_step4.xlsx"
    out_excel = "test_resultados_step4.xlsx"

    for f in [db_path, vac_tpl, pad_tpl, out_excel]:
        if os.path.exists(f):
            os.remove(f)

    proc = OMRBatchProcessor(db_path=db_path, template_json="template_coords.json", schools_json="unsaac_schools.json")

    print("1. Verificando catálogo oficial de Supabase (unsaac_schools.json) en plantillas...")
    proc.export_vacancies_template_excel(vac_tpl)
    wb_v = openpyxl.load_workbook(vac_tpl)
    try:
        ws_v = wb_v["Vacantes"]
        assert ws_v.max_row >= 50, f"Deben precargarse >=50 escuelas activas, fueron {ws_v.max_row - 1}"
        # Asignar 1 vacante a Medicina (205) y 2 vacantes a Enfermería (203)
        for r in range(2, ws_v.max_row + 1):
            cod = str(ws_v.cell(row=r, column=1).value or "").strip()
            if cod == "205":
                ws_v.cell(row=r, column=6, value=1)
            elif cod == "203":
                ws_v.cell(row=r, column=6, value=2)
        wb_v.save(vac_tpl)
    finally:
        wb_v.close()

    assert proc.import_vacancies_from_excel(vac_tpl) >= 50
    proc.export_applicants_template_excel(pad_tpl)
    wb_p = openpyxl.load_workbook(pad_tpl)
    try:
        assert "Catalogo Escuelas" in wb_p.sheetnames
        ws_p = wb_p["Padron"]
        # Limpiar filas de ejemplo y cargar 6 casos de prueba usando SOLO códigos (sin abreviatura obligatoria)
        ws_p.delete_rows(2, ws_p.max_row)
        ws_p.append(["20000001", "UNO MEDICINA", "205", "", "", "203", "", "", "B", "B-1"])       # 18 pts -> Ingresa 1ra (205)
        ws_p.append(["20000002", "DOS SEGUNDA", "205", "", "", "203", "", "", "B", "B-1"])        # 16 pts -> 2da (203)
        ws_p.append(["20000003", "TRES MISMA", "205", "", "", "205", "", "", "B", "B-1"])         # 16 pts -> misma 2da = no mueve
        ws_p.append(["20000004", "CUATRO VACIA", "205", "", "", "", "", "", "B", "B-1"])           # 14 pts -> sin 2da = no mueve
        ws_p.append(["20000005", "CINCO SEGUNDA", "205", "", "", "203", "", "", "B", "B-1"])      # 12 pts -> 2da (203)
        ws_p.append(["20000006", "SEIS ARRASTRE 2DA", "205", "", "", "203", "", "", "B", "B-1"])  # 12 pts -> arrastre 2da (203)
        wb_p.save(pad_tpl)
    finally:
        wb_p.close()

    assert proc.import_applicants_from_excel(pad_tpl) == 6
    print("   ✅ Plantillas con catálogo UNSAAC (51 escuelas activas) e importación por código OK")

    print("2. Ejecutando calificación con Ronda 1 + Ronda 2 (2.ª Opción + Arrastre)...")
    key_p = {f"Q{i:02d}": "A" for i in range(1, 11)}
    keys = {"B": {"P": key_p}}
    proc.save_answer_keys(keys)

    def make_ans(n_correct):
        d = {"_THEME_": "P"}
        for i in range(1, 11):
            d[f"Q{i:02d}"] = "A" if i <= n_correct else "B"
        return d

    for idx, (dni, n_ok) in enumerate([
        ("20000001", 9),
        ("20000002", 8),
        ("20000003", 8),
        ("20000004", 7),
        ("20000005", 6),
        ("20000006", 6),
    ], start=1):
        code = f"OMR-2026-{idx:04d}"
        proc.register_identification(code, dni, sync_id=idx, source_file="lote_b.pdf", source_page=idx)
        proc.register_answers(code, make_ans(n_ok), sync_id=idx, source_file="lote_b.pdf", source_page=idx)

    results = proc.reconcile_and_grade(keys, batch_area="AUTO")
    by_dni = {r["student_id"]: r for r in results}

    assert by_dni["20000001"]["admission_result"] == "INGRESÓ"
    assert by_dni["20000001"]["career_code"] == "205"
    assert by_dni["20000002"]["admission_result"] == "INGRESÓ (2.ª Opción: EN)", f"Fue: {by_dni['20000002']['admission_result']}"
    assert by_dni["20000003"]["admission_result"] == "NO ALCANZÓ VACANTE"
    assert by_dni["20000003"]["career_code_2"] == ""  # Anulada por ser igual a la 1ra
    assert by_dni["20000004"]["admission_result"] == "NO ALCANZÓ VACANTE"
    assert by_dni["20000005"]["admission_result"] == "INGRESÓ (2.ª Opción: EN)"
    assert by_dni["20000006"]["admission_result"] == "INGRESÓ (2.ª Opción - Arrastre: EN)"
    print("   ✅ 1.ª Opción, 2.ª Opción, misma carrera, vacía y Arrastre en 2.ª Opción OK")

    proc.export_to_excel(out_excel)
    wb_out = openpyxl.load_workbook(out_excel)
    try:
        ws_res = wb_out["Resultados Area B"]
        headers = [ws_res.cell(row=1, column=c).value for c in range(1, ws_res.max_column + 1)]
        assert "Cód. 1.ª" in headers and "Cód. 2.ª" in headers
    finally:
        wb_out.close()
    print("   ✅ Excel exportado con columnas de Cód. 1.ª y Cód. 2.ª OK")

    for f in [db_path, vac_tpl, pad_tpl, out_excel]:
        if os.path.exists(f):
            os.remove(f)

    print("\n✅ TODAS LAS PRUEBAS DEL PASO 4 PASARON AL 100%!")


if __name__ == "__main__":
    run_step4_tests()
