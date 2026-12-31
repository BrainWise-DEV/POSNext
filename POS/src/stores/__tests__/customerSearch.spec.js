// @vitest-environment jsdom
import { createPinia, setActivePinia } from "pinia"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const call = vi.fn(async () => [
	{ name: "C1", customer_name: "C1", disabled: 0 },
])
let offlineFlag = false
let realtimeHandler = null

const offlineWorkerMock = {
	searchCachedCustomers: vi.fn(async () => []),
	cacheCustomers: vi.fn(async () => {}),
	deleteCustomers: vi.fn(async () => {}),
	clearCustomersCache: vi.fn(async () => {}),
}

vi.mock("@/utils/apiWrapper", () => ({ call }))
vi.mock("@/utils/offline", () => ({ isOffline: () => offlineFlag }))
vi.mock("@/utils/offline/workerClient", () => ({
	offlineWorker: offlineWorkerMock,
}))
vi.mock("@/composables/useRealtimeCustomers", () => ({
	useRealtimeCustomers: () => ({
		onCustomerUpdate: vi.fn((cb) => {
			realtimeHandler = cb
		}),
		onCustomerDelete: vi.fn(),
	}),
}))

globalThis.__ = (s, args) => (args ? s.replace(/\{(\d+)\}/g, (_, i) => args[i]) : s)

const { useCustomerSearchStore, DEFAULT_SEARCH_LIMIT, MAX_OFFLINE_CACHE_SIZE, SEARCH_DEBOUNCE_MS } =
	await import("../customerSearch")

