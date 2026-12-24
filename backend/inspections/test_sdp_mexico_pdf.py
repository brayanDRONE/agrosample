from io import BytesIO

import pdfplumber
from django.test import SimpleTestCase
from openpyxl import Workbook

from .sag_sdp_service import parse_mexico_sag_sdp_html
from .sdp_excel_parser import parse_sdp_workbook
from .sdp_mexico_validation_views import _build_summary_pdf, _compare_row, _merge_excel_rows


class SdpMexicoVarietyTests(SimpleTestCase):
    def setUp(self):
        self.sag = parse_mexico_sag_sdp_html(
            '<table><tr><td>00052032<br>SDP: NECTARINES CUARTEL 2023</td>'
            '<td>SI</td><td>'
            'NECTARIN.BOREAL - Clasificación: A<br>'
            'NECTARIN.CLARISS - Clasificación: B<br>'
            'NECTARIN.GARTAIRO - Clasificación: C*<br>'
            'NECTARIN.GARCICA - Clasificación: A<br>'
            'NECTARIN.TIFANY - Clasificación: A'
            '</td><td>MOSTAZAL</td><td>6</td></tr></table>'
        )
        self.row = {
            'csg': '123', 'sdp': '52032', 'provincia': 'Cachapoal',
            'comuna': 'Mostazal', 'fecha': '24/12/2026', 'cajas': 12,
            'variedad_agronomica': 'Tifany', 'variedad_rotulada': 'Comercial',
        }

    def compare(self, rows):
        return _compare_row(_merge_excel_rows(rows)[0], {'status': 'FOUND', 'datos': self.sag})

    def test_extracts_all_varieties_and_their_categories(self):
        self.assertEqual(
            [(item['variedad'], item['categoria']) for item in self.sag['variedades']],
            [('BOREAL', 'A'), ('CLARISS', 'B'), ('GARTAIRO', 'C*'),
             ('GARCICA', 'A'), ('TIFANY', 'A')],
        )

    def test_matches_agronomic_variety_not_commercial(self):
        result = self.compare([self.row])
        self.assertTrue(result['comparacion']['variedad_agronomica'])
        self.assertTrue(result['cumple'])
        self.assertEqual(result['categoria'], 'A')

    def test_reads_agronomic_varieties_from_excel(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.append([
            'CSG', 'Provincia', 'Comuna', 'Variedad Agronómica',
            'Variedad Comercial', 'SDP', 'Fecha', 'Cajas',
        ])
        sheet.append(['123', 'Cachapoal', 'Mostazal', 'TIFANY', 'OTRA', '52032', '24/12/2026', 12])
        sheet.append(['123', 'Cachapoal', 'Mostazal', 'CLARISS', 'OTRA', '52032', '24/12/2026', 5])
        excel = BytesIO()
        workbook.save(excel)
        workbook.close()
        excel.seek(0)
        parsed = parse_sdp_workbook(excel)
        self.assertEqual(parsed['errors'], [])
        result = self.compare(parsed['rows'])
        self.assertTrue(result['cumple'])
        self.assertEqual(result['cajas'], 17)
        self.assertEqual(result['categoria'], 'A, B')

    def test_consolidated_varieties_must_all_match(self):
        result = self.compare([self.row, {**self.row, 'variedad_agronomica': 'CLARISS'}])
        self.assertTrue(result['cumple'])
        self.assertEqual(result['categoria'], 'A, B')
        mismatch = self.compare([self.row, {**self.row, 'variedad_agronomica': 'DESCONOCIDA'}])
        self.assertFalse(mismatch['cumple'])
        self.assertIn('Variedad no coincide', mismatch['diferencias'][0])
        self.assertIn('DESCONOCIDA', mismatch['diferencias'][0])

    def test_missing_and_partial_varieties_do_not_match(self):
        for value in ('', 'TIF', 'TIFANY EXTRA'):
            with self.subTest(value=value):
                result = self.compare([self.row, {**self.row, 'variedad_agronomica': value}])
                self.assertFalse(result['comparacion']['variedad_agronomica'])

    def test_pdf_shows_variety_mismatch(self):
        result = self.compare([{**self.row, 'variedad_agronomica': 'OTRA'}])
        with pdfplumber.open(BytesIO(_build_summary_pdf([result], '1'))) as pdf:
            text = '\n'.join(page.extract_text() or '' for page in pdf.pages)
        self.assertIn('Variedad no coincide', ' '.join(text.split()))


class SdpMexicoPdfTests(SimpleTestCase):
    def test_portrait_table_fits_page_and_repeats_headers(self):
        result = {
            'csg': '3176511',
            'sdp': '52048',
            'provincia': 'Cachapoal',
            'comuna': 'QUINTA DE TILCOCO',
            'variedad_agronomica': 'NE 678',
            'variedad_comercial': 'CANDY WHITE',
            'datos_sag': {'variedad': 'MAGIC PEARL'},
            'categoria': 'C*',
            'fecha': '19/12/2026',
            'cajas': 944,
        }
        with pdfplumber.open(BytesIO(_build_summary_pdf([result] * 45, '100'))) as pdf:
            self.assertGreater(len(pdf.pages), 1)
            for page in pdf.pages:
                self.assertLess(page.width, page.height)
                table = page.find_tables()[0]
                self.assertGreaterEqual(table.bbox[0], 18)
                self.assertLessEqual(table.bbox[2], page.width - 18)
                cells = table.extract()
                self.assertEqual(cells[0][0], 'CSG')
                self.assertEqual(cells[0][-1], 'Cajas')
                for row in cells[1:]:
                    if row[0] == 'TOTAL DE CAJAS':
                        self.assertEqual(row[-1], '42480')
                        continue
                    self.assertEqual(row[0], '3176511')
                    self.assertEqual(row[6], 'MAGIC PEARL')
                    self.assertEqual(row[8], '19/12/2026')
                    self.assertEqual(row[9], '944')
            self.assertEqual(pdf.pages[-1].find_tables()[0].extract()[-1][-1], '42480')

    def test_pdf_shows_zero_total_when_there_are_no_results(self):
        with pdfplumber.open(BytesIO(_build_summary_pdf([], '1'))) as pdf:
            row = pdf.pages[-1].find_tables()[0].extract()[-1]
        self.assertEqual(row[0], 'TOTAL DE CAJAS')
        self.assertEqual(row[-1], '0')

    def test_pdf_displays_variety_without_species(self):
        sag = parse_mexico_sag_sdp_html(
            '<table><tr><td>00053635<br>SDP: PREDIO</td><td>SI</td>'
            '<td>NECTARIN.NE 308 - Clasificación: C*</td>'
            '<td>MOSTAZAL</td><td>6</td></tr></table>'
        )
        self.assertEqual(sag['variedad'], 'NE 308')
        result = {
            'csg': '123',
            'sdp': '53635',
            'provincia': 'Cachapoal',
            'comuna': 'Mostazal',
            'variedad_agronomica': 'Otra',
            'variedad_comercial': 'Otra',
            'datos_sag': sag,
            'categoria': 'C*',
            'fecha': '24/12/2026',
            'cajas': 12,
        }
        with pdfplumber.open(BytesIO(_build_summary_pdf([result], '1'))) as pdf:
            text = '\n'.join(page.extract_text() or '' for page in pdf.pages)
        self.assertIn('NE 308', text)
        self.assertNotIn('NECTARIN', text)

    def test_pdf_sums_distinct_box_counts(self):
        row = {
            'csg': '123', 'sdp': '456', 'provincia': 'P', 'comuna': 'C',
            'variedad_comercial': 'V', 'cajas': 184,
        }
        results = [row, {**row, 'cajas': 1045}, {**row, 'cajas': 0}]
        with pdfplumber.open(BytesIO(_build_summary_pdf(results, '1'))) as pdf:
            total = pdf.pages[-1].find_tables()[0].extract()[-1]
        self.assertEqual(total[0], 'TOTAL DE CAJAS')
        self.assertEqual(total[-1], '1229')
