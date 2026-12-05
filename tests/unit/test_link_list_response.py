import unittest
from datetime import datetime, timedelta, timezone

from shortener.link_list_response import serialize_link_list


class LinkListResponseTests(unittest.TestCase):
    def test_serialize_link_list_preserves_stored_url_and_serializes_timestamp_in_utc(self):
        target_url = 'https://Example.COM:443/a%2fb?z=one+two&x=%2f&x=%2F#Part'
        created_at = datetime(2025, 1, 2, 1, 4, 5, tzinfo=timezone(timedelta(hours=5, minutes=30)))
        response = serialize_link_list([('aB9', target_url, created_at)])

        self.assertEqual(set(response), {'items'})
        self.assertIsInstance(response['items'], list)
        item, = response['items']
        self.assertEqual(set(item), {'code', 'targetUrl', 'createdAt'})
        self.assertEqual(item['code'], 'aB9')
        self.assertEqual(item['targetUrl'], target_url)
        timestamp = item['createdAt']
        self.assertIsInstance(timestamp, str)
        self.assertTrue(timestamp.endswith(('Z', '+00:00')))
        self.assertEqual(timestamp[10], 'T')
        self.assertEqual(
            datetime.fromisoformat(timestamp.replace('Z', '+00:00')),
            datetime(2025, 1, 1, 19, 34, 5, tzinfo=timezone.utc),
        )

    def test_serialize_link_list_returns_empty_items_array(self):
        self.assertEqual(serialize_link_list([]), {'items': []})
