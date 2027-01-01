"""Original offline request identity; never compare a retried request to a server invoice."""

import json
import re
from decimal import Decimal, ROUND_HALF_UP, localcontext
from hashlib import sha256

ID_PATTERN = re.compile(r"^(pos_offline_[\w-]+)-([0-9a-f]{20})$")


def _number(value):
	try:
		number = float(value.strip() or 0) if isinstance(value, str) else float(value or 0)
		if not (-float("inf") < number < float("inf")):
			raise ValueError("Invalid offline sale number")
		with localcontext() as context:
			context.prec = 400  # A finite binary64 value needs at most 309 whole digits.
			rounded = Decimal(repr(number)).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
	except (TypeError, ValueError, OverflowError) as error:
		raise ValueError("Invalid offline sale number") from error
	return format(rounded, ".6f").rstrip("0").rstrip(".") if rounded else "0"


def _value(value):
	return str(value) if value is not None else ""


def _serials(value):
	return "\n".join(map(str, value)) if isinstance(value, list) else _value(value)


def sale_facts(sale):
	return [
		_value(sale.get("pos_profile")),
		_value(sale.get("posa_pos_opening_shift") or sale.get("pos_opening_shift")),
		_value(sale.get("customer")), bool(sale.get("is_return")),
		[[_value(item.get("item_code")), _value(item.get("uom")),
		  _number(item.get("qty", item.get("quantity"))), _number(item.get("rate")),
		  _number(item.get("discount_percentage")), _number(item.get("discount_amount")),
		  _serials(item.get("serial_no")), _value(item.get("batch_no"))]
		 for item in sale.get("items") or []],
		_number(sale.get("discount_amount")), _number(sale.get("additional_discount_percentage")),
		_number(sale.get("total_discount")), _value(sale.get("apply_discount_on")),
		[[_value(payment.get("mode_of_payment")), _number(payment.get("amount"))]
		 for payment in sale.get("payments") or []],
		_number(sale.get("grand_total")),
	]


def identity_hash(text):
	return sha256(text.encode("utf-8")).hexdigest()[:20]


def verify_offline_identity(offline_id, text, sale=None):
	"""Validate text, digest, and optional original request before any DB mutation."""
	if not text:
		if ID_PATTERN.fullmatch(offline_id or ""):
			raise ValueError("OFFLINE_IDENTITY_REQUIRED")
		return  # Legacy random IDs from already queued rows and open tabs.
	if not isinstance(text, str) or not ID_PATTERN.fullmatch(offline_id or ""):
		raise ValueError("OFFLINE_IDENTITY_CONFLICT")
	try:
		version, facts, nonce = json.loads(text)
		canonical = json.dumps([version, facts, nonce], ensure_ascii=False, separators=(",", ":"))
		if (version != 1 or canonical != text or offline_id != f"{nonce}-{identity_hash(text)}"
				or not str(nonce).startswith("pos_offline_")
				or (sale is not None and facts != sale_facts(sale))):
			raise ValueError("OFFLINE_IDENTITY_CONFLICT")
	except (TypeError, ValueError, KeyError) as error:
		raise ValueError("OFFLINE_IDENTITY_CONFLICT") from error
