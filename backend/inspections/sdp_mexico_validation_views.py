"""Validacion de SDP contra el registro SAG Mexico."""

import logging
import re
import unicodedata
from datetime import datetime
from io import BytesIO

from django.http import HttpResponse
from django.urls import reverse
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status

from .models import PlanBatchArtifact
from .plan_usage import PlanUsageError, finish_usage, reserve_usage
from .sag_sdp_service import SagSdpMexicoService
from .sdp_excel_parser import parse_sdp_workbook


logger = logging.getLogger(__name__)


def _normalize_text(value):
    text = unicodedata.normalize('NFKD', str(value or ''))
    text = ''.join(char for char in text if not unicodedata.combining(char))
    return ' '.join(text.upper().split())


def _normalize_compact(value):
    return re.sub(r'[^A-Z0-9]', '', _normalize_text(value))


def _csg_sort_key(item):
    csg_str = str(item.get('csg', '')).strip()
    digits = re.findall(r'\d+', csg_str)
    number = int(digits[0]) if digits else float('inf')
    return (number, csg_str, str(item.get('sdp', '')), str(item.get('fecha', '')))


def _merge_excel_rows(rows):
    grouped = {}
    for row in rows:
        key = (row['sdp'], row.get('fecha', ''))
        grouped.setdefault(key, []).append(row)

    consolidated = []
    for _, group_rows in grouped.items():
        def unique_values(field):
            return list(dict.fromkeys(str(row[field]) for row in group_rows if row.get(field)))

        consolidated.append({
            'csg': ', '.join(unique_values('csg')),
            'provincia': ', '.join(unique_values('provincia')),
            'comuna': ', '.join(unique_values('comuna')),
            'variedad_agronomica': ', '.join(unique_values('variedad_agronomica')),
            'variedades_agronomicas': list(dict.fromkeys(
                str(row.get('variedad_agronomica', '') or '').strip() for row in group_rows
            )),
            'variedad_comercial': ', '.join(unique_values('variedad_rotulada')),
            'sdp': group_rows[0]['sdp'],
            'fecha': group_rows[0].get('fecha', '') or '-',
            'cajas': sum(int(row.get('cajas', 0) or 0) for row in group_rows),
            'registros_excel': len(group_rows),
        })
    return consolidated


def _compare_row(row, sag_result):
    data = sag_result.get('datos')
    if sag_result['status'] != 'FOUND' or not data:
        return {
            **row,
            'sag_status': sag_result['status'],
            'datos_sag': None,
            'categoria': '',
            'cumple': False,
            'diferencias': ['SDP no encontrado en SAG Mexico'] if sag_result['status'] == 'NOT_FOUND' else [
                f"Consulta SAG Mexico: {sag_result['status']}"
            ],
        }

    differences = []
    comuna_match = _normalize_text(row['comuna']) == _normalize_text(data['comuna'])
    if not comuna_match:
        differences.append(f"Comuna Excel '{row['comuna']}' vs SAG Mexico '{data['comuna']}'")

    sag_varieties = data.get('variedades') or [
        {'variedad': data.get('variedad', ''), 'categoria': data.get('categoria', '')}
    ]
    varieties_by_name = {}
    for item in sag_varieties:
        normalized = _normalize_compact(item['variedad'])
        if normalized:
            varieties_by_name.setdefault(normalized, []).append(item)
    excel_varieties = row.get('variedades_agronomicas', [row.get('variedad_agronomica', '')])
    unmatched = [
        value for value in excel_varieties
        if not _normalize_compact(value) or _normalize_compact(value) not in varieties_by_name
    ]
    variety_match = bool(excel_varieties) and not unmatched
    if not variety_match:
        differences.append(
            "Variedad no coincide: "
            + ', '.join(f"'{value}'" if value else '(sin variedad agronomica)' for value in unmatched)
            + f" vs SAG Mexico '{data['variedad']}'"
        )

    if not data['muestreo_lote']:
        differences.append('SAG Mexico no autoriza muestreo')

    categories = list(dict.fromkeys(
        item['categoria']
        for value in excel_varieties
        for item in varieties_by_name.get(_normalize_compact(value), [])
        if item.get('categoria')
    ))
    return {
        **row,
        'sag_status': 'FOUND',
        'datos_sag': {key: value for key, value in data.items() if key not in {'raw_row', 'raw_match'}},
        'categoria': ', '.join(categories),
        'comparacion': {
            'comuna': comuna_match,
            'variedad_agronomica': variety_match,
            'muestreo_lote': data['muestreo_lote'],
        },
        'cumple': data['muestreo_lote'] and comuna_match and variety_match,
        'diferencias': differences,
    }