describe("customerSearch server-side search & bounded cache", () => {
	beforeEach(() => {
		vi.useFakeTimers()
		setActivePinia(createPinia())
		offlineFlag = false
		call.mockReset()
		call.mockImplementation(async () => [{ name: "C1", customer_name: "C1", disabled: 0 }])
		offlineWorkerMock.searchCachedCustomers.mockReset()
		offlineWorkerMock.searchCachedCustomers.mockImplementation(async () => [])
		offlineWorkerMock.cacheCustomers.mockReset()
		offlineWorkerMock.deleteCustomers.mockReset()
		localStorage.clear()
	})

	afterEach(() => {
		vi.useRealTimers()
	})

	it("loads only a bounded initial page (never limit=0 or full sync)", async () => {
		const store = useCustomerSearchStore()
		await store.loadAllCustomers("POS-MAIN")

		expect(call).toHaveBeenCalledTimes(1)
		expect(call).toHaveBeenCalledWith("pos_next.api.customers.get_customers", {
			pos_profile: "POS-MAIN",
			search_term: "",
			limit: DEFAULT_SEARCH_LIMIT,
		})
		expect(call.mock.calls[0][1].limit).toBeGreaterThan(0)
		expect(call.mock.calls[0][1].limit).toBeLessThanOrEqual(MAX_OFFLINE_CACHE_SIZE)
		expect(call.mock.calls[0][1]).not.toHaveProperty("modified_since")
		expect(store.allCustomers.map((c) => c.name)).toEqual(["C1"])
	})

	it("debounces typing and queries the server live for newly created ERP customers", async () => {
		call.mockImplementation(async (_method, params) => {
			if (params.search_term === "omar") {
				return [{ name: "CUST-NEW", customer_name: "Omar ERP", mobile_no: "0501234567", disabled: 0 }]
			}
			return []
		})

		const store = useCustomerSearchStore()
		store.searchCustomers("om", "POS-MAIN")
		store.searchCustomers("oma", "POS-MAIN")
		const searchPromise = store.searchCustomers("omar", "POS-MAIN")

		expect(store.searching).toBe(true)
		expect(call).not.toHaveBeenCalled()

		await vi.advanceTimersByTimeAsync(SEARCH_DEBOUNCE_MS)
		const results = await searchPromise

		expect(call).toHaveBeenCalledTimes(1)
		expect(call).toHaveBeenCalledWith("pos_next.api.customers.get_customers", {
			pos_profile: "POS-MAIN",
			search_term: "omar",
			limit: DEFAULT_SEARCH_LIMIT,
		})
		expect(results.map((c) => c.name)).toEqual(["CUST-NEW"])
		expect(store.filteredCustomers.map((c) => c.name)).toEqual(["CUST-NEW"])
		expect(store.searching).toBe(false)
		expect(store.hasSearched).toBe(true)
	})

	it("ignores stale out-of-order server responses", async () => {
		let resolveSlow
		const slowPromise = new Promise((resolve) => {
			resolveSlow = resolve
		})

		call.mockImplementationOnce(() => slowPromise)
		call.mockImplementationOnce(async () => [
			{ name: "CUST-FAST", customer_name: "Fast Result", disabled: 0 },
		])

		const store = useCustomerSearchStore()
		const first = store.searchCustomers("first", "POS-MAIN", { immediate: true })
		const second = store.searchCustomers("second", "POS-MAIN", { immediate: true })

		await second
		expect(store.filteredCustomers.map((c) => c.name)).toEqual(["CUST-FAST"])

		resolveSlow([{ name: "CUST-SLOW", customer_name: "Slow Stale", disabled: 0 }])
		await first

		expect(store.filteredCustomers.map((c) => c.name)).toEqual(["CUST-FAST"])
	})

	it("falls back to bounded IndexedDB cache when offline", async () => {
		offlineFlag = true
		offlineWorkerMock.searchCachedCustomers.mockResolvedValueOnce([
			{ name: "CUST-OFF", customer_name: "Offline Customer", disabled: 0 },
		])

		const store = useCustomerSearchStore()
		const results = await store.searchCustomers("offline", "POS-MAIN", { immediate: true })

		expect(call).not.toHaveBeenCalled()
		expect(offlineWorkerMock.searchCachedCustomers).toHaveBeenCalledWith(
			"offline",
			DEFAULT_SEARCH_LIMIT
		)
		expect(results.map((c) => c.name)).toEqual(["CUST-OFF"])
		expect(store.filteredCustomers.map((c) => c.name)).toEqual(["CUST-OFF"])
	})

	it("falls back to cached customers when server request fails", async () => {
		call.mockRejectedValueOnce(new Error("Network timeout"))
		offlineWorkerMock.searchCachedCustomers.mockResolvedValueOnce([
			{ name: "CUST-FALLBACK", customer_name: "Fallback Customer", disabled: 0 },
		])

		const store = useCustomerSearchStore()
		const results = await store.searchCustomers("fall", "POS-MAIN", { immediate: true })

		expect(results.map((c) => c.name)).toEqual(["CUST-FALLBACK"])
		expect(store.filteredCustomers.map((c) => c.name)).toEqual(["CUST-FALLBACK"])
	})

	it("caps in-memory cache size to MAX_OFFLINE_CACHE_SIZE", async () => {
		const store = useCustomerSearchStore()
		for (let i = 0; i < MAX_OFFLINE_CACHE_SIZE + 15; i++) {
			await store.addCustomerToCache({ name: `C-${i}`, customer_name: `Customer ${i}`, disabled: 0 })
		}
		expect(store.allCustomers.length).toBe(MAX_OFFLINE_CACHE_SIZE)
	})

	it("does not grow local cache unboundedly on unrelated realtime updates, but updates/purges known entries", async () => {
		const store = useCustomerSearchStore()
		await store.addCustomerToCache({ name: "KNOWN-1", customer_name: "Old Name", disabled: 0 })
		offlineWorkerMock.cacheCustomers.mockClear()

		await realtimeHandler({ name: "OTHER-BRANCH", customer_name: "Remote", disabled: 0 })
		expect(store.allCustomers.some((c) => c.name === "OTHER-BRANCH")).toBe(false)
		expect(offlineWorkerMock.cacheCustomers).not.toHaveBeenCalled()

		await realtimeHandler({ name: "KNOWN-1", customer_name: "New Name", disabled: 0 })
		expect(store.allCustomers.find((c) => c.name === "KNOWN-1")?.customer_name).toBe("New Name")

		await realtimeHandler({ name: "KNOWN-1", customer_name: "New Name", disabled: 1 })
		expect(store.allCustomers.some((c) => c.name === "KNOWN-1")).toBe(false)
		expect(offlineWorkerMock.deleteCustomers).toHaveBeenCalledWith(["KNOWN-1"])
	})

	it("resets all in-memory state on logout reset()", async () => {
		const store = useCustomerSearchStore()
		await store.loadAllCustomers("POS-MAIN")
		await store.searchCustomers("C1", "POS-MAIN", { immediate: true })

		store.reset()

		expect(store.allCustomers).toEqual([])
		expect(store.searchResults).toEqual([])
		expect(store.searchTerm).toBe("")
		expect(store.activePosProfile).toBeNull()
	})
})
