import logging
import re
from calendar import monthrange
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.db import models, transaction
from django.utils import timezone
from playwright.sync_api import sync_playwright

from inspections.models import Establishment, EstablishmentPlan
from inspections.plan_usage import finish_usage, plan_summary
from .locations import resolve_location
from .models import StoneFruitQuery
from .rules import campaign_is_current
from .sources import MOSCA_PBI_URL, _normal, _query_descolgados_rows, _query_sra, _select_powerbi_tab


logger = logging.getLogger(__name__)

STONE_FRUIT_CHINA_URL = (
    'https://app.powerbi.com/view?r=eyJrIjoiYzE0NmY1OGItOTE5Mi00ZGE2LWE4YjctMGRmNTViODNjNTQ2IiwidCI6Ijc3ZWNkYTc1LTU4NjQtNDIyYS1hNTM1LTZlYTY3MTU0MDI5YyIsImMiOjR9'
)
LOBESIA_URL = (
    'https://app.powerbi.com/view?r=eyJrIjoiNzRhMTFjMmMtYzg5ZC00MmI2LThlZTMtZmM0NzhmZjA2MmU5IiwidCI6Ijc3ZWNkYTc1LTU4NjQtNDIyYS1hNTM1LTZlYTY3MTU0MDI5YyIsImMiOjR9'
)


def parse_stone_fruit_species(lines):
    species, varieties = [], {}
    for line in lines:
        parts = re.split(r'\s+-\s+', line, maxsplit=1)
        if len(parts) != 2:
            continue
        name = _normal(parts[0])
        category = next((item for item in ('CIRUELA', 'DURAZNO', 'NECTARIN') if item in name), None)
        if category is None:
            continue
        if category not in species:
            species.append(category)
            varieties[category] = []
        variety = parts[1].strip()
        if variety and variety not in varieties[category]:
            varieties[category].append(variety)
    return species, varieties


def _powerbi_rows(page, required, source):
    grid = page.locator('.tableEx [role="grid"]')
    headers = {
        _normal(header.inner_text()): int(header.get_attribute('aria-colindex'))
        for header in grid.locator('[role="columnheader"]').all()
    }
    if any(name not in headers for name in required):
        raise RuntimeError(f'No se reconocieron las columnas de {source}.')
    expected = int(grid.get_attribute('aria-rowcount')) - 1
    if expected >= 500:
        raise RuntimeError(f'La tabla de {source} puede estar truncada.')
    viewport = grid.locator('.mid-viewport')
    rows = {}
    while True:
        for row in viewport.locator('[role="row"]').all():
            index = int(row.get_attribute('aria-rowindex'))
            cells = {
                int(cell.get_attribute('aria-colindex')): cell.inner_text().strip()
                for cell in row.locator('[role="gridcell"][aria-colindex]').all()
            }
            if not all(headers[name] in cells for name in required):
                raise RuntimeError(f'La tabla de {source} contiene una fila incompleta.')
            rows[index] = [cells[headers[name]] for name in required]
        if len(rows) == expected:
            return list(rows.values())
        before = viewport.evaluate('(element) => element.scrollTop')
        viewport.evaluate('(element) => { element.scrollTop += element.clientHeight * 0.8; }')
        if viewport.evaluate('(element) => element.scrollTop') <= before:
            raise RuntimeError(f'No se pudieron leer todas las filas de {source}.')
        page.wait_for_timeout(300)


def _summarize_approved_rows(rows, code):
    species = {}
    for row_code, name, variety_text in rows:
        if row_code.strip() != code:
            continue
        name = name.strip()
        if not name:
            raise RuntimeError('La tabla contiene una especie aprobada sin nombre.')
        varieties = species.setdefault(name, [])
        for value in variety_text.split(';'):
            variety = ' '.join(value.split())
            if variety and variety not in varieties:
                varieties.append(variety)
    return {
        'status': 'approved' if species else 'not_found',
        'species': [{'name': name, 'varieties': varieties} for name, varieties in species.items()],
    }


