import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";

const returnSerials = vi.fn();
const draft = {
	draft_id: "D-1",
	items: [
		{ item_code: "SER-1", has_serial_no: 1, serial_no: "SN-1\nSN-2" },
		{ item_code: "PLAIN", has_serial_no: 0 },
	],
};

vi.mock("@/stores/serialNumber", () => ({
	useSerialNumberStore: () => ({ returnSerials }),
}));
vi.mock("@/composables/useToast", () => ({
	useToast: () => ({
		showSuccess: vi.fn(),
		showError: vi.fn(),
		showWarning: vi.fn(),
	}),
}));
vi.mock("@/utils/draftManager", () => ({
	deleteDraft: vi.fn(async () => true),
	getAllDrafts: vi.fn(async () => [draft]),
	getDraftsCount: vi.fn(async () => 1),
	saveDraft: vi.fn(),
	updateDraft: vi.fn(),
}));

globalThis.__ = (s) => s;

const { usePOSDraftsStore } = await import("../posDrafts");
const { saveDraft } = await import("@/utils/draftManager");

describe("posDrafts serial release", () => {
	beforeEach(async () => {
		setActivePinia(createPinia());
		returnSerials.mockClear();
	});

	it("returns a discarded draft's serials to the cache", async () => {
		const store = usePOSDraftsStore();
		await store.loadDrafts();
		await store.deleteDraft("D-1", { returnSerials: true });
		expect(returnSerials).toHaveBeenCalledTimes(1);
		expect(returnSerials).toHaveBeenCalledWith("SER-1", "SN-1\nSN-2");
	});

	it("keeps serials consumed when the draft was sold", async () => {
		const store = usePOSDraftsStore();
		await store.loadDrafts();
		await store.deleteDraft("D-1");
		expect(returnSerials).not.toHaveBeenCalled();
	});
});

describe("posDrafts held coupons", () => {
	beforeEach(() => setActivePinia(createPinia()));

	it("holds a line coupon with its lines but drops a whole-cart coupon", async () => {
		const store = usePOSDraftsStore();
		await store.saveDraftInvoice(draft.items, "CUST-1", "POS-1", [], null, {
			code: "C50",
			amount: 50,
		});
		await store.saveDraftInvoice(draft.items, "CUST-1", "POS-1", [], null, {
			code: "L10",
			line_level: true,
		});
		expect(saveDraft.mock.calls.map(([data]) => data.applied_coupon?.code ?? null)).toEqual([
			null,
			"L10",
		]);
	});
});

describe("posDrafts held total (review M8)", () => {
	beforeEach(() => {
		setActivePinia(createPinia());
		saveDraft.mockClear();
	});

	it("a held cart keeps the total it showed, header discount included", async () => {
		const store = usePOSDraftsStore();
		await store.saveDraftInvoice([{ item_code: "UIT-C", quantity: 2 }], "C", "P", [], null, null, 29);
		expect(saveDraft).toHaveBeenCalledWith(expect.objectContaining({ grand_total: 29 }));
	});
});
