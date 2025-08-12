from docx import Document
from docx.shared import Pt, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.enum.section import WD_ORIENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
try:
    import weasyprint
    from weasyprint import HTML, CSS
    WEASYPRINT_AVAILABLE = True
except (ImportError, OSError):
    weasyprint = None
    HTML = CSS = None
    WEASYPRINT_AVAILABLE = False
from pathlib import Path
from typing import List, Dict, Any, Optional
from datetime import datetime
import pandas as pd
import logging
import base64

logger = logging.getLogger(__name__)

class ReportGenerator:
    def __init__(self, font_path: Optional[str] = None):
        self.font_path = font_path
    
    def format_date(self, date_value: Any) -> str:
        if pd.isna(date_value) or not date_value:
            return "N/A"
        try:
            if isinstance(date_value, str):
                date_obj = pd.to_datetime(date_value)
            else:
                date_obj = date_value
            return date_obj.strftime("%m/%d/%Y")
        except:
            return str(date_value)
    
    def format_charges(self, charges: List[Dict[str, str]]) -> List[str]:
        formatted = []
        for charge in charges:
            count = charge.get('count', 1)
            statute = charge.get('statute_number', '')
            desc = charge.get('description', '')
            
            if statute and desc:
                formatted.append(f"Count {count} — {statute}: {desc}")
            elif statute:
                formatted.append(f"Count {count} — {statute}")
            elif desc:
                formatted.append(f"Count {count} — {desc}")
        
        return formatted if formatted else ["No charges listed"]
    
    def add_toc_field(self, paragraph):
        run = paragraph.add_run()
        fldChar = OxmlElement('w:fldChar')
        fldChar.set(qn('w:fldCharType'), 'begin')
        
        instrText = OxmlElement('w:instrText')
        instrText.set(qn('xml:space'), 'preserve')
        instrText.text = 'TOC \\o "1-2" \\h \\z \\u'
        
        fldChar2 = OxmlElement('w:fldChar')
        fldChar2.set(qn('w:fldCharType'), 'end')
        
        run._element.append(fldChar)
        run._element.append(instrText)
        run._element.append(fldChar2)
    
    def generate_docx(self, cases: List[Dict[str, Any]], orientation: str = "landscape") -> bytes:
        doc = Document()
        
        section = doc.sections[0]
        if orientation.lower() == "landscape":
            section.orientation = WD_ORIENT.LANDSCAPE
            section.page_width, section.page_height = section.page_height, section.page_width
        
        section.top_margin = Inches(0.5)
        section.bottom_margin = Inches(0.5)
        section.left_margin = Inches(0.5)
        section.right_margin = Inches(0.5)
        
        styles = doc.styles
        for style_name in ['Normal', 'Heading 1', 'Heading 2']:
            if style_name in styles:
                style = styles[style_name]
                style.font.name = 'Times New Roman'
                style.font.size = Pt(10)
        
        toc_heading = doc.add_heading('Table of Contents', 0)
        toc_heading.style.font.name = 'Times New Roman'
        toc_heading.style.font.size = Pt(10)
        
        toc_para = doc.add_paragraph()
        self.add_toc_field(toc_para)
        
        doc.add_page_break()
        
        for case in cases:
            case_heading = doc.add_heading(f"Case: {case['case_number']}", 1)
            case_heading.style.font.name = 'Times New Roman'
            case_heading.style.font.size = Pt(10)
            
            for hearing in case['hearings']:
                hearing_date = self.format_date(hearing['court_date'])
                hearing_heading = doc.add_heading(f"Hearing: {hearing_date} - {hearing.get('court_event_type', 'Unknown')}", 2)
                hearing_heading.style.font.name = 'Times New Roman'
                hearing_heading.style.font.size = Pt(10)
                
                table = doc.add_table(rows=11, cols=2)
                table.style = 'Table Grid'
                
                for row in table.rows:
                    for cell in row.cells:
                        for paragraph in cell.paragraphs:
                            paragraph.style.font.name = 'Times New Roman'
                            paragraph.style.font.size = Pt(10)
                
                rows_data = [
                    ("1. Hearing Date:", hearing_date),
                    ("2. Case Number:", case['case_number']),
                    ("3. Client Name:", case.get('defendant_name', 'N/A')),
                    ("4. Assistant State Attorney:", hearing.get('state_attorney', 'N/A')),
                    ("5. Defense Counsel:", f"PD: {hearing.get('public_defender', 'N/A')}\nPrivate: {hearing.get('defense_attorney', 'N/A')}"),
                    ("6. Charges:", "\n".join(self.format_charges(hearing.get('charges', [])))),
                    ("7. Offense Date:", self.format_date(hearing.get('offense_date'))),
                    ("8. Speedy Trial:", self._format_speedy_info(case, hearing)),
                    ("9. Jail Cell:", hearing.get('jail_cell', 'N/A') if hearing.get('jail_cell') else 'N/A'),
                    ("10. Offender Number:", hearing.get('offender_number', 'N/A') if hearing.get('offender_number') else 'N/A'),
                    ("11. Notes:", "\n\n\n\n\n\n")
                ]
                
                for i, (label, value) in enumerate(rows_data):
                    row = table.rows[i]
                    row.cells[0].text = label
                    row.cells[0].width = Inches(2)
                    row.cells[1].text = str(value)
                    
                    for cell in row.cells:
                        for paragraph in cell.paragraphs:
                            for run in paragraph.runs:
                                run.font.name = 'Times New Roman'
                                run.font.size = Pt(10)
                
                for row in table.rows:
                    for cell in row.cells:
                        cell._element.get_or_add_tcPr().append(OxmlElement('w:tcW'))
                        for paragraph in cell.paragraphs:
                            paragraph.paragraph_format.keep_together = True
                            paragraph.paragraph_format.keep_with_next = True
                
                doc.add_paragraph()
        
        from io import BytesIO
        buffer = BytesIO()
        doc.save(buffer)
        buffer.seek(0)
        return buffer.read()
    
    def _format_speedy_info(self, case: Dict[str, Any], hearing: Dict[str, Any]) -> str:
        speedy_date = self.format_date(case.get('speedy_trial_date'))
        waived = "Yes" if case.get('speedy_waived') else "No"
        waiver_date = self.format_date(case.get('speedy_waiver_date')) if case.get('speedy_waived') else "N/A"
        
        return f"Speedy trial date: {speedy_date}\nWaived: {waived}\nWaived on: {waiver_date}"
    
    def generate_pdf(self, cases: List[Dict[str, Any]], orientation: str = "landscape") -> bytes:
        if not WEASYPRINT_AVAILABLE:
            raise ImportError(
                "PDF generation requires WeasyPrint and system dependencies. "
                "Please install GTK+ libraries or use DOCX format instead. "
                "See: https://doc.courtbouillon.org/weasyprint/stable/first_steps.html#installation"
            )
        
        html_content = self._generate_html(cases, orientation)
        css_content = self._generate_css(orientation)
        
        font_config = None
        if self.font_path and Path(self.font_path).exists():
            font_config = weasyprint.text.FontConfiguration()
        
        html = HTML(string=html_content)
        css = CSS(string=css_content)
        
        pdf_bytes = html.write_pdf(
            stylesheets=[css],
            font_config=font_config
        )
        
        return pdf_bytes
    
    def _generate_html(self, cases: List[Dict[str, Any]], orientation: str) -> str:
        html = """<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <title>Case Report</title>
</head>
<body>
    <div class="toc-page">
        <h1>Table of Contents</h1>
        <ul class="toc">"""
        
        for case in cases:
            html += f'<li class="toc-case"><a href="#case-{case["case_number"]}">{case["case_number"]}</a><ul>'
            for i, hearing in enumerate(case['hearings']):
                hearing_date = self.format_date(hearing['court_date'])
                html += f'<li class="toc-hearing"><a href="#hearing-{case["case_number"]}-{i}">{hearing_date} - {hearing.get("court_event_type", "Unknown")}</a></li>'
            html += '</ul></li>'
        
        html += """</ul>
    </div>"""
        
        for case in cases:
            html += f'<div class="case-section" id="case-{case["case_number"]}">'
            html += f'<h1 class="case-heading">Case: {case["case_number"]}</h1>'
            
            for i, hearing in enumerate(case['hearings']):
                hearing_date = self.format_date(hearing['court_date'])
                html += f'''
<div class="hearing-tile" id="hearing-{case["case_number"]}-{i}">
    <h2 class="hearing-heading">Hearing: {hearing_date} - {hearing.get('court_event_type', 'Unknown')}</h2>
    <table class="hearing-table">
        <tr><td class="label">1. Hearing Date:</td><td>{hearing_date}</td></tr>
        <tr><td class="label">2. Case Number:</td><td>{case['case_number']}</td></tr>
        <tr><td class="label">3. Client Name:</td><td>{case.get('defendant_name', 'N/A')}</td></tr>
        <tr><td class="label">4. Assistant State Attorney:</td><td>{hearing.get('state_attorney', 'N/A')}</td></tr>
        <tr><td class="label">5. Defense Counsel:</td><td>PD: {hearing.get('public_defender', 'N/A')}<br>Private: {hearing.get('defense_attorney', 'N/A')}</td></tr>
        <tr><td class="label">6. Charges:</td><td>{'<br>'.join(self.format_charges(hearing.get('charges', [])))}</td></tr>
        <tr><td class="label">7. Offense Date:</td><td>{self.format_date(hearing.get('offense_date'))}</td></tr>
        <tr><td class="label">8. Speedy Trial:</td><td>{self._format_speedy_info_html(case, hearing)}</td></tr>
        <tr><td class="label">9. Jail Cell:</td><td>{hearing.get('jail_cell', 'N/A') if hearing.get('jail_cell') else 'N/A'}</td></tr>
        <tr><td class="label">10. Offender Number:</td><td>{hearing.get('offender_number', 'N/A') if hearing.get('offender_number') else 'N/A'}</td></tr>
        <tr><td class="label">11. Notes:</td><td class="notes-area"><div class="notes-content">&nbsp;<br>&nbsp;<br>&nbsp;<br>&nbsp;<br>&nbsp;<br>&nbsp;</div></td></tr>
    </table>
</div>'''
            
            html += '</div>'
        
        html += """
</body>
</html>"""
        
        return html
    
    def _format_speedy_info_html(self, case: Dict[str, Any], hearing: Dict[str, Any]) -> str:
        speedy_date = self.format_date(case.get('speedy_trial_date'))
        waived = "Yes" if case.get('speedy_waived') else "No"
        waiver_date = self.format_date(case.get('speedy_waiver_date')) if case.get('speedy_waived') else "N/A"
        
        return f"Speedy trial date: {speedy_date}<br>Waived: {waived}<br>Waived on: {waiver_date}"
    
    def _generate_css(self, orientation: str) -> str:
        page_size = "size: A4 landscape;" if orientation.lower() == "landscape" else "size: A4 portrait;"
        
        css = f"""
@page {{
    {page_size}
    margin: 0.5in;
}}

@font-face {{
    font-family: 'Times New Roman';
    src: local('Times New Roman');
}}

body {{
    font-family: 'Times New Roman', 'Liberation Serif', serif;
    font-size: 10pt;
    line-height: 1.2;
}}

.toc-page {{
    page-break-after: always;
}}

h1 {{
    font-size: 10pt;
    font-weight: bold;
    margin: 10pt 0;
}}

h2 {{
    font-size: 10pt;
    font-weight: bold;
    margin: 8pt 0;
}}

.toc {{
    list-style: none;
    padding-left: 0;
}}

.toc-case {{
    margin: 5pt 0;
}}

.toc-hearing {{
    margin-left: 20pt;
    font-size: 10pt;
}}

.case-section {{
    page-break-before: auto;
}}

.hearing-tile {{
    border: 1px solid black;
    padding: 10pt;
    margin: 10pt 0;
    page-break-inside: avoid;
    break-inside: avoid;
}}

.hearing-table {{
    width: 100%;
    border-collapse: collapse;
}}

.hearing-table td {{
    padding: 3pt;
    vertical-align: top;
    font-size: 10pt;
}}

.label {{
    width: 25%;
    font-weight: bold;
}}

.notes-area {{
    border: 1px solid #666;
    min-height: 60pt;
}}

.notes-content {{
    padding: 5pt;
    min-height: 50pt;
}}

a {{
    color: black;
    text-decoration: none;
}}
"""
        return css