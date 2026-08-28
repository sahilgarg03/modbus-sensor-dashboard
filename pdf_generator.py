"""
Pure-Python PDF Report Generator
Generates executive-level industrial compliance & weekly telemetry reports in PDF 1.4 format
without requiring external binary dependencies or third-party packages (zero pip dependencies).
Compatible with all standard PDF viewers (Adobe Acrobat, Chrome, macOS Preview, Windows Edge).
"""

import io
import time
from typing import Dict, Any, List, Optional, Tuple


class PDFCanvas:
    """Lightweight 2D graphics & text canvas for generating compliant PDF 1.4 page streams."""
    def __init__(self, width: float = 595.28, height: float = 841.89): # A4 in points
        self.width = width
        self.height = height
        self.commands: List[str] = []

    def set_fill_color(self, r: float, g: float, b: float):
        self.commands.append(f"{r:.3f} {g:.3f} {b:.3f} rg")

    def set_stroke_color(self, r: float, g: float, b: float):
        self.commands.append(f"{r:.3f} {g:.3f} {b:.3f} RG")

    def set_line_width(self, w: float):
        self.commands.append(f"{w:.2f} w")

    def rect(self, x: float, y: float, w: float, h: float, fill: bool = True, stroke: bool = False):
        self.commands.append(f"{x:.2f} {y:.2f} {w:.2f} {h:.2f} re")
        if fill and stroke:
            self.commands.append("B")
        elif fill:
            self.commands.append("f")
        elif stroke:
            self.commands.append("S")
        else:
            self.commands.append("n")

    def round_rect(self, x: float, y: float, w: float, h: float, r: float = 4.0, fill: bool = True, stroke: bool = False):
        # Simplified rounded rectangle approximation
        self.rect(x, y, w, h, fill=fill, stroke=stroke)

    def line(self, x1: float, y1: float, x2: float, y2: float):
        self.commands.append(f"{x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S")

    def draw_text(self, text: str, x: float, y: float, font: str = "/F1", size: float = 10.0,
                  r: float = 0.1, g: float = 0.1, b: float = 0.1, align: str = "left"):
        # Sanitize text for PDF string syntax
        clean = (text.replace("\\", "\\\\")
                     .replace("(", "\\(")
                     .replace(")", "\\)")
                     .replace("°", " deg ")
                     .replace("•", "-")
                     .replace("⚠️", "[!]")
                     .replace("🚨", "[ALERT]")
                     .replace("🔴", "[OUT]")
                     .replace("🟢", "[OK]")
                     .replace("🟡", "[WARN]"))

        # ASCII fallback
        ascii_clean = "".join([c if ord(c) < 128 else " " for c in clean])

        # Estimate width (approx 0.52 * size per character for standard Helvetica)
        approx_w = len(ascii_clean) * (size * 0.52)
        tx = x
        if align == "right":
            tx = x - approx_w
        elif align == "center":
            tx = x - (approx_w / 2.0)

        self.commands.append(f"BT {font} {size:.1f} Tf {r:.3f} {g:.3f} {b:.3f} rg {tx:.2f} {y:.2f} Td ({ascii_clean}) Tj ET")

    def get_stream_bytes(self) -> bytes:
        content = "\n".join(self.commands)
        return content.encode("latin-1", errors="replace")


