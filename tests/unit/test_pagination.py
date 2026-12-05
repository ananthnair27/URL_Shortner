import unittest
from urllib.parse import parse_qs

from shortener.api import _QueryValues
from shortener.pagination import InvalidPagination, parse_pagination


class PaginationTests(unittest.TestCase):
    def test_parse_pagination_accepts_defaults_bounds_and_leading_zeros(self):
        for label, query, expected in (
            ('defaults', '', (20, 0)),
            ('min-limit', 'limit=1', (1, 0)),
            ('max-limit', 'limit=100', (100, 0)),
            ('min-offset', 'offset=0', (20, 0)),
            ('max-offset', 'offset=2147483647', (20, 2147483647)),
            ('leading-zeros', 'limit=00002&offset=00003', (2, 3)),
            ('long-leading-zeros', 'limit=' + '0' * 5000 + '1&offset=' + '0' * 5000, (1, 0)),
        ):
            with self.subTest(case=label):
                self.assertEqual(parse_pagination(_QueryValues(parse_qs(query, keep_blank_values=True))), expected)

    def test_parse_pagination_rejects_invalid_decoded_values(self):
        for name in ('limit', 'offset'):
            for label, value in (
                ('empty', ''), ('negative', '-1'), ('explicit-plus', '+1'),
                ('fractional', '1.5'), ('letters', 'abc'), ('exponent', '1e1'),
                ('underscore', '1_0'), ('leading-space', ' 1'), ('trailing-newline', '1\n'),
                ('arabic-indic-digit', '١'), ('fullwidth-digit', '１'),
                ('overflow-sized', '1' + '0' * 4999),
            ):
                with self.subTest(name=name, case=label), self.assertRaises(InvalidPagination):
                    parse_pagination(_QueryValues({name: [value]}))

    def test_parse_pagination_rejects_duplicates_and_out_of_range_values(self):
        for query in (
            'limit=1&limit=1', 'limit=1&limit=2', 'offset=0&offset=0',
            'offset=0&offset=1', 'limit=0', 'limit=101', 'offset=2147483648',
        ):
            with self.subTest(query=query), self.assertRaises(InvalidPagination):
                parse_pagination(_QueryValues(parse_qs(query, keep_blank_values=True)))
