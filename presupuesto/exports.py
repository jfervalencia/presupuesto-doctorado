"""Exportación de reportes a PDF (vía plantilla HTML) y Excel."""

import io

from django.http import HttpResponse
from django.template.loader import render_to_string
from openpyxl import Workbook
from openpyxl.styles import Font
from xhtml2pdf import pisa


def render_pdf(template_name, context, filename):
    html = render_to_string(template_name, context)
    buffer = io.BytesIO()
    resultado = pisa.CreatePDF(src=html, dest=buffer, encoding='utf-8')
    if resultado.err:
        raise ValueError('No se pudo generar el PDF.')
    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


COLUMNAS_FLUJO = [
    ('periodo', 'Período', None),
    ('tipo_semestre', 'Tipo', None),
    ('total_ingreso', 'Total ingreso', '#,##0'),
    ('bolsa_semestre', 'Bolsa (60%)', '#,##0'),
    ('total_presupuesto', 'Presupuesto', '#,##0'),
    ('total_ejecutado', 'Ejecutado', '#,##0'),
    ('flujo_presupuestado', 'Flujo presupuestado', '#,##0'),
    ('flujo_real', 'Flujo real', '#,##0'),
]

COLUMNAS_CONSOLIDADO = [
    ('periodo', 'Período', None),
    ('num_estudiantes', 'Estudiantes', '0'),
    ('total_ingreso', 'Total ingreso', '#,##0'),
    ('bolsa_semestre', 'Bolsa (60%)', '#,##0'),
    ('total_presupuesto', 'Presupuesto', '#,##0'),
    ('total_ejecutado', 'Ejecutado', '#,##0'),
    ('flujo_presupuestado', 'Flujo presupuestado', '#,##0'),
    ('flujo_real', 'Flujo real', '#,##0'),
]


def _hoja_desde_filas(ws, columnas, filas):
    ws.append([titulo for _clave, titulo, _formato in columnas])
    for celda in ws[1]:
        celda.font = Font(bold=True)
    for fila in filas:
        ws.append([fila[clave] for clave, _titulo, _formato in columnas])
    for indice, (_clave, _titulo, formato) in enumerate(columnas, start=1):
        letra = ws.cell(row=1, column=indice).column_letter
        if formato:
            for celda in ws[letra][1:]:
                celda.number_format = formato
        ancho = max((len(str(ws.cell(row=r, column=indice).value or '')) for r in range(1, ws.max_row + 1)), default=10)
        ws.column_dimensions[letra].width = ancho + 2


def exportar_excel(nombre_hoja, columnas, filas, nombre_archivo):
    wb = Workbook()
    ws = wb.active
    ws.title = nombre_hoja
    _hoja_desde_filas(ws, columnas, filas)
    buffer = io.BytesIO()
    wb.save(buffer)
    response = HttpResponse(
        buffer.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="{nombre_archivo}"'
    return response
