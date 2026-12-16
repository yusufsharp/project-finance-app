"""Offline regression tests. Run with the dependencies from operations/requirements.txt."""
from datetime import datetime, timezone
from decimal import Decimal
from email.message import Message
from io import BytesIO
import json
import os
import unittest
from unittest.mock import Mock, patch

import redis

with patch.dict(os.environ, POSTGRES_PASSWORD="offline", DB_POOL_SIZE="0"):
    import server


class PayloadTest(unittest.TestCase):
    def parse(self, body):
        raw = body.encode()
        headers = Message()
        headers["Content-Type"] = "application/json"
        headers["Content-Length"] = str(len(raw))
        request = Mock(headers=headers, rfile=BytesIO(raw))
        value = server.OperationsHandler.read_payload(request)
        if value is None:
            self.assertEqual(request.respond.call_args.args[0], 400)
        return value

    def test_exact_amounts_and_default_kind(self):
        for text in ('"123.45"', '123.45', '0.01', '999999999999.99'):
            with self.subTest(amount=text):
                self.assertEqual(self.parse('{"amount":' + text + ',"category":" Кафе "}'),
                                 (Decimal(text.strip('"')), 'Кафе', 'expense'))

    def test_bad_values_are_rejected_before_sql(self):
        for raw in [
            '{"amount":123.45000000000000001,"category":"Кафе"}',
            '{"amount":999999999999.99001,"category":"Кафе"}',
            '{"amount":1,"category":"a\\u0000b"}',
            '{"amount":1,"category":"a\\ud800b"}',
            '{"amount":1,"category":' + '[' * 1200 + ']' * 1200 + '}',
        ]:
            with self.subTest(raw=raw[:64]):
                self.assertIsNone(self.parse(raw))


@patch.object(server, "cache")
class CacheTest(unittest.TestCase):
    identifier = "731fdf58-a285-44e1-9c73-f5663f43fa57"
    key = "operation:" + identifier
    row = dict(id=identifier, amount=Decimal("3.45"), kind="expense", category="Кафе",
               created_at=datetime(2026, 12, 16, tzinfo=timezone.utc))

    def setUp(self):
        self.conn = Mock()

    def read(self, pending, row):
        self.conn.execute.return_value.fetchone.side_effect = [(1,) if pending else None, row]
        return server.load_operation(self.conn, self.identifier)

    def test_failed_delete_records_invalidation_on_same_connection(self, cache):
        cache.delete.side_effect = redis.ConnectionError()
        server.invalidate(self.conn, self.identifier)
        statement, values = self.conn.execute.call_args.args
        self.assertIn("INSERT INTO pending_cache_deletes", statement)
        self.assertEqual(values, (self.identifier, server.CACHE_TTL))

    def test_repair_after_update_and_next_cache_hit(self, cache):
        current = server.serialize(self.row)
        self.assertEqual(self.read(True, self.row), (current, "database"))
        cache.get.assert_not_called()
        cache.setex.assert_called_once_with(self.key, server.CACHE_TTL, json.dumps(current))
        self.assertIn("DELETE FROM pending_cache_deletes", self.conn.execute.call_args.args[0])
        cache.get.return_value = json.dumps(current)
        self.assertEqual(self.read(False, None), (current, "cache"))

    def test_deleted_record_cannot_reappear(self, cache):
        self.assertEqual(self.read(True, None), (None, "database"))
        cache.get.assert_not_called()
        cache.delete.assert_called_once_with(self.key)
        self.assertIn("DELETE FROM pending_cache_deletes", self.conn.execute.call_args.args[0])

    def test_second_failure_keeps_marker(self, cache):
        cache.setex.side_effect = redis.ConnectionError()
        self.assertEqual(self.read(True, self.row), (server.serialize(self.row), "database"))
        self.assertNotIn("DELETE FROM pending_cache_deletes", str(self.conn.execute.call_args_list))

    def test_unavailable_cache_is_not_retried_on_fill(self, cache):
        cache.get.side_effect = redis.TimeoutError()
        self.assertEqual(self.read(False, self.row), (server.serialize(self.row), "database"))
        cache.setex.assert_not_called()

    def test_malformed_cache_entry_is_replaced(self, cache):
        cache.get.return_value = "broken"
        self.assertEqual(self.read(False, self.row), (server.serialize(self.row), "database"))
        cache.setex.assert_called_once()


if __name__ == "__main__":
    unittest.main()
