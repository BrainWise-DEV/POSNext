import { afterEach, describe, expect, it, vi } from "vitest";
import { CoalescingMutex } from "../mutex";
import {
	checkoutKeyPayload,
	createSubmitRequestTracker,
	existingSaleMismatch,
	isSubmitTimeoutError,
	randomUuid,
} from "../submitRequestId";

const counter = () => {
	let n = 0;
	return () => `id-${++n}`;
};

describe("createSubmitRequestTracker", () => {
	it("reuses the key for an identical payload (retry after a timeout)", () => {
		const t = createSubmitRequestTracker(counter());
		const payload = { items: [{ item_code: "A", qty: 1 }], customer: "C" };
		const first = t.idFor(payload);
		expect(t.idFor({ ...payload })).toBe(first);
	});

	it("keeps the key when the cart is edited, and says it was edited", () => {
		const t = createSubmitRequestTracker(counter());
		const first = t.idFor({ items: [{ item_code: "A", qty: 1 }] });
		expect(t.edited()).toBe(false);

		expect(t.idFor({ items: [{ item_code: "A", qty: 2 }] })).toBe(first);
		expect(t.edited()).toBe(true);
	});

	it("an edit drops the draft (it belongs to one payload) but not the key", () => {
		const t = createSubmitRequestTracker(counter());
		const first = t.idFor({ qty: 1 });
		t.rememberDraft({ name: "DRAFT-1" });
		t.idFor({ qty: 1 });
		expect(t.draft()).toEqual({ name: "DRAFT-1" });

		expect(t.idFor({ qty: 2 })).toBe(first);
		expect(t.draft()).toBeNull();
	});

	it("an unchanged cart is not an edit, however many times it is sent", () => {
		const t = createSubmitRequestTracker(counter());
		t.idFor({ qty: 1 });
		t.idFor({ qty: 1 });
		t.idFor({ qty: 1 });
		expect(t.edited()).toBe(false);
	});

	it("reset ends the session: new key, and no memory of earlier edits", () => {
		const t = createSubmitRequestTracker(counter());
		const first = t.idFor({ qty: 1 });
		t.idFor({ qty: 2 });
		t.reset();

		expect(t.edited()).toBe(false);
		expect(t.idFor({ qty: 1 })).not.toBe(first);
		expect(t.edited()).toBe(false);
	});

	it("rotates the key after reset (next sale)", () => {
		const t = createSubmitRequestTracker(counter());
		const payload = { items: [] };
		const first = t.idFor(payload);
		t.reset();
		expect(t.idFor(payload)).not.toBe(first);
	});

	it("generates a unique default key", () => {
		const a = createSubmitRequestTracker().idFor({ a: 1 });
		const b = createSubmitRequestTracker().idFor({ a: 1 });
		expect(a).toMatch(/^pos_online_/);
		expect(a).not.toBe(b);
	});
});

describe("submit timeout handling", () => {
	it("recognises the mutex timeout error", async () => {
		const mutex = new CoalescingMutex({ timeout: 20, name: "InvoiceSubmit" });
		let caught;
		try {
			await mutex.withLock(() => new Promise(() => {}));
		} catch (e) {
			caught = e;
		}
		expect(isSubmitTimeoutError(caught)).toBe(true);
		expect(caught.message).toContain("InvoiceSubmit: Operation timed out after 20ms");
	});

	it("does not treat other errors as timeouts", () => {
		expect(isSubmitTimeoutError(new Error("Insufficient stock"))).toBe(false);
		expect(isSubmitTimeoutError(null)).toBe(false);
	});

	it("lets a new submit start after a timeout (lock is released)", async () => {
		const mutex = new CoalescingMutex({ timeout: 20, name: "InvoiceSubmit" });
		await expect(mutex.withLock(() => new Promise(() => {}))).rejects.toThrow(/timed out/);
		expect(mutex.isLocked).toBe(false);
		await expect(mutex.withLock(async () => "ok")).resolves.toBe("ok");
	});
});

