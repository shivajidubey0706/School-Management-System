"""Printable report cards, receipts and dashboard exports."""
import io
from xml.sax.saxutils import escape

from django.http import HttpResponse
from django.utils import timezone
from django.utils.text import slugify
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from office.demo import is_demo_school
from publicsite.models import SchoolProfile
from .models import letter_grade

NAVY, GOLD, LINE, INK = (colors.HexColor(c) for c in ('#10244d', '#b98a2c', '#cfd6e4', '#1d2740'))
BODY = ParagraphStyle('body', fontName='Helvetica', fontSize=9.5, leading=13, textColor=INK)
SMALL = ParagraphStyle('small', parent=BODY, fontSize=8, leading=10.5)
HEAD = ParagraphStyle('head', parent=BODY, fontName='Times-Bold', fontSize=19, leading=23, textColor=NAVY)
TITLE = ParagraphStyle('title', parent=BODY, fontName='Helvetica-Bold', fontSize=12, leading=16, textColor=NAVY, spaceBefore=8)
WHITE = ParagraphStyle('white', parent=SMALL, fontName='Helvetica-Bold', textColor=colors.white)
DEMO = ParagraphStyle('demo', parent=BODY, fontName='Helvetica-Bold', textColor=colors.HexColor('#9b1c1c'))


def text(value, style=BODY):
    # The built-in PDF fonts cover Latin text only, so other characters print as "?".
    clean = str(value).replace('₹', 'Rs. ').encode('cp1252', 'replace').decode('cp1252')
    return Paragraph(escape(clean).replace('\n', '<br/>'), style)


def table(rows, widths, zebra=True):
    data = [[text(c, WHITE) for c in rows[0]]] + [[text(c, SMALL) for c in row] for row in rows[1:]]
    style = [('BACKGROUND', (0, 0), (-1, 0), NAVY), ('LINEBELOW', (0, 1), (-1, -1), .5, LINE),
             ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 4)]
    if zebra:
        style.append(('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f5f7fb')]))
    return Table(data, colWidths=widths, style=TableStyle(style), repeatRows=1)


def respond(story, filename, title, pagesize=A4):
    school = SchoolProfile.load()

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont('Helvetica', 7.5)
        canvas.setFillColor(colors.HexColor('#5b6680'))
        canvas.drawString(16 * mm, 9 * mm, f'{school.full_name} · generated {timezone.localtime():%d %b %Y, %H:%M}')
        canvas.drawRightString(pagesize[0] - 16 * mm, 9 * mm, f'Page {doc.page}')
        canvas.restoreState()
    buffer = io.BytesIO()
    SimpleDocTemplate(buffer, pagesize=pagesize, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=15 * mm,
                      bottomMargin=17 * mm, title=title, author=school.school_name).build(story, onFirstPage=footer, onLaterPages=footer)
    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    response['Cache-Control'] = 'private, no-store'
    return response


def letterhead(title):
    rule = Table([['']], colWidths=[178 * mm], rowHeights=[2], style=TableStyle([('BACKGROUND', (0, 0), (-1, -1), GOLD)]))
    school = SchoolProfile.load()
    return [text(school.school_name, HEAD), text(school.town), Spacer(1, 6), rule, text(title, TITLE), Spacer(1, 6)]


def details(rows):
    cells = [[text(label, SMALL), text(value)] for label, value in rows]
    return Table(cells, colWidths=[42 * mm, 136 * mm], style=TableStyle([('LINEBELOW', (0, 0), (-1, -1), .5, LINE),
                 ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 4)]))


def report_card(student, assessment, results, attendance_percent):
    rows = [['Subject', 'Marks', 'Out of', 'Percent', 'Grade', 'Remarks']]
    marks = total = 0
    for row in results:
        rows.append([row.subject, row.marks, row.out_of, f'{row.percent}%', row.grade, row.remarks])
        marks += row.marks
        total += row.out_of
    percent = round(float(marks) / float(total) * 100, 1) if total else 0
    story = letterhead(f'Report card: {assessment}')
    if student.is_demo:
        story.append(text('DEMO RECORD. Fictional student and marks.', DEMO))
    story += [details([('Student', student), ('Section', student.classroom), ('Admission number', student.admission_number),
                       ('Roll number', student.roll_number or '-'),
                       ('Attendance', f'{attendance_percent}%' if attendance_percent is not None else 'Not recorded')]),
              Spacer(1, 12), table(rows, [m * mm for m in (48, 22, 22, 24, 18, 44)]), Spacer(1, 10),
              text(f'Total: {marks} of {total}     Overall: {percent}%     Grade: {letter_grade(percent)}', TITLE), Spacer(1, 40),
              Table([['Class teacher', 'Parent or guardian', 'Principal']], colWidths=[59 * mm] * 3,
                    style=TableStyle([('FONTSIZE', (0, 0), (-1, -1), 8.5), ('LINEABOVE', (0, 0), (-1, -1), .5, INK), ('TEXTCOLOR', (0, 0), (-1, -1), INK)]))]
    return respond(story, f'report-card-{student.pk}.pdf', f'Report card {assessment}')


def receipt(payment):
    fee = payment.fee
    story = letterhead('Fee receipt')
    if payment.is_demo:
        story.append(text('DEMO RECEIPT. Fictional student. No money was received. This is not proof of payment.', DEMO))
    story += [details([('Receipt number', payment.reference), ('Date', f'{payment.received:%d %B %Y}'), ('Student', fee.student),
                       ('Admission number', fee.student.admission_number), ('Section', fee.student.classroom), ('Fee', fee.description),
                       ('Fee amount', f'Rs. {fee.amount}'), ('Amount received', f'Rs. {payment.amount}'),
                       ('Payment mode', payment.get_mode_display()), ('Transaction number', payment.transaction_id or '-'),
                       ('Balance on this fee', f'Rs. {fee.balance}')]), Spacer(1, 18),
              text('This is a computer-generated receipt. Contact the school office about any difference.', SMALL)]
    return respond(story, f'receipt-{payment.pk}.pdf', f'Receipt {payment.reference}')


def list_report(title, headers, rows):
    width = (landscape(A4)[0] - 32 * mm) / max(len(headers), 1)
    label = [text('DEMO DATA. Every person and record is fictional.', DEMO)] if is_demo_school() else []
    return respond([text(title, HEAD), text(f'{len(rows)} records'), *label, Spacer(1, 8), table([headers] + rows, [width] * len(headers))],
                   f'{slugify(title)}.pdf', title, landscape(A4))
