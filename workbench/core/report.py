"""Reports: an Excel workbook with native (editable) charts, and a PDF printed by Edge or Chrome."""
from datetime import datetime
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile

from .text import text

NAVY = '10243C'
SERIES = ['257DE0', 'F47230', '00B894', 'F2A600', 'EE7FAC', '008A17', '6A4CE2', 'EC4647']
BROWSERS = [
    r'%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe',
    r'%ProgramFiles%\Microsoft\Edge\Application\msedge.exe',
    r'%ProgramFiles%\Google\Chrome\Application\chrome.exe',
    r'%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe',
    r'%LocalAppData%\Google\Chrome\Application\chrome.exe',
]


class ReportError(ValueError):
    pass


def _sheet_name(title, used):
    base = re.sub(r'[\\/*?:\[\]]', ' ', title).strip()[:28] or 'Sheet'
    name, n = base, 2
    while name.casefold() in used:
        name = f'{base[:26]} {n}'
        n += 1
    used.add(name.casefold())
    return name


def _num(v):
    return None if v is None else (round(float(v), 4) if isinstance(v, (int, float)) else v)


def _group_word(g):
    """'Order Date (month)' -> 'month (Order Date)'."""
    return f"month ({g[:-8]})" if str(g).endswith(' (month)') else g


def chart_title(summary):
    sp = summary.get('spec', {})
    return summary['label'] + (f" by {_group_word(sp['group'])}" if sp.get('group') else '') + (f", split by {_group_word(sp['split'])}" if sp.get('split') else '')


