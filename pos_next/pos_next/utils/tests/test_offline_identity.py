"""Pure identity checks; runnable without a Frappe site."""

import importlib.util
import json
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[3] / "api" / "offline_identity.py"
spec = importlib.util.spec_from_file_location("offline_identity", MODULE_PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
print("Python identity module:", module.__file__)
_number = module._number
identity_hash = module.identity_hash
sale_facts = module.sale_facts
verify_offline_identity = module.verify_offline_identity


class TestOfflineIdentity(unittest.TestCase):
	def setUp(self):
		self.fixture = json.loads(Path(__file__).with_name("offline_identity_fixture.json").read_text())

	def test_shared_arabic_fraction_fixture(self):
		fixture = self.fixture
		for case in fixture["numbers"]:
			with self.subTest(value=case["value"]):
				self.assertEqual(_number(case["value"]), case["text"])
		self.assertEqual(sale_facts(fixture["sale"]), json.loads(fixture["text"])[1])
		self.assertEqual(fixture["offline_id"], f'{fixture["nonce"]}-{identity_hash(fixture["text"])}')
		verify_offline_identity(fixture["offline_id"], fixture["text"], fixture["sale"])

	def test_changed_sale_and_missing_text_are_conflicts(self):
		fixture = self.fixture
		for change in ({"grand_total": 99}, {"customer": "Other"},
		               {"payments": [{"mode_of_payment": "Card", "amount": 12.5}]},
		               {"items": [{"item_code": "Other", "qty": 1}]}):
			with self.subTest(change=change), self.assertRaisesRegex(ValueError, "OFFLINE_IDENTITY_CONFLICT"):
				verify_offline_identity(fixture["offline_id"], fixture["text"], {**fixture["sale"], **change})
		with self.assertRaisesRegex(ValueError, "OFFLINE_IDENTITY_REQUIRED"):
			verify_offline_identity(fixture["offline_id"], None, fixture["sale"])
		with self.assertRaisesRegex(ValueError, "OFFLINE_IDENTITY_CONFLICT"):
			verify_offline_identity(fixture["nonce"] + "-00000000000000000000", fixture["text"], fixture["sale"])

	def test_legacy_ids_remain_accepted(self):
		verify_offline_identity(self.fixture["nonce"], None, self.fixture["sale"])


if __name__ == "__main__":
	unittest.main()
