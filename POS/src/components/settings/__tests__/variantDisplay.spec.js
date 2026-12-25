/** @vitest-environment jsdom */
import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const mocks = vi.hoisted(() => {
	globalThis.__ = (text) => text
	return { saved: {}, call: vi.fn(), detect: vi.fn(), error: vi.fn() }
})

vi.mock("frappe-ui", () => ({
	Button: { template: "<button><slot /></button>" },
	call: mocks.call,
	createResource: (options) => ({
		reload: () => options.onSuccess({ ...mocks.saved }),
	}),
}))
vi.mock("@/composables/useToast", () => ({
	useToast: () => ({ showSuccess: vi.fn(), showError: mocks.error }),
}))
vi.mock("@/composables/usePOSEvents", () => ({
	usePOSEvents: () => ({
		detectSettingsChanges: mocks.detect,
		updateSettingsSnapshot: vi.fn(),
		emitStockSyncConfigured: vi.fn(),
	}),
}))
vi.mock("@/utils/offline/workerClient", () => ({
	offlineWorker: { getStockSyncStatus: async () => ({ enabled: false }) },
}))
vi.mock("@/composables/useQzTray", () => ({ useQzTray: () => ({}) }))
vi.mock("@/utils/currency", () => ({ formatTime: () => "" }))
vi.mock("@/utils/logger", () => ({
	logger: { create: () => ({ info: vi.fn(), error: vi.fn() }) },
}))

const { default: POSSettings } = await import("../POSSettings.vue")
let wrapper

async function openSettings(value = 0) {
	mocks.saved = {
		pos_profile: "Test Profile",
		enabled: 1,
		allow_negative_stock: 0,
		tax_inclusive: 0,
		show_variants_as_items: value,
	}
	mocks.call.mockImplementation(async (method, args) => {
		if (method.endsWith("get_warehouses")) return []
		mocks.saved = { ...args.settings }
		return { ...mocks.saved }
	})
	wrapper = mount(POSSettings, {
		props: { modelValue: false, posProfile: "Test Profile" },
		global: {
			mocks: { __: globalThis.__ },
			stubs: { TranslatedHTML: true, SelectField: true, NumberField: true },
		},
	})
	await wrapper.setProps({ modelValue: true })
	await flushPromises()
	return wrapper
		.findAllComponents({ name: "CheckboxField" })
		.find((field) => field.props("label") === "Show Variants as Items")
		.find("input")
}

beforeEach(() => vi.clearAllMocks())
afterEach(() => wrapper?.unmount())

describe("POS variant display setting", () => {
	it("keeps the existing template display by default", async () => {
		const checkbox = await openSettings()
		expect(checkbox.element.checked).toBe(false)
	})

	it.each([
		[0, true, 1],
		[1, false, 0],
	])(
		"saves a change from %s and emits the original mode",
		async (initial, checked, expected) => {
			const checkbox = await openSettings(initial)
			await checkbox.setValue(checked)
			const save = wrapper
				.findAll("button")
				.find((button) => button.text() === "Save Changes")
			await save.trigger("click")
			await flushPromises()
			expect(mocks.call).toHaveBeenCalledWith(
				expect.stringContaining("update_pos_settings"),
				expect.objectContaining({
					pos_profile: "Test Profile",
					settings: expect.objectContaining({
						show_variants_as_items: expected,
					}),
				}),
			)
			expect(mocks.detect).toHaveBeenCalledWith(
				expect.objectContaining({ show_variants_as_items: expected }),
				expect.objectContaining({ show_variants_as_items: initial }),
			)
			expect(mocks.error).not.toHaveBeenCalled()
		},
	)

	it("restores the saved mode when the settings are reopened", async () => {
		const checkbox = await openSettings(1)
		expect(checkbox.element.checked).toBe(true)
	})
})
