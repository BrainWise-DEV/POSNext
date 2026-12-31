import { createPinia, setActivePinia } from "pinia"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const resources = {}
const call = vi.fn()
const offline = vi.hoisted(() => ({ value: false }))

vi.mock("frappe-ui", () => ({
	createResource: ({ url }) => ({
		submit: (...args) => resources[url](...args),
		fetch: vi.fn(),
		reload: vi.fn(),
		data: null,
		error: null,
	}),
	call: vi.fn(),
}))
vi.mock("@/utils/apiWrapper", () => ({ call: (...args) => call(...args) }))
vi.mock("@/utils/offline", () => ({
	isOffline: () => offline.value,
	getCachedItem: vi.fn(),
}))
vi.mock("@/stores/serialNumber", () => ({
	useSerialNumberStore: () => ({ returnSerials: vi.fn() }),
}))

const { useInvoice } = await import("../useInvoice")
const { checkoutAttempts } = await import("@/utils/checkoutAttempts")

const DRAFT = { name: "ACC-SINV-DRAFT", docstatus: 0, grand_total: 20 }
const SUBMITTED = {
	name: "ACC-SINV-1",
	status: 1,
	grand_total: 20,
	paid_amount: 20,
}

function newInvoiceWithCart() {
	const invoice = useInvoice()
	invoice.posProfile.value = "P1"
	invoice.customer.value = { name: "C1", customer_name: "C1" }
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
	]
	invoice.payments.value = [
		{ mode_of_payment: "Cash", amount: 20, type: "Cash" },
	]
	return invoice
}

const submitCalls = () =>
	resources["pos_next.api.invoices.submit_invoice"].mock.calls
const idempotencyKeyOf = (callArgs) => callArgs[0]?.data?.idempotency_key

describe("useInvoice submit gate and timeout handling", () => {
	beforeEach(async () => {
		setActivePinia(createPinia())
		useInvoice().resetInvoice({ refreshCustomer: false })
		for (const row of await checkoutAttempts.list(null)) {
			await checkoutAttempts.settle(row.key)
		}
		vi.useFakeTimers()
		offline.value = false
		call.mockReset()
		resources["pos_next.api.invoices.update_invoice"] = vi
			.fn()
			.mockResolvedValue(DRAFT)
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockResolvedValue(SUBMITTED)
		resources["pos_next.api.pos_profile.get_default_customer"] = vi
			.fn()
			.mockResolvedValue({ customer: "Walk-in" })
	})

	afterEach(() => {
		vi.useRealTimers()
	})

	it("a double-click is dropped, not re-run against the cleared cart", async () => {
		let finish
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn(
			() =>
				new Promise((resolve) => {
					finish = () => resolve(SUBMITTED)
				}),
		)
		const invoice = newInvoiceWithCart()

		const first = invoice.submitInvoice()
		await vi.advanceTimersByTimeAsync(0)
		const second = await invoice.submitInvoice()
		expect(second).toBeNull()

		finish()
		expect(await first).toEqual(SUBMITTED)
		await vi.advanceTimersByTimeAsync(0)

		expect(
			resources["pos_next.api.invoices.update_invoice"],
		).toHaveBeenCalledTimes(0)
		expect(submitCalls()).toHaveLength(1)
		expect(invoice.invoiceItems.value).toHaveLength(0)
	})

	it("on timeout, releases isSubmitting, marks outcomeUnknown, keeps the cart, and a retry reuses the same key", async () => {
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn(
			() => new Promise(() => {}),
		)
		const invoice = newInvoiceWithCart()

		const pending = invoice.submitInvoice()
		pending.catch(() => {})
		await vi.advanceTimersByTimeAsync(60000)
		await expect(pending).rejects.toMatchObject({
			timeoutUnresolved: true,
			outcomeUnknown: true,
		})

		expect(invoice.invoiceItems.value).toHaveLength(1)
		expect(invoice.isSubmitting.value).toBe(false)
		expect(invoice.hasUnresolvedSubmit()).toBe(true)

		const firstKey = idempotencyKeyOf(submitCalls()[0])
		expect(firstKey).toBeTruthy()

		resources["pos_next.api.invoices.submit_invoice"].mockResolvedValueOnce(
			SUBMITTED,
		)
		const retried = await invoice.submitInvoice()
		expect(retried).toEqual(SUBMITTED)
		expect(idempotencyKeyOf(submitCalls()[1])).toBe(firstKey)
	})

	it("an abandoned first request finishing later does not wipe a new cart", async () => {
		let finishFirst
		resources["pos_next.api.invoices.submit_invoice"] = vi.fn(
			() =>
				new Promise((resolve) => {
					finishFirst = () => resolve(SUBMITTED)
				}),
		)
		const invoice = newInvoiceWithCart()

		const first = invoice.submitInvoice()
		first.catch(() => {})
		await vi.advanceTimersByTimeAsync(60000)
		await expect(first).rejects.toMatchObject({ timeoutUnresolved: true })

		// Cashier moves on to a different cart
		invoice.invoiceItems.value = [
			{
				item_code: "B",
				item_name: "B",
				quantity: 1,
				rate: 30,
				price_list_rate: 30,
				uom: "Nos",
				warehouse: "W1",
			},
		]

		finishFirst()
		await vi.advanceTimersByTimeAsync(0)
		expect(invoice.invoiceItems.value).toHaveLength(1)
		expect(invoice.invoiceItems.value[0].item_code).toBe("B")
	})
})

