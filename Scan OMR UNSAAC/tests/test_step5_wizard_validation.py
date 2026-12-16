import os
import sys

APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if APP_ROOT not in sys.path:
    sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)

from batch_processor import OMRBatchProcessor
from generate_batch_sheets import generate_mass_omr_sheets


def _mark_sheet_image(img_path, dni_str, theme, answers_dict):
    img = cv2.imread(img_path)
    h, w = img.shape[:2]

    def draw_circle_norm(nx, ny, r=0.008):
        cx, cy = int(nx * w), int(ny * h)
        rad = max(4, int(r * w))
        cv2.circle(img, (cx, cy), rad, (20, 20, 20), -1)

    # DNI en mitad inferior (coordenadas exactas de omr_generator)
    # 8 dígitos x 10 filas (0..9)
    for col_idx, ch in enumerate(dni_str):
        digit = int(ch)
        nx = 0.252 + col_idx * 0.025
        ny = 0.545 + digit * 0.0215
        draw_circle_norm(nx, ny, r=0.0065)

    # Tema en mitad superior: P..U
    themes = ["P", "Q", "R", "S", "T", "U"]
    if theme in themes:
        t_idx = themes.index(theme)
        draw_circle_norm(0.322 + t_idx * 0.044, 0.088, r=0.0065)

    # Respuestas 1..80 (4 columnas x 20 filas)
    opts = ["A", "B", "C", "D", "E"]
    col_x0 = [0.105, 0.305, 0.505, 0.705]
    for q_num in range(1, 81):
        ans = answers_dict.get(f"Q{q_num:02d}")
        if ans in opts:
            c_idx = (q_num - 1) // 20
            r_idx = (q_num - 1) % 20
            o_idx = opts.index(ans)
            nx = col_x0[c_idx] + o_idx * 0.024
            ny = 0.145 + r_idx * 0.0155
            draw_circle_norm(nx, ny, r=0.006)

    cv2.imwrite(img_path, img)