def excel(path, info, charts=(), prediction=None, data=None):
    """info: {table, rows, filters:[str], created}; charts: [(summary, 'bar'|'line', title)];
    prediction: report dict from predict.build; data: DataFrame of the rows in view (or None)."""
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.chart import BarChart, LineChart, Reference
    from openpyxl.styles import Alignment, Font, PatternFill

    dest = Path(path).expanduser()
    if dest.suffix.lower() != '.xlsx':
        raise ReportError('End the report name with .xlsx.')
    if not dest.parent.is_dir():
        raise ReportError(f'The folder {dest.parent} does not exist.')
    book = Workbook(write_only=True)
    used = set()
    counts = {}

    def put(ws, row):
        counts[id(ws)] = counts.get(id(ws), 0) + 1
        ws.append(row)

    def cell(ws, value, bold=False, size=None, head=False, fmt=None, italic=False, color=None):
        c = WriteOnlyCell(ws, value=value)
        if head:
            c.font = Font(bold=True, color='FFFFFF')
            c.fill = PatternFill('solid', fgColor=NAVY)
        elif bold or size or italic or color:
            c.font = Font(bold=bold, size=size, italic=italic, color=color)
        if fmt:
            c.number_format = fmt
        return c

    def sized(ws, widths):
        for i, w in enumerate(widths):
            ws.column_dimensions[chr(65 + i) if i < 26 else 'A'].width = w

    # ---------------------------------------------------------------- summary
    contents = [chart_title(s) if not t else t for s, _, t in charts]
    if prediction:
        from .briefing import outcome_words
        contents.append(f"Prediction: {outcome_words(prediction['target'], prediction['outcome'])[0]}")
    if data is not None:
        contents.append(f'Data ({len(data):,} rows)')
    ws = book.create_sheet(_sheet_name('Summary', used))
    sized(ws, [26, 70])
    put(ws, [cell(ws, 'Data Workbench report', bold=True, size=16)])
    put(ws, [])
    for k, v in [('Table', info.get('table', '')), ('Rows included', f"{info.get('rows', 0):,}"),
                 ('Filters', '; '.join(info.get('filters') or []) or 'none (all rows)'),
                 ('Created', info.get('created') or datetime.now().strftime('%Y-%m-%d %H:%M'))]:
        put(ws, [cell(ws, k, bold=True), v])
    put(ws, [])
    put(ws, [cell(ws, 'Contents', bold=True, size=12)])
    for c in contents:
        put(ws, ['', c])
    put(ws, [])
    put(ws, [cell(ws, 'Made on this computer with Data Workbench. Charts are Excel charts: click one to restyle or copy it.', italic=True, color='666666')])

    # ---------------------------------------------------------------- charts
    for summary, kind, title in charts:
        title = title or chart_title(summary)
        ws = book.create_sheet(_sheet_name(title, used))
        series = summary['series']
        fc = summary.get('forecast')
        from .briefing import nice
        groups = [nice(g) for g in summary['groups']]  # Oct 2025, not 2025-10
        future = [nice(g) for g in fc['labels']] if fc else []
        ncol = 1 + len(series) * (2 if summary['spec'].get('measure') != 'count' else 1) + (len(series) if fc else 0)
        sized(ws, [22] + [16] * (ncol - 1))
        put(ws, [cell(ws, title, bold=True, size=14)])
        note = f"{summary['rows']:,} rows"
        if summary.get('skipped_non_numbers'):
            note += f"; {summary['skipped_non_numbers']:,} cells weren't numbers and were left out"
        put(ws, [cell(ws, note, italic=True, color='666666')])
        if fc:
            put(ws, [cell(ws, fc['note'].replace('The shaded band is', 'The forecast range further down is'), italic=True, color='666666')])
        else:
            put(ws, [])
        header_row = 4
        head = [summary['spec'].get('group') or 'Group']
        for s in series:
            name = s['name'] if len(series) > 1 else summary['label']
            head.append(name)
        if fc:
            for s in series:
                head.append((s['name'] if len(series) > 1 else summary['label']) + ' (forecast)')
        counted = summary['spec'].get('measure') != 'count'  # a count already is the number of rows
        if counted:
            for s in series:
                head.append(('Rows: ' + s['name']) if len(series) > 1 else 'Rows')
        put(ws, [cell(ws, h, head=True) for h in head])
        measure = summary['spec'].get('measure')
        pct = measure in ('share', 'rate')  # 16.2 means 16.2%: stored as 0.162 so Excel shows it as a percent
        fmt = '0.0%' if pct else '#,##0' if measure in ('count', 'distinct') else '$#,##0.00' if summary.get('unit') == 'money' else '#,##0.00'
        scale = 0.01 if pct else 1
        for i, g in enumerate(groups):
            row = [g]
            row += [cell(ws, None if s['values'][i] is None else _num(s['values'][i]) * scale, fmt=fmt) for s in series]
            if fc:  # join the forecast line to the last actual point
                row += [cell(ws, _num(s['values'][i]) * scale if i == len(groups) - 1 and s['values'][i] is not None else None, fmt=fmt) for s in series]
            if counted:
                row += [s['counts'][i] for s in series]
            put(ws, row)
        for j, g in enumerate(future):
            row = [cell(ws, f'{g} (forecast)', italic=True)] + [None] * len(series)
            row += [cell(ws, None if f['values'][j] is None else _num(f['values'][j]) * scale, fmt=fmt) for f in fc['series']]
            put(ws, row)
        if fc:
            put(ws, [])
            put(ws, [cell(ws, 'Forecast range (about 8 in 10 results fell inside it when tested on past periods)', bold=True)])
            put(ws, [cell(ws, h, head=True) for h in [summary['spec'].get('group') or 'Period'] + [f"{f['name'] if len(series) > 1 else summary['label']}: {x}" for f in fc['series'] for x in ('low', 'expected', 'high')]])
            for j, g in enumerate(future):
                put(ws, [g] + [cell(ws, None if v is None else _num(v) * scale, fmt=fmt) for f in fc['series'] for v in (f['lo'][j], f['values'][j], f['hi'][j])])
        last = header_row + len(groups) + len(future)
        nvals = len(series) * (2 if fc else 1)
        chart = LineChart() if (kind == 'line' or fc) else BarChart()
        if isinstance(chart, BarChart):
            chart.type = 'col'
            chart.gapWidth = 60
            chart.y_axis.scaling.min = 0  # bars always start at zero, or small differences look huge
        chart.title = title
        chart.height, chart.width = 9, 18
        chart.y_axis.title = summary['label']
        chart.y_axis.majorGridlines = chart.y_axis.majorGridlines  # keep gridlines
        chart.y_axis.delete = False
        chart.x_axis.delete = False
        chart.add_data(Reference(ws, min_col=2, max_col=1 + nvals, min_row=header_row, max_row=last), titles_from_data=True)
        chart.set_categories(Reference(ws, min_col=1, min_row=header_row + 1, max_row=last))
        for k, s in enumerate(chart.series):
            colour = SERIES[(k % len(series)) % len(SERIES)]
            if isinstance(chart, LineChart):
                s.graphicalProperties.line.solidFill = colour
                s.graphicalProperties.line.width = 22000
                s.marker.symbol = 'circle'
                s.marker.size = 6
                s.marker.graphicalProperties.solidFill = colour
                s.marker.graphicalProperties.line.solidFill = colour
                s.smooth = False
                if k >= len(series):
                    s.graphicalProperties.line.dashStyle = 'dash'
            else:
                s.graphicalProperties.solidFill = colour
                s.graphicalProperties.line.solidFill = colour
        if len(chart.series) == 1:
            chart.legend = None
        else:
            chart.legend.position = 'b'
        anchor_col = 1 + ncol + 1
        ws.add_chart(chart, f'{_col(anchor_col)}{header_row}')

    # ---------------------------------------------------------------- prediction
    if prediction:
        r = prediction
        from .briefing import outcome_words, _note_binary
        if data is not None and r['target'] in data:
            _note_binary(data, [r['target']])
        what = outcome_words(r['target'], r['outcome'])[0]
        ws = book.create_sheet(_sheet_name('Prediction', used))
        sized(ws, [34, 18, 44, 70, 16, 16, 16])
        top = next((t for t in r['top'] if t['percent'] == r['flag_top']), r['top'][1])
        put(ws, [cell(ws, f'Prediction: {what}', bold=True, size=14)])
        put(ws, [cell(ws, f"{r['grade']}. {r['advice']}", bold=True)])
        put(ws, [f"Reaching out to the top {r['flag_top']}% it ranks highest ({top['rows']:,} rows) reaches {top['caught']:.0%} of everyone marked “{what}”: {top['lift']:.1f}x better than random."])
        put(ws, [cell(ws, 'Measured on rows the model did not learn from (5-fold cross-validation).', italic=True, color='666666')])
        put(ws, [])
        put(ws, [cell(ws, h, head=True) for h in ['Measure', 'Value']])
        for k, v, f in [('Ranking quality (0.5 = guessing, 1 = perfect)', r['auc'], '0.00'), (f'Overall rate: {what}', r['base_rate'], '0.0%'),
                        (f"Top {r['flag_top']}%: share that had it", top['rate'], '0.0%'), ('Rows learned from', r['rows'], '#,##0'),
                        ('Rows with no outcome yet', r['unknown_rows'], '#,##0')]:
            put(ws, [k, cell(ws, v, fmt=f)])
        put(ws, [])
        put(ws, [cell(ws, 'What drives it (patterns, not causes)', bold=True, size=12)])
        put(ws, [cell(ws, h, head=True) for h in ['Column', 'Share of influence', 'Effect', 'Detail']])
        for d in r['drivers']:
            put(ws, [d['column'], cell(ws, d['share'], fmt='0%'), d['text'], d.get('detail', '')])
        put(ws, [])
        put(ws, [cell(ws, 'Can you trust the percentages?', bold=True, size=12)])
        put(ws, [cell(ws, h, head=True) for h in ['Group (lowest to highest chance)', 'Predicted', 'Actually happened', 'Rows']])
        start = counts.get(id(ws), 0)  # the header row just written
        for c in r['calibration']:
            put(ws, [str(c['group']), cell(ws, c['predicted'], fmt='0%'), cell(ws, c['actual'], fmt='0%'), c['rows']])
        chart = BarChart()
        chart.type, chart.title, chart.height, chart.width = 'col', 'Predicted vs what happened', 8, 16
        chart.add_data(Reference(ws, min_col=2, max_col=3, min_row=start, max_row=start + len(r['calibration'])), titles_from_data=True)
        chart.set_categories(Reference(ws, min_col=1, min_row=start + 1, max_row=start + len(r['calibration'])))
        for k, s in enumerate(chart.series):
            s.graphicalProperties.solidFill = SERIES[k]
            s.graphicalProperties.line.solidFill = SERIES[k]
        chart.legend.position = 'b'
        chart.y_axis.delete = False
        chart.x_axis.delete = False
        ws.add_chart(chart, f'F{start}')
        for f in r['fairness']:
            put(ws, [])
            put(ws, [cell(ws, f"Fairness across {f['column']}", bold=True, size=12)])
            for n in f['notes']:
                put(ws, [cell(ws, '⚠ ' + n, color='9A5B00')])
            put(ws, [cell(ws, h, head=True) for h in [f['column'], 'Rows', 'Actually had it', 'Average predicted', 'Marked High', 'Caught', 'False alarms']])
            for g in f['groups']:
                put(ws, [g['group'], g['rows']] + [cell(ws, g[k], fmt='0%') for k in ('actual', 'predicted', 'flagged', 'caught', 'false_alarm')])
        put(ws, [])
        put(ws, [cell(ws, 'Before you use it', bold=True, size=12)])
        for c in r['caveats']:
            put(ws, ['• ' + c])

    # ---------------------------------------------------------------- data
    if data is not None:
        if len(data) > 1048575:
            raise ReportError('The data has more rows than an Excel sheet holds; leave the data out of the report.')
        ws = book.create_sheet(_sheet_name('Data', used))
        ws.freeze_panes = 'A2'
        put(ws, [cell(ws, text(c), head=True) for c in data.columns])
        for row in data.itertuples(index=False, name=None):
            put(ws, [text(v) for v in row])

    fd, tmp = tempfile.mkstemp(dir=dest.parent, suffix='.xlsx')
    os.close(fd)
    try:
        book.save(tmp)
        os.replace(tmp, dest)
    except PermissionError:
        raise ReportError(f'{dest.name} is open in Excel. Close it and export again.')
    finally:
        if Path(tmp).exists():
            Path(tmp).unlink()
    return str(dest)


