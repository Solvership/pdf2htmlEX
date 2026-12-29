#!/usr/bin/env python3
"""
Tests of the semantic table layer (run inside the dev container):

    scripts/dev.sh exec python3 pdf2htmlEX/test/tables/test_tables.py

For every PDF of this directory with an expected/<name>.json file the PDF is
converted with --semantic-tables 1 and the detected tables are compared with
the expectation (rows of cell texts, spans). The copy & paste handler is
exercised in headless Chromium.

Set P2H_TEST_GEN=1 to (re)generate the expectations from the current output
(review them before committing!).
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
BUILD = os.environ.get('P2H_BUILD_DIR', os.path.join(ROOT, 'pdf2htmlEX', 'build'))
DATA = os.path.join(BUILD, 'install', 'usr', 'local', 'share', 'pdf2htmlEX')
EXE = os.path.join(BUILD, 'pdf2htmlEX')
EXPECTED = os.path.join(HERE, 'expected')
GEN = bool(os.environ.get('P2H_TEST_GEN'))

# per document extra options
OPTIONS = {
    'borderless': ['--table-detect', 'all'],
    'twocolumn': ['--table-detect', 'all'],
    'office_ligatures': ['--tounicode', '1'],  # as the document job converts
    'office_nbsp': ['--tounicode', '1'],
}


def convert(pdf, outdir, extra=()):
    env = dict(os.environ, SOURCE_DATE_EPOCH='1700000000')
    subprocess.run([EXE, '--data-dir', DATA, '--poppler-data-dir', os.path.join(DATA, 'poppler'), '--quiet', '1',
                    '--semantic-tables', '1', '--semantic-output', 'attrs,inline,json,html',
                    *extra, '--dest-dir', outdir, pdf], check=True, env=env)
    name = os.path.splitext(os.path.basename(pdf))[0]
    with open(os.path.join(outdir, name + '.semantic.json')) as f:
        return name, json.load(f)


def summarize(sem):
    """Reduce the semantic json to what the tests check."""
    tables = []
    for p in sem['pages']:
        for t in p['tables']:
            rows = {}
            for c in t['cells']:
                cell = c['text']
                if c.get('rs', 1) > 1 or c.get('cs', 1) > 1:
                    cell = {'text': c['text'], 'rs': c.get('rs', 1), 'cs': c.get('cs', 1)}
                rows.setdefault(c['r'], {})[c['c']] = cell
            entry = {
                'page': p['page'],
                'source': t['source'],
                'rows': t['rows'],
                'cols': t['cols'],
                'cells': [[rows[r][c] for c in sorted(rows[r])] for r in sorted(rows)],
            }
            if 'continued_from' in t:
                entry['continued_from'] = t['continued_from']
            if t.get('repeated_header'):
                entry['repeated_header'] = True
            tables.append(entry)
    paragraphs = [q['text'] for p in sem['pages'] for q in p['paragraphs']]
    return {'tables': tables, 'paragraphs': paragraphs}


class TableTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.out = tempfile.mkdtemp(prefix='p2h-tables-')
        cls.results = {}
        cls.semantic = {}
        for f in sorted(os.listdir(HERE)):
            if f.endswith('.pdf'):
                name = f[:-4]
                _, sem = convert(os.path.join(HERE, f), cls.out, OPTIONS.get(name, []))
                cls.results[name] = summarize(sem)
                cls.semantic[name] = sem
        if GEN:
            os.makedirs(EXPECTED, exist_ok=True)
            for name, res in cls.results.items():
                with open(os.path.join(EXPECTED, name + '.json'), 'w') as f:
                    json.dump(res, f, ensure_ascii=False, indent=1)
                    f.write('\n')

    def test_expected(self):
        for name, res in sorted(self.results.items()):
            path = os.path.join(EXPECTED, name + '.json')
            if not os.path.exists(path):
                continue
            with self.subTest(document=name):
                with open(path) as f:
                    self.assertEqual(json.load(f), res)

    def test_multiline_cells_stay_one_row(self):
        t = self.results['ruled_multiline']['tables'][0]
        self.assertEqual(t['rows'], 5)
        self.assertEqual(t['cells'][1][1], 'Isporuka električne energije za razdoblje od siječnja do ožujka')

    def test_tagged_tables_identical_with_and_without_borders(self):
        a = self.results['tagged_bordered']['tables']
        b = self.results['tagged_borderless']['tables']
        self.assertEqual(a, b)
        self.assertEqual(a[0]['source'], 'tagged')

    def test_multipage_chain(self):
        tables = self.results['multipage']['tables']
        self.assertEqual(len(tables), 2)
        self.assertEqual(tables[1].get('continued_from'), 'p1t0')
        self.assertTrue(tables[1].get('repeated_header'))
        data_rows = tables[0]['rows'] - 1 + tables[1]['rows'] - 1
        self.assertEqual(data_rows, 45)

    def test_no_false_table_in_prose(self):
        # with all detectors on, the paragraphs of the borderless document are not tables
        b = self.results['borderless']
        self.assertEqual(len(b['tables']), 1)
        self.assertTrue(any(p.startswith('Ovo je običan odlomak') for p in b['paragraphs']))

    def test_two_column_prose(self):
        res = self.results['twocolumn']
        self.assertEqual(res['tables'], [])
        # read column by column, paragraphs never mix the two columns
        self.assertEqual(len(res['paragraphs']), 9)
        self.assertTrue(res['paragraphs'][5].startswith('jenu sustava'))

    def test_unruled_rows_in_frame(self):
        t = self.results['framed_unruled']['tables'][0]
        self.assertEqual(t['rows'], 5)
        self.assertEqual(t['cells'][2], ['K2', 'Transformator s dugim opisom koji se prelama u drugi redak', '1'])

    def test_financial_statement(self):
        # rules only under the numbers: labels and note numbers left of them are columns,
        # the wrapped label is one row, the sentence separates two tables
        tables = self.results['financial']['tables']
        self.assertEqual(len(tables), 2)
        t = tables[0]
        self.assertEqual(t['cells'][0], ['(u tisućama eura)', 'Bilješka', '2025.', '2024.'])
        self.assertEqual(t['cells'][1], ['Nabavna vrijednost'])  # cells without text are left out
        self.assertIn(['Potraživanja od kupaca i ostala potraživanja', '20', '650', '288'], t['cells'])
        self.assertEqual(t['cells'][-1], ['11.460', '1.346'])
        self.assertEqual(tables[1]['cells'][0], ['2025.', '2024.'])
        self.assertEqual(tables[1]['rows'], 5)

    def test_notes_headings_over_two_columns(self):
        # a year and the unit centered over "Brend | Goodwill" span both columns
        t = self.results['notes']['tables'][0]
        self.assertEqual(t['cells'][0], ['Brend', 'Goodwill', 'Brend', 'Goodwill'])
        self.assertEqual(t['cells'][1], [{'text': '2025.', 'rs': 1, 'cs': 2}, {'text': '2024.', 'rs': 1, 'cs': 2}])
        self.assertEqual(t['cells'][2][0], {'text': '(u tisućama eura)', 'rs': 1, 'cs': 2})

    def test_notes_wrapped_label_last_line_upper_case(self):
        t = self.results['notes']['tables'][1]
        # a wrapped heading ending with a full stop stays a row of its own ...
        self.assertEqual(t['cells'][1], ['Razdoblje od datuma stjecanja do 31. prosinca 2024.'])
        # ... a wrapped label is one row with the numbers on its last line
        self.assertEqual(t['cells'][3], ['Neto knjigovodstvena vrijednost Na 31. prosinca 2025.', '7.073', '2.730', '9.803'])
        self.assertEqual(t['rows'], 6)

    def test_notes_stacked_tables_stay_separate(self):
        tables = self.results['notes']['tables'][2:]
        self.assertEqual([t['cells'][0][0] for t in tables],
                         ['Prihodi od prodaje', 'Troškovi prodane robe', 'Krediti i zajmovi'])
        for t in tables:
            self.assertEqual(t['rows'], 5)
            self.assertEqual(t['cells'][1], [{'text': '(u tisućama eura)', 'rs': 1, 'cs': 2}])

    def test_statement_rows_below_last_rule(self):
        # "attributable to" / "earnings per share" rows without rules belong to the
        # statement, the sentence after it does not
        t = self.results['statement']['tables'][0]
        self.assertEqual(t['rows'], 12)
        self.assertEqual(t['cells'][6], ['Dobit za raspodjelu:'])
        self.assertEqual(t['cells'][-1], ['Razrijeđena', '0,57', '0,47'])
        self.assertTrue(self.results['statement']['paragraphs'][0].startswith('Računovodstvene politike'))

    def test_statement_short_total_rules(self):
        # values in the last columns only, a long label, short total rules under them
        t = self.results['statement']['tables'][1]
        self.assertEqual(t['rows'], 7)
        self.assertEqual(t['cells'][5], [{'text': 'Središnji administrativni i ostali troškovi', 'rs': 1, 'cs': 3},
                                         '(6.211)', '(6.261)'])
        self.assertEqual(t['cells'][6], ['Dobit prije poreza', '13.936', '10.516'])

    def test_single_rule_under_headings(self):
        # one rule under the column headings, all rows below it
        t = self.results['fewrules']['tables'][0]
        self.assertEqual((t['rows'], t['cols']), (7, 7))
        self.assertEqual(t['cells'][0], [{'text': '2025.', 'rs': 1, 'cs': 2}, {'text': '2024.', 'rs': 1, 'cs': 2}])
        self.assertEqual(t['cells'][4], ['Potokar d.o.o.', '***', 'SLO', '0%', '100%'])

    def test_rules_around_one_row(self):
        tables = self.results['fewrules']['tables']
        self.assertEqual(len(tables), 5)
        # the rows and headings above a rule pair around the total
        t = tables[1]
        self.assertEqual(t['rows'], 6)
        self.assertEqual(t['cells'][1], ['Vlasnička struktura', 'Broj dionica', '% vlasništva', 'Broj dionica', '% vlasništva'])
        self.assertEqual(t['cells'][-1], ['Ukupno', '19.742.749', '100,00%', '19.733.122', '100,00%'])
        # a single row with its label left of the rules; the unit under both years spans all
        t = tables[2]
        self.assertEqual(t['cells'][2], [{'text': '(u tisućama eura)', 'rs': 1, 'cs': 4}])
        self.assertEqual(t['cells'][3], ['Krediti i zajmovi', '3.717', '57.417', '3.735', '64.559'])
        # the row below a rule pair around a line without numbers
        self.assertEqual(tables[3]['cells'], [['2025.', '2024.'], ['EUR', 'EUR'], ['Prosječna ponderirana stopa', '3,49%', '4,51%']])

    def test_group_headings_over_years(self):
        # "Obveze | Imovina" a bit off center over "2025. 2024. 2025. 2024."
        t = self.results['fewrules']['tables'][4]
        self.assertEqual(t['cells'][0], [{'text': 'Obveze', 'rs': 1, 'cs': 2}, {'text': 'Imovina', 'rs': 1, 'cs': 2}])
        self.assertEqual(t['cells'][1], ['2025.', '2024.', '2025.', '2024.'])
        self.assertEqual(t['rows'], 5)

    def test_word_columns_underlined_separately(self):
        # Word: each number column underlined on its own; section heading and a
        # "...:" subheading between the headings and the rows; a label starting with '('
        tables = self.results['word']['tables']
        self.assertEqual(len(tables), 3)  # none on the page of text between header and footer rules
        t = tables[0]
        self.assertEqual(t['cells'][0], ['Bilješka', '2025.', '2024.'])
        self.assertEqual(t['cells'][1], ['IMOVINA'])
        self.assertEqual(t['cells'][4], ['Usklađivanja za:'])
        self.assertEqual(t['cells'][6][0], '(Umanjenje vrijednosti brodova) / ukidanje prethodno provedenog umanjenja')
        self.assertEqual(t['cells'][-1], ['Ukupno', '81.706', '104.205'])

    def test_word_label_centered_numbers(self):
        # a label of two lines, the numbers vertically centered on it; rules only
        # around the total, the rows above them
        t = self.results['word']['tables'][1]
        self.assertEqual(t['cells'][1], ['Centar za restrukturiranje i prodaju', '1.152.975', '1.152.975'])
        self.assertEqual(t['rows'], 5)

    def test_word_single_number_column(self):
        t = self.results['word']['tables'][2]
        self.assertEqual(t['cells'][0], ['Godina', 'Iznos'])
        self.assertEqual(t['cells'][4], ['Poslije 2030.', '20.956'])
        self.assertEqual(t['cells'][5], ['51.577'])

    def test_columns_reading_order(self):
        # two columns with different baselines and paragraph gaps at the same
        # heights: column by column, block by block; the margin number stays
        # with its heading
        starts = [p.split(' uprava')[0] for p in self.results['columns']['paragraphs']]
        self.assertEqual([s for s in starts if s.startswith(('Lijevi', 'Desni', '1.1.'))],
                         ['Lijevi prvi', 'Lijevi drugi', 'Desni prvi', 'Desni drugi',
                          '1.1. DIONIČARI I INVESTICIJSKA JAVNOST',
                          'Lijevi treći', 'Lijevi četvrti', 'Desni treći', 'Desni četvrti'])

    def test_ligatures_expanded(self):
        # LaTeX sets "fi" as the ligature U+FB01: the semantic text has the letters
        paras = self.results['statement']['paragraphs']
        self.assertTrue(any('financijskih' in p for p in paras))
        self.assertFalse(any('ﬁ' in p for p in paras))

    def test_ligature_glyphs_keep_their_letters(self):
        # LibreOffice writes "fi" and "fl" as ligature glyphs whose ToUnicode is two
        # letters; the HTML text gets the ligature's code point, not a private-use one
        import unicodedata
        with open(os.path.join(self.out, 'office_ligatures.html'), encoding='utf-8') as f:
            text = re.sub(r'<[^>]+>', '', re.search(r'<div id="page-container">(.*)</div>', f.read(), re.S).group(1))
        self.assertFalse([c for c in text if 0xE000 <= ord(c) <= 0xF8FF or ord(c) >= 0xF0000])
        self.assertTrue(any(0xFB00 <= ord(c) <= 0xFB06 for c in text))  # the glyph is still the ligature
        letters = unicodedata.normalize('NFKC', text)
        for word in ('financijski', 'Fluktuacija', 'fiksnih', 'efikasnost'):
            self.assertIn(word, letters)

    def test_no_break_spaces_stay_spaces(self):
        # Word cells and a thousands separator hold a no-break space, in a font the
        # subset gives a code whose base-encoding name is "seven": the HTML text has spaces
        with open(os.path.join(self.out, 'office_nbsp.html'), encoding='utf-8') as f:
            body = re.search(r'<div id="page-container">(.*)</div>', f.read(), re.S).group(1)
        text = ' '.join(re.sub(r'<[^>]+>', ' ', body).split())
        self.assertFalse([c for c in text if 0xE000 <= ord(c) <= 0xF8FF or ord(c) >= 0xF0000])
        self.assertIn('1 234 567,89', text)
        self.assertIn('Stanje 1. siječnja 7.800.000,00 48.626.718,00 Ostale', text)
        self.assertIn('Stanje 31. prosinca 88.269.077,36', text)

    def test_tagged_spacer_rows_and_columns_dropped(self):
        t = self.results['tagged_spacer']['tables'][0]
        self.assertEqual((t['rows'], t['cols']), (4, 3))
        self.assertEqual(t['cells'][0], ['Opis', '2025.', '2024.'])
        self.assertEqual(t['cells'][3], ['Ukupno', '440.932', '403.927'])

    def test_tagged_empty_cells_keep_their_columns(self):
        # Chromium leaves the elements of empty cells out: the amounts of a total
        # without a note number are still under their years
        t = self.semantic['chrome_empty_cells']['pages'][0]['tables'][0]
        self.assertEqual((t['source'], t['cols']), ('tagged', 4))
        rows = {}
        for c in t['cells']:
            rows.setdefault(c['r'], {})[c['c']] = c['text']
        self.assertEqual(rows[1], {0: 'Nekretnine, postrojenja i oprema', 1: '5', 2: '1.250', 3: '1.100'})
        self.assertEqual(rows[3], {0: 'Ukupno dugotrajna imovina', 2: '1.590', 3: '1.410'})
        self.assertEqual(rows[4], {0: 'Imovina namijenjena prodaji', 3: '25'})
        self.assertEqual(rows[5], {0: 'Ukupno imovina', 2: '1.590', 3: '1.435'})
        # the character ranges of the HTML line carry the same columns
        with open(os.path.join(self.out, 'chrome_empty_cells.html'), encoding='utf-8') as f:
            sems = re.findall(r'data-sem="([^"]*)"', f.read())
        self.assertIn('t:p1t0:3:0@0-25 t:p1t0:3:2@26-31 t:p1t0:3:3@32-37', sems)
        # without heading cells (no Headers to follow) the cells go where they are drawn
        t = self.semantic['chrome_empty_cells']['pages'][0]['tables'][1]
        self.assertEqual((t['source'], t['cols']), ('tagged', 4))
        rows = {}
        for c in t['cells']:
            rows.setdefault(c['r'], {})[c['c']] = c['text']
        self.assertEqual(rows[2], {0: 'Zadržana dobit', 2: '420', 3: '300'})
        self.assertEqual(rows[3], {0: 'Ukupno kapital', 3: '800'})
        # a row with fewer cells, its last one running across the columns: it stays where it starts
        self.assertEqual(rows[4], {0: 'Dividenda', 1: '13', 2: 'bit će predložena glavnoj skupštini u lipnju 2026.'})

    def test_copy_joins_hyphenated_words(self):
        """Lines marked data-hy end with a hyphen added at the line break: copy joins the word."""
        script = os.path.join(DATA, 'pdf2htmlEX-semantic.js')
        page = """<!DOCTYPE html><html><head><meta charset="utf-8"></head><body>