def _query_powerbi_rows(context, code, url, required, source, tab=None, request_marker=None, ready_header=None):
    page = context.new_page()
    try:
        page.set_default_timeout(30000)
        page.goto(url, wait_until='domcontentloaded', timeout=60000)
        if tab:
            _select_powerbi_tab(page, tab)
        grid = page.locator('.tableEx [role="grid"]')
        grid.get_by_role('columnheader', name=ready_header or required[-2], exact=True).wait_for(timeout=60000)
        grid.locator('.mid-viewport [role="row"]').first.wait_for(timeout=60000)
        before = grid.evaluate('''element => JSON.stringify([
            element.getAttribute('aria-rowcount'),
            element.querySelector('.mid-viewport [role="row"]')?.innerText
        ])''')
        sandbox = next((frame for frame in page.frames if frame.name == 'visual-sandbox'), None)
        if sandbox is None:
            raise RuntimeError(f'No se encontró el buscador de {source}.')
        search = sandbox.get_by_role('textbox', name='Enter your search')
        search.fill(code)
        with page.expect_response(
            lambda response: (
                'querydata' in response.url.lower()
                and code in (response.request.post_data or '')
                and (not request_marker or request_marker in (response.request.post_data or ''))
            ),
            timeout=30000,
        ) as response_info:
            search.press('Enter')
        response = response_info.value
        if not response.ok:
            raise RuntimeError(f'{source} respondió con error HTTP.')
        payload = response.json()
        if not payload.get('results') or any('data' not in item.get('result', {}) for item in payload['results']):
            raise RuntimeError(f'{source} devolvió una respuesta inválida.')
        datasets = payload['results'][0]['result']['data'].get('dsr', {}).get('DS', [])
        groups = datasets[0].get('PH', []) if len(datasets) == 1 else []
        if len(groups) != 1 or not isinstance(groups[0].get('DM0'), list):
            raise RuntimeError(f'No se pudo confirmar la cantidad de resultados de {source}.')
        count = len(groups[0]['DM0'])
        if count >= 500:
            raise RuntimeError(f'La tabla de {source} puede estar truncada.')
        page.wait_for_function('''({previous, count}) => {
            const grid = document.querySelector('.tableEx [role="grid"]');
            return grid && Number(grid.getAttribute('aria-rowcount')) === count + 1 && JSON.stringify([
                grid.getAttribute('aria-rowcount'),
                grid.querySelector('.mid-viewport [role="row"]')?.innerText
            ]) !== previous;
        }''', arg={'previous': before, 'count': count}, timeout=30000)
        return _powerbi_rows(page, required, source)
    finally:
        page.close()


def query_china_approved(context, code):
    rows = _query_powerbi_rows(
        context, code, STONE_FRUIT_CHINA_URL,
        ('CSG', 'ESPECIE APROBADA', 'VARIEDAD/ES'), 'CSG Aprobados',
        tab='CSG Aprobados',
    )
    return _summarize_approved_rows(rows, code)


def _parse_visit_date(value):
    for date_format in ('%m/%d/%Y', '%m-%d-%Y'):
        try:
            return datetime.strptime(value.strip(), date_format).date()
        except ValueError:
            continue
    raise ValueError(f'Fecha de visita no reconocida: {value!r}')


def _one_month_later(value):
    year = value.year + (value.month == 12)
    month = value.month % 12 + 1
    return date(year, month, min(value.day, monthrange(year, month)[1]))


def _summarize_lobesia_rows(rows, code, today):
    latest = {}
    for row_code, species, varieties, visit_text, result in rows:
        name = _normal(species)
        if row_code.strip() != code or name not in ('CIRUELA', 'DURAZNO', 'NECTARIN'):
            continue
        visit = _parse_visit_date(visit_text)
        if name not in latest or visit > latest[name]['visit']:
            latest[name] = {'visit': visit, 'records': []}
        if visit == latest[name]['visit']:
            record = {'varieties': ' '.join(varieties.split()), 'result': ' '.join(result.split())}
            if record not in latest[name]['records']:
                latest[name]['records'].append(record)
    species_results = []
    for name, item in latest.items():
        visit = item['visit']
        expiry = _one_month_later(visit)
        valid_date = visit <= today <= expiry
        no_detection = all(_normal(record['result']) == 'SIN DETECCION' for record in item['records'])
        species_results.append({
            'name': name,
            'visit_date': visit.isoformat(),
            'expires_on': expiry.isoformat(),
            'date_status': 'future' if today < visit else 'valid' if valid_date else 'expired',
            'valid': valid_date and no_detection,
            'records': item['records'],
        })
    return {'status': 'ok' if species_results else 'not_found', 'species': species_results}


def query_lobesia(context, code):
    rows = _query_powerbi_rows(
        context, code, LOBESIA_URL,
        ('CODIGO CSG', 'ESPECIE', 'VARIEDAD(ES)', 'FECHA DE VISITA', 'RESULTADO'),
        'prospecciones de Lobesia', request_marker='FECHA DE VISITA',
    )
    return _summarize_lobesia_rows(rows, code, datetime.now(ZoneInfo('America/Santiago')).date())


def _summarize_fruit_fly_rows(rows, code):
    countries = []
    seen = set()
    for row_code, country, current_text in rows:
        if row_code.strip() != code:
            continue
        country = ' '.join(country.split())
        current = campaign_is_current(current_text)
        key = (_normal(country), current)
        if key not in seen:
            seen.add(key)
            countries.append({'country': country, 'current': current})
    if any(item['current'] is True for item in countries):
        status = 'current'
    elif any(item['current'] is None for item in countries):
        status = 'unknown'
    else:
        status = 'not_current'
    return {'status': status, 'countries': countries}


def query_fruit_fly(context, code):
    rows = _query_powerbi_rows(
        context, code, MOSCA_PBI_URL,
        ('CSG', 'PAIS', 'CAMPANA VIGENTE'), 'campañas de mosca de la fruta',
        tab='CSG', request_marker='VIGENTE', ready_header='CSG',
    )
    return _summarize_fruit_fly_rows(rows, code)


