/**
 * @vitest-environment jsdom
 */
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.hoisted(() => {
	globalThis.__ = (text, args) =>
		args ? text.replace(/\{(\d+)\}/g, (_, i) => String(args[i])) : text;
});

const call = vi.fn();
vi.mock("@/utils/apiWrapper", () => ({ call: (...args) => call(...args) }));
vi.mock("@/utils/currency", () => ({ formatCurrency: (value) => `$${value}` }));

const isHeld = vi.fn();
vi.mock("@/utils/checkoutTabGuard", () => ({
	checkoutTabGuard: { isHeld: (...args) => isHeld(...args) },
}));

const { checkoutAttempts } = await import("@/utils/checkoutAttempts");
const { default: Banner } = await import("../UnsettledCheckoutBanner.vue");

const mountBanner = (props) => mount(Banner, { props, global: { mocks: { __: globalThis.__ } } });

const record = (key, extra = {}) =>
	checkoutAttempts.record({ key, posProfile: "P1", total: 20, itemCount: 2, ...extra });

const clearAll = async () => {
	for (const row of await checkoutAttempts.list(null)) await checkoutAttempts.settle(row.key);
};

describe("UnsettledCheckoutBanner", () => {
	beforeEach(async () => {
		call.mockReset();
		isHeld.mockReset();
		isHeld.mockResolvedValue(false);
		call.mockResolvedValue({ synced: false, sales_invoice: null });
		await clearAll();
	});

	it("shows nothing when every checkout was settled", async () => {
		const wrapper = mountBanner({ posProfile: "P1" });
		await flushPromises();

		expect(wrapper.text()).toBe("");
	});

	it("after a reload, shows a sale the server does not know and keeps the cashier free to sell", async () => {
		await record("k1");

		const wrapper = mountBanner({ posProfile: "P1" });
		await flushPromises();

		expect(call).toHaveBeenCalledWith("pos_next.api.invoices.check_offline_invoice_synced", {
			offline_id: "k1",
		});
		expect(wrapper.text()).toContain("may have been saved");
		expect(wrapper.text()).toContain("$20");
		expect(wrapper.text()).toContain("will not create a duplicate");
	});

	it("tells the cashier when the earlier sale turns out to exist, and stops listing it", async () => {
		await record("k1");
		call.mockResolvedValue({
			synced: true,
			sales_invoice: "ACC-SINV-1",
			invoice: { name: "ACC-SINV-1" },
		});

		const wrapper = mountBanner({ posProfile: "P1" });
		await flushPromises();

		expect(wrapper.text()).toContain("went through: invoice ACC-SINV-1");
		expect(wrapper.text()).not.toContain("may have been saved");
		expect(await checkoutAttempts.list("P1")).toEqual([]);
	});

	it("keeps the sale listed when the check fails, and Check again asks once more", async () => {
		await record("k1");
		call.mockRejectedValue(new Error("Failed to fetch"));
		const wrapper = mountBanner({ posProfile: "P1" });
		await flushPromises();
		expect(wrapper.text()).toContain("may have been saved");

		call.mockResolvedValue({ synced: true, sales_invoice: "ACC-SINV-2" });
		await wrapper
			.findAll("button")
			.find((b) => b.text() === "Check again")
			.trigger("click");
		await flushPromises();

		expect(wrapper.text()).toContain("invoice ACC-SINV-2");
	});

	it("does not ask the server while offline, and asks again when back online", async () => {
		await record("k1");
		const wrapper = mountBanner({ posProfile: "P1", isOffline: true });
		await flushPromises();
		expect(call).not.toHaveBeenCalled();
		expect(wrapper.text()).toContain("may have been saved");

		await wrapper.setProps({ isOffline: false });
		await flushPromises();

		expect(call).toHaveBeenCalledTimes(1);
	});

	it("Dismiss removes the sale from the list", async () => {
		await record("k1");
		const wrapper = mountBanner({ posProfile: "P1" });
		await flushPromises();

		await wrapper
			.findAll("button")
			.find((b) => b.text() === "Dismiss")
			.trigger("click");
		await flushPromises();

		expect(wrapper.text()).toBe("");
		expect(await checkoutAttempts.list("P1")).toEqual([]);
	});

	it("shows a sale recorded while the page is open, and only this profile's sales", async () => {
		const wrapper = mountBanner({ posProfile: "P1" });
		await flushPromises();

		await record("k-other", { posProfile: "P2" });
		await flushPromises();
		expect(wrapper.text()).toBe("");

		await record("k-new");
		await flushPromises();
		expect(wrapper.text()).toContain("may have been saved");
	});

	describe("an attempt still in flight", () => {
		const inFlight = (key) =>
			record(key, { inFlight: true, guardName: "pos_next:checkout:P1:u:S1" });

		it("is left alone while a live tab holds the checkout slot: no banner, no server check", async () => {
			isHeld.mockResolvedValue(true);
			await inFlight("k1");

			const wrapper = mountBanner({ posProfile: "P1" });
			await flushPromises();

			expect(wrapper.text()).toBe("");
			expect(call).not.toHaveBeenCalled();
			expect(isHeld).toHaveBeenCalledWith("pos_next:checkout:P1:u:S1");
		});

		it("is treated as unknown once its tab is gone (the slot is free): asked about by key", async () => {
			isHeld.mockResolvedValue(false);
			await inFlight("k1");

			const wrapper = mountBanner({ posProfile: "P1" });
			await flushPromises();

			expect(call).toHaveBeenCalledWith(
				"pos_next.api.invoices.check_offline_invoice_synced",
				{
					offline_id: "k1",
				}
			);
			expect(wrapper.text()).toContain("may have been saved");
		});

		it("an attempt that is not marked in flight is always shown, whatever the slot says", async () => {
			isHeld.mockResolvedValue(true);
			await record("k1", { inFlight: false, guardName: "pos_next:checkout:P1:u:S1" });

			const wrapper = mountBanner({ posProfile: "P1" });
			await flushPromises();

			expect(wrapper.text()).toContain("may have been saved");
		});
	});
});