def run_test():
    db_path = "test_step5_wizard.db"
    if os.path.exists(db_path):
        os.remove(db_path)

    proc = OMRBatchProcessor(db_path=db_path)
    proc.reset_database()
    proc.clear_applicants()
    proc.clear_vacancies()

    # 1. CSV en cp1252 con separador ';' y caracteres especiales (Ñ, tildes) + errores
    bad_csv = "test_step5_bad_roster.csv"
    with open(bad_csv, "w", encoding="cp1252", newline="") as f:
        f.write("DNI;APELLIDOS Y NOMBRES;CODIGO_CARRERA;CARRERA;CODIGO_OPCION_2;CARRERA_OPCION_2\n")
        f.write("71234561;PEÑA NUÑEZ, JOSÉ ÁNGEL;101;;103;\n")
        f.write("71234561;DUPLICADO DNI, CARLOS;101;;;\n")       # DNI duplicado
        f.write("71234562;CHÁVEZ QUISPE, MARÍA;999;;;\n")      # Código inexistente
        f.write("71234563;LÓPEZ BACA, RAÚL;101;;201;\n")       # 2da opción de distinta Área (A vs B)

    prev_bad = proc.preview_applicants_import(bad_csv, strict_codes=True)
    assert len(prev_bad["duplicates"]) == 1, f"Se esperaba 1 duplicado, got {prev_bad['duplicates']}"
    assert len(prev_bad["errors"]) == 2, f"Se esperaban 2 errores (código inválido + 2da opción distinta área), got {prev_bad['errors']}"
    assert any("PEÑA NUÑEZ, JOSÉ ÁNGEL" == r[1] for r in prev_bad["records"]), "No decodificó Ñ/tildes cp1252"
    print("[OK] 1. Preview Padrón detectó duplicados, código inválido, 2da opción distinta Área y decodificó cp1252/Ñ/tildes.")

    # 2. CSV limpio con 2da opción igual a 1ra (advertencia, no error)
    good_csv = "test_step5_good_roster.csv"
    with open(good_csv, "w", encoding="cp1252", newline="") as f:
        f.write("DNI;APELLIDOS Y NOMBRES;CODIGO_CARRERA;CARRERA;CODIGO_OPCION_2;CARRERA_OPCION_2\n")
        f.write("71234561;PEÑA NUÑEZ, JOSÉ ÁNGEL;101;;103;\n")
        f.write("71234564;GÓMEZ ZÚÑIGA, LUCÍA;103;;103;\n")

    prev_good = proc.preview_applicants_import(good_csv, strict_codes=True)
    assert not prev_good["errors"], f"No debía haber errores: {prev_good['errors']}"
    assert len(prev_good["warnings"]) == 1, f"Debía advertir 2da opción igual a 1ra: {prev_good['warnings']}"
    assert prev_good["summary"]["total"] == 2
    assert prev_good["summary"]["by_area"]["A"] == 2
    assert prev_good["summary"]["with_opt2"] == 1

    committed = proc.commit_applicants_records(prev_good["records"], replace_existing=True)
    assert committed == 2
    assert proc.get_applicants_summary_by_area() == {"A": 2}
    print("[OK] 2. Commit de Padrón limpio (con tildes/Ñ y validación de 2da opción misma Área) verificado.")

    # 3. Preview de Vacantes (errores vs limpio)
    vac_bad = "test_step5_bad_vac.csv"
    with open(vac_bad, "w", encoding="utf-8-sig", newline="") as f:
        f.write("CODIGO_CARRERA;ESCUELA;VACANTES\n")
        f.write("101;;2\n")
        f.write("101;;3\n")   # Duplicado
        f.write("998;;1\n")   # Código inválido

    pv_bad = proc.preview_vacancies_import(vac_bad, strict_codes=True)
    assert len(pv_bad["errors"]) == 1 and len(pv_bad["duplicates"]) == 1, f"Se esperaba 1 error + 1 duplicado: {pv_bad['errors']} / {pv_bad['duplicates']}"

    vac_good = "test_step5_good_vac.csv"
    with open(vac_good, "w", encoding="utf-8-sig", newline="") as f:
        f.write("CODIGO_CARRERA;ESCUELA;VACANTES\n")
        f.write("101;;1\n")
        f.write("103;;1\n")

    pv_good = proc.preview_vacancies_import(vac_good, strict_codes=True)
    assert not pv_good["errors"]
    assert pv_good["summary"]["schools"] == 2
    assert pv_good["summary"]["total_seats"] == 2
    proc.commit_vacancies_records(pv_good["records"], replace_existing=True)
    assert proc.get_vacancies_summary() == (2, 2)
    print("[OK] 3. Preview y Commit de Vacantes verificados.")

    # 4. Procesamiento multi-tanda (Tanda 1 + Tanda 2 acumuladas en el mismo lote)
    key_p = {f"Q{i:02d}": "A" for i in range(1, 81)}
    teacher_keys = {"A": {"P": key_p}}

    t1_pdf = "test_step5_tanda1.pdf"
    t2_pdf = "test_step5_tanda2.pdf"
    generate_mass_omr_sheets(output_pdf=t1_pdf, prefix="OMR-2026-", start_num=1001, quantity=1)
    generate_mass_omr_sheets(output_pdf=t2_pdf, prefix="OMR-2026-", start_num=1002, quantity=1)

    # Procesar tanda 1 y tanda 2 sin reiniciar DB entre ellas
    proc.reset_database()
    proc.process_scanned_pdf(t1_pdf)
    proc.process_scanned_pdf(t2_pdf)

    results = proc.reconcile_and_grade(teacher_keys, batch_area="AUTO")
    sources = {r["source_info"] for r in results}
    assert any("test_step5_tanda1.pdf" in s for s in sources), f"Falta origen tanda 1 en {sources}"
    assert any("test_step5_tanda2.pdf" in s for s in sources), f"Falta origen tanda 2 en {sources}"
    print("[OK] 4. Procesamiento multi-tanda acumulado verificado con trazabilidad de origen.")

    # Limpieza
    for f in [db_path, bad_csv, good_csv, vac_bad, vac_good, t1_pdf, t2_pdf]:
        if os.path.exists(f):
            try:
                os.remove(f)
            except Exception:
                pass
    print("\n🎉 TEST STEP 5 WIZARD & VALIDATION 100% EXITOSO!")


if __name__ == "__main__":
    run_test()