describe("useInvoice deadlock retry", () => {
	const deadlock = () =>
		Object.assign(new Error("Deadlock found when trying to get lock"), {
			exc_type: "QueryDeadlockError",
		})

	beforeEach(async () => {
		setActivePinia(createPinia())
		useInvoice().resetInvoice({ refreshCustomer: false })
		for (const row of await checkoutAttempts.list(null)) {
			await checkoutAttempts.settle(row.key)
		}
		vi.useFakeTimers()
		offline.value = false
		call.mockReset()
		resources["pos_next.api.invoices.update_invoice"] = vi
			.fn()
			.mockResolvedValue(DRAFT)
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockResolvedValue(SUBMITTED)
	})

	afterEach(() => {
		vi.useRealTimers()
	})

	it("a deadlock on the submit call is retried invisibly, with the same key", async () => {
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(deadlock())
			.mockResolvedValueOnce(SUBMITTED)
		const invoice = newInvoiceWithCart()

		const pending = invoice.submitInvoice()
		await vi.advanceTimersByTimeAsync(2000)
		const result = await pending

		expect(result).toEqual(SUBMITTED)
		expect(submitCalls()).toHaveLength(2)
		expect(idempotencyKeyOf(submitCalls()[1])).toBe(
			idempotencyKeyOf(submitCalls()[0]),
		)
	})

	it("a deadlock while creating a Sales Order draft is retried too", async () => {
		resources["pos_next.api.invoices.update_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(deadlock())
			.mockResolvedValueOnce({ name: "SAL-ORD-DRAFT", docstatus: 0 })
		const invoice = newInvoiceWithCart()

		const pending = invoice.submitInvoice("Sales Order", "2026-12-31")
		await vi.advanceTimersByTimeAsync(2000)
		const result = await pending

		expect(result).toEqual(SUBMITTED)
		expect(
			resources["pos_next.api.invoices.update_invoice"],
		).toHaveBeenCalledTimes(2)
		expect(submitCalls()).toHaveLength(1)
	})

	it("keeps failing deadlocks visible after 3 attempts and keeps the cart", async () => {
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValue(deadlock())
		const invoice = newInvoiceWithCart()

		const pending = invoice.submitInvoice()
		pending.catch(() => {})
		await vi.advanceTimersByTimeAsync(5000)
		await expect(pending).rejects.toThrow(/Deadlock/)

		expect(submitCalls()).toHaveLength(3)
		expect(invoice.invoiceItems.value).toHaveLength(1)
	})

	it("an ambiguous failure (no answer from the server) is not auto-retried, and a manual retry reuses the key", async () => {
		const netErr = new TypeError("Failed to fetch")
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(netErr)
		const invoice = newInvoiceWithCart()

		await expect(invoice.submitInvoice()).rejects.toBe(netErr)
		expect(submitCalls()).toHaveLength(1)
		expect(netErr.outcomeUnknown).toBe(true)
		expect(invoice.hasUnresolvedSubmit()).toBe(true)

		const firstKey = idempotencyKeyOf(submitCalls()[0])
		resources["pos_next.api.invoices.submit_invoice"].mockResolvedValueOnce(
			SUBMITTED,
		)
		expect(await invoice.submitInvoice()).toEqual(SUBMITTED)
		expect(idempotencyKeyOf(submitCalls()[1])).toBe(firstKey)
	})

	it("a server answer with an exception type is rolled back, clears unresolved, and settles checkoutAttempts", async () => {
		const validationErr = Object.assign(new Error("Insufficient stock"), {
			exc_type: "ValidationError",
		})
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(validationErr)
		const invoice = newInvoiceWithCart()

		await expect(invoice.submitInvoice()).rejects.toBe(validationErr)
		expect(invoice.hasUnresolvedSubmit()).toBe(false)
		expect(await checkoutAttempts.list("P1")).toEqual([])
	})

	it("falls back to submitting the cart as a new invoice when a checked paymentDraftName is missing", async () => {
		const missingErr = Object.assign(new Error("Draft missing"), {
			exc_type: "DoesNotExistError",
		})
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(missingErr)
			.mockResolvedValueOnce(SUBMITTED)
		const invoice = newInvoiceWithCart()
		invoice.paymentDraftName.value = "ACC-SINV-STALE"

		const result = await invoice.submitInvoice()
		expect(result).toEqual(SUBMITTED)
		expect(submitCalls()).toHaveLength(2)
		expect(submitCalls()[0][0].invoice.name).toBe("ACC-SINV-STALE")
		expect(submitCalls()[1][0].invoice.name).toBeUndefined()
		expect(invoice.paymentDraftName.value).toBeNull()
	})
})

describe("useInvoice default customer and checkoutAttempts tracking", () => {
	beforeEach(async () => {
		setActivePinia(createPinia())
		useInvoice().resetInvoice({ refreshCustomer: false })
		for (const row of await checkoutAttempts.list(null)) {
			await checkoutAttempts.settle(row.key)
		}
		offline.value = false
		resources["pos_next.api.invoices.update_invoice"] = vi
			.fn()
			.mockResolvedValue(DRAFT)
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockResolvedValue(SUBMITTED)
		resources["pos_next.api.pos_profile.get_default_customer"] = vi
			.fn()
			.mockResolvedValue({ customer: "Walk-in" })
	})

	it("a completed sale does not load the default customer itself and leaves no unsettled checkout attempt", async () => {
		const invoice = newInvoiceWithCart()
		expect(await invoice.submitInvoice()).toEqual(SUBMITTED)
		expect(
			resources["pos_next.api.pos_profile.get_default_customer"],
		).not.toHaveBeenCalled()
		expect(await checkoutAttempts.list("P1")).toEqual([])
	})

	it("clearing the cart loads default customer once and sends no server draft cleanup request", async () => {
		const cleanup = vi.fn()
		resources["pos_next.api.invoices.cleanup_old_drafts"] = cleanup
		const invoice = newInvoiceWithCart()
		await invoice.clearCart()
		expect(
			resources["pos_next.api.pos_profile.get_default_customer"],
		).toHaveBeenCalledTimes(1)
		expect(cleanup).not.toHaveBeenCalled()
		resources["pos_next.api.invoices.cleanup_old_drafts"] = undefined
	})

	it("an unresolved unknown outcome is recorded in checkoutAttempts and settled on retry", async () => {
		const netErr = new TypeError("Failed to fetch")
		resources["pos_next.api.invoices.submit_invoice"] = vi
			.fn()
			.mockRejectedValueOnce(netErr)
		const invoice = newInvoiceWithCart()

		await expect(invoice.submitInvoice()).rejects.toBe(netErr)
		const recorded = await checkoutAttempts.list("P1")
		expect(recorded).toHaveLength(1)
		expect(recorded[0].key).toBe(
			`pos_online:${idempotencyKeyOf(submitCalls()[0])}`,
		)
		expect(recorded[0].inFlight).toBe(false)

		resources["pos_next.api.invoices.submit_invoice"].mockResolvedValueOnce(
			SUBMITTED,
		)
		await invoice.submitInvoice()
		expect(await checkoutAttempts.list("P1")).toEqual([])
	})
})