class PurePDFDocument:
    """PDF 1.4 Object Model Container."""
    def __init__(self):
        self.pages: List[PDFCanvas] = []

    def new_page(self) -> PDFCanvas:
        canvas = PDFCanvas(width=595.28, height=841.89) # A4
        self.pages.append(canvas)
        return canvas

    def _generate_complete_pdf(self) -> bytes:
        out = io.BytesIO()
        out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")

        objects: List[bytes] = []

        # 1. Catalog
        objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")

        # 2. Pages Root (placeholder, filled below)
        pages_root_idx = 1 # index in objects (0-based)
        objects.append(b"") # placeholder

        # 3. Fonts
        objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>") # F1 (3 0 R)
        objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>") # F2 (4 0 R)

        page_refs = []

        # For each canvas page, add stream and page dict
        for canvas in self.pages:
            s_bytes = canvas.get_stream_bytes()
            s_len = len(s_bytes)
            stream_content = f"<< /Length {s_len} >>\nstream\n".encode("ascii") + s_bytes + b"\nendstream"
            objects.append(stream_content)
            stream_obj_num = len(objects)

            page_dict = f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595.28 841.89] /Contents {stream_obj_num} 0 R /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>".encode("ascii")
            objects.append(page_dict)
            page_obj_num = len(objects)
            page_refs.append(f"{page_obj_num} 0 R")

        # Fill Pages Root
        kids_str = " ".join(page_refs)
        objects[pages_root_idx] = f"<< /Type /Pages /Kids [{kids_str}] /Count {len(self.pages)} >>".encode("ascii")

        # Write all objects and record offsets
        offsets = [0] # 0 obj offset
        for idx, obj_bytes in enumerate(objects, start=1):
            offsets.append(out.tell())
            out.write(f"{idx} 0 obj\n".encode("ascii"))
            out.write(obj_bytes)
            out.write(b"\nendobj\n")

        # Write xref table
        xref_offset = out.tell()
        out.write(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
        out.write(b"0000000000 65535 f \n")
        for off in offsets[1:]:
            out.write(f"{off:010d} 00000 n \n".encode("ascii"))

        # Write trailer
        out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii"))

        return out.getvalue()


def generate_weekly_pdf_report(report_data: Dict[str, Any], company_title: str = "ZENACA • AW5145W SMART MONITOR") -> bytes:
    """
    Builds a multi-page, formatted weekly PDF telemetry & compliance report.
    Highlights out-of-limit incidents with colored indicators and badges.
    """
    doc = PurePDFDocument()

    # --- PAGE 1: EXECUTIVE SUMMARY & DEVICE KPI OVERVIEW ---
    p1 = doc.new_page()

    # 1. Top Decorative Brand Banner
    p1.set_fill_color(0.06, 0.09, 0.16) # Dark navy (#0f172a)
    p1.rect(0, 770, 595.28, 72, fill=True, stroke=False)

    p1.set_fill_color(0.96, 0.62, 0.07) # Amber accent (#f59e0b)
    p1.rect(0, 766, 595.28, 4, fill=True, stroke=False)

    p1.draw_text(company_title, 40, 810, font="/F2", size=15, r=1.0, g=1.0, b=1.0)
    p1.draw_text("WEEKLY TELEMETRY & ENVIRONMENTAL COMPLIANCE", 40, 792, font="/F1", size=10, r=0.85, g=0.9, b=1.0)
    p1.draw_text(f"Generated: {report_data.get('generated_at', time.strftime('%Y-%m-%d %H:%M:%S'))}", 555, 810, font="/F1", size=8, r=0.7, g=0.8, b=0.9, align="right")
    p1.draw_text(f"Audit Window: {report_data.get('report_period', 'Past 7 Days')}", 555, 792, font="/F2", size=8, r=0.96, g=0.62, b=0.07, align="right")

    # 2. Executive KPI Cards
    card_y = 700
    card_w = 120
    card_h = 50
    spacing = 10
    start_x = 40

    # Total Devices Card
    p1.set_fill_color(0.95, 0.96, 0.98)
    p1.set_stroke_color(0.85, 0.88, 0.92)
    p1.set_line_width(1)
    p1.rect(start_x, card_y, card_w, card_h, fill=True, stroke=True)
    p1.draw_text("MONITORED SENSORS", start_x + 10, card_y + 34, font="/F1", size=7.5, r=0.4, g=0.45, b=0.5)
    p1.draw_text(f"{report_data.get('total_devices', 0)} Active", start_x + 10, card_y + 14, font="/F2", size=14, r=0.1, g=0.15, b=0.25)

    # Total Samples Card
    c2_x = start_x + card_w + spacing
    p1.rect(c2_x, card_y, card_w, card_h, fill=True, stroke=True)
    p1.draw_text("TOTAL DATA POINTS", c2_x + 10, card_y + 34, font="/F1", size=7.5, r=0.4, g=0.45, b=0.5)
    p1.draw_text(f"{report_data.get('total_samples', 0):,}", c2_x + 10, card_y + 14, font="/F2", size=14, r=0.05, g=0.45, b=0.75)

    # Compliance Rate Card
    c3_x = c2_x + card_w + spacing
    p1.rect(c3_x, card_y, card_w, card_h, fill=True, stroke=True)
    comp_pct = report_data.get("overall_compliance_pct", 100.0)
    p1.draw_text("COMPLIANCE RATE", c3_x + 10, card_y + 34, font="/F1", size=7.5, r=0.4, g=0.45, b=0.5)
    comp_color = (0.0, 0.6, 0.3) if comp_pct >= 98.0 else ((0.85, 0.5, 0.0) if comp_pct >= 90.0 else (0.85, 0.2, 0.2))
    p1.draw_text(f"{comp_pct:.1f}%", c3_x + 10, card_y + 14, font="/F2", size=14, r=comp_color[0], g=comp_color[1], b=comp_color[2])

    # Out of Limit Incidents Card
    c4_x = c3_x + card_w + spacing
    out_cnt = report_data.get("total_out_of_limit_incidents", 0)
    out_bg = (1.0, 0.94, 0.94) if out_cnt > 0 else (0.95, 0.98, 0.95)
    p1.set_fill_color(out_bg[0], out_bg[1], out_bg[2])
    p1.rect(c4_x, card_y, card_w, card_h, fill=True, stroke=True)
    p1.draw_text("OUT-OF-LIMIT BREACHES", c4_x + 10, card_y + 34, font="/F1", size=7.5, r=0.4, g=0.45, b=0.5)
    out_color = (0.85, 0.15, 0.15) if out_cnt > 0 else (0.0, 0.6, 0.3)
    p1.draw_text(f"{out_cnt} Events", c4_x + 10, card_y + 14, font="/F2", size=14, r=out_color[0], g=out_color[1], b=out_color[2])

    # 3. Section: Per-Device Summary Table
    table_y = card_y - 28
    p1.draw_text("SECTION 1: SENSOR DEVICE METRICS & EXCURSION COMPLIANCE", 40, table_y, font="/F2", size=10, r=0.1, g=0.15, b=0.25)

    # Table Header Row
    th_y = table_y - 18
    p1.set_fill_color(0.12, 0.18, 0.30)
    p1.rect(40, th_y, 515.28, 16, fill=True, stroke=False)

    p1.draw_text("Device Name", 46, th_y + 4, font="/F2", size=7.5, r=1, g=1, b=1)
    p1.draw_text("Location", 155, th_y + 4, font="/F2", size=7.5, r=1, g=1, b=1)
    p1.draw_text("IP Address", 240, th_y + 4, font="/F2", size=7.5, r=1, g=1, b=1)
    p1.draw_text("Temp (Min / Avg / Max)", 325, th_y + 4, font="/F2", size=7.5, r=1, g=1, b=1)
    p1.draw_text("Humidity (Avg)", 430, th_y + 4, font="/F2", size=7.5, r=1, g=1, b=1)
    p1.draw_text("Out-of-Limit", 495, th_y + 4, font="/F2", size=7.5, r=1, g=1, b=1)

    cur_row_y = th_y - 14
    for idx, d in enumerate(report_data.get("device_summaries", [])):
        bg_col = (0.97, 0.98, 0.99) if idx % 2 == 0 else (1.0, 1.0, 1.0)
        p1.set_fill_color(bg_col[0], bg_col[1], bg_col[2])
        p1.rect(40, cur_row_y, 515.28, 14, fill=True, stroke=False)

        dev_out = d.get("out_of_limit_count", 0)
        t_str = f"{d['temp_min']:.1f}° / {d['temp_avg']:.1f}° / {d['temp_max']:.1f}°" if d.get("temp_min") is not None else "--"
        h_str = f"{d['hum_avg']:.1f}% RH" if d.get("hum_avg") is not None else "--"

        p1.draw_text(d["name"][:20], 46, cur_row_y + 3, font="/F2" if dev_out > 0 else "/F1", size=7.5, r=0.1, g=0.1, b=0.1)
        p1.draw_text(d.get("location", "Main Area")[:15], 155, cur_row_y + 3, font="/F1", size=7, r=0.4, g=0.4, b=0.4)
        p1.draw_text(d.get("ip", "--"), 240, cur_row_y + 3, font="/F1", size=7, r=0.3, g=0.3, b=0.3)
        p1.draw_text(t_str, 325, cur_row_y + 3, font="/F1", size=7, r=0.2, g=0.2, b=0.2)
        p1.draw_text(h_str, 430, cur_row_y + 3, font="/F1", size=7, r=0.2, g=0.2, b=0.2)

        out_badge_col = (0.85, 0.1, 0.1) if dev_out > 0 else (0.0, 0.6, 0.2)
        p1.draw_text(f"{dev_out} events" if dev_out > 0 else "0 (Pass)", 495, cur_row_y + 3, font="/F2" if dev_out > 0 else "/F1", size=7, r=out_badge_col[0], g=out_badge_col[1], b=out_badge_col[2])

        cur_row_y -= 14
        if cur_row_y < 120:
            break

    # 4. Section: Highlighted Out-of-Limit Incidents
    sec2_y = cur_row_y - 20
    p1.draw_text("SECTION 2: HIGHLIGHTED OUT-OF-LIMIT INCIDENTS LOG", 40, sec2_y, font="/F2", size=10, r=0.85, g=0.15, b=0.15)

    out_records = report_data.get("out_of_limit_records", [])

    if not out_records:
        box_y = sec2_y - 35
        p1.set_fill_color(0.92, 0.98, 0.94)
        p1.set_stroke_color(0.2, 0.7, 0.3)
        p1.rect(40, box_y, 515.28, 25, fill=True, stroke=True)
        p1.draw_text("PERFECT COMPLIANCE: No out-of-limit temperature or humidity excursions were recorded in this period.", 55, box_y + 8, font="/F2", size=8, r=0.1, g=0.5, b=0.2)
    else:
        # Table of breaches
        h2_y = sec2_y - 18
        p1.set_fill_color(0.85, 0.15, 0.15) # Red header
        p1.rect(40, h2_y, 515.28, 16, fill=True, stroke=False)
        p1.draw_text("Timestamp", 46, h2_y + 4, font="/F2", size=7.5, r=1, g=1, b=1)
        p1.draw_text("Sensor Name", 150, h2_y + 4, font="/F2", size=7.5, r=1, g=1, b=1)
        p1.draw_text("Excursion Detail & Threshold Limits", 260, h2_y + 4, font="/F2", size=7.5, r=1, g=1, b=1)
        p1.draw_text("Status Flag", 480, h2_y + 4, font="/F2", size=7.5, r=1, g=1, b=1)

        row_y = h2_y - 14
        active_page = p1

        for r_idx, rec in enumerate(out_records[:60]): # Show up to 60 incidents
            if row_y < 60:
                # Add new page
                active_page = doc.new_page()
                # Page Header
                active_page.set_fill_color(0.06, 0.09, 0.16)
                active_page.rect(0, 800, 595.28, 42, fill=True, stroke=False)
                active_page.draw_text("OUT-OF-LIMIT INCIDENTS LOG (CONTINUED)", 40, 815, font="/F2", size=10, r=1, g=1, b=1)
                h_cont_y = 780
                active_page.set_fill_color(0.85, 0.15, 0.15)
                active_page.rect(40, h_cont_y, 515.28, 14, fill=True, stroke=False)
                active_page.draw_text("Timestamp", 46, h_cont_y + 3, font="/F2", size=7.5, r=1, g=1, b=1)
                active_page.draw_text("Sensor Name", 150, h_cont_y + 3, font="/F2", size=7.5, r=1, g=1, b=1)
                active_page.draw_text("Excursion Detail & Threshold Limits", 260, h_cont_y + 3, font="/F2", size=7.5, r=1, g=1, b=1)
                active_page.draw_text("Status Flag", 480, h_cont_y + 3, font="/F2", size=7.5, r=1, g=1, b=1)
                row_y = h_cont_y - 14

            # Highlighted Row (Light pink/red highlight)
            active_page.set_fill_color(1.0, 0.93, 0.93)
            active_page.rect(40, row_y, 515.28, 14, fill=True, stroke=False)

            active_page.draw_text(rec["timestamp"], 46, row_y + 3, font="/F1", size=7, r=0.2, g=0.2, b=0.2)
            active_page.draw_text(rec["device_name"][:18], 150, row_y + 3, font="/F2", size=7, r=0.1, g=0.1, b=0.1)
            active_page.draw_text(rec["details"][:45], 260, row_y + 3, font="/F1", size=7, r=0.8, g=0.1, b=0.1)
            active_page.draw_text("[!] OUT OF LIMIT", 480, row_y + 3, font="/F2", size=7, r=0.85, g=0.15, b=0.15)

            row_y -= 14

    # Footer on all pages
    for p_idx, page in enumerate(doc.pages, start=1):
        page.set_stroke_color(0.85, 0.88, 0.92)
        page.line(40, 35, 555.28, 35)
        page.draw_text("ZENACA • AW5145W Smart Monitor • Environmental Telemetry & Audit Service", 40, 24, font="/F1", size=7, r=0.5, g=0.5, b=0.5)
        page.draw_text(f"Page {p_idx} of {len(doc.pages)}", 555.28, 24, font="/F1", size=7, r=0.5, g=0.5, b=0.5, align="right")

    return doc._generate_complete_pdf()
