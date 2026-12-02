"""Thirty calendar days of comparable, per-ETF holdings changes.

Use the daily archive (which outlives the single-fund snapshot retention),
deduplicate issuer dates, and retain a baseline before the window.
"""
import datetime
import json
from pathlib import Path
import re

from etf_details import ROOT, compare_holdings, normalize_holdings, read_json, snapshot_signature


def valid_date(value):
    try:
        if not re.fullmatch(r'\d{8}', str(value)):
            return None
        return datetime.datetime.strptime(value, '%Y%m%d').date()
    except ValueError:
        return None


def canonical_code(code):
    return re.sub(r'^(\d{4,6})(?: TT|\.TW|\.TWO)$', r'\1', str(code or '').strip())


def build_stock_activity(root=ROOT):
    root = Path(root)
    latest = read_json(root / 'etf/all_stocks.json')
    end = valid_date(latest.get('date'))
    if end is None:
        raise ValueError('最新持股快照缺少有效日期')
    start = end - datetime.timedelta(days=29)
    start_key, end_key = start.strftime('%Y%m%d'), end.strftime('%Y%m%d')
    archives = []
    for path in (root / 'etf').glob('all_stocks_*.json'):
        date = valid_date(path.stem.removeprefix('all_stocks_'))
        if date is not None and date <= end:
            archives.append((date, path))
    archives.sort()
    before = [item for item in archives if item[0] < start]
    selected = before[-1:] + [item for item in archives if item[0] >= start]
    snapshots, names, unreadable = {}, {}, []

    def collect(payload, observed):
        if not isinstance(payload, dict) or not isinstance(payload.get('etfs'), dict):
            raise ValueError('持股封存格式不完整')
        for code, info in payload.get('etfs', {}).items():
            if not isinstance(info, dict):
                continue
            names[code] = info.get('name') or code
            rows = info.get('stocks')
            if (info.get('status', 'fresh') != 'fresh' or not isinstance(rows, list) or not rows
                    or not all(isinstance(row, dict) for row in rows)):
                continue
            date = valid_date(info.get('date', observed))
            if date is None or date > end:
                continue
            key = date.strftime('%Y%m%d')
            rows = [{**row, '股票代號': canonical_code(row.get('股票代號'))} for row in rows]
            # A later observation of the same issuer date is a correction, not
            # an additional daily transaction. Metadata precedes legacy defaults.
            source = tuple(sorted({(row.get('_source_kind', info.get('source_kind', 'official')),
                row.get('_date_basis') or info.get('date_basis') or
                ('issuer' if row.get('_source_kind', info.get('source_kind')) == 'backup' else 'crawl_date')) for row in rows}))
            snapshots.setdefault(code, {})[key] = (rows, source)

    for date, path in selected:
        try:
            collect(read_json(path), date.strftime('%Y%m%d'))
        except (OSError, ValueError, TypeError):
            unreadable.append(path.name)
    collect(latest, end_key)

    stocks, coverage = {}, []
    for etf_code, daily in sorted(snapshots.items()):
        previous = None
        stats = {'etf_code': etf_code, 'etf_name': names[etf_code],
                 'first_date': min(daily), 'last_date': max(daily),
                 'compared_days': 0, 'unchanged_days': 0, 'excluded_days': 0}
        for date, (rows, source) in sorted(daily.items()):
            holdings = normalize_holdings(rows)
            signature = snapshot_signature(rows)
            if date >= start_key:
                if previous is None or source != previous['source']:
                    stats['excluded_days'] += 1
                elif signature == previous['signature']:
                    stats['unchanged_days'] += 1
                else:
                    comparable, changes = compare_holdings(holdings, previous['holdings'])
                    if not comparable:
                        stats['excluded_days'] += 1
                    else:
                        stats['compared_days' if changes else 'unchanged_days'] += 1
                        for change in changes:
                            stock_code = change['code']
                            stock = stocks.setdefault(stock_code, {'code': stock_code, 'name': change['name'],
                                'lot_size': change['lot_size'], 'added_shares': 0, 'reduced_shares': 0,
                                'added_count': 0, 'reduced_count': 0, 'events': []})
                            direction = 'added' if change['delta_shares'] > 0 else 'reduced'
                            stock[direction + '_shares'] += abs(change['delta_shares'])
                            stock[direction + '_count'] += 1
                            stock['name'] = change['name'] or stock['name']
                            stock['events'].append({'date': date, 'previous_date': previous['date'],
                                'etf_code': etf_code, 'etf_name': names[etf_code],
                                'previous_shares': change['previous_shares'], 'shares': change['shares'],
                                'delta_shares': change['delta_shares'], 'delta_lots': change['delta_lots'],
                                'date_basis': source[0][1] if len(source) == 1 else 'mixed',
                                'kind': 'new' if change['previous_shares'] == 0 else
                                        'exit' if change['shares'] == 0 else
                                        'increase' if direction == 'added' else 'decrease'})
            previous = {'date': date, 'holdings': holdings, 'signature': signature, 'source': source}
        coverage.append(stats)
    for code, info in latest.get('etfs', {}).items():
        if code not in snapshots:
            coverage.append({'etf_code': code, 'etf_name': info.get('name') or code,
                'first_date': None, 'last_date': None, 'compared_days': 0,
                'unchanged_days': 0, 'excluded_days': 1})
    for stock in stocks.values():
        for direction, positive in (('added', True), ('reduced', False)):
            stock[direction + '_etfs'] = len({event['etf_code'] for event in stock['events']
                if (event['delta_shares'] > 0) == positive})
        stock['events'].sort(key=lambda event: (event['date'], abs(event['delta_shares']), event['etf_code']), reverse=True)
    return {'window_days': 30, 'start_date': start_key, 'end_date': end_key,
            'updated_at': latest.get('updated_at'), 'fund_count': len(latest.get('etfs', {})),
            'event_count': sum(len(stock['events']) for stock in stocks.values()),
            'coverage': coverage, 'unreadable_archives': unreadable,
            'note': '依持股快照計算，非實際成交紀錄；日期為官方基準日或抓取日。重複資料、來源切換及缺少有效股數不計入；跨日缺口以兩次快照區間顯示。',
            'stocks': sorted(stocks.values(), key=lambda stock: (-(stock['added_shares'] + stock['reduced_shares']), stock['code']))}


def export_stock_activity(directory, root=ROOT):
    path = Path(directory) / 'stock_activity_30d.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(build_stock_activity(root), ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
    return path


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--export', required=True)
    args = parser.parse_args()
    print(export_stock_activity(args.export))
