import json
from pathlib import Path
import tempfile
import unittest

from stock_activity import build_stock_activity, export_stock_activity


class StockActivityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def row(self, code, quantity):
        return {'股票代號': code, '股票名稱': code + ' 測試股', '股數': quantity, '持股比例': '5%'}

    def fund(self, date, quantities, **metadata):
        return {'name': '測試 ETF', 'date': date, 'status': 'fresh',
                'source_kind': 'official', 'date_basis': 'issuer',
                'stocks': [self.row(code, quantity) for code, quantity in quantities.items()], **metadata}

    def write(self, date, funds, latest=False):
        target = self.root / 'etf' / ('all_stocks.json' if latest else f'all_stocks_{date}.json')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps({'date': date, 'etfs': funds}), encoding='utf-8')

    def test_window_includes_first_day_baseline_and_keeps_both_directions(self):
        # June 2..July 1 inclusive: changes on June 1 must not be counted.
        self.write('20260531', {'00980A': self.fund('20260531', {'2330': 9000})})
        self.write('20260601', {'00980A': self.fund('20260601', {'2330': 1000})})
        self.write('20260602', {'00980A': self.fund('20260602', {'2330': 3000, '2454': 500})})
        self.write('20260701', {'00980A': self.fund('20260701', {'2330': 2000})}, latest=True)
        result = build_stock_activity(self.root)
        self.assertEqual(result['start_date'], '20260602')
        stocks = {stock['code']: stock for stock in result['stocks']}
        self.assertEqual(stocks['2330']['added_shares'], 2000)
        self.assertEqual(stocks['2330']['reduced_shares'], 1000)
        self.assertEqual(stocks['2330']['added_count'], 1)
        self.assertEqual(stocks['2454']['events'][0]['kind'], 'exit')
        self.assertEqual(stocks['2454']['events'][1]['kind'], 'new')
        self.assertEqual(stocks['2330']['events'][0]['previous_date'], '20260602')

    def test_duplicate_disclosure_dates_are_corrected_without_extra_trades(self):
        self.write('20260601', {'00980A': self.fund('20260601', {'2330': 1000})})
        self.write('20260602', {'00980A': self.fund('20260602', {'2330': 2000})})
        self.write('20260603', {'00980A': self.fund('20260602', {'2330': 2500})})
        self.write('20260604', {'00980A': self.fund('20260602', {'2330': 2500})}, latest=True)
        stock = build_stock_activity(self.root)['stocks'][0]
        self.assertEqual(stock['added_shares'], 1500)
        self.assertEqual(stock['added_count'], 1)
        self.assertEqual(stock['events'][0]['date'], '20260602')

    def test_stale_copies_unknown_quantities_and_source_changes_are_excluded(self):
        self.write('20260601', {'00980A': self.fund('20260601', {'2330': 1000})})
        self.write('20260602', {'00980A': self.fund('20260602', {'2330': 9000}, status='stale')})
        self.write('20260603', {'00980A': self.fund('20260603', {'2330': 9000}, source_kind='backup')})
        self.write('20260604', {'00980A': self.fund('20260604', {'2330': None}, source_kind='backup')})
        self.write('20260605', {'00980A': self.fund('20260605', {'2330': 2000}, source_kind='backup')}, latest=True)
        result = build_stock_activity(self.root)
        self.assertEqual(result['event_count'], 0)
        self.assertEqual(result['stocks'], [])
        self.assertGreaterEqual(result['coverage'][0]['excluded_days'], 3)

    def test_two_etfs_canonical_taiwan_codes_and_foreign_units(self):
        self.write('20260601', {
            '00980A': self.fund('20260601', {'2330': 1000, 'AAPL': 50}),
            '00982A': self.fund('20260601', {'2330 TT': 2000})})
        self.write('20260602', {
            '00980A': self.fund('20260602', {'2330': 2000, 'AAPL': 100}),
            '00982A': self.fund('20260602', {'2330 TT': 2500})}, latest=True)
        stocks = {row['code']: row for row in build_stock_activity(self.root)['stocks']}
        self.assertEqual(stocks['2330']['added_shares'], 1500)
        self.assertEqual(stocks['2330']['added_etfs'], 2)
        self.assertEqual(stocks['2330']['added_count'], 2)
        self.assertEqual(stocks['2330']['events'][0]['delta_lots'], 1)
        self.assertIsNone(stocks['AAPL']['lot_size'])
        self.assertIsNone(stocks['AAPL']['events'][0]['delta_lots'])

    def test_unchanged_weekend_and_unavailable_fund_report_coverage(self):
        self.write('20260601', {'00980A': self.fund('20260601', {'2330': 1000})})
        self.write('20260602', {'00980A': self.fund('20260602', {'2330': '1,000'}),
                              '00419A': self.fund('20260602', {}, status='unavailable')}, latest=True)
        result = build_stock_activity(self.root)
        self.assertEqual(result['stocks'], [])
        self.assertEqual(result['fund_count'], 2)
        coverage = {row['etf_code']: row for row in result['coverage']}
        self.assertEqual(coverage['00980A']['unchanged_days'], 1)
        self.assertIsNone(coverage['00419A']['first_date'])

    def test_code_format_change_is_not_a_sale_and_repurchase(self):
        self.write('20260601', {'00980A': self.fund('20260601', {'2330 TT': 1000})})
        self.write('20260602', {'00980A': self.fund('20260602', {'2330': 1000})}, latest=True)
        result = build_stock_activity(self.root)
        self.assertEqual(result['event_count'], 0)
        self.assertEqual(result['coverage'][0]['unchanged_days'], 1)

    def test_no_baseline_does_not_treat_every_holding_as_a_purchase(self):
        self.write('20260602', {'00980A': self.fund('20260602', {'2330': 1000})}, latest=True)
        result = build_stock_activity(self.root)
        self.assertEqual(result['event_count'], 0)
        path = export_stock_activity(self.root / 'export', self.root)
        self.assertEqual(json.loads(path.read_text(encoding='utf-8')), result)

    def test_future_snapshot_and_corrupt_archive_are_not_trades(self):
        self.write('20260601', {'00980A': self.fund('20260601', {'2330': 1000})})
        self.write('20260603', {'00980A': self.fund('20260603', {'2330': 99999})})
        self.write('20260602', {'00980A': self.fund('20260602', {'2330': 2000})}, latest=True)
        (self.root / 'etf/all_stocks_20260531.json').write_text('{invalid', encoding='utf-8')
        result = build_stock_activity(self.root)
        self.assertEqual(result['event_count'], 1)
        self.assertEqual(result['stocks'][0]['added_shares'], 1000)
        self.assertEqual(len(result['unreadable_archives']), 1)

