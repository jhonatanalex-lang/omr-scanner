"""
Motor Central de Visión por Computadora para OMR (OpenCV)
Capacidades:
  1. Detecta los 4 marcadores de esquina fiduciarios de una hoja o sección escaneada.
  2. Corrige perspectiva isométrica (warpPerspective).
  3. Muestrea las burbujas basándose en template_coords.json.
  4. Extrae marcas válidas utilizando densidad relativa de píxeles y contraste local.
"""

import cv2
import hashlib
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

        self.template_500001 = None
        p5 = os.path.join(os.path.dirname(os.path.abspath(resolved_path)), "template_500001.json")
        if not os.path.exists(p5):
            p5 = get_resource_path("template_500001.json")
        if os.path.exists(p5):
            with open(p5, "r", encoding="utf-8") as f:
                self.template_500001 = json.load(f)

    def _get_template_for_format(self, sheet_format="standard"):
        if sheet_format == "500001" and self.template_500001 is not None:
            return self.template_500001
        return self.template

    @staticmethod
    def _normalize_for_omr(img, use_red_channel=False):
        """
        Normaliza desniveles de iluminación/sombras laterales mediante estimación suave
        del tono de papel blanco (escala de grises continua 0..255).
        Si use_red_channel=True y la imagen es BGR a color, extrae el canal Rojo para
        atenuar tinta salmón/naranja (*color dropout*) conservando el grafito 2B.
        """
        if len(img.shape) == 3:
            gray = img[:, :, 2].copy() if use_red_channel else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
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

    # =========================================================================
    # SOPORTE HÍBRIDO FORMATO OMR: 500001 (TIMING TRACKS + TIRA LITOGRÁFICA)
    # =========================================================================
    @staticmethod
    def find_500001_timing_track(image, side="left"):
        """
        Localiza la columna de 45 barras negras de sincronización (*timing track*)
        en el borde izquierdo (Identificación) o derecho (Respuestas) del Formato 500001.
        """
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if len(image.shape) == 3 else image
        h, w = gray.shape[:2]
        if side == "left":
            x0, x1 = 0, int(w * 0.35)
        else:
            x0, x1 = int(w * 0.65), w

        roi = gray[:, x0:x1]
        if roi.size == 0:
            return []
        _, bw = cv2.threshold(roi, 155, 255, cv2.THRESH_BINARY_INV)
        cnts, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        bars = []
        for c in cnts:
            x, y, bw_c, bh_c = cv2.boundingRect(c)
            ar = cv2.contourArea(c)
            if (
                bw_c > bh_c * 1.35
                and h * 0.003 <= bh_c <= h * 0.022
                and bw_c <= w * 0.10
                and ar > bw_c * bh_c * 0.55
            ):
                bars.append((x + x0 + bw_c / 2.0, y + bh_c / 2.0, bw_c, bh_c))

        if len(bars) < 35:
            return []

        bars.sort(key=lambda b: b[0])
        x_tol = max(14.0, w * 0.014)
        best_cluster = []
        for b_ref in bars:
            cl = [b for b in bars if abs(b[0] - b_ref[0]) <= x_tol]
            if len(cl) > len(best_cluster):
                best_cluster = cl

        best_cluster.sort(key=lambda b: b[1])
        clean = []
        for b in best_cluster:
            if not clean or abs(b[1] - clean[-1][1]) > h * 0.010:
                clean.append(b)

        if len(clean) < 40 or (clean[-1][1] - clean[0][1]) < h * 0.65:
            return []
        return clean

    def detect_500001_half_quad(self, image, is_id=True):
        """
        Detecta los 4 vértices canónicos de una mitad del Formato 500001 (Identificación o Respuestas)
        usando su *timing track* lateral (45 barras) y los anclajes superior (Bar #10) e inferior
        (Bar #44) de la columna litográfica central.
        Retorna np.ndarray (4, 2) [TL, TR, BR, BL] si coincide con orientación derecha (0°), o None.
        """
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if len(image.shape) == 3 else image
        h, w = gray.shape[:2]
        bars = self.find_500001_timing_track(gray, side="left" if is_id else "right")
        if len(bars) < 40:
            return None

        b0 = np.array([bars[0][0], bars[0][1]], dtype=np.float32)
        b44 = np.array([bars[-1][0], bars[-1][1]], dtype=np.float32)
        track_h = float(b44[1] - b0[1])
        if track_h < h * 0.65:
            return None

        # Bar #10 está a 10/44 del recorrido vertical desde b0 hasta b44
        b10_idx = min(10, len(bars) - 1) if len(bars) >= 44 else int(round((10.0 / 44.0) * (len(bars) - 1)))
        b10 = np.array([bars[b10_idx][0], bars[b10_idx][1]], dtype=np.float32)

        # Banda horizontal esperada para la columna externa de anclaje litográfico (independiente del ancho del escáner)
        if is_id:
            ax0 = int(np.clip(b0[0] + track_h * 0.40, 0, w - 1))
            ax1 = int(np.clip(b0[0] + track_h * 0.60, 0, w))
        else:
            ax0 = int(np.clip(b0[0] - track_h * 1.02, 0, w - 1))
            ax1 = int(np.clip(b0[0] - track_h * 0.78, 0, w))

        if ax1 - ax0 < 20:
            return None

        roi = gray[:, ax0:ax1]
        _, bw = cv2.threshold(roi, 148, 255, cv2.THRESH_BINARY_INV)
        cnts, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        sqs = []
        for c in cnts:
            x, y, bw_c, bh_c = cv2.boundingRect(c)
            ar = cv2.contourArea(c)
            if (
                0.65 <= bw_c / max(bh_c, 1) <= 1.45
                and track_h * 0.009 <= bh_c <= track_h * 0.032
                and ar > bw_c * bh_c * 0.50
            ):
                sqs.append((x + ax0 + bw_c / 2.0, y + bh_c / 2.0))

        if len(sqs) < 4:
            return None

        clusters = []
        col_tol = max(14.0, track_h * 0.012)
        for sx, sy in sorted(sqs, key=lambda p: p[0]):
            if not clusters or abs(sx - clusters[-1][0][0]) > col_tol:
                clusters.append([(sx, sy)])
            else:
                clusters[-1].append((sx, sy))

        valid_cols = []
        for cl in clusters:
            ys = [p[1] for p in cl]
            if len(cl) >= 4 and (max(ys) - min(ys)) > track_h * 0.60:
                valid_cols.append((float(np.mean([p[0] for p in cl])), float(min(ys)), float(max(ys))))

        if not valid_cols:
            return None

        # Columna externa de anclaje: la más cercana al corte (max X para ID, min X para Respuestas)
        valid_cols.sort(key=lambda t: t[0], reverse=is_id)
        ax, ay_top, ay_bot = valid_cols[0]

        # Verificación estricta de orientación 0° (cabeza arriba):
        # El tope de la tira debe alinearse con Bar #10 y el fondo con Bar #44 (nunca invertido 180°)
        if abs(ay_top - float(b10[1])) > track_h * 0.08 or abs(ay_bot - float(b44[1])) > track_h * 0.08:
            return None

        a_top = np.array([ax, ay_top], dtype=np.float32)
        a_bot = np.array([ax, ay_bot], dtype=np.float32)
        a_bar0 = a_top + (b0 - b10)

        if is_id:
            return np.array([b0, a_bar0, a_bot, b44], dtype=np.float32)
        return np.array([a_bar0, b0, b44, a_bot], dtype=np.float32)

    def align_500001_half(self, image, is_id=True, src_pts=None):
        """Alinea una mitad del Formato 500001 a 800x1500 (ID) o 1500x1500 (Respuestas) con margen interno."""
        pts = src_pts if src_pts is not None else self.detect_500001_half_quad(image, is_id=is_id)
        if pts is None:
            return None, None
        out_w, out_h = (800, 1500) if is_id else (1500, 1500)
        inset = (self.template_500001 or {}).get("align_inset_px", {"x": 20, "y": 15})
        mx, my = int(inset.get("x", 20)), int(inset.get("y", 15))
        dst = np.array(
            [[mx, my], [out_w - 1 - mx, my], [out_w - 1 - mx, out_h - 1 - my], [mx, out_h - 1 - my]],
            dtype=np.float32,
        )
        M = cv2.getPerspectiveTransform(pts.astype(np.float32), dst)
        warped = cv2.warpPerspective(image, M, (out_w, out_h))
        return warped, M

    def read_500001_litho_strip(self, aligned_img, section_name="identification"):
        """
        Lee la huella binaria litográfica gemela (70 posiciones = 35 filas x 2 columnas)
        en canal Rojo (descarta el texto salmón 'NO ESCRIBA EN ESTA ÁREA') y retorna
        (sync_int, sheet_code) para conciliación y detección antifraude.
        """
        tpl = self._get_template_for_format("500001")
        litho_bits = tpl["sections"][section_name].get("litho_bits", [])
        if not litho_bits:
            return None, None

        norm_red = self._normalize_for_omr(aligned_img, use_red_channel=True)
        h, w = norm_red.shape
        r = max(5, int(min(w, h) * 0.0085))
        bits = []
        ones_count = 0
        for b in litho_bits:
            px_x = int(np.clip(round(b["norm_x"] * w), 0, w - 1))
            px_y = int(np.clip(round((1.0 - b["norm_y"]) * h), 0, h - 1))
            x0, x1 = max(0, px_x - r), min(w, px_x + r + 1)
            y0, y1 = max(0, px_y - r), min(h, px_y + r + 1)
            patch = norm_red[y0:y1, x0:x1]
            is_on = (float(np.mean(patch < 155)) > 0.40) if patch.size > 0 else False
            bits.append("1" if is_on else "0")
            if is_on:
                ones_count += 1

        if ones_count < 4:
            return None, None

        bit_str = "".join(bits)
        sync_int = int(hashlib.sha256(bit_str.encode("ascii")).hexdigest()[:8], 16) & 0x7FFFFFFF
        return sync_int, f"OMR5000-{sync_int:08X}"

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

    def read_answers_section(self, aligned_img, sheet_format="standard"):
        """
        Lee las respuestas desde una sección de respuestas alineada ortogonalmente.
        - Formato 'standard': micro-centrado por bloque/fila + P60 sobre escala de grises normalizada.
        - Formato '500001': extracción por canal Rojo (*color dropout* salmón) + P60 sobre Q01..Q80.
        """
        is_500001 = (sheet_format == "500001" and self.template_500001 is not None)
        tpl = self._get_template_for_format(sheet_format)
        norm_gray = self._normalize_for_omr(aligned_img, use_red_channel=is_500001)
        answers_cfg = tpl["sections"]["answers"]
        h, w = norm_gray.shape
        r = max(6, int(w * (0.0070 if is_500001 else 0.0095)))
        
        # 1. Leer Tema del Examen (P, Q, R, S, T, U) si está presente
        detected_theme = "SIN_TEMA"
        if "theme_bubbles" in answers_cfg:
            theme_scores = []
            t_pct = 60 if is_500001 else 65
            t_thr = 0.12 if is_500001 else 0.10
            for tb in answers_cfg["theme_bubbles"]:
                px_x = int(round(tb["norm_x"] * w))
                px_y = int(round((1.0 - tb["norm_y"]) * h))
                fill_score = self._sample_circular_darkness(norm_gray, px_x, px_y, r, percentile=t_pct)
                theme_scores.append((tb["theme"], fill_score))
                
            theme_scores_sorted = sorted(theme_scores, key=lambda x: x[1], reverse=True)
            t1_name, t1_val = theme_scores_sorted[0]
            _, t2_val = theme_scores_sorted[1]
            if t1_val >= t_thr:
                if (t2_val >= t_thr and t2_val >= t1_val * 0.45) or (t1_val - t2_val) < 0.05:
                    detected_theme = "MULTIPLE_THEME"
                else:
                    detected_theme = t1_name
            else:
                detected_theme = "SIN_TEMA"
                
        # 2. Leer Preguntas (micro-centrado por anillos solo en formato estándar impreso en negro)
        bubbles = answers_cfg["bubbles"]
        if is_500001:
            sm_dx = np.zeros((4, 20), dtype=np.int32)
            sm_dy = np.zeros((4, 20), dtype=np.int32)
        else:
            sm_dx, sm_dy = self._estimate_answers_micro_shifts(aligned_img, bubbles)
        questions = {}
        
        for b in bubbles:
            q = b["question"]
            if q not in questions:
                questions[q] = []

            if is_500001:
                dx, dy = 0, 0
            else:
                dx = int(sm_dx[(q - 1) // 20, (q - 1) % 20]) if 1 <= q <= 80 else 0
                dy = int(sm_dy[(q - 1) // 20, (q - 1) % 20]) if 1 <= q <= 80 else 0
            px_x = int(np.clip(int(round(b["norm_x"] * w)) + dx, 0, w - 1))
            px_y = int(np.clip(int(round((1.0 - b["norm_y"]) * h)) + dy, 0, h - 1))
            fill_score = self._sample_circular_darkness(norm_gray, px_x, px_y, r, percentile=60)
            questions[q].append({
                "option": b["option"],
                "score": fill_score
            })
            
        results = {"_THEME_": detected_theme}
        ans_thr = 0.12 if is_500001 else 0.115
            
        for q, opts in sorted(questions.items()):
            opts_sorted = sorted(opts, key=lambda x: x["score"], reverse=True)
            top1 = opts_sorted[0]
            top2 = opts_sorted[1]
            t1_val = top1["score"]
            t2_val = top2["score"]
            
            if t1_val >= ans_thr:
                if (t2_val >= ans_thr and t2_val >= t1_val * 0.50) or (t1_val - t2_val) < 0.05:
                    results[f"Q{q:02d}"] = "MULTIPLE_MARK"
                else:
                    results[f"Q{q:02d}"] = top1["option"]
            else:
                results[f"Q{q:02d}"] = "BLANK"
                
        return results
                
    def generate_audit_overlay(self, aligned_img, student_answers, target_key, sheet_format="standard"):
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
        is_500001 = (sheet_format == "500001" and self.template_500001 is not None)
        tpl = self._get_template_for_format(sheet_format)
        answers_cfg = tpl["sections"]["answers"]
        r = int(w * (0.0072 if is_500001 else 0.010))
        if is_500001:
            sm_dx = np.zeros((4, 20), dtype=np.int32)
            sm_dy = np.zeros((4, 20), dtype=np.int32)
        else:
            sm_dx, sm_dy = self._estimate_answers_micro_shifts(overlay, answers_cfg["bubbles"])
        
        for b in answers_cfg["bubbles"]:
            q_num = b["question"]
            opt = b["option"]
            q_key = f"Q{q_num:02d}"
            
            if is_500001:
                dx, dy = 0, 0
            else:
                dx = int(sm_dx[(q_num - 1) // 20, (q_num - 1) % 20]) if 1 <= q_num <= 80 else 0
                dy = int(sm_dy[(q_num - 1) // 20, (q_num - 1) % 20]) if 1 <= q_num <= 80 else 0
            px_x = int(np.clip(int(round(b["norm_x"] * w)) + dx, 0, w - 1))
            px_y = int(np.clip(int(round((1.0 - b["norm_y"]) * h)) + dy, 0, h - 1))
            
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

    def read_identification_section(self, aligned_img, sheet_format="standard"):
        """
        Lee el DNI / código de estudiante desde la sección de identificación alineada
        usando intensidad continua normalizada (P65 en estándar, P60 canal Rojo en 500001).
        """
        is_500001 = (sheet_format == "500001" and self.template_500001 is not None)
        tpl = self._get_template_for_format(sheet_format)
        norm_gray = self._normalize_for_omr(aligned_img, use_red_channel=is_500001)
        id_cfg = tpl["sections"]["identification"]
        bubbles = id_cfg["bubbles"]
        
        digits = {i: [] for i in range(id_cfg["num_digits"])}
        h, w = norm_gray.shape
        r = max(6, int(w * (0.014 if is_500001 else 0.017)))
        pct = 60 if is_500001 else 65
        thr = 0.14 if is_500001 else 0.11
        
        for b in bubbles:
            col = b["digit_index"]
            px_x = int(round(b["norm_x"] * w))
            px_y = int(round((1.0 - b["norm_y"]) * h))
            fill_score = self._sample_circular_darkness(norm_gray, px_x, px_y, r, percentile=pct)
            
            digits[col].append({
                "value": b["value"],
                "score": fill_score
            })
            
        student_id = ""
        for col, values in sorted(digits.items()):
            values_sorted = sorted(values, key=lambda x: x["score"], reverse=True)
            t1_val = values_sorted[0]["score"]
            t2_val = values_sorted[1]["score"]
            
            # Burbuja vacía ~0.00-0.015; lápiz tenue >=thr; doble marca si t2>=thr y >=50% de t1
            is_double = (t2_val >= thr and t2_val >= t1_val * 0.50) or (t1_val - t2_val) < 0.05
            if t1_val >= thr and not is_double:
                student_id += str(values_sorted[0]["value"])
            else:
                student_id += "?" # Dígito dudoso, doble marca o vacío
                
        return student_id