describe("checkoutKeyPayload (what identifies a checkout)", () => {
	const invoiceData = {
		customer: "C1",
		items: [{ item_code: "A", qty: 2, rate: 10 }],
		payments: [{ mode_of_payment: "Cash", amount: 20 }],
		discount_amount: 0,
		receivable_account: "Debtors - X",
	};
	const submitData = {
		change_amount: 0,
		write_off_amount: 0,
		client_request_id: "ignored",
		redeemed_customer_credit: 5,
		customer_credit_dict: [
			{
				type: "Credit Note",
				credit_origin: "CN-1",
				credit_to_redeem: 5,
				available_credit: 40,
				total_credit: 40,
			},
		],
	};
	const key = (inv, sub) =>
		createSubmitRequestTracker(counter()).idFor(checkoutKeyPayload(inv, sub));
	// True when the second payload is not seen as an edit of the first
	const keysMatch = (inv2, sub2) => {
		const t = createSubmitRequestTracker(counter());
		t.idFor(checkoutKeyPayload(invoiceData, submitData));
		t.idFor(checkoutKeyPayload(inv2, sub2));
		return !t.edited();
	};

	it("is not seen as an edit by fields the server never reads or by refetched credit values", () => {
		expect(keysMatch({ ...invoiceData, receivable_account: "Other - X" }, submitData)).toBe(
			true
		);
		expect(keysMatch({ ...invoiceData, receivable_account: undefined }, submitData)).toBe(
			true
		);
		expect(keysMatch(invoiceData, { ...submitData, change_amount: 3 })).toBe(true);
		expect(
			keysMatch(invoiceData, {
				...submitData,
				customer_credit_dict: [
					{
						...submitData.customer_credit_dict[0],
						available_credit: 12,
						total_credit: 12,
					},
				],
			})
		).toBe(true);
	});

	it("is seen as an edit by every field the server does read", () => {
		const changed = [
			[{ ...invoiceData, customer: "C2" }, submitData],
			[{ ...invoiceData, items: [{ item_code: "A", qty: 3, rate: 10 }] }, submitData],
			[{ ...invoiceData, payments: [{ mode_of_payment: "Card", amount: 20 }] }, submitData],
			[{ ...invoiceData, discount_amount: 1 }, submitData],
			[invoiceData, { ...submitData, write_off_amount: 1 }],
			[invoiceData, { ...submitData, redeemed_customer_credit: 6 }],
			[
				invoiceData,
				{
					...submitData,
					customer_credit_dict: [
						{ ...submitData.customer_credit_dict[0], credit_to_redeem: 4 },
					],
				},
			],
			[
				invoiceData,
				{
					...submitData,
					customer_credit_dict: [
						{ ...submitData.customer_credit_dict[0], credit_origin: "CN-2" },
					],
				},
			],
		];
		for (const [inv, sub] of changed) expect(keysMatch(inv, sub)).toBe(false);
	});

	it("handles a submit without credit rows and missing input", () => {
		expect(key(invoiceData, { write_off_amount: 0 })).toBeTruthy();
		expect(() => checkoutKeyPayload(undefined, undefined)).not.toThrow();
	});
});

describe("randomUuid", () => {
	afterEach(() => {
		vi.unstubAllGlobals();
	});

	const V4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

	it("works where crypto.randomUUID does not exist (a POS served over plain http)", () => {
		vi.stubGlobal("crypto", {
			getRandomValues: (bytes) => {
				bytes.fill(0xab);
				return bytes;
			},
		});
		expect(randomUuid()).toMatch(V4);
	});

	it("works with no crypto at all, and gives different values", () => {
		vi.stubGlobal("crypto", undefined);
		const a = randomUuid();
		expect(a).toMatch(V4);
		expect(randomUuid()).not.toBe(a);
	});

	it("uses the native one when present, and the default key stays within the key limit", () => {
		expect(randomUuid()).toMatch(V4);
		const key = createSubmitRequestTracker().idFor({ a: 1 });
		expect(key.length).toBeLessThanOrEqual(137);
	});
});

describe("draftKey (one server draft slot per payload of a cart session)", () => {
	it("is the checkout key plus the number of the payload, starting at 0", () => {
		const t = createSubmitRequestTracker(counter());
		const key = t.idFor({ qty: 1 });

		expect(t.draftKey()).toBe(`${key}:d0`);
	});

	it("an edited cart gets the next slot, and going back finds the earlier one again", () => {
		const t = createSubmitRequestTracker(counter());
		const key = t.idFor({ qty: 1 });
		t.idFor({ qty: 2 });
		expect(t.draftKey()).toBe(`${key}:d1`);
		t.idFor({ qty: 3 });
		expect(t.draftKey()).toBe(`${key}:d2`);

		t.idFor({ qty: 1 });
		expect(t.draftKey()).toBe(`${key}:d0`);
	});

	it("sending the same payload again keeps the slot", () => {
		const t = createSubmitRequestTracker(counter());
		const key = t.idFor({ qty: 1 });
		t.idFor({ qty: 1 });
		expect(t.draftKey()).toBe(`${key}:d0`);
	});

	it("is null before the first submit and after reset, and the default key leaves room for it", () => {
		const t = createSubmitRequestTracker();
		expect(t.draftKey()).toBeNull();
		t.idFor({ a: 1 });
		expect(t.draftKey()).toMatch(/^pos_online_[0-9a-f-]{36}:d0$/);
		expect(t.draftKey().length).toBeLessThanOrEqual(140);
		t.reset();
		expect(t.draftKey()).toBeNull();
	});
});

describe("existingSaleMismatch", () => {
	const duplicate = (grand_total) => ({ name: "RET-1", grand_total, duplicate_prevented: true });

	it("is false for anything that is not an edited cart meeting an existing sale", () => {
		expect(existingSaleMismatch(duplicate(-30), 20, false)).toBe(false); // unedited: same sale
		expect(existingSaleMismatch({ name: "X", grand_total: -30 }, 20, true)).toBe(false); // not a duplicate
		expect(existingSaleMismatch(null, 20, true)).toBe(false);
		expect(existingSaleMismatch(duplicate(undefined), 20, true)).toBe(false);
	});

	it("compares sizes, so a return's negative total matches the positive total on screen", () => {
		expect(existingSaleMismatch(duplicate(-30), 30, true)).toBe(false);
		expect(existingSaleMismatch(duplicate(-30), 20, true)).toBe(true);
		expect(existingSaleMismatch(duplicate(20), -20, true)).toBe(false);
	});

	it("allows a rounding difference", () => {
		expect(existingSaleMismatch(duplicate(-30.004), 30, true)).toBe(false);
		expect(existingSaleMismatch(duplicate(-30.02), 30, true)).toBe(true);
	});
});
