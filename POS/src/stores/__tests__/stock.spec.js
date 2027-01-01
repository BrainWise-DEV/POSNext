import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";

const call = vi.fn();

vi.mock("@/utils/apiWrapper", () => ({ call: (...args) => call(...args) }));
vi.mock("@/utils/offline/workerClient", () => ({
	offlineWorker: { updateStockQuantities: async () => {} },
}));
vi.mock("@/stores/posEvents", () => ({ usePOSEventsStore: () => ({ on: () => {} }) }));

const { useStockStore } = await import("../stock");

const line = (quantity, extra = {}) => ({ item_code: "ITEM", quantity, ...extra });
const row = (actual_qty) => [{ item_code: "ITEM", actual_qty, warehouse: "Main" }];

describe("stock store refresh", () => {
	let stock;
	let requests;

	beforeEach(() => {
		setActivePinia(createPinia());
		requests = [];
		call.mockReset();
		call.mockImplementation(() => new Promise((resolve) => requests.push({ resolve })));
		stock = useStockStore();
		stock.setWarehouse("Main");
		stock.init([{ item_code: "ITEM", actual_qty: 20 }]);
	});

	it("does not count a sold cart twice when it is cleared during the refresh", async () => {
		stock.reserve([line(1)]);
		const refresh = stock.refresh(["ITEM"]);
		stock.reserve([]);
		requests[0].resolve(row(19));
		await refresh;
		expect(stock.getDisplayStock("ITEM")).toBe(19);
	});

	it("keeps the reservation of a new cart started during the refresh", async () => {
		stock.reserve([line(1)]);
		const refresh = stock.refresh(["ITEM"]);
		stock.reserve([]);
		stock.reserve([line(2, { conversion_factor: 3 })]);
		requests[0].resolve(row(19));
		await refresh;
		expect(stock.getDisplayStock("ITEM")).toBe(13);
	});
});
