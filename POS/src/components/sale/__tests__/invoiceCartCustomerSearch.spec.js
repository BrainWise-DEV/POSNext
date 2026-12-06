// @vitest-environment jsdom
import { flushPromises, mount } from "@vue/test-utils"
import { createPinia, setActivePinia } from "pinia"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const call = vi.fn(async () => [])

vi.hoisted(() => {
	globalThis.__ = (s, args) => (args ? s.replace(/\{(\d+)\}/g, (_, i) => args[i]) : s)
})
vi.mock("frappe-ui", () => ({
	FeatherIcon: { template: "<i />" },
	createResource: () => ({ submit: vi.fn(), reload: vi.fn(), fetch: vi.fn(), data: null }),
	call: vi.fn(async () => ({})),
}))
vi.mock("@/utils/apiWrapper", () => ({ call }))
vi.mock("@/composables/useToast", () => ({
	useToast: () => ({
		showSuccess: vi.fn(),
		showError: vi.fn(),
		showWarning: vi.fn(),
		showInfo: vi.fn(),
	}),
}))
vi.mock("@/utils/offline", () => ({ isOffline: () => false, getCachedItem: vi.fn() }))
vi.mock("@/utils/offline/workerClient", () => ({
	offlineWorker: new Proxy({}, { get: () => vi.fn(async () => []) }),
}))
vi.mock("@/composables/useRealtimeCustomers", () => ({
	useRealtimeCustomers: () => ({ onCustomerUpdate: vi.fn() }),
}))

const { default: InvoiceCart } = await import("../InvoiceCart.vue")
const { SEARCH_DEBOUNCE_MS } = await import("@/stores/customerSearch")

describe("InvoiceCart server-side customer search", () => {
	beforeEach(() => {
		vi.useFakeTimers()
		setActivePinia(createPinia())
		call.mockReset()
		call.mockResolvedValue([])
	})

	afterEach(() => {
		vi.useRealTimers()
	})

	it("keeps search input enabled even when initial load returns empty, and queries server on typing", async () => {
		call.mockImplementation(async (_method, params) => {
			if (params.search_term === "sara") {
				return [
					{
						name: "CUST-ERP-99",
						customer_name: "Sara Direct ERP",
						mobile_no: "0559998888",
						disabled: 0,
					},
				]
			}
			return []
		})

		const wrapper = mount(InvoiceCart, {
			props: {
				items: [],
				subtotal: 0,
				grandTotal: 0,
				posProfile: "Branch POS",
				currency: "SAR",
			},
			global: {
				mocks: { __: globalThis.__ },
				stubs: { EditItemDialog: true, Teleport: true },
			},
		})
		await flushPromises()

		const input = wrapper.find("#cart-customer-search")
		expect(input.exists()).toBe(true)
		expect(input.attributes("disabled")).toBeUndefined()

		await input.trigger("focus")
		await input.setValue("sara")
		await input.trigger("input")

		await vi.advanceTimersByTimeAsync(SEARCH_DEBOUNCE_MS)
		await flushPromises()

		expect(call).toHaveBeenCalledWith("pos_next.api.customers.get_customers", {
			pos_profile: "Branch POS",
			search_term: "sara",
			limit: 20,
		})
		expect(wrapper.text()).toContain("Sara Direct ERP")
		expect(wrapper.text()).toContain("0559998888")

		wrapper.unmount()
	})
})
