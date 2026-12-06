import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const resources = {};
const call = vi.fn();
const offline = vi.hoisted(() => ({ value: false }));

vi.mock("frappe-ui", () => ({
	createResource: ({ url }) => ({
		submit: (...args) => resources[url](...args),
		fetch: vi.fn(),
		reload: vi.fn(),
		data: null,
		error: null,
	}),
	call: vi.fn(),
}));
vi.mock("@/utils/apiWrapper", () => ({ call: (...args) => call(...args) }));
vi.mock("@/utils/offline", () => ({
	isOffline: () => offline.value,
	getCachedItem: vi.fn(),
}));
vi.mock("@/stores/serialNumber", () => ({
	useSerialNumberStore: () => ({ returnSerials: vi.fn() }),
}));

const { useInvoice } = await import("../useInvoice");
const { checkoutAttempts } = await import("@/utils/checkoutAttempts");

const DRAFT = { name: "ACC-SINV-DRAFT", docstatus: 0 };
const SUBMITTED = { name: "ACC-SINV-1", status: 1, grand_total: 20, paid_amount: 20 };

function newInvoiceWithCart() {
	const invoice = useInvoice();
	invoice.posProfile.value = "P1";
	invoice.customer.value = { name: "C1", customer_name: "C1" };
	invoice.invoiceItems.value = [
		{
			item_code: "A",
			item_name: "A",
			quantity: 2,
			rate: 10,
			price_list_rate: 10,
			uom: "Nos",
			warehouse: "W1",
		},
	];
	invoice.payments.value = [{ mode_of_payment: "Cash", amount: 20, type: "Cash" }];
	return invoice;
}

const submitCalls = () => resources["pos_next.api.invoices.submit_invoice"].mock.calls;
const requestIdOf = (callArgs) =>
	JSON.parse(callArgs[0].data ? JSON.stringify(callArgs[0].data) : "{}").client_request_id;

// A failure with no answer from the server makes the screen ask the server whether the sale exists.
// The server has no such sale, so the checkout ends with the original error and the cart stays.
const failsUnresolved = async (invoice, error) => {
	call.mockResolvedValue({ synced: false });
	const pending = invoice.submitInvoice();
	pending.catch(() => {});
	await vi.advanceTimersByTimeAsync(4 * 2500);
	await expect(pending).rejects.toBe(error);
};

describe("useInvoice submit gate and timeout recovery", () => {
	beforeEach(() => {
		setActivePinia(createPinia());
		useInvoice().resetInvoice(); // module-level checkout state (key, draft) is shared
		vi.useFakeTimers();
		offline.value = false;
		call.mockReset();
		resources["pos_next.api.invoices.update_invoice"] = vi.fn().mockResolvedValue(DRAFT);
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn().mockResolvedValue(SUBMITTED);
	});

	afterEach(() => {
		vi.useRealTimers();
	});

	it("a double-click is dropped, not re-run against the cleared cart", async () => {
		let finish;
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn(
			() =>
				new Promise((resolve) => {
					finish = () => resolve(SUBMITTED);
				})
		);
		const invoice = newInvoiceWithCart();

		const first = invoice.submitInvoice();
		await vi.advanceTimersByTimeAsync(0);
		const second = await invoice.submitInvoice();
		expect(second).toBeNull();

		finish();
		expect(await first).toEqual(SUBMITTED);
		await vi.advanceTimersByTimeAsync(0);

		expect(resources["pos_next.api.invoices.update_invoice"]).toHaveBeenCalledTimes(1);
		expect(submitCalls()).toHaveLength(1);
		expect(invoice.invoiceItems.value).toHaveLength(0);
	});

	it("after a timeout, finishes the checkout when the server already has the sale", async () => {
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn(() => new Promise(() => {}));
		call.mockResolvedValue({ synced: true, sales_invoice: "ACC-SINV-1", invoice: SUBMITTED });
		const invoice = newInvoiceWithCart();

		const pending = invoice.submitInvoice();
		await vi.advanceTimersByTimeAsync(60000);
		const result = await pending;

		expect(result).toEqual(SUBMITTED);
		expect(call).toHaveBeenCalledWith("pos_next.api.invoices.check_offline_invoice_synced", {
			offline_id: expect.stringMatching(/^pos_online_/),
		});
		expect(invoice.invoiceItems.value).toHaveLength(0); // sale completed: cart cleared
		expect(invoice.isSubmitting.value).toBe(false);
	});

	it("when the sale is not found, keeps the cart and a retry reuses the same key", async () => {
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn(() => new Promise(() => {}));
		call.mockResolvedValue({ synced: false });
		const invoice = newInvoiceWithCart();

		const pending = invoice.submitInvoice();
		pending.catch(() => {});
		await vi.advanceTimersByTimeAsync(60000 + 4 * 2500);
		await expect(pending).rejects.toMatchObject({ timeoutUnresolved: true });
		await expect(pending).rejects.toThrow(
			/Pressing pay again with the same cart will not create a duplicate/
		);

		expect(invoice.invoiceItems.value).toHaveLength(1); // nothing lost
		expect(invoice.isSubmitting.value).toBe(false); // cashier can retry

		const firstKey = requestIdOf(submitCalls()[0]);

		resources["pos_next.api.invoices.submit_invoice"].mockResolvedValueOnce(SUBMITTED);
		await invoice.submitInvoice();
		const retryKey = requestIdOf(submitCalls()[1]);

		expect(firstKey).toMatch(/^pos_online_/);
		expect(retryKey).toBe(firstKey);
	});

	it("an abandoned first request finishing later does not wipe a new cart", async () => {
		let finishFirst;
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockImplementationOnce(
				() =>
					new Promise((resolve) => {
						finishFirst = () => resolve(SUBMITTED);
					})
			)
			.mockImplementation(() => new Promise(() => {}));
		call.mockResolvedValue({ synced: false });
		const invoice = newInvoiceWithCart();

		const pending = invoice.submitInvoice();
		pending.catch(() => {});
		await vi.advanceTimersByTimeAsync(60000 + 4 * 2500);
		await expect(pending).rejects.toMatchObject({ timeoutUnresolved: true });

		finishFirst(); // the timed-out request completes afterwards
		await vi.advanceTimersByTimeAsync(0);

		expect(invoice.invoiceItems.value).toHaveLength(1); // cart not wiped by the stale request
	});
});

