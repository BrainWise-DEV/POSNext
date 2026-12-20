import unittest
from unittest.mock import MagicMock, patch

import frappe

from pos_next.api.invoices import _read_committed


class TestReadCommitted(unittest.TestCase):
	def test_active_driver_returns_dict_rows(self):
		query = MagicMock()
		query.walk.return_value = ("SELECT %s AS item_code, %s AS returned_qty", ("ITEM-1", 2))
		rows = _read_committed(query)
		self.assertEqual(rows, [{"item_code": "ITEM-1", "returned_qty": 2}])
		self.assertIsInstance(rows[0], frappe._dict)
		self.assertEqual(rows[0].item_code, "ITEM-1")

	def test_pymysql_cursor_protocol_and_cleanup(self):
		import pymysql

		connection = MagicMock(spec=pymysql.connections.Connection)
		cursor = connection.cursor.return_value.__enter__.return_value
		cursor.description = (("item_code",), ("returned_qty",))
		cursor.fetchall.return_value = (("ITEM-1", 2), ("ITEM-2", 3))
		query = MagicMock()
		query.walk.return_value = ("SELECT item_code, returned_qty FROM returns WHERE parent = %s", ("INV-1",))
		with patch.object(frappe.db, "get_connection", return_value=connection):
			rows = _read_committed(query)
		self.assertEqual(rows, [dict(item_code="ITEM-1", returned_qty=2), dict(item_code="ITEM-2", returned_qty=3)])
		self.assertTrue(all(isinstance(row, frappe._dict) for row in rows))
		connection.autocommit.assert_called_once_with(True)
		cursor.execute.assert_called_once_with(*query.walk.return_value)
		connection.close.assert_called_once_with()

		connection.reset_mock()
		cursor.execute.side_effect = RuntimeError("query failed")
		with patch.object(frappe.db, "get_connection", return_value=connection):
			with self.assertRaisesRegex(RuntimeError, "query failed"):
				_read_committed(query)
		connection.close.assert_called_once_with()