def _build_summary_pdf(results, numero_lote):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        rightMargin=0.25 * inch,
        leftMargin=0.25 * inch,
        topMargin=0.25 * inch,
        bottomMargin=0.25 * inch,
    )
    styles = getSampleStyleSheet()
    body_style = styles['BodyText'].clone('SdpMexicoBody')
    body_style.fontSize = 7.5
    body_style.leading = 8.5
    header_style = styles['BodyText'].clone('SdpMexicoHeader')
    header_style.fontName = 'Helvetica-Bold'
    header_style.fontSize = 7
    header_style.leading = 8
    title_style = styles['Title'].clone('SdpMexicoTitle')
    title_style.fontSize = 12
    title_style.leading = 14

    generated_date = datetime.now().strftime('%d/%m/%Y')
    elements = [
        Paragraph('REPORTE RESUMIDO DE VALIDACION SDP - SAG MEXICO', title_style),
        Paragraph(
            f"Numero de lote: {numero_lote or 'No informado'} | Fecha de generacion: {generated_date}",
            body_style,
        ),
        Spacer(1, 0.10 * inch),
    ]

    headers = [
        'CSG', 'SDP', 'Provincia Excel', 'Comuna Excel',
        'Variedad Agronomica', 'Variedad Comercial', 'Variedad Registro',
        'Categoria', 'Fecha', 'Cajas',
    ]
    widths = [0.65, 0.55, 0.82, 0.95, 1.05, 1.05, 1.05, 0.62, 0.80, 0.50]
    table_width = document.width - 12
    table_data = [[Paragraph(header, header_style) for header in headers]]

    for result in results:
        sag = result.get('datos_sag') or {}
        sag_variety = sag.get('variedad', '')
        if result.get('comparacion', {}).get('variedad_agronomica') is False:
            sag_variety = f'{sag_variety}<br/>Variedad no coincide'
        row = [
            result['csg'],
            result['sdp'],
            result['provincia'],
            result['comuna'],
            result.get('variedad_agronomica', ''),
            result['variedad_comercial'],
            sag_variety,
            result.get('categoria', sag.get('categoria', '')),
            result.get('fecha', '') or '-',
            str(result.get('cajas', 0)),
        ]
        table_data.append(row)

    wrapped_data = [table_data[0]] + [
        [Paragraph(str(cell), body_style) for cell in row]
        for row in table_data[1:]
    ]
    total_cajas = sum(result['cajas'] for result in results)
    wrapped_data.append([
        Paragraph('TOTAL DE CAJAS', header_style),
        *([''] * (len(headers) - 2)),
        Paragraph(str(total_cajas), header_style),
    ])
    table = Table(
        wrapped_data,
        colWidths=[width / sum(widths) * table_width for width in widths],
        repeatRows=1,
    )
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e5e7eb')),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 7.5),
        ('LEADING', (0, 0), (-1, -1), 8.5),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 2),
        ('RIGHTPADDING', (0, 0), (-1, -1), 2),
        ('GRID', (0, 0), (-1, -1), 0.6, colors.black),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f3f4f6')]),
        ('SPAN', (0, -1), (-2, -1)),
        ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#e5e7eb')),
    ]))
    elements.append(table)
    document.build(elements)
    return buffer.getvalue()