def query_stone_fruit_exclusions(page, code):
    rows = _query_descolgados_rows(page, code)
    if rows is None:
        logger.warning('No se pudo autenticar la consulta de Descolgados.')
        return {'status': 'unavailable', 'exclusions': []}
    exclusions = []
    seen = set()
    for row in rows:
        if str(row['csg']).strip() != code or not _normal(row['species']).startswith(('CIRUEL', 'DURAZN', 'NECTARIN')):
            continue
        item = {
            'species': row['species'],
            'variety': row['variety'],
            'target_country': row['country_to_remove'],
            'exclusion_type': row['exclusion_type'],
        }
        key = tuple(_normal(value) for value in item.values())
        if key not in seen:
            seen.add(key)
            exclusions.append(item)
    return {'status': 'found' if exclusions else 'not_found', 'exclusions': exclusions}


def query_sra(csgs):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=['--no-sandbox', '--disable-setuid-sandbox'])
        try:
            context = browser.new_context(locale='es-CL', viewport={'width': 1800, 'height': 1100})
            page = context.new_page()
            page.set_default_timeout(18000)
            descolgados_page = context.new_page()
            descolgados_page.set_default_timeout(18000)
            results = []
            for code in csgs:
                result = _query_sra(page, code, species_parser=parse_stone_fruit_species)
                result.update(resolve_location(result.get('address', '')))
                result['code'] = code
                try:
                    result['china_approved'] = query_china_approved(context, code)
                except Exception:
                    logger.exception('No se pudo consultar CSG Aprobados para %s', code)
                    result['china_approved'] = {'status': 'unavailable', 'species': []}
                try:
                    result['lobesia'] = query_lobesia(context, code)
                except Exception:
                    logger.exception('No se pudo consultar prospecciones de Lobesia para %s', code)
                    result['lobesia'] = {'status': 'unavailable', 'species': []}
                try:
                    result['fruit_fly'] = query_fruit_fly(context, code)
                except Exception:
                    logger.exception('No se pudo consultar campañas de mosca de la fruta para %s', code)
                    result['fruit_fly'] = {'status': 'unavailable', 'countries': []}
                try:
                    result['exclusions'] = query_stone_fruit_exclusions(descolgados_page, code)
                except Exception:
                    logger.exception('No se pudo consultar Descolgados para %s', code)
                    result['exclusions'] = {'status': 'unavailable', 'exclusions': []}
                results.append(result)
            return results
        finally:
            browser.close()


def claim_next_query():
    cutoff = timezone.now() - timedelta(hours=1)
    establishments = StoneFruitQuery.objects.filter(
        status__in=['QUEUED', 'PROCESSING'], plan_usage__isnull=False,
    ).filter(
        models.Q(status='QUEUED', created_at__lt=cutoff) |
        models.Q(status='PROCESSING', started_at__lt=cutoff)
    ).values_list('plan_usage__establishment_id', flat=True).distinct()
    for plan in EstablishmentPlan.objects.filter(establishment_id__in=establishments):
        plan_summary(plan)
    expired = StoneFruitQuery.objects.filter(plan_usage__isnull=True).filter(
        models.Q(status='QUEUED', created_at__lt=cutoff) |
        models.Q(status='PROCESSING', started_at__lt=cutoff)
    )
    # Un UPDATE sin filas igual bloquea SQLite, y el worker pasa por aquí cada 2 segundos.
    if expired.exists():
        expired.update(status='FAILED', error_message='La consulta excedió el tiempo de espera.', completed_at=timezone.now())
    with transaction.atomic():
        query = StoneFruitQuery.objects.select_for_update(skip_locked=True).filter(status='QUEUED').order_by('created_at', 'pk').first()
        if query is None:
            return None
        query.status = 'PROCESSING'
        query.started_at = timezone.now()
        query.save(update_fields=['status', 'started_at'])
        return query.pk


def process_query(query_id):
    query = StoneFruitQuery.objects.get(pk=query_id)
    try:
        results = query_sra(query.csgs)
        with transaction.atomic():
            if query.plan_usage_id:
                Establishment.objects.select_for_update().get(pk=query.plan_usage.establishment_id)
            query = StoneFruitQuery.objects.select_for_update().get(pk=query.pk)
            if query.status != 'PROCESSING':
                return query
            if not finish_usage(query.plan_usage, True):
                raise RuntimeError('La reserva de uso fue cancelada.')
            query.results = results
            query.status = 'COMPLETED'
            query.completed_at = timezone.now()
            query.save(update_fields=['results', 'status', 'completed_at'])
    except Exception:
        logger.exception('Falló la consulta SRA de carozo %s', query.pk)
        with transaction.atomic():
            if query.plan_usage_id:
                Establishment.objects.select_for_update().get(pk=query.plan_usage.establishment_id)
            query = StoneFruitQuery.objects.select_for_update().get(pk=query.pk)
            if query.status == 'PROCESSING':
                finish_usage(query.plan_usage, False)
                query.status = 'FAILED'
                query.error_message = 'No fue posible consultar SRA. Inténtalo nuevamente.'
                query.completed_at = timezone.now()
                query.save(update_fields=['status', 'error_message', 'completed_at'])
    return query
