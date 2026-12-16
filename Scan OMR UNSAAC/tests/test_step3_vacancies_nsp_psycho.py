"""
Pruebas de Integración - Paso 3 (Vacantes con Arrastre + NSP + Origen PDF/Pág + Psicometría):
  1. Registro de archivo origen y número de página (source_info).
  2. Cuadro de vacantes con empate en la última vacante -> Ingreso por Arrastre.
  3. Detección automática de ausentes (NSP) desde el Padrón Oficial y exportación en hoja 'NSP (Ausentes)'.
  4. Análisis psicométrico para detectar clave errónea en Q01.
"""

import os
import sys
import openpyxl

APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if APP_ROOT not in sys.path:
    sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)

from batch_processor import OMRBatchProcessor


def run_step3_tests():
    db_path = "test_step3.db"
    roster_xlsx = "test_padron_step3.xlsx"
    vac_xlsx = "test_vacantes_step3.xlsx"
    out_excel = "test_resultados_step3.xlsx"

    for f in [db_path, roster_xlsx, vac_xlsx, out_excel]:
        if os.path.exists(f):
            os.remove(f)

    proc = OMRBatchProcessor(db_path=db_path, template_json="template_coords.json")

    print("1. Cargando Padrón (5 postulantes) y Cuadro de Vacantes (2 cupos en Sistemas)...")
    wb_r = openpyxl.Workbook()
    ws_r = wb_r.active
    ws_r.title = "Padron"
    ws_r.append(["DNI", "Apellidos y Nombres", "Escuela Profesional", "Área", "Aula"])
    ws_r.append(["10000001", "ALUMNO UNO", "INGENIERÍA DE SISTEMAS", "A", "A-1"])
    ws_r.append(["10000002", "ALUMNO DOS", "INGENIERÍA DE SISTEMAS", "A", "A-1"])
    ws_r.append(["10000003", "ALUMNO TRES", "INGENIERÍA DE SISTEMAS", "A", "A-1"])
    ws_r.append(["10000004", "ALUMNO CUATRO", "INGENIERÍA DE SISTEMAS", "A", "A-1"])
    ws_r.append(["10000005", "ALUMNO AUSENTE", "INGENIERÍA DE SISTEMAS", "A", "A-1"])
    wb_r.save(roster_xlsx)
    wb_r.close()
    assert proc.import_applicants_from_excel(roster_xlsx) == 5

    wb_v = openpyxl.Workbook()
    ws_v = wb_v.active
    ws_v.title = "Vacantes"
    ws_v.append(["Escuela Profesional", "Área", "Vacantes", "Puntaje Minimo"])
    ws_v.append(["INGENIERÍA DE SISTEMAS", "A", 2, 0.0])
    wb_v.save(vac_xlsx)
    wb_v.close()
    assert proc.import_vacancies_from_excel(vac_xlsx) == 1

    # Claves: Q01..Q10 = A (pero simularemos que Q01 tiene clave errónea 'E' mientras todos marcan 'A')
    key_p = {f"Q{i:02d}": "A" for i in range(1, 11)}
    key_p["Q01"] = "E"  # Clave supuestamente mal digitada!
    keys = {"A": {"P": key_p}}
    proc.save_answer_keys(keys)

    print("2. Registrando 4 fichas con origen PDF/Pág (puesto 2 y 3 empatados -> arrastre; alumno 5 NSP)...")
    # Alumno 1: 9 buenas (Q02..Q10 = A, Q01 = A)
    ans_9 = {"_THEME_": "P", **{f"Q{i:02d}": "A" for i in range(1, 11)}}
    # Alumnos 2 y 3: 8 buenas (empate en el 2.º cupo!)
    ans_8 = {"_THEME_": "P", **{f"Q{i:02d}": "A" for i in range(1, 10)}, "Q10": "B"}
    # Alumno 4: 5 buenas
    ans_5 = {"_THEME_": "P", **{f"Q{i:02d}": "A" for i in range(1, 6)}, **{f"Q{i:02d}": "B" for i in range(6, 11)}}

    for idx, (dni, ans, pg) in enumerate([
        ("10000001", ans_9, 1),
        ("10000002", ans_8, 2),
        ("10000003", ans_8, 3),
        ("10000004", ans_5, 4),
    ], start=1):
        code = f"OMR-2026-{idx:04d}"
        proc.register_identification(code, dni, sync_id=idx, source_file="lote_aula1.pdf", source_page=pg)
        proc.register_answers(code, ans, sync_id=idx, source_file="lote_aula1.pdf", source_page=pg)

    results = proc.reconcile_and_grade(keys, batch_area="AUTO")
    by_dni = {r["student_id"]: r for r in results}

    assert by_dni["10000001"]["admission_result"] == "INGRESÓ"
    assert by_dni["10000002"]["admission_result"] == "INGRESÓ"
    assert by_dni["10000003"]["admission_result"] == "INGRESÓ (Por Arrastre)", f"Debió ingresar por arrastre: {by_dni['10000003']}"
    assert by_dni["10000004"]["admission_result"] == "NO ALCANZÓ VACANTE"
    assert by_dni["10000005"]["admission_result"] == "NSP"
    assert by_dni["10000005"]["status"] == "NSP (No se presentó)"
    assert by_dni["10000003"]["source_info"] == "lote_aula1.pdf | Pág. 3"
    print("   ✅ Ingreso por Arrastre, NSP y Origen PDF/Pág OK")

    print("3. Probando Detector Psicométrico de Clave Errónea...")
    psycho = proc.compute_psychometrics(keys, batch_area="AUTO")
    q01_row = next(x for x in psycho if x["question"] == "Q01")
    assert "POSIBLE CLAVE ERRÓNEA" in q01_row["alert"], f"Debió alertar Q01: {q01_row}"
    print(f"   ✅ Alerta psicométrica Q01 detectada: {q01_row['alert']}")

    print("4. Probando exportación Excel con hoja 'NSP (Ausentes)'...")
    proc.export_to_excel(out_excel)
    wb_out = openpyxl.load_workbook(out_excel)
    try:
        assert "NSP (Ausentes)" in wb_out.sheetnames
        assert wb_out["NSP (Ausentes)"].max_row == 2  # Header + 1 NSP
    finally:
        wb_out.close()
    print("   ✅ Exportación Excel con Resultados + NSP OK")

    for f in [db_path, roster_xlsx, vac_xlsx, out_excel]:
        if os.path.exists(f):
            os.remove(f)

    print("\n✅ TODAS LAS PRUEBAS DEL PASO 3 PASARON AL 100%!")


if __name__ == "__main__":
    run_step3_tests()
