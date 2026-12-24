from io import BytesIO

import pdfplumber
from django.test import SimpleTestCase

from .sag_sdp_service import parse_mexico_sag_sdp_html
from .sdp_mexico_validation_views import _build_summary_pdf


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