<div id="page-container"><div class="pf">
<div class="t" data-para="p1p0" data-hy="1">Rezultati poka-</div>
<div class="t" data-para="p1p0">zuju stabilno poslovanje i ﬁnancije.</div>
<div class="t" data-para="p1p1">ČELIK-</div>
<div class="t" data-para="p1p1">D&amp;T</div>
</div></div>
<script src="file://""" + script + """"></script>
<script>
window.addEventListener('load', function() {
  var res = {};
  [['p1p0', 'para0'], ['p1p1', 'para1']].forEach(function(x) {
    var lines = document.querySelectorAll('.t[data-para="' + x[0] + '"]');
    var range = document.createRange();
    range.setStartBefore(lines[0]); range.setEndAfter(lines[lines.length - 1]);
    var sel = window.getSelection(); sel.removeAllRanges(); sel.addRange(range);
    var dt = new DataTransfer();
    document.dispatchEvent(new ClipboardEvent('copy', {clipboardData: dt, bubbles: true, cancelable: true}));
    res[x[1]] = dt.getData('text/plain');
  });
  var pre = document.createElement('pre'); pre.id = 'copy-result';
  pre.textContent = JSON.stringify(res);
  document.body.appendChild(pre);
});
</script></body></html>"""
        test_html = os.path.join(self.out, 'hyphen_test.html')
        with open(test_html, 'w', encoding='utf-8') as f:
            f.write(page)
        dom = subprocess.run(['chromium', '--headless=new', '--no-sandbox', '--disable-gpu', '--virtual-time-budget=3000',
                              '--allow-file-access-from-files', '--dump-dom', 'file://' + test_html],
                             check=True, capture_output=True, text=True).stdout
        m = re.search(r'<pre id="copy-result">(.*?)</pre>', dom, re.S)
        self.assertIsNotNone(m, 'copy handler did not run')
        import html as h
        res = json.loads(h.unescape(m.group(1)))
        self.assertEqual(res['para0'], 'Rezultati pokazuju stabilno poslovanje i financije.')
        # a hyphen of the text (no data-hy) stays
        self.assertEqual(res['para1'], 'ČELIK- D&T')

    def test_chart_is_not_a_table(self):
        self.assertEqual(self.results['chart']['tables'], [])

    def test_overlay_hover_shows_cell(self):
        """Overlay on, the mouse over a cell box shows its table, row, column and text."""
        html = os.path.join(self.out, 'ruled_multiline.html')
        with open(html, encoding='utf-8') as f:
            doc = f.read()
        script = r"""
<script>
window.addEventListener('load', function() {
  window.pdf2htmlEXSemantic.toggleOverlay(true);
  var res = {cells: document.querySelectorAll('.pdf2htmlEX-sem-cell').length, tip: null};
  var cells = document.querySelectorAll('.pdf2htmlEX-sem-cell');
  for (var i = 0; i < cells.length; ++i) {
    if (cells[i]._sem.r !== 1 || cells[i]._sem.c !== 1) continue;
    var b = cells[i].getBoundingClientRect();
    cells[i].scrollIntoView({block: 'center'});
    b = cells[i].getBoundingClientRect();
    document.dispatchEvent(new MouseEvent('mousemove', {clientX: b.left + 3, clientY: b.top + b.height / 2, bubbles: true}));
    var tip = document.querySelector('.pdf2htmlEX-sem-tip');
    res.tip = tip && tip.style.display !== 'none' ? tip.textContent : null;
    res.outline = cells[i].style.outline;
    break;
  }
  var pre = document.createElement('pre'); pre.id = 'hover-result';
  pre.textContent = JSON.stringify(res);
  document.body.appendChild(pre);
});
</script>"""
        test_html = os.path.join(self.out, 'hover_test.html')
        with open(test_html, 'w', encoding='utf-8') as f:
            f.write(doc.replace('</body>', script + '</body>'))
        dom = subprocess.run(['chromium', '--headless=new', '--no-sandbox', '--disable-gpu', '--virtual-time-budget=3000',
                              '--window-size=1200,900', '--dump-dom', 'file://' + test_html],
                             check=True, capture_output=True, text=True).stdout
        m = re.search(r'<pre id="hover-result">(.*?)</pre>', dom, re.S)
        self.assertIsNotNone(m, 'overlay script did not run')
        import html as h
        res = json.loads(h.unescape(m.group(1)))
        self.assertGreater(res['cells'], 0)
        self.assertEqual(res['tip'], 'p1t0  red 2, stupac 2\n'
                                     'Isporuka električne energije za razdoblje od siječnja do ožujka')
        self.assertIn('2px', res['outline'])  # the hovered cell is highlighted

    def test_copy_paste_table(self):
        """Select the ruled table in Chromium, fire 'copy', check TSV / HTML."""
        html = os.path.join(self.out, 'ruled_multiline.html')
        with open(html, encoding='utf-8') as f:
            doc = f.read()
        script = r"""
<script>
window.addEventListener('load', function() {
  var lines = document.querySelectorAll('.t[data-tbl="p1t0"], .t[data-sem*="t:p1t0:"]');
  var range = document.createRange();
  range.setStartBefore(lines[0]);
  range.setEndAfter(lines[lines.length - 1]);
  var sel = window.getSelection(); sel.removeAllRanges(); sel.addRange(range);
  var dt = new DataTransfer();
  var ev = new ClipboardEvent('copy', {clipboardData: dt, bubbles: true, cancelable: true});
  document.dispatchEvent(ev);
  var pre = document.createElement('pre'); pre.id = 'copy-result';
  pre.textContent = JSON.stringify({text: dt.getData('text/plain'), html: dt.getData('text/html')});
  document.body.appendChild(pre);
});
</script>"""
        test_html = os.path.join(self.out, 'copy_test.html')
        with open(test_html, 'w', encoding='utf-8') as f:
            f.write(doc.replace('</body>', script + '</body>'))
        dom = subprocess.run(['chromium', '--headless=new', '--no-sandbox', '--disable-gpu', '--virtual-time-budget=3000',
                              '--dump-dom', 'file://' + test_html],
                             check=True, capture_output=True, text=True).stdout
        m = re.search(r'<pre id="copy-result">(.*?)</pre>', dom, re.S)
        self.assertIsNotNone(m, 'copy handler did not run')
        import html as h
        res = json.loads(h.unescape(m.group(1)))
        rows = res['text'].split('\n')
        self.assertEqual(rows[0].split('\t'), ['Šifra', 'Opis stavke', 'Iznos'])
        self.assertEqual(rows[1].split('\t'),
                         ['A-001', 'Isporuka električne energije za razdoblje od siječnja do ožujka', '1.250,00'])
        self.assertEqual(len(rows), 5)
        self.assertIn('colspan="2"', res['html'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
