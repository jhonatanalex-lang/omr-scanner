"""
Motor Central de Visión por Computadora para OMR (OpenCV)
Capacidades:
  1. Detecta los 4 marcadores de esquina fiduciarios de una hoja o sección escaneada.
  2. Corrige perspectiva isométrica (warpPerspective).
  3. Muestrea las burbujas basándose en template_coords.json.
  4. Extrae marcas válidas utilizando densidad relativa de píxeles y contraste local.
"""

import cv2
import numpy as np
import json
import os
from version import get_resource_path

class OMREngine:
    def __init__(self, template_json_path="template_coords.json", target_w=1200, target_h=1600):
        self.target_w = target_w
        self.target_h = target_h
        self.last_markers_recovered = False
        resolved_path = template_json_path if os.path.exists(template_json_path) else get_resource_path(template_json_path)

        with open(resolved_path, "r", encoding="utf-8") as f:
            self.template = json.load(f)

    @staticmethod
    def _binarize_for_omr(img):
        """
        Normaliza desniveles de iluminación/sombras laterales mediante estimación suave
        de fondo de papel antes de aplicar Otsu invertido.
        """
        if len(img.shape) == 3:
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        else:
            gray = img.copy()

        # Dilatar más allá del diámetro máximo de burbujas (~4% ancho) para aislar el tono de papel
        k_size = max(25, int(gray.shape[1] * 0.04) | 1)
        k_dil = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_size, k_size))
        dilated = cv2.dilate(gray, k_dil)
        bg = cv2.GaussianBlur(dilated, (101, 101), 0)
        norm = np.clip((gray.astype(np.float32) / np.maximum(bg.astype(np.float32), 20.0)) * 255.0, 0, 255).astype(np.uint8)
        _, binary = cv2.threshold(norm, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        return binary

    @staticmethod
    def _sample_circular_fill(binary, cx, cy, r):
        """Mide la proporción de píxeles marcados dentro de una máscara circular real."""
        h, w = binary.shape[:2]
        x0, x1 = max(0, cx - r), min(w, cx + r + 1)
        y0, y1 = max(0, cy - r), min(h, cy + r + 1)
        roi = binary[y0:y1, x0:x1]
        if roi.size == 0:
            return 0.0
        yy, xx = np.ogrid[y0:y1, x0:x1]
        mask = ((xx - cx) ** 2 + (yy - cy) ** 2) <= (r * r)
        cnt = int(np.count_nonzero(mask))
        return float(np.count_nonzero(roi[mask])) / cnt if cnt > 0 else 0.0

    def order_points(self, pts):
        """
        Ordena 4 puntos en el sentido:
        [top-left, top-right, bottom-right, bottom-left]
        """
        rect = np.zeros((4, 2), dtype="float32")
        s = pts.sum(axis=1)
        rect[0] = pts[np.argmin(s)] # top-left tiene la suma x+y menor
        rect[2] = pts[np.argmax(s)] # bottom-right tiene la suma x+y mayor
        
        diff = np.diff(pts, axis=1)
        rect[1] = pts[np.argmin(diff)] # top-right tiene la menor diferencia y-x
        rect[3] = pts[np.argmax(diff)] # bottom-left tiene la mayor diferencia y-x
        return rect

    def _recover_fourth_marker(self, markers, img_w, img_h):
        """
        Si exactamente 1 de las 4 esquinas fiduciarias se perdió (hoja doblada/mordida/sucia),
        reconstruye el 4.º vértice por geometría de paralelogramo usando los 3 cuadrantes presentes.
        """
        if len(markers) != 3:
            return None

        quads = {}
        for cx, cy, _ in markers:
            q_name = ("T" if cy < img_h * 0.5 else "B") + ("L" if cx < img_w * 0.5 else "R")
            if q_name in quads:
                return None  # Dos marcadores en el mismo cuadrante -> ambiguo
            quads[q_name] = np.array([float(cx), float(cy)])

        if len(quads) != 3:
            return None

        xs = [p[0] for p in quads.values()]
        ys = [p[1] for p in quads.values()]
        # Validar que los 3 marcadores realmente abarquen la hoja y no sean ruido agrupado
        if (max(xs) - min(xs)) < img_w * 0.50 or (max(ys) - min(ys)) < img_h * 0.50:
            return None

        missing = ({"TL", "TR", "BR", "BL"} - set(quads.keys())).pop()
        if missing == "BR":
            p4 = quads["TR"] + quads["BL"] - quads["TL"]
        elif missing == "TL":
            p4 = quads["TR"] + quads["BL"] - quads["BR"]
        elif missing == "TR":
            p4 = quads["TL"] + quads["BR"] - quads["BL"]
        else:  # BL
            p4 = quads["TL"] + quads["BR"] - quads["TR"]

        # Verificar que el punto reconstruido sea geométricamente coherente con los bordes
        if not (-0.08 * img_w <= p4[0] <= 1.08 * img_w and -0.08 * img_h <= p4[1] <= 1.08 * img_h):
            return None

        quads[missing] = np.array([
            float(np.clip(p4[0], 0, img_w - 1)),
            float(np.clip(p4[1], 0, img_h - 1))
        ])
        ordered = [quads["TL"], quads["TR"], quads["BR"], quads["BL"]]
        return [(int(round(p[0])), int(round(p[1])), 1000) for p in ordered]

    def find_fiducial_markers(self, image):
        """
        Localiza los marcadores cuadrados fiduciarios sólidos en las esquinas de la imagen.
        Si se detectan exactamente 3 esquinas válidas, reconstruye la 4.ª por geometría.
        """
        self.last_markers_recovered = False
        if len(image.shape) == 3:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        else:
            gray = image.copy()
            
        blurred = cv2.GaussianBlur(gray, (5, 5), 0)
        thresh = cv2.adaptiveThreshold(
            blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, 
            cv2.THRESH_BINARY_INV, 25, 7
        )
        
        contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        markers = []
        img_h, img_w = gray.shape[:2]
        img_area = img_w * img_h
        
        for c in contours:
            area = cv2.contourArea(c)
            # El marcador es de 8x8mm en una hoja de ~140x210mm (~0.2% del área)
            if area < img_area * 0.0005 or area > img_area * 0.03:
                continue
                
            x, y, w, h = cv2.boundingRect(c)
            aspect_ratio = float(w) / h
            
            # Debe ser estrictamente cuadrado
            if 0.8 <= aspect_ratio <= 1.2:
                hull = cv2.convexHull(c)
                hull_area = cv2.contourArea(hull)
                if hull_area > 0 and (area / hull_area) > 0.85: # Cuadrado sólido relleno
                    M = cv2.moments(c)
                    if M["m00"] != 0:
                        cX = int(M["m10"] / M["m00"])
                        cY = int(M["m01"] / M["m00"])
                        markers.append((cX, cY, area))
                        
        if len(markers) == 3:
            recovered = self._recover_fourth_marker(markers, img_w, img_h)
            if recovered is not None:
                self.last_markers_recovered = True
                return recovered
            return markers

        if len(markers) < 4:
            return markers
            
        # Si hay más candidatos por casillas cuadradas, seleccionar los 4 más cercanos a las 4 esquinas extremas
        pts = np.array([(m[0], m[1]) for m in markers])
        
        tl = pts[np.argmin(pts[:, 0] + pts[:, 1])]
        br = pts[np.argmax(pts[:, 0] + pts[:, 1])]
        tr = pts[np.argmax(pts[:, 0] - pts[:, 1])]
        bl = pts[np.argmin(pts[:, 0] - pts[:, 1])]
        
        selected = [tuple(tl), tuple(tr), tuple(br), tuple(bl)]
        return [(p[0], p[1], 1000) for p in selected]

    def align_quad(self, image, four_points, out_w=None, out_h=None):
        """
        Aplica transformación de perspectiva ortogonal dada por 4 puntos ordenados.
        """
        w = out_w or self.target_w
        h = out_h or self.target_h
        
        ordered_pts = self.order_points(np.array(four_points, dtype="float32"))
        
        dst = np.array([
            [0, 0],
            [w - 1, 0],
            [w - 1, h - 1],
            [0, h - 1]
        ], dtype="float32")
        
        M = cv2.getPerspectiveTransform(ordered_pts, dst)
        warped = cv2.warpPerspective(image, M, (w, h))
        return warped, M

    def read_sync_strip(self, aligned_img, section_name="identification"):
        """
        Lee la tira binaria óptica (16 bits) a lo largo del horizonte de corte.
        Devuelve el número entero reconstruido a partir de las burbujas pre-rellenadas (bit 1 vs bit 0).
        """
        binary = self._binarize_for_omr(aligned_img)
        h, w = binary.shape
        
        sync_bits = self.template["sections"][section_name].get("sync_bits", [])
        if not sync_bits:
            return None
            
        r = max(4, int(w * 0.009))
        bit_string = ""
        
        for b in sync_bits:
            px_x = int(b["norm_x"] * w)
            px_y = int((1.0 - b["norm_y"]) * h)
            fill_score = self._sample_circular_fill(binary, px_x, px_y, r)
            
            # Si está rellena en negro sólido (>= 0.50), el bit es 1; si es hueca, es 0
            bit_string += "1" if fill_score >= 0.50 else "0"
                
        try:
            return int(bit_string, 2)
        except ValueError:
            return None

    def read_answers_section(self, aligned_img):
        """
        Lee las respuestas desde una sección de respuestas alineada ortogonalmente.
        """
        binary = self._binarize_for_omr(aligned_img)
        answers_cfg = self.template["sections"]["answers"]
        h, w = binary.shape
        r = max(5, int(w * 0.010))
        
        # 1. Leer Tema del Examen (P, Q, R, S, T, U) si está presente
        detected_theme = "SIN_TEMA"
        if "theme_bubbles" in answers_cfg:
            theme_scores = []
            for tb in answers_cfg["theme_bubbles"]:
                px_x = int(tb["norm_x"] * w)
                px_y = int((1.0 - tb["norm_y"]) * h)
                fill_score = self._sample_circular_fill(binary, px_x, px_y, r)
                theme_scores.append((tb["theme"], fill_score))
                
            theme_scores_sorted = sorted(theme_scores, key=lambda x: x[1], reverse=True)
            t_top1 = theme_scores_sorted[0]
            t_top2 = theme_scores_sorted[1]
            if t_top1[1] >= 0.45 and (t_top1[1] - t_top2[1]) >= 0.08:
                detected_theme = t_top1[0]
            elif t_top1[1] >= 0.45 and (t_top1[1] - t_top2[1]) < 0.08:
                detected_theme = "MULTIPLE_THEME"
            else:
                detected_theme = "SIN_TEMA"
                
        # 2. Leer Preguntas
        bubbles = answers_cfg["bubbles"]
        questions = {}
        
        for b in bubbles:
            q = b["question"]
            if q not in questions:
                questions[q] = []
                
            px_x = int(b["norm_x"] * w)
            px_y = int((1.0 - b["norm_y"]) * h)
            fill_score = self._sample_circular_fill(binary, px_x, px_y, r)
            questions[q].append({
                "option": b["option"],
                "score": fill_score
            })
            
        results = {"_THEME_": detected_theme}
            
        for q, opts in sorted(questions.items()):
            opts_sorted = sorted(opts, key=lambda x: x["score"], reverse=True)
            top1 = opts_sorted[0]
            top2 = opts_sorted[1]
            
            if top1["score"] >= 0.48 and (top1["score"] - top2["score"]) >= 0.15:
                results[f"Q{q:02d}"] = top1["option"]
            elif top1["score"] >= 0.48 and (top1["score"] - top2["score"]) < 0.15:
                results[f"Q{q:02d}"] = "MULTIPLE_MARK"
            else:
                results[f"Q{q:02d}"] = "BLANK"
                
        return results
                
    def generate_audit_overlay(self, aligned_img, student_answers, target_key):
        """
        Genera una imagen para auditoría visual docente:
          - Dibuja un círculo VERDE sobre la opción marcada correcta.
          - Dibuja un círculo ROJO sobre la opción marcada incorrecta.
          - Dibuja un círculo AZUL sobre la opción que era la respuesta correcta.
          - Resalta en NARANJA dobles marcas o tachones.
        """
        if len(aligned_img.shape) == 2:
            overlay = cv2.cvtColor(aligned_img, cv2.COLOR_GRAY2BGR)
        else:
            overlay = aligned_img.copy()
            
        h, w = overlay.shape[:2]
        answers_cfg = self.template["sections"]["answers"]
        r = int(w * 0.010)
        
        for b in answers_cfg["bubbles"]:
            q_num = b["question"]
            opt = b["option"]
            q_key = f"Q{q_num:02d}"
            
            px_x = int(b["norm_x"] * w)
            px_y = int((1.0 - b["norm_y"]) * h)
            
            marked = student_answers.get(q_key)
            correct_opt = target_key.get(q_key)
            
            if marked == "MULTIPLE_MARK":
                # Marca doble / dudosa: resaltar en naranja
                cv2.circle(overlay, (px_x, px_y), r + 3, (0, 165, 255), 2)
            elif marked == opt:
                if opt == correct_opt:
                    # Marcó correcta: Círculo verde grueso
                    cv2.circle(overlay, (px_x, px_y), r + 4, (0, 200, 0), 3)
                else:
                    # Marcó incorrecta: Círculo rojo grueso
                    cv2.circle(overlay, (px_x, px_y), r + 4, (0, 0, 230), 3)
            elif opt == correct_opt and marked != correct_opt:
                # Era la correcta pero el alumno no la marcó (o la dejó en blanco): círculo azul
                cv2.circle(overlay, (px_x, px_y), r + 2, (230, 120, 0), 2)
                
        return overlay

    def read_identification_section(self, aligned_img):
        """
        Lee el DNI / código de estudiante desde la sección de identificación alineada
        usando normalización de iluminación, máscara circular y calibración anti-falsos positivos.
        """
        binary = self._binarize_for_omr(aligned_img)
        id_cfg = self.template["sections"]["identification"]
        bubbles = id_cfg["bubbles"]
        
        digits = {i: [] for i in range(id_cfg["num_digits"])}
        h, w = binary.shape
        r = max(5, int(w * 0.014))
        
        for b in bubbles:
            col = b["digit_index"]
            px_x = int(b["norm_x"] * w)
            px_y = int((1.0 - b["norm_y"]) * h)
            fill_score = self._sample_circular_fill(binary, px_x, px_y, r)
            
            digits[col].append({
                "value": b["value"],
                "score": fill_score
            })
            
        student_id = ""
        for col, values in sorted(digits.items()):
            values_sorted = sorted(values, key=lambda x: x["score"], reverse=True)
            top1 = values_sorted[0]
            top2 = values_sorted[1]
            
            # Burbuja DNI vacía (con dígito impreso) ~0.25-0.44; marcada >=0.52 con ventaja >=0.15
            if top1["score"] >= 0.52 and (top1["score"] - top2["score"]) >= 0.15:
                student_id += str(top1["value"])
            else:
                student_id += "?" # Dígito dudoso o vacío
                
        return student_id