@api_view(['POST'])
@parser_classes((MultiPartParser, FormParser))
@permission_classes([IsAuthenticated])
def validate_sdp_mexico_excel(request):
    uploaded_file = request.FILES.get('file')
    if not uploaded_file:
        return Response({'success': False, 'message': 'Debe seleccionar un archivo Excel'}, status=status.HTTP_400_BAD_REQUEST)
    if not uploaded_file.name.lower().endswith(('.xlsx', '.xlsm')):
        return Response({'success': False, 'message': 'El archivo debe ser .xlsx o .xlsm'}, status=status.HTTP_400_BAD_REQUEST)

    usage = None
    usage_completed = False
    try:
        parsed = parse_sdp_workbook(uploaded_file)
        if parsed['errors']:
            return Response({'success': False, 'message': 'El Excel no tiene las columnas requeridas', 'errors': parsed['errors']}, status=status.HTTP_400_BAD_REQUEST)

        try:
            usage = reserve_usage(request.user, 'sdp')
        except PlanUsageError as error:
            return Response({'success': False, 'message': str(error)}, status=status.HTTP_403_FORBIDDEN)

        service = SagSdpMexicoService()
        sag_cache = {sdp: service.query(sdp) for sdp in parsed['unique_sdps']}
        if not any(item['status'] in ('FOUND', 'NOT_FOUND') for item in sag_cache.values()):
            return Response({'success': False, 'message': 'No se pudo completar ninguna consulta SAG Mexico.'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        if not finish_usage(usage, True):
            return Response({'success': False, 'message': 'La reserva de uso fue cancelada. Contacta al administrador.'}, status=status.HTTP_409_CONFLICT)
        usage_completed = True

        consolidated_rows = _merge_excel_rows(parsed['rows'])
        results = [_compare_row(row, sag_cache[row['sdp']]) for row in consolidated_rows]
        results.sort(key=_csg_sort_key)

        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f'validacion_sdp_mexico_{timestamp}.pdf'
        pdf_data = _build_summary_pdf(results, parsed['metadata'].get('numero_lote', ''))
        artifact = PlanBatchArtifact.objects.create(
            user=request.user, usage=usage, filename=filename, data=pdf_data,
        )
        counts = {
            'total': len(results),
            'cumplen': sum(1 for result in results if result['cumple']),
            'no_cumplen': sum(1 for result in results if not result['cumple']),
            'consultas_unicas': len(parsed['unique_sdps']),
        }
        return Response({
            'success': True,
            'message': 'Validacion completada',
            'sheets': parsed['sheets'],
            'numero_lote': parsed['metadata'].get('numero_lote', ''),
            'fecha_generacion': datetime.now().strftime('%d/%m/%Y'),
            'include_box_date': True,
            'summary': counts,
            'results': results,
            'pdf_url': request.build_absolute_uri(reverse('plan-batch-pdf', args=[artifact.pk]),
            ),
            'pdf_size': len(pdf_data),
        })
    except Exception as error:
        logger.exception('[SDP-MEXICO] Error procesando Excel')
        return Response({'success': False, 'message': 'No se pudo procesar el Excel', 'errors': [str(error)]}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    finally:
        if usage and not usage_completed:
            finish_usage(usage, False)


@api_view(['POST'])
@parser_classes((JSONParser,))
@permission_classes([IsAuthenticated])
def generate_sdp_mexico_pdf(request):
    results = request.data.get('results')
    if not isinstance(results, list):
        return Response({'success': False, 'message': 'Resultados invalidos'}, status=status.HTTP_400_BAD_REQUEST)

    numero_lote = str(request.data.get('numero_lote', '') or '')
    pdf_data = _build_summary_pdf(results, numero_lote)
    response = HttpResponse(pdf_data, content_type='application/pdf')
    filename = f'validacion_sdp_mexico_{datetime.now().strftime("%Y%m%d_%H%M%S")}.pdf'
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response