def _col(n):
    s = ''
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def find_browser():
    for candidate in BROWSERS:
        exe = Path(os.path.expandvars(candidate))
        if exe.is_file():
            return str(exe)
    for name in ('msedge', 'microsoft-edge', 'google-chrome', 'chromium', 'chromium-browser', 'chrome'):
        exe = shutil.which(name)
        if exe:
            return exe
    return None


def pdf(html, path):
    """Print a self-contained HTML report to PDF with headless Edge/Chrome (no extra packages)."""
    dest = Path(path).expanduser()
    if dest.suffix.lower() != '.pdf':
        raise ReportError('End the report name with .pdf.')
    if not dest.parent.is_dir():
        raise ReportError(f'The folder {dest.parent} does not exist.')
    exe = find_browser()
    if not exe:
        raise ReportError('Making a PDF needs Microsoft Edge or Google Chrome. Use "Print or save as PDF" instead.')
    work = Path(tempfile.mkdtemp(prefix='dw_report_'))
    try:
        page = work / 'report.html'
        page.write_text(html, encoding='utf-8')
        out = work / 'report.pdf'
        cmd = [exe, '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check', '--disable-extensions',
               f'--user-data-dir={work / "profile"}', '--no-pdf-header-footer', '--print-to-pdf-no-header',
               f'--print-to-pdf={out}', page.as_uri()]
        if os.name != 'nt' and hasattr(os, 'geteuid') and os.geteuid() == 0:
            cmd.insert(1, '--no-sandbox')
        try:
            subprocess.run(cmd, capture_output=True, timeout=90, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except subprocess.TimeoutExpired:
            raise ReportError('The browser took too long to make the PDF. Try again, or use "Print or save as PDF".')
        if not out.is_file() or out.stat().st_size < 500:
            raise ReportError('The browser could not make the PDF. Use "Print or save as PDF" instead.')
        try:
            shutil.copyfile(out, dest)
        except PermissionError:
            raise ReportError(f'{dest.name} is open in another program. Close it and export again.')
        return str(dest)
    finally:
        shutil.rmtree(work, ignore_errors=True)