describe("useInvoice deadlock retry", () => {
	const deadlock = () =>
		Object.assign(new Error("Internal Server Error"), { exc_type: "QueryDeadlockError" });

	beforeEach(() => {
		setActivePinia(createPinia());
		useInvoice().resetInvoice();
		vi.useFakeTimers();
		offline.value = false;
		call.mockReset();
		resources["pos_next.api.invoices.update_invoice"] = vi.fn().mockResolvedValue(DRAFT);
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn().mockResolvedValue(SUBMITTED);
	});

	afterEach(() => {
		vi.useRealTimers();
	});

	it("a deadlock on the submit call is retried invisibly, with the same key", async () => {
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(deadlock())
			.mockResolvedValue(SUBMITTED);
		const invoice = newInvoiceWithCart();

		const pending = invoice.submitInvoice();
		await vi.advanceTimersByTimeAsync(2000);

		expect(await pending).toEqual(SUBMITTED);
		expect(submitCalls()).toHaveLength(2);
		expect(requestIdOf(submitCalls()[1])).toBe(requestIdOf(submitCalls()[0]));
		expect(resources["pos_next.api.invoices.update_invoice"]).toHaveBeenCalledTimes(1);
		expect(invoice.invoiceItems.value).toHaveLength(0);
	});

	it("a deadlock while creating the draft is retried too", async () => {
		resources["pos_next.api.invoices.update_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(deadlock())
			.mockResolvedValue(DRAFT);
		const invoice = newInvoiceWithCart();

		const pending = invoice.submitInvoice();
		await vi.advanceTimersByTimeAsync(2000);

		expect(await pending).toEqual(SUBMITTED);
		expect(resources["pos_next.api.invoices.update_invoice"]).toHaveBeenCalledTimes(2);
	});

	it("keeps failing deadlocks visible after 3 attempts and keeps the cart", async () => {
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn().mockRejectedValue(deadlock());
		const invoice = newInvoiceWithCart();

		const pending = invoice.submitInvoice();
		pending.catch(() => {});
		await vi.advanceTimersByTimeAsync(5000);

		await expect(pending).rejects.toMatchObject({ exc_type: "QueryDeadlockError" });
		expect(submitCalls()).toHaveLength(3);
		expect(invoice.invoiceItems.value).toHaveLength(1);
		expect(invoice.isSubmitting.value).toBe(false);
	});

	it("an ambiguous failure (no answer from the server) is not auto-retried, and a manual retry reuses the key", async () => {
		// The request may or may not have been committed: only a human retry, carrying the
		// same key so the server returns the existing invoice if it was, is allowed.
		const networkError = new Error("Failed to fetch");
		call.mockResolvedValue({ synced: false });
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(networkError)
			.mockResolvedValue(SUBMITTED);
		const invoice = newInvoiceWithCart();

		const pending = invoice.submitInvoice();
		pending.catch(() => {});
		await vi.advanceTimersByTimeAsync(4 * 2500); // the server is asked, and has no sale
		await expect(pending).rejects.toBe(networkError);
		expect(submitCalls()).toHaveLength(1); // not repeated behind the cashier's back
		expect(invoice.invoiceItems.value).toHaveLength(1); // cart intact
		expect(invoice.isSubmitting.value).toBe(false);

		expect(await invoice.submitInvoice()).toEqual(SUBMITTED); // the cashier presses pay again
		expect(requestIdOf(submitCalls()[1])).toBe(requestIdOf(submitCalls()[0]));
	});

	it("a second click while a deadlock retry is waiting is dropped, not sent", async () => {
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(deadlock())
			.mockResolvedValue(SUBMITTED);
		const invoice = newInvoiceWithCart();

		const first = invoice.submitInvoice();
		await vi.advanceTimersByTimeAsync(10); // first attempt failed, retry delay running
		expect(await invoice.submitInvoice()).toBeNull(); // double click during the backoff
		await vi.advanceTimersByTimeAsync(2000);

		expect(await first).toEqual(SUBMITTED);
		expect(submitCalls()).toHaveLength(2); // one failed attempt + one retry, nothing extra
		expect(resources["pos_next.api.invoices.update_invoice"]).toHaveBeenCalledTimes(1);
	});

	it("a lock wait timeout (1205) is not retried automatically, keeps the cart, and the manual retry reuses the key", async () => {
		const timeout = Object.assign(
			new Error("(1205, 'Lock wait timeout exceeded; try restarting transaction')"),
			{ exc_type: "QueryTimeoutError" }
		);
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(timeout)
			.mockResolvedValue(SUBMITTED);
		const invoice = newInvoiceWithCart();

		await expect(invoice.submitInvoice()).rejects.toBe(timeout);
		expect(submitCalls()).toHaveLength(1); // not repeated: the blocker is probably still there
		expect(invoice.invoiceItems.value).toHaveLength(1);
		expect(invoice.isSubmitting.value).toBe(false);

		expect(await invoice.submitInvoice()).toEqual(SUBMITTED); // cashier presses pay again
		expect(requestIdOf(submitCalls()[1])).toBe(requestIdOf(submitCalls()[0]));
	});

	it("a manual retry of the same cart reuses the draft: no second draft, no second series lock", async () => {
		const netError = new Error("Failed to fetch");
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(netError)
			.mockResolvedValue(SUBMITTED);
		const invoice = newInvoiceWithCart();

		await failsUnresolved(invoice, netError);
		expect(await invoice.submitInvoice()).toEqual(SUBMITTED); // cashier presses pay again, same cart

		expect(resources["pos_next.api.invoices.update_invoice"]).toHaveBeenCalledTimes(1);
		expect(submitCalls()).toHaveLength(2);
		expect(submitCalls()[1][0].invoice.name).toBe(DRAFT.name); // the first attempt's draft
		expect(requestIdOf(submitCalls()[1])).toBe(requestIdOf(submitCalls()[0]));
	});

	it("an edited cart gets a new draft but keeps the key, never the old draft", async () => {
		const netError = new Error("Failed to fetch");
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(netError)
			.mockResolvedValue(SUBMITTED);
		resources["pos_next.api.invoices.update_invoice"] = vi
			.fn()
			.mockResolvedValueOnce({ name: "DRAFT-1", docstatus: 0 })
			.mockResolvedValueOnce({ name: "DRAFT-2", docstatus: 0 });
		const invoice = newInvoiceWithCart();

		await failsUnresolved(invoice, netError);
		invoice.invoiceItems.value[0].quantity = 3; // the cashier changes the cart
		await invoice.submitInvoice();

		expect(resources["pos_next.api.invoices.update_invoice"]).toHaveBeenCalledTimes(2);
		expect(submitCalls()[1][0].invoice.name).toBe("DRAFT-2");
		// The first attempt may have committed: a new key would sell the basket twice
		expect(requestIdOf(submitCalls()[1])).toBe(requestIdOf(submitCalls()[0]));
	});

	it("after a completed sale the next sale starts with a fresh draft", async () => {
		resources["pos_next.api.invoices.update_invoice"] = vi
			.fn()
			.mockResolvedValueOnce({ name: "DRAFT-1", docstatus: 0 })
			.mockResolvedValueOnce({ name: "DRAFT-2", docstatus: 0 });
		const invoice = newInvoiceWithCart();

		await invoice.submitInvoice(); // success clears the cart and the checkout state
		const second = newInvoiceWithCart(); // the next sale, same items
		await second.submitInvoice();

		expect(resources["pos_next.api.invoices.update_invoice"]).toHaveBeenCalledTimes(2);
		expect(submitCalls()[1][0].invoice.name).toBe("DRAFT-2");
	});

	it("clearing the cart forgets the old draft and key, so an identical later cart is a new sale", async () => {
		const netError = new Error("Failed to fetch");
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(netError)
			.mockResolvedValue(SUBMITTED);
		resources["pos_next.api.invoices.update_invoice"] = vi
			.fn()
			.mockResolvedValueOnce({ name: "DRAFT-1", docstatus: 0 })
			.mockResolvedValueOnce({ name: "DRAFT-2", docstatus: 0 });
		const invoice = newInvoiceWithCart();

		await failsUnresolved(invoice, netError);
		invoice.resetInvoice(); // the cashier clears the cart ...
		const rebuilt = newInvoiceWithCart(); // ... and builds the very same cart again
		await rebuilt.submitInvoice();

		expect(resources["pos_next.api.invoices.update_invoice"]).toHaveBeenCalledTimes(2);
		expect(submitCalls()[1][0].invoice.name).toBe("DRAFT-2");
		expect(requestIdOf(submitCalls()[1])).not.toBe(requestIdOf(submitCalls()[0]));
	});

	it("other errors are not retried", async () => {
		const stock = Object.assign(new Error("1 units needed in"), {
			exc_type: "NegativeStockError",
		});
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn().mockRejectedValue(stock);
		const invoice = newInvoiceWithCart();

		await expect(invoice.submitInvoice()).rejects.toBe(stock);
		expect(submitCalls()).toHaveLength(1);
		expect(call).not.toHaveBeenCalled(); // a rolled-back request needs no recovery
	});
});

describe("useInvoice unknown outcomes", () => {
	const CHECK = "pos_next.api.invoices.check_offline_invoice_synced";
	const failWith = (error) => {
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn().mockRejectedValue(error);
	};

	beforeEach(() => {
		setActivePinia(createPinia());
		useInvoice().resetInvoice();
		vi.useFakeTimers();
		offline.value = false;
		call.mockReset();
		resources["pos_next.api.invoices.update_invoice"] = vi.fn().mockResolvedValue(DRAFT);
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn().mockResolvedValue(SUBMITTED);
	});

	afterEach(() => {
		vi.useRealTimers();
	});

	it("a network failure after the server committed completes the checkout from the server's record", async () => {
		failWith(new Error("Failed to fetch"));
		call.mockResolvedValue({ synced: true, sales_invoice: "ACC-SINV-1", invoice: SUBMITTED });
		const invoice = newInvoiceWithCart();

		expect(await invoice.submitInvoice()).toEqual(SUBMITTED);
		expect(call).toHaveBeenCalledWith(CHECK, {
			offline_id: expect.stringMatching(/^pos_online_/),
		});
		expect(submitCalls()).toHaveLength(1); // the sale was not sent again
		expect(invoice.invoiceItems.value).toHaveLength(0); // sale completed: cart cleared
	});

	it("every kind of unknown outcome is checked: no-JSON 502, 503, 504 and 500, and an unreadable body", async () => {
		for (const httpStatus of [502, 503, 504, 500]) {
			call.mockReset();
			call.mockResolvedValue({
				synced: true,
				sales_invoice: "ACC-SINV-1",
				invoice: SUBMITTED,
			});
			failWith(Object.assign(new Error("Bad Gateway"), { httpStatus }));
			const invoice = newInvoiceWithCart();

			expect(await invoice.submitInvoice()).toEqual(SUBMITTED);
			expect(call).toHaveBeenCalledWith(CHECK, expect.anything());
		}
	});

	it("when the sale is not on the server it keeps the cart and the key, and says the outcome is unknown", async () => {
		const networkError = new Error("Failed to fetch");
		failWith(networkError);
		call.mockResolvedValue({ synced: false });
		const invoice = newInvoiceWithCart();

		const pending = invoice.submitInvoice();
		pending.catch(() => {});
		await vi.advanceTimersByTimeAsync(4 * 2500);
		await expect(pending).rejects.toMatchObject({ outcomeUnknown: true });
		expect(networkError.timeoutUnresolved).toBeUndefined(); // that flag is for the screen's own limit
		expect(networkError.message).toMatch(/same cart will not create a duplicate/);
		expect(invoice.invoiceItems.value).toHaveLength(1);
		expect(invoice.isSubmitting.value).toBe(false);
	});

	it("a server answer with an exception type was rolled back and is never checked", async () => {
		for (const error of [
			Object.assign(new Error("rejected"), { exc_type: "ValidationError", httpStatus: 417 }),
			Object.assign(new Error("read only"), { exc_type: "InReadOnlyMode", httpStatus: 503 }),
			Object.assign(new Error("(1205, 'Lock wait timeout')"), {
				exc_type: "QueryTimeoutError",
				httpStatus: 500,
			}),
		]) {
			call.mockReset();
			failWith(error);
			const invoice = newInvoiceWithCart();

			await expect(invoice.submitInvoice()).rejects.toBe(error);
			expect(call).not.toHaveBeenCalled();
			expect(error.outcomeUnknown).toBeUndefined();
		}
	});

	it("an error raised by this screen itself is not mistaken for a network failure", async () => {
		const bug = new TypeError("Cannot read properties of undefined (reading 'name')");
		failWith(bug);
		const invoice = newInvoiceWithCart();

		await expect(invoice.submitInvoice()).rejects.toBe(bug);
		expect(call).not.toHaveBeenCalled();
	});

	it("offline, the server cannot be asked: the outcome stays unknown and the key is kept", async () => {
		offline.value = true;
		const networkError = new Error("Failed to fetch");
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(networkError)
			.mockResolvedValue(SUBMITTED);
		const invoice = newInvoiceWithCart();

		await expect(invoice.submitInvoice()).rejects.toMatchObject({ outcomeUnknown: true });
		expect(call).not.toHaveBeenCalled();
		expect(invoice.invoiceItems.value).toHaveLength(1);

		offline.value = false;
		expect(await invoice.submitInvoice()).toEqual(SUBMITTED);
		expect(requestIdOf(submitCalls()[1])).toBe(requestIdOf(submitCalls()[0]));
	});

	it("the screen's own timeout still releases the guard before it asks the server", async () => {
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn(() => new Promise(() => {}));
		call.mockResolvedValue({ synced: false });
		const invoice = newInvoiceWithCart();

		const pending = invoice.submitInvoice();
		pending.catch(() => {});
		await vi.advanceTimersByTimeAsync(60000);
		expect(invoice.isSubmitting.value).toBe(false);
		await vi.advanceTimersByTimeAsync(4 * 2500);
		await expect(pending).rejects.toMatchObject({
			timeoutUnresolved: true,
			outcomeUnknown: true,
		});
	});
});

describe("useInvoice default customer after a sale", () => {
	const DEFAULT_CUSTOMER = "pos_next.api.pos_profile.get_default_customer";

	beforeEach(() => {
		setActivePinia(createPinia());
		useInvoice().resetInvoice();
		vi.useFakeTimers();
		offline.value = false;
		call.mockReset();
		resources["pos_next.api.invoices.update_invoice"] = vi.fn().mockResolvedValue(DRAFT);
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn().mockResolvedValue(SUBMITTED);
		resources[DEFAULT_CUSTOMER] = vi.fn().mockResolvedValue({ customer: "C1" });
	});

	afterEach(() => {
		vi.useRealTimers();
	});

	it("a completed sale does not load the default customer itself: the cart clearing that follows does", async () => {
		const invoice = newInvoiceWithCart();

		await invoice.submitInvoice();

		expect(resources[DEFAULT_CUSTOMER]).not.toHaveBeenCalled();
	});

	it("a sale completed through the recovery check does not either", async () => {
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValue(new Error("Failed to fetch"));
		call.mockResolvedValue({ synced: true, sales_invoice: "ACC-SINV-1", invoice: SUBMITTED });
		const invoice = newInvoiceWithCart();

		await invoice.submitInvoice();

		expect(resources[DEFAULT_CUSTOMER]).not.toHaveBeenCalled();
	});

	it("clearing the cart still loads it once", async () => {
		const invoice = newInvoiceWithCart();

		await invoice.clearCart({ returnSerials: false });

		expect(resources[DEFAULT_CUSTOMER]).toHaveBeenCalledTimes(1);
	});

	it("a plain reset still loads it (every other caller is unchanged)", () => {
		const invoice = newInvoiceWithCart();

		invoice.resetInvoice();

		expect(resources[DEFAULT_CUSTOMER]).toHaveBeenCalledTimes(1);
	});
});

describe("useInvoice clearing the cart ends the checkout in progress", () => {
	beforeEach(() => {
		setActivePinia(createPinia());
		useInvoice().resetInvoice();
		vi.useFakeTimers();
		offline.value = false;
		call.mockReset();
		call.mockResolvedValue({ synced: false });
		resources["pos_next.api.invoices.update_invoice"] = vi.fn().mockResolvedValue(DRAFT);
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn().mockResolvedValue(SUBMITTED);
		resources["pos_next.api.pos_profile.get_default_customer"] = vi.fn().mockResolvedValue({});
	});

	afterEach(() => {
		vi.useRealTimers();
	});

	it("clearCart (the path the screen uses) gives an identical later cart a new key and a new draft", async () => {
		const netError = new Error("Failed to fetch");
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(netError)
			.mockResolvedValue(SUBMITTED);
		const invoice = newInvoiceWithCart();
		const pending = invoice.submitInvoice();
		pending.catch(() => {});
		await vi.advanceTimersByTimeAsync(4 * 2500);
		await expect(pending).rejects.toBe(netError);

		await invoice.clearCart({ returnSerials: false }); // the cashier abandons the cart
		const next = newInvoiceWithCart(); // an identical cart is built
		await next.submitInvoice();

		expect(resources["pos_next.api.invoices.update_invoice"]).toHaveBeenCalledTimes(2);
		expect(requestIdOf(submitCalls()[1])).not.toBe(requestIdOf(submitCalls()[0]));
	});

	it("clearCart deletes nothing on the server: no draft cleanup request is sent", async () => {
		const cleanup = vi.fn().mockResolvedValue({});
		resources["pos_next.api.invoices.cleanup_old_drafts"] = cleanup;
		const invoice = newInvoiceWithCart();

		await invoice.clearCart({ returnSerials: false });

		expect(cleanup).not.toHaveBeenCalled();
		expect(resources["pos_next.api.invoices.update_invoice"]).not.toHaveBeenCalled();
		expect(resources["pos_next.api.invoices.submit_invoice"]).not.toHaveBeenCalled();
		delete resources["pos_next.api.invoices.cleanup_old_drafts"];
	});

	it("the same cart pressed twice without clearing still reuses key and draft (unchanged)", async () => {
		const netError = new Error("Failed to fetch");
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(netError)
			.mockResolvedValue(SUBMITTED);
		const invoice = newInvoiceWithCart();
		const pending = invoice.submitInvoice();
		pending.catch(() => {});
		await vi.advanceTimersByTimeAsync(4 * 2500);
		await expect(pending).rejects.toBe(netError);

		await invoice.submitInvoice();

		expect(resources["pos_next.api.invoices.update_invoice"]).toHaveBeenCalledTimes(1);
		expect(requestIdOf(submitCalls()[1])).toBe(requestIdOf(submitCalls()[0]));
	});

	it("a refetched credit value between two presses of Pay does not change the key", async () => {
		const netError = new Error("Failed to fetch");
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(netError)
			.mockResolvedValue(SUBMITTED);
		const invoice = newInvoiceWithCart();
		const credit = (available) => ({
			mode_of_payment: "Customer Credit",
			amount: 5,
			is_customer_credit: true,
			credit_details: [
				{ type: "Credit Note", credit_origin: "CN-1", available_credit: available },
			],
		});
		invoice.payments.value = [
			{ mode_of_payment: "Cash", amount: 15, type: "Cash" },
			credit(40),
		];
		const pending = invoice.submitInvoice();
		pending.catch(() => {});
		await vi.advanceTimersByTimeAsync(4 * 2500);
		await expect(pending).rejects.toBe(netError);

		invoice.payments.value = [
			{ mode_of_payment: "Cash", amount: 15, type: "Cash" },
			credit(35), // refetched, now different
		];
		await invoice.submitInvoice();

		expect(requestIdOf(submitCalls()[1])).toBe(requestIdOf(submitCalls()[0]));
		expect(resources["pos_next.api.invoices.update_invoice"]).toHaveBeenCalledTimes(1);
	});
});

describe("useInvoice remembers sales whose outcome is unknown", () => {
	const unsettled = async () => (await checkoutAttempts.list("P1")).map((a) => a.key);

	beforeEach(async () => {
		setActivePinia(createPinia());
		useInvoice().resetInvoice();
		vi.useFakeTimers();
		offline.value = false;
		call.mockReset();
		call.mockResolvedValue({ synced: false });
		resources["pos_next.api.invoices.update_invoice"] = vi.fn().mockResolvedValue(DRAFT);
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn().mockResolvedValue(SUBMITTED);
		for (const key of await unsettled()) await checkoutAttempts.settle(key);
	});

	afterEach(() => {
		vi.useRealTimers();
	});

	it("an unresolved unknown outcome is recorded with the key the retry will carry", async () => {
		const netError = new Error("Failed to fetch");
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn().mockRejectedValue(netError);
		const invoice = newInvoiceWithCart();
		invoice.rebuildIncrementalCache(); // the screen adds items through addItem, which keeps totals
		const pending = invoice.submitInvoice();
		pending.catch(() => {});
		await vi.advanceTimersByTimeAsync(4 * 2500);
		await expect(pending).rejects.toBe(netError);

		const [saved] = await checkoutAttempts.list("P1");
		expect(saved.key).toBe(requestIdOf(submitCalls()[0]));
		expect(saved).toMatchObject({ posProfile: "P1", total: 20, itemCount: 1 });
	});

	it("clearing the cart keeps the unknown sale on the list", async () => {
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValue(new Error("Failed to fetch"));
		const invoice = newInvoiceWithCart();
		const pending = invoice.submitInvoice();
		pending.catch(() => {});
		await vi.advanceTimersByTimeAsync(4 * 2500);
		await pending.catch(() => {});

		await invoice.clearCart({ returnSerials: false });

		expect(await unsettled()).toHaveLength(1);
	});

	it("is settled when the retry finds the sale, and when the first request did complete", async () => {
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(new Error("Failed to fetch"))
			.mockResolvedValue(SUBMITTED);
		const invoice = newInvoiceWithCart();
		const pending = invoice.submitInvoice();
		pending.catch(() => {});
		await vi.advanceTimersByTimeAsync(4 * 2500);
		await pending.catch(() => {});
		expect(await unsettled()).toHaveLength(1);

		await invoice.submitInvoice(); // pressing pay again: same key, the server answers

		expect(await unsettled()).toEqual([]);
	});

	it("is not recorded when the recovery check finds the sale", async () => {
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValue(new Error("Failed to fetch"));
		call.mockResolvedValue({ synced: true, sales_invoice: "ACC-SINV-1", invoice: SUBMITTED });
		const invoice = newInvoiceWithCart();

		await invoice.submitInvoice();

		expect(await unsettled()).toEqual([]);
	});

	it("the key is written before the request goes out, so a tab that dies mid-sale is not forgotten", async () => {
		let during = null;
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn(async () => {
			during = await checkoutAttempts.list("P1");
			return SUBMITTED;
		});
		const invoice = newInvoiceWithCart();

		await invoice.submitInvoice();

		expect(during).toHaveLength(1);
		expect(during[0]).toMatchObject({ inFlight: true, posProfile: "P1" });
		expect(during[0].guardName).toMatch(/^pos_next:checkout:P1:/);
		expect(during[0].key).toBe(requestIdOf(submitCalls()[0]));
		expect(await unsettled()).toEqual([]); // and it is gone once the sale completed
	});

	it("an unknown outcome replaces the in-flight mark: from then on it is a sale to look for", async () => {
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValue(new Error("Failed to fetch"));
		const invoice = newInvoiceWithCart();
		const pending = invoice.submitInvoice();
		pending.catch(() => {});
		await vi.advanceTimersByTimeAsync(4 * 2500);
		await pending.catch(() => {});

		const rows = await checkoutAttempts.list("P1");
		expect(rows).toHaveLength(1);
		expect(rows[0].inFlight).toBe(false);
	});

	it("a refusal with an exception type means no sale: nothing is left to look for", async () => {
		for (const error of [
			Object.assign(new Error("rejected"), { exc_type: "ValidationError", httpStatus: 417 }),
			Object.assign(new Error("(1205, 'Lock wait timeout')"), {
				exc_type: "QueryTimeoutError",
				httpStatus: 500,
			}),
		]) {
			resources["pos_next.api.invoices.submit_invoice"] = vi.fn().mockRejectedValue(error);
			const invoice = newInvoiceWithCart();
			await expect(invoice.submitInvoice()).rejects.toBe(error);
		}

		expect(await unsettled()).toEqual([]);
	});

	it('"still being processed" is a refusal too, but the first request may yet commit: it stays', async () => {
		const stillRunning = Object.assign(
			new Error("This invoice is currently being processed. Please wait."),
			{ exc_type: "ValidationError", httpStatus: 417 }
		);
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValue(stillRunning);
		const invoice = newInvoiceWithCart();

		await expect(invoice.submitInvoice()).rejects.toBe(stillRunning);

		expect(await unsettled()).toHaveLength(1);
	});

	it("an error raised by the screen itself leaves the key too, to be asked about", async () => {
		const bug = new TypeError("Cannot read properties of undefined");
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn().mockRejectedValue(bug);
		const invoice = newInvoiceWithCart();

		await expect(invoice.submitInvoice()).rejects.toBe(bug);

		expect(await unsettled()).toHaveLength(1);
	});

	it("a sale that completes normally leaves nothing behind", async () => {
		await newInvoiceWithCart().submitInvoice();

		expect(await unsettled()).toEqual([]);
	});
});

describe("useInvoice an edited cart meets a sale that already exists", () => {
	const DUPLICATE = (grandTotal) => ({
		name: "ACC-SINV-1",
		status: 1,
		grand_total: grandTotal,
		paid_amount: grandTotal,
		duplicate_prevented: true,
	});

	beforeEach(async () => {
		setActivePinia(createPinia());
		useInvoice().resetInvoice();
		vi.useFakeTimers();
		offline.value = false;
		call.mockReset();
		call.mockResolvedValue({ synced: false });
		resources["pos_next.api.invoices.update_invoice"] = vi.fn().mockResolvedValue(DRAFT);
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn().mockResolvedValue(SUBMITTED);
		for (const row of await checkoutAttempts.list(null))
			await checkoutAttempts.settle(row.key);
	});

	afterEach(() => {
		vi.useRealTimers();
	});

	/** The first attempt ends unknown; the cashier then changes quantity to 3 (total 30). */
	async function editedAfterUnknown(secondAnswer) {
		const netError = new Error("Failed to fetch");
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(netError)
			.mockImplementation(secondAnswer);
		const invoice = newInvoiceWithCart();
		invoice.rebuildIncrementalCache();
		await failsUnresolved(invoice, netError);
		invoice.invoiceItems.value[0].quantity = 3;
		invoice.rebuildIncrementalCache();
		return invoice;
	}

	it("refuses to call it done when the sale that exists has a different total, and keeps the cart", async () => {
		const invoice = await editedAfterUnknown(async () => DUPLICATE(20));

		const error = await invoice.submitInvoice().catch((e) => e);

		expect(error.duplicateMismatch).toBe(true);
		expect(error.existingInvoice).toBe("ACC-SINV-1");
		expect(error.message).toMatch(/ACC-SINV-1.*earlier attempt.*clear the cart/);
		expect(invoice.invoiceItems.value).toHaveLength(1); // the cart is still there
		expect(invoice.invoiceItems.value[0].quantity).toBe(3);
	});

	it("keeps the key after a mismatch, so pressing pay again is answered the same way", async () => {
		const invoice = await editedAfterUnknown(async () => DUPLICATE(20));
		await invoice.submitInvoice().catch(() => {});

		await invoice.submitInvoice().catch(() => {});

		expect(requestIdOf(submitCalls()[2])).toBe(requestIdOf(submitCalls()[0]));
	});

	it("clearing the cart is the way out: the next sale has a new key", async () => {
		const invoice = await editedAfterUnknown(async () => DUPLICATE(20));
		await invoice.submitInvoice().catch(() => {});
		await invoice.clearCart({ returnSerials: false });

		const next = newInvoiceWithCart();
		await next.submitInvoice().catch(() => {});

		expect(requestIdOf(submitCalls().at(-1))).not.toBe(requestIdOf(submitCalls()[0]));
	});

	it("accepts it when the edited cart has the same total as the sale that exists", async () => {
		const invoice = await editedAfterUnknown(async () => DUPLICATE(30));

		await expect(invoice.submitInvoice()).resolves.toMatchObject({ name: "ACC-SINV-1" });
		expect(invoice.invoiceItems.value).toHaveLength(0);
	});

	it("does not compare an unchanged cart: a plain retry of the same basket is the same sale", async () => {
		const netError = new Error("Failed to fetch");
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(netError)
			.mockResolvedValue(DUPLICATE(25)); // the server's total differs (rounding, taxes)
		const invoice = newInvoiceWithCart();
		invoice.rebuildIncrementalCache();
		await failsUnresolved(invoice, netError);

		await expect(invoice.submitInvoice()).resolves.toMatchObject({ name: "ACC-SINV-1" });
	});

	it("an ordinary sale that is not a duplicate is never compared", async () => {
		const invoice = newInvoiceWithCart();
		invoice.rebuildIncrementalCache();
		invoice.invoiceItems.value[0].quantity = 3;
		await invoice.submitInvoice(); // submitted once, edited before: no earlier attempt

		expect(invoice.invoiceItems.value).toHaveLength(0);
	});

	it("the recovery check finding a sale for an edited cart is compared too", async () => {
		const netError = new Error("Failed to fetch");
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn().mockRejectedValue(netError);
		const invoice = newInvoiceWithCart();
		invoice.rebuildIncrementalCache();
		await failsUnresolved(invoice, netError);
		invoice.invoiceItems.value[0].quantity = 3;
		invoice.rebuildIncrementalCache();
		call.mockResolvedValue({
			synced: true,
			sales_invoice: "ACC-SINV-1",
			invoice: { name: "ACC-SINV-1", grand_total: 20 },
		});

		const error = await invoice.submitInvoice().catch((e) => e);

		expect(error.duplicateMismatch).toBe(true);
		expect(invoice.invoiceItems.value).toHaveLength(1);
	});

	it("the recovery check finding the sale for an unchanged cart finishes it as before", async () => {
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValue(new Error("Failed to fetch"));
		call.mockResolvedValue({
			synced: true,
			sales_invoice: "ACC-SINV-1",
			invoice: { name: "ACC-SINV-1", grand_total: 999 },
		});
		const invoice = newInvoiceWithCart();
		invoice.rebuildIncrementalCache();

		await expect(invoice.submitInvoice()).resolves.toMatchObject({ name: "ACC-SINV-1" });
	});
});

describe("useInvoice draft key", () => {
	const draftKeys = () =>
		resources["pos_next.api.invoices.update_invoice"].mock.calls.map(
			(c) => c[0].data.draft_key
		);

	beforeEach(() => {
		setActivePinia(createPinia());
		useInvoice().resetInvoice();
		vi.useFakeTimers();
		offline.value = false;
		call.mockReset();
		call.mockResolvedValue({ synced: false });
		resources["pos_next.api.invoices.update_invoice"] = vi.fn().mockResolvedValue(DRAFT);
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn().mockResolvedValue(SUBMITTED);
	});

	afterEach(() => {
		vi.useRealTimers();
	});

	it("the draft request carries the checkout key and slot 0", async () => {
		const invoice = newInvoiceWithCart();

		await invoice.submitInvoice();

		expect(draftKeys()).toEqual([`${requestIdOf(submitCalls()[0])}:d0`]);
	});

	it("an edited cart asks for the next slot under the same checkout key", async () => {
		const netError = new Error("Failed to fetch");
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(netError)
			.mockResolvedValue(SUBMITTED);
		const invoice = newInvoiceWithCart();
		await failsUnresolved(invoice, netError);
		invoice.invoiceItems.value[0].quantity = 3;

		await invoice.submitInvoice();

		const key = requestIdOf(submitCalls()[0]);
		expect(draftKeys()).toEqual([`${key}:d0`, `${key}:d1`]);
	});

	it("a retry of an unchanged cart does not ask for a draft at all (it has one)", async () => {
		const netError = new Error("Failed to fetch");
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(netError)
			.mockResolvedValue(SUBMITTED);
		const invoice = newInvoiceWithCart();
		await failsUnresolved(invoice, netError);

		await invoice.submitInvoice();

		expect(draftKeys()).toHaveLength(1);
	});

	it("the key is not part of what identifies the cart", async () => {
		const invoice = newInvoiceWithCart();
		await invoice.submitInvoice();
		const second = newInvoiceWithCart();

		await second.submitInvoice();

		expect(requestIdOf(submitCalls()[1])).not.toBe(requestIdOf(submitCalls()[0]));
		expect(draftKeys()[1].endsWith(":d0")).toBe(true);
	});
});

describe("useInvoice sends the draft's name, not the draft", () => {
	const draftOf = (name) => ({ name, doctype: "Sales Invoice", docstatus: 0, grand_total: 20 });

	beforeEach(() => {
		setActivePinia(createPinia());
		useInvoice().resetInvoice();
		vi.useFakeTimers();
		offline.value = false;
		call.mockReset();
		call.mockResolvedValue({ synced: false });
		resources["pos_next.api.invoices.update_invoice"] = vi.fn().mockResolvedValue(DRAFT);
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn().mockResolvedValue(SUBMITTED);
	});

	afterEach(() => {
		vi.useRealTimers();
	});

	it("the submit request carries the doctype and the name of the draft, nothing else of it", async () => {
		resources["pos_next.api.invoices.update_invoice"] = vi.fn().mockResolvedValue({
			...draftOf("ACC-SINV-D1"),
			items: [{ item_code: "A", rate: 10 }],
			payments: [{ amount: 20 }],
		});
		const invoice = newInvoiceWithCart();

		await invoice.submitInvoice();

		expect(submitCalls()[0][0].invoice).toEqual({
			doctype: "Sales Invoice",
			name: "ACC-SINV-D1",
		});
	});

	it("the submit data still carries what the cashier decided at payment", async () => {
		const invoice = newInvoiceWithCart();

		await invoice.submitInvoice(undefined, null, 3);

		const data = submitCalls()[0][0].data;
		expect(data.write_off_amount).toBe(3);
		expect(data.client_request_id).toMatch(/^pos_online_/);
	});

	it("a remembered draft that was cleaned up is made again from the cart, once, under the same key", async () => {
		const netError = new Error("Failed to fetch");
		resources["pos_next.api.invoices.update_invoice"] = vi
			.fn()
			.mockResolvedValueOnce(draftOf("ACC-SINV-OLD"))
			.mockResolvedValueOnce(draftOf("ACC-SINV-NEW"));
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(netError) // the first press: no answer
			.mockRejectedValueOnce(
				Object.assign(new Error("gone"), { exc_type: "DoesNotExistError" })
			)
			.mockResolvedValue(SUBMITTED);
		const invoice = newInvoiceWithCart();
		await failsUnresolved(invoice, netError);

		const result = await invoice.submitInvoice(); // pay again: the old draft no longer exists

		expect(result).toEqual(SUBMITTED);
		expect(resources["pos_next.api.invoices.update_invoice"]).toHaveBeenCalledTimes(2);
		expect(submitCalls().map((c) => c[0].invoice.name)).toEqual([
			"ACC-SINV-OLD",
			"ACC-SINV-OLD",
			"ACC-SINV-NEW",
		]);
		expect(new Set(submitCalls().map(requestIdOf)).size).toBe(1);
	});

	it("a draft that was just made and is reported missing is a real error, not retried", async () => {
		const missing = Object.assign(new Error("gone"), { exc_type: "DoesNotExistError" });
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn().mockRejectedValue(missing);
		const invoice = newInvoiceWithCart();

		await expect(invoice.submitInvoice()).rejects.toBe(missing);

		expect(resources["pos_next.api.invoices.update_invoice"]).toHaveBeenCalledTimes(1);
		expect(submitCalls()).toHaveLength(1);
	});

	it("any other error on a remembered draft is not mistaken for a missing draft", async () => {
		const netError = new Error("Failed to fetch");
		const refused = Object.assign(new Error("rejected"), { exc_type: "ValidationError" });
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(netError)
			.mockRejectedValueOnce(refused);
		const invoice = newInvoiceWithCart();
		await failsUnresolved(invoice, netError);

		await expect(invoice.submitInvoice()).rejects.toBe(refused);

		expect(resources["pos_next.api.invoices.update_invoice"]).toHaveBeenCalledTimes(1);
	});
});
