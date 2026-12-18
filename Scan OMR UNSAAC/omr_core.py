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
        self._ring_kernel = None
        resolved_path = template_json_path if os.path.exists(template_json_path) else get_resource_path(template_json_path)

        with open(resolved_path, "r", encoding="utf-8") as f:
            self.template = json.load(f)

    @staticmethod
    def _normalize_for_omr(img):
        """
        Normaliza desniveles de iluminación/sombras laterales mediante estimación suave
        del tono de papel blanco (escala de grises continua 0..255).
        """
        if len(img.shape) == 3:
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        else:
            gray = img.copy()

        # Dilatar más allá del diámetro máximo de burbujas (~5% lado menor) para aislar el tono de papel
        k_size = max(31, int(min(gray.shape[:2]) * 0.05) | 1)
        k_dil = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_size, k_size))
        dilated = cv2.dilate(gray, k_dil)
        bg = cv2.GaussianBlur(dilated, (k_size, k_size), 0)
        norm = cv2.divide(gray, np.maximum(bg, 1), scale=255)
        return norm

    @classmethod
    def _binarize_for_omr(cls, img):
        """Binarización Otsu invertida sobre imagen normalizada (usada en tira binaria antifraude)."""
        norm = cls._normalize_for_omr(img)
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

    @staticmethod
    def _sample_circular_darkness(norm_gray, cx, cy, r, percentile=65):
        """
        Mide la oscuridad continua (0.0=papel blanco .. 1.0=negro sólido) del percentil interior
        de la burbuja. Al usar el percentil 65 sobre el núcleo interior, elimina matemáticamente
        el dígito/letra impresa (~30% de píxeles) logrando ~0.00 en burbujas vacías y alta
        sensibilidad incluso en trazos tenues de lápiz 2B (~0.20+).
        """
        h, w = norm_gray.shape[:2]
        x0, x1 = max(0, cx - r), min(w, cx + r + 1)
        y0, y1 = max(0, cy - r), min(h, cy + r + 1)
        roi = norm_gray[y0:y1, x0:x1]
        if roi.size == 0:
            return 0.0
        yy, xx = np.ogrid[y0:y1, x0:x1]
        mask = ((xx - cx) ** 2 + (yy - cy) ** 2) <= (r * r)
        vals = roi[mask]
        if vals.size == 0:
            return 0.0
        return 1.0 - float(np.percentile(vals, percentile)) / 255.0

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

        xs_all = [float(m[0]) for m in markers]
        ys_all = [float(m[1]) for m in markers]
        mid_x = (min(xs_all) + max(xs_all)) * 0.5
        mid_y = (min(ys_all) + max(ys_all)) * 0.5

        quads = {}
        for cx, cy, _ in markers:
            q_name = ("T" if cy < mid_y else "B") + ("L" if cx < mid_x else "R")
            if q_name in quads:
                return None  # Dos marcadores en el mismo cuadrante -> ambiguo
            quads[q_name] = np.array([float(cx), float(cy)])

        if len(quads) != 3:
            return None

        xs = [p[0] for p in quads.values()]
        ys = [p[1] for p in quads.values()]
        # Validar que los 3 marcadores realmente abarquen una tarjeta/hoja válida (incluye mitad ID 95mm en hoja A4/A5)
        if (max(xs) - min(xs)) < img_w * 0.25 or (max(ys) - min(ys)) < img_h * 0.45:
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
            
            # Debe ser estrictamente cuadrado, convexo y realmente relleno en negro sólido
            if 0.8 <= aspect_ratio <= 1.2:
                hull = cv2.convexHull(c)
                hull_area = cv2.contourArea(hull)
                if hull_area > 0 and (area / hull_area) > 0.85:
                    # Verificar relleno sólido en el núcleo interior respecto al papel local (descarta casillas huecas de DNI incluso con sombra)
                    pad = max(6, min(w, h) // 4)
                    patch_bg = gray[max(0, y - pad):min(img_h, y + h + pad), max(0, x - pad):min(img_w, x + w + pad)]
                    inner = gray[y + h // 4:y + (3 * h) // 4, x + w // 4:x + (3 * w) // 4]
                    if patch_bg.size == 0 or inner.size == 0:
                        continue
                    local_paper = float(np.percentile(patch_bg, 85))
                    if local_paper <= 20.0 or float(np.median(inner)) >= local_paper * 0.68:
                        continue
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
            
        # Asignar candidatos por cuadrante relativo a su caja envolvente para garantizar 4 esquinas distintas
        xs_m = [m[0] for m in markers]
        ys_m = [m[1] for m in markers]
        mid_x = (min(xs_m) + max(xs_m)) * 0.5
        mid_y = (min(ys_m) + max(ys_m)) * 0.5

        by_quad = {"TL": [], "TR": [], "BR": [], "BL": []}
        for m in markers:
            qn = ("T" if m[1] < mid_y else "B") + ("L" if m[0] < mid_x else "R")
            by_quad[qn].append(m)

        quad_picks = {}
        if by_quad["TL"]:
            quad_picks["TL"] = min(by_quad["TL"], key=lambda p: p[0] + p[1])
        if by_quad["TR"]:
            quad_picks["TR"] = max(by_quad["TR"], key=lambda p: p[0] - p[1])
        if by_quad["BR"]:
            quad_picks["BR"] = max(by_quad["BR"], key=lambda p: p[0] + p[1])
        if by_quad["BL"]:
            quad_picks["BL"] = min(by_quad["BL"], key=lambda p: p[0] - p[1])

        if len(quad_picks) == 4:
            ordered = [quad_picks["TL"], quad_picks["TR"], quad_picks["BR"], quad_picks["BL"]]
            return [(p[0], p[1], 1000) for p in ordered]

        if len(quad_picks) == 3:
            recovered = self._recover_fourth_marker(list(quad_picks.values()), img_w, img_h)
            if recovered is not None:
                self.last_markers_recovered = True
                return recovered

        return [(p[0], p[1], p[2]) for p in quad_picks.values()]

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

    def _get_ring_kernel(self):
        """Kernel anular cero-media para localizar los bordes circulares impresos de cada fila."""
        if self._ring_kernel is None:
            kern = np.zeros((41, 41), dtype=np.float32)
            cv2.circle(kern, (20, 20), 16, 1.0, 2)
            cv2.circle(kern, (20, 20), 10, -0.5, 2)
            kern -= np.mean(kern)
            self._ring_kernel = kern
        return self._ring_kernel

    def _estimate_answers_micro_shifts(self, img, bubbles):
        """
        Estima el micro-desplazamiento local (dx, dy) por bloque y fila alineando
        contra los anillos circulares impresos de las burbujas para compensar el
        estiramiento/curvatura del alimentador automático (ADF) del escáner.
        Devuelve matrices enteras (sm_dx, sm_dy) de forma (4, 20), o ceros si
        la imagen no corresponde a una ficha impresa estándar.
        """
        sm_dx = np.zeros((4, 20), dtype=np.int32)
        sm_dy = np.zeros((4, 20), dtype=np.int32)
        h, w = img.shape[:2]
        if abs(w - 1500) > 250 or abs(h - 1500) > 250:
            return sm_dx, sm_dy

        opt_map = {"A": 0, "B": 1, "C": 2, "D": 3, "E": 4}
        pts_grid = np.full((4, 20, 5, 2), -1, dtype=np.int32)
        for b in bubbles:
            q = b.get("question", 0)
            oi = opt_map.get(b.get("option", ""), -1)
            if 1 <= q <= 80 and oi >= 0:
                blk = (q - 1) // 20
                row = (q - 1) % 20
                pts_grid[blk, row, oi] = (
                    int(b["norm_x"] * w),
                    int((1.0 - b["norm_y"]) * h),
                )

        if np.any(pts_grid < 0):
            return sm_dx, sm_dy

        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if len(img.shape) == 3 else img
        resp = cv2.filter2D(255.0 - gray.astype(np.float32), cv2.CV_32F, self._get_ring_kernel())

        xs_all = pts_grid[:, :, :, 0]
        ys_all = pts_grid[:, :, :, 1]
        best_scores = np.full((4, 20), -1e18, dtype=np.float32)
        best_dx = np.zeros((4, 20), dtype=np.float32)
        best_dy = np.zeros((4, 20), dtype=np.float32)

        for dy in range(-12, 13):
            y_idx = np.clip(ys_all + dy, 0, h - 1)
            for dx in range(-8, 9):
                x_idx = np.clip(xs_all + dx, 0, w - 1)
                scores = resp[y_idx, x_idx].mean(axis=2)
                mask = scores > best_scores
                best_scores[mask] = scores[mask]
                best_dx[mask] = dx
                best_dy[mask] = dy

        # Verificar presencia real de anillos impresos (evita derivas en láminas sintéticas lisas)
        if float(np.median(best_scores)) < 4000.0:
            return sm_dx, sm_dy

        sm_dx = np.rint(
            cv2.GaussianBlur(best_dx, (3, 5), 1.0, borderType=cv2.BORDER_REPLICATE)
        ).astype(np.int32)
        sm_dy = np.rint(
            cv2.GaussianBlur(best_dy, (3, 5), 1.0, borderType=cv2.BORDER_REPLICATE)
        ).astype(np.int32)
        return sm_dx, sm_dy

    def read_answers_section(self, aligned_img):
        """
        Lee las respuestas desde una sección de respuestas alineada ortogonalmente
        aplicando micro-centrado por bloque/fila sobre los anillos impresos y muestreo
        de intensidad continua normalizada (P60) para estabilidad entre pasadas de escáner.
        """
        norm_gray = self._normalize_for_omr(aligned_img)
        answers_cfg = self.template["sections"]["answers"]
        h, w = norm_gray.shape
        r = max(6, int(w * 0.0095))
        
        # 1. Leer Tema del Examen (P, Q, R, S, T, U) si está presente
        detected_theme = "SIN_TEMA"
        if "theme_bubbles" in answers_cfg:
            theme_scores = []
            for tb in answers_cfg["theme_bubbles"]:
                px_x = int(tb["norm_x"] * w)
                px_y = int((1.0 - tb["norm_y"]) * h)
                fill_score = self._sample_circular_darkness(norm_gray, px_x, px_y, r, percentile=65)
                theme_scores.append((tb["theme"], fill_score))
                
            theme_scores_sorted = sorted(theme_scores, key=lambda x: x[1], reverse=True)
            t1_name, t1_val = theme_scores_sorted[0]
            _, t2_val = theme_scores_sorted[1]
            if t1_val >= 0.10:
                if (t2_val >= 0.10 and t2_val >= t1_val * 0.45) or (t1_val - t2_val) < 0.05:
                    detected_theme = "MULTIPLE_THEME"
                else:
                    detected_theme = t1_name
            else:
                detected_theme = "SIN_TEMA"
                
        # 2. Micro-centrar burbujas por bloque/fila y leer Preguntas
        bubbles = answers_cfg["bubbles"]
        sm_dx, sm_dy = self._estimate_answers_micro_shifts(aligned_img, bubbles)
        questions = {}
        
        for b in bubbles:
            q = b["question"]
            if q not in questions:
                questions[q] = []

            dx = int(sm_dx[(q - 1) // 20, (q - 1) % 20]) if 1 <= q <= 80 else 0
            dy = int(sm_dy[(q - 1) // 20, (q - 1) % 20]) if 1 <= q <= 80 else 0
            px_x = int(np.clip(int(b["norm_x"] * w) + dx, 0, w - 1))
            px_y = int(np.clip(int((1.0 - b["norm_y"]) * h) + dy, 0, h - 1))
            fill_score = self._sample_circular_darkness(norm_gray, px_x, px_y, r, percentile=60)
            questions[q].append({
                "option": b["option"],
                "score": fill_score
            })
            
        results = {"_THEME_": detected_theme}
            
        for q, opts in sorted(questions.items()):
            opts_sorted = sorted(opts, key=lambda x: x["score"], reverse=True)
            top1 = opts_sorted[0]
            top2 = opts_sorted[1]
            t1_val = top1["score"]
            t2_val = top2["score"]
            
            if t1_val >= 0.115:
                if (t2_val >= 0.115 and t2_val >= t1_val * 0.50) or (t1_val - t2_val) < 0.05:
                    results[f"Q{q:02d}"] = "MULTIPLE_MARK"
                else:
                    results[f"Q{q:02d}"] = top1["option"]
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
        sm_dx, sm_dy = self._estimate_answers_micro_shifts(overlay, answers_cfg["bubbles"])
        
        for b in answers_cfg["bubbles"]:
            q_num = b["question"]
            opt = b["option"]
            q_key = f"Q{q_num:02d}"
            
            dx = int(sm_dx[(q_num - 1) // 20, (q_num - 1) % 20]) if 1 <= q_num <= 80 else 0
            dy = int(sm_dy[(q_num - 1) // 20, (q_num - 1) % 20]) if 1 <= q_num <= 80 else 0
            px_x = int(np.clip(int(b["norm_x"] * w) + dx, 0, w - 1))
            px_y = int(np.clip(int((1.0 - b["norm_y"]) * h) + dy, 0, h - 1))
            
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
        usando intensidad continua normalizada (P65) de alta sensibilidad y cero falsos positivos.
        """
        norm_gray = self._normalize_for_omr(aligned_img)
        id_cfg = self.template["sections"]["identification"]
        bubbles = id_cfg["bubbles"]
        
        digits = {i: [] for i in range(id_cfg["num_digits"])}
        h, w = norm_gray.shape
        r = max(6, int(w * 0.017))
        
        for b in bubbles:
            col = b["digit_index"]
            px_x = int(b["norm_x"] * w)
            px_y = int((1.0 - b["norm_y"]) * h)
            fill_score = self._sample_circular_darkness(norm_gray, px_x, px_y, r, percentile=65)
            
            digits[col].append({
                "value": b["value"],
                "score": fill_score
            })
            
        student_id = ""
        for col, values in sorted(digits.items()):
            values_sorted = sorted(values, key=lambda x: x["score"], reverse=True)
            t1_val = values_sorted[0]["score"]
            t2_val = values_sorted[1]["score"]
            
            # Burbuja vacía ~0.00-0.015; lápiz tenue >=0.11 (20x vacía); doble marca si t2>=0.11 y >=50% de t1
            is_double = (t2_val >= 0.11 and t2_val >= t1_val * 0.50) or (t1_val - t2_val) < 0.05
            if t1_val >= 0.11 and not is_double:
                student_id += str(values_sorted[0]["value"])
            else:
                student_id += "?" # Dígito dudoso, doble marca o vacío
                
        return student_id
