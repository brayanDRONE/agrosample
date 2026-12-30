from datetime import date, timedelta
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from inspections.models import Establishment, UserProfile
from inspections.plan_usage import assign_plan
from .models import StoneFruitQuery
from .quota import get_account_quota
from .sources import _query_descolgados, _query_descolgados_rows
from .stone_fruit import (
    _summarize_approved_rows, _summarize_fruit_fly_rows, _summarize_lobesia_rows,
    claim_next_query, parse_stone_fruit_species, query_stone_fruit_exclusions,
    process_query, query_sra,
)


class StoneFruitTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='stone-fruit', password='test-password')
        establishment = Establishment.objects.create(planta_fruticola='Test', license_key='stone-fruit')
        UserProfile.objects.create(user=self.user, establishment=establishment)
        assign_plan(establishment, 'FREE')
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_species_and_varieties_ignore_cherry_and_duplicates(self):
        self.assertEqual(
            parse_stone_fruit_species([
                'CIRUELA - ANGELENO', 'CIRUELA - ANGELENO', 'DURAZNO - O HENRY',
                'NECTARÍN - NECTARED', 'CEREZA - LAPINS',
            ]),
            (['CIRUELA', 'DURAZNO', 'NECTARIN'],
             {'CIRUELA': ['ANGELENO'], 'DURAZNO': ['O HENRY'], 'NECTARIN': ['NECTARED']}),
        )

    def test_china_species_keep_their_varieties_and_match_exact_csg(self):
        rows = [
            ['89916', 'NECTARIN', 'ANDESNECDOS; ANDESNECCINCO; PRO 733'],
            ['89916', 'NECTARIN', 'PRO 712; ANDESNECDOS'],
            ['89916', 'CIRUELA', 'ANGELENO'],
            ['189916', 'DURAZNO', 'OTHER'],
        ]
        self.assertEqual(_summarize_approved_rows(rows, '89916'), {
            'status': 'approved',
            'species': [
                {'name': 'NECTARIN', 'varieties': ['ANDESNECDOS', 'ANDESNECCINCO', 'PRO 733', 'PRO 712']},
                {'name': 'CIRUELA', 'varieties': ['ANGELENO']},
            ],
        })
        self.assertEqual(_summarize_approved_rows(rows, '99999'), {'status': 'not_found', 'species': []})

    def test_china_unavailable_does_not_hide_sra_or_mean_not_approved(self):
        browser = MagicMock()
        playwright = MagicMock()
        playwright.chromium.launch.return_value = browser
        sra = {'found': False, 'active': None, 'address': '', 'species': [], 'varieties': []}
        with patch('cherry_china_validation.stone_fruit.sync_playwright') as start, \
             patch('cherry_china_validation.stone_fruit._query_sra', return_value=sra), \
             patch('cherry_china_validation.stone_fruit.query_china_approved', side_effect=RuntimeError('offline')), \
             patch('cherry_china_validation.stone_fruit.query_lobesia', return_value={'status': 'not_found', 'species': []}), \
             patch('cherry_china_validation.stone_fruit.query_fruit_fly', return_value={'status': 'not_current', 'countries': []}), \
             patch('cherry_china_validation.stone_fruit.query_stone_fruit_exclusions', return_value={'status': 'not_found', 'exclusions': []}):
            start.return_value.__enter__.return_value = playwright
            with self.assertLogs('cherry_china_validation.stone_fruit', level='ERROR'):
                result = query_sra(['89916'])[0]
        self.assertFalse(result['found'])
        self.assertEqual(result['china_approved'], {'status': 'unavailable', 'species': []})
        browser.close.assert_called_once()

    def test_lobesia_latest_visit_per_species_and_inclusive_expiry(self):
        rows = [
            ['89916', 'NECTARIN', 'ANTIGUA', '11/19/2026', 'SIN DETECCIÓN'],
            ['89916', 'NECTARIN', 'VARIEDAD A - VARIEDAD B', '12/16/2026', 'SIN DETECCIÓN'],
            ['89916', 'CIRUELA', 'C', '12/17/2026', 'CON DETECCIÓN'],
            ['89916', 'CEREZA', 'LAPINS', '12/18/2026', 'SIN DETECCIÓN'],
            ['189916', 'DURAZNO', 'D', '12/18/2026', 'SIN DETECCIÓN'],
        ]
        result = _summarize_lobesia_rows(rows, '89916', date(2027, 1, 16))
        self.assertEqual(result['status'], 'ok')
        nectarin, ciruela = result['species']
        self.assertEqual(nectarin['visit_date'], '2026-12-16')
        self.assertEqual(nectarin['expires_on'], '2027-01-16')
        self.assertTrue(nectarin['valid'])
        self.assertEqual(nectarin['records'], [{'varieties': 'VARIEDAD A - VARIEDAD B', 'result': 'SIN DETECCIÓN'}])
        self.assertFalse(ciruela['valid'])
        self.assertEqual(ciruela['records'][0]['result'], 'CON DETECCIÓN')
        expired = _summarize_lobesia_rows(rows, '89916', date(2027, 1, 17))['species'][0]
        self.assertEqual(expired['date_status'], 'expired')
        self.assertFalse(expired['valid'])

    def test_lobesia_month_end_future_and_same_day_detection(self):
        rows = [
            ['123', 'DURAZNO', 'A', '01/31/2027', 'SIN DETECCIÓN'],
            ['123', 'DURAZNO', 'B', '01/31/2027', 'DETECCIÓN'],
        ]
        future = _summarize_lobesia_rows(rows, '123', date(2027, 1, 30))['species'][0]
        self.assertEqual(future['date_status'], 'future')
        self.assertEqual(future['expires_on'], '2027-02-28')
        current = _summarize_lobesia_rows(rows, '123', date(2027, 2, 28))['species'][0]
        self.assertEqual(current['date_status'], 'valid')
        self.assertFalse(current['valid'])
        self.assertEqual(len(current['records']), 2)

    def test_lobesia_empty_or_invalid_date(self):
        self.assertEqual(_summarize_lobesia_rows([], '123', date(2026, 12, 30)), {'status': 'not_found', 'species': []})
        with self.assertRaises(ValueError):
            _summarize_lobesia_rows([['123', 'CIRUELA', 'A', 'sin fecha', 'SIN DETECCIÓN']], '123', date(2026, 12, 30))

    def test_lobesia_unavailable_does_not_hide_other_sources(self):
        browser = MagicMock()
        playwright = MagicMock()
        playwright.chromium.launch.return_value = browser
        sra = {'found': False, 'active': None, 'address': '', 'species': [], 'varieties': []}
        china = {'status': 'not_found', 'species': []}
        with patch('cherry_china_validation.stone_fruit.sync_playwright') as start, \
             patch('cherry_china_validation.stone_fruit._query_sra', return_value=sra), \
             patch('cherry_china_validation.stone_fruit.query_china_approved', return_value=china), \
             patch('cherry_china_validation.stone_fruit.query_lobesia', side_effect=RuntimeError('offline')), \
             patch('cherry_china_validation.stone_fruit.query_fruit_fly', return_value={'status': 'not_current', 'countries': []}), \
             patch('cherry_china_validation.stone_fruit.query_stone_fruit_exclusions', return_value={'status': 'not_found', 'exclusions': []}):
            start.return_value.__enter__.return_value = playwright
            with self.assertLogs('cherry_china_validation.stone_fruit', level='ERROR'):
                result = query_sra(['89916'])[0]
        self.assertEqual(result['china_approved'], china)
        self.assertEqual(result['lobesia'], {'status': 'unavailable', 'species': []})

    def test_fruit_fly_countries_and_vigency_for_exact_code(self):
        rows = [
            ['101629', 'CHINA', 'SIAdditional Conditional Formatting'],
            ['101629', 'CHINA', 'SÍ'],
            ['101629', 'MÉXICO', 'NOFormato condicional adicional'],
            ['101629', 'PERÚ', ''],
            ['1101629', 'JAPÓN', 'SI'],
        ]
        self.assertEqual(_summarize_fruit_fly_rows(rows, '101629'), {
            'status': 'current',
            'countries': [
                {'country': 'CHINA', 'current': True},
                {'country': 'MÉXICO', 'current': False},
                {'country': 'PERÚ', 'current': None},
            ],
        })

    def test_fruit_fly_no_campaign_and_unknown_are_distinct(self):
        self.assertEqual(_summarize_fruit_fly_rows([], '101629'), {'status': 'not_current', 'countries': []})
        self.assertEqual(
            _summarize_fruit_fly_rows([['101629', 'CHINA', 'NO']], '101629')['status'], 'not_current',
        )
        self.assertEqual(
            _summarize_fruit_fly_rows([['101629', 'CHINA', '']], '101629')['status'], 'unknown',
        )

    def test_fruit_fly_unavailable_does_not_hide_other_sources(self):
        browser = MagicMock()
        playwright = MagicMock()
        playwright.chromium.launch.return_value = browser
        sra = {'found': False, 'active': None, 'address': '', 'species': [], 'varieties': []}
        china = {'status': 'not_found', 'species': []}
        lobesia = {'status': 'not_found', 'species': []}
        with patch('cherry_china_validation.stone_fruit.sync_playwright') as start, \
             patch('cherry_china_validation.stone_fruit._query_sra', return_value=sra), \
             patch('cherry_china_validation.stone_fruit.query_china_approved', return_value=china), \
             patch('cherry_china_validation.stone_fruit.query_lobesia', return_value=lobesia), \
             patch('cherry_china_validation.stone_fruit.query_fruit_fly', side_effect=RuntimeError('offline')), \
             patch('cherry_china_validation.stone_fruit.query_stone_fruit_exclusions', return_value={'status': 'not_found', 'exclusions': []}):
            start.return_value.__enter__.return_value = playwright
            with self.assertLogs('cherry_china_validation.stone_fruit', level='ERROR'):
                result = query_sra(['101629'])[0]
        self.assertEqual(result['lobesia'], lobesia)
        self.assertEqual(result['fruit_fly'], {'status': 'unavailable', 'countries': []})

    def test_exclusions_include_only_stone_fruit_for_exact_csg(self):
        rows = [
            {'csg': '97351', 'species': 'NECTARINES', 'variety': 'BOREAL', 'country_to_remove': 'CHINA, COLOMBIA', 'exclusion_type': 'VARIEDAD'},
            {'csg': '97351', 'species': 'CEREZAS', 'variety': 'SANTINA', 'country_to_remove': 'PERU', 'exclusion_type': 'VARIEDAD'},
            {'csg': '197351', 'species': 'CIRUELAS', 'variety': 'A', 'country_to_remove': 'CHINA', 'exclusion_type': 'HUERTO'},
        ]
        with patch('cherry_china_validation.stone_fruit._query_descolgados_rows', return_value=rows):
            result = query_stone_fruit_exclusions(MagicMock(), '97351')
        self.assertEqual(result, {'status': 'found', 'exclusions': [{
            'species': 'NECTARINES', 'variety': 'BOREAL',
            'target_country': 'CHINA, COLOMBIA', 'exclusion_type': 'VARIEDAD',
        }]})

    def test_exclusions_no_results_and_unavailable_are_distinct(self):
        with patch('cherry_china_validation.stone_fruit._query_descolgados_rows', return_value=[]):
            self.assertEqual(query_stone_fruit_exclusions(MagicMock(), '97351'), {'status': 'not_found', 'exclusions': []})
        with patch('cherry_china_validation.stone_fruit._query_descolgados_rows', return_value=None):
            with self.assertLogs('cherry_china_validation.stone_fruit', level='WARNING'):
                self.assertEqual(query_stone_fruit_exclusions(MagicMock(), '97351'), {'status': 'unavailable', 'exclusions': []})

    def test_exclusions_failure_does_not_hide_other_sources(self):
        browser = MagicMock()
        playwright = MagicMock()
        playwright.chromium.launch.return_value = browser
        sra = {'found': False, 'active': None, 'address': '', 'species': [], 'varieties': []}
        china = {'status': 'not_found', 'species': []}
        with patch('cherry_china_validation.stone_fruit.sync_playwright') as start, \
             patch('cherry_china_validation.stone_fruit._query_sra', return_value=sra), \
             patch('cherry_china_validation.stone_fruit.query_china_approved', return_value=china), \
             patch('cherry_china_validation.stone_fruit.query_lobesia', return_value={'status': 'not_found', 'species': []}), \
             patch('cherry_china_validation.stone_fruit.query_fruit_fly', return_value={'status': 'not_current', 'countries': []}), \
             patch('cherry_china_validation.stone_fruit.query_stone_fruit_exclusions', side_effect=RuntimeError('offline')):
            start.return_value.__enter__.return_value = playwright
            with self.assertLogs('cherry_china_validation.stone_fruit', level='ERROR'):
                result = query_sra(['97351'])[0]
        self.assertEqual(result['china_approved'], china)
        self.assertEqual(result['exclusions'], {'status': 'unavailable', 'exclusions': []})

    def test_descolgados_loads_all_pages_and_rejects_truncated_results(self):
        page = MagicMock()
        page.goto.return_value.status = 200
        page.expect_navigation.return_value.__enter__.return_value.value.status = 200
        page.get_by_text.return_value.count.return_value = 0
        selector = MagicMock()
        selector.first = selector
        selector.input_value.side_effect = ['20', 'ALL']
        cells = MagicMock()
        cells.all_text_contents.return_value = ['Nombre Especie', 'País a Descolgar', 'Tipo Exclusión']
        pager = MagicMock()
        pager.first = pager
        pager.inner_text.return_value = 'REGISTROS 1 a 25 DE 25'
        table = MagicMock()
        header = MagicMock()
        header.first = header
        header.locator.return_value = table
        records = []
        for index in range(25):
            row = MagicMock()
            row.locator.return_value.all_inner_texts.return_value = [
                str(index + 1), 'exportador', 'planta', 'rut', 'productor',
                '97351', 'comuna', 'NECTARINES', f'VARIEDAD {index}',
                'deteccion', 'CHINA', 'CHINA', 'plaga', 'VARIEDAD',
            ]
            records.append(row)
        table.locator.return_value.all.return_value = records

        def by_role(role, **kwargs):
            if role == 'combobox':
                return selector
            if role == 'row':
                return header
            return pager if 'name' in kwargs else cells

        page.get_by_role.side_effect = by_role
        with patch('cherry_china_validation.sources._login_descolgados', return_value=True):
            rows = _query_descolgados_rows(page, '97351')
        self.assertEqual(len(rows), 25)
        self.assertEqual(rows[-1]['variety'], 'VARIEDAD 24')
        selector.select_option.assert_called_once_with(label='TODOS LOS REGISTROS')

        selector.input_value.side_effect = None
        selector.input_value.return_value = 'ALL'
        table.locator.return_value.all.return_value = records[:20]
        with patch('cherry_china_validation.sources._login_descolgados', return_value=True):
            with self.assertRaises(RuntimeError):
                _query_descolgados_rows(page, '97351')

    def test_cherry_descolgados_still_filters_cherry_and_china(self):
        rows = [
            {'csg': '97351', 'species': 'CEREZAS', 'variety': 'SANTINA', 'country_to_remove': 'CHINA', 'pest': 'PLAGA'},
            {'csg': '97351', 'species': 'NECTARINES', 'variety': 'BOREAL', 'country_to_remove': 'CHINA', 'pest': 'PLAGA'},
        ]
        with patch('cherry_china_validation.sources._query_descolgados_rows', return_value=rows):
            result = _query_descolgados(MagicMock(), '97351')
        self.assertTrue(result['descolgado_china'])
        self.assertEqual([item['variety'] for item in result['detections']], ['SANTINA'])

    def test_multiple_codes_reserve_one_use_and_complete(self):
        response = self.client.post('/api/carozo/queries/', {'csgs': ['123456', '654321', '123456']}, format='json')
        self.assertEqual(response.status_code, 202)
        query = StoneFruitQuery.objects.get(pk=response.data['query_id'])
        self.assertEqual(query.csgs, ['123456', '654321'])
        self.assertEqual(get_account_quota(self.user)['remaining'], 1)
        self.assertEqual(claim_next_query(), query.pk)
        results = [{'code': '123456', 'found': True}, {'code': '654321', 'found': False}]
        with patch('cherry_china_validation.stone_fruit.query_sra', return_value=results):
            process_query(query.pk)
        response = self.client.get(f'/api/carozo/queries/{query.pk}/')
        self.assertEqual(response.data['status'], 'COMPLETED')
        self.assertEqual(response.data['results'], results)
        self.assertEqual(response.data['quota']['remaining'], 1)

    def test_invalid_input_never_reserves_usage(self):
        response = self.client.post('/api/carozo/queries/', {'csgs': ['123456', 'bad']}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(get_account_quota(self.user)['remaining'], 2)

    def test_source_failure_releases_usage(self):
        response = self.client.post('/api/carozo/queries/', {'csgs': ['123456']}, format='json')
        query_id = response.data['query_id']
        claim_next_query()
        with patch('cherry_china_validation.stone_fruit.query_sra', side_effect=RuntimeError('SRA failed')):
            with self.assertLogs('cherry_china_validation.stone_fruit', level='ERROR'):
                process_query(query_id)
        response = self.client.get(f'/api/carozo/queries/{query_id}/')
        self.assertEqual(response.data['status'], 'FAILED')
        self.assertEqual(response.data['quota']['remaining'], 2)

    def test_other_user_cannot_access_query(self):
        response = self.client.post('/api/carozo/queries/', {'csgs': ['123456']}, format='json')
        other = User.objects.create_user(username='other')
        self.client.force_authenticate(other)
        self.assertEqual(self.client.get(f"/api/carozo/queries/{response.data['query_id']}/").status_code, 404)

    def test_expired_query_releases_usage(self):
        response = self.client.post('/api/carozo/queries/', {'csgs': ['123456']}, format='json')
        query = StoneFruitQuery.objects.get(pk=response.data['query_id'])
        StoneFruitQuery.objects.filter(pk=query.pk).update(created_at=timezone.now() - timedelta(hours=2))
        self.assertEqual(get_account_quota(self.user)['remaining'], 2)
        query.refresh_from_db()
        self.assertEqual(query.status, 'FAILED')
