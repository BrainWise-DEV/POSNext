import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const call = vi.fn();

vi.mock("@/utils/apiWrapper", () => ({ call: (...args) => call(...args) }));
vi.mock("@/utils/offline/offlineReceiptCache", () => ({ getOfflineReceiptPayload: vi.fn() }));
vi.mock("@/utils/offline/sync", () => ({ getOfflineInvoiceByOfflineId: vi.fn() }));
vi.mock("@/utils/offline/workerClient", () => ({ offlineWorker: {} }));
vi.mock("@/utils/qzTray", () => ({ printHTML: vi.fn() }));
vi.mock("@/stores/posSettings", () => ({ usePOSSettingsStore: () => ({ settings: {} }) }));

const { printInvoiceByName } = await import("../printInvoice");

describe("printInvoiceByName", () => {
	let open;

	beforeEach(() => {
		call.mockReset();
		open = vi.fn().mockReturnValue({});
		vi.stubGlobal("open", open);
		vi.stubGlobal("window", { open, __: undefined });
		vi.stubGlobal("__", (text) => text);
	});

	afterEach(() => {
		vi.unstubAllGlobals();
	});

	it("opens the receipt without any request when the print format is known", async () => {
		await printInvoiceByName("ACC-SINV-1", "POS Next Receipt", "Main Head");

		expect(call).not.toHaveBeenCalled();
		expect(open).toHaveBeenCalledTimes(1);
		const url = new URL(open.mock.calls[0][0], "http://pos.local");
		expect(url.pathname).toBe("/printview");
		expect(url.searchParams.get("name")).toBe("ACC-SINV-1");
		expect(url.searchParams.get("doctype")).toBe("Sales Invoice");
		expect(url.searchParams.get("format")).toBe("POS Next Receipt");
		expect(url.searchParams.get("letterhead")).toBe("Main Head");
		expect(url.searchParams.get("no_letterhead")).toBe("0");
	});

	it("without a letterhead the receipt asks for none", async () => {
		await printInvoiceByName("ACC-SINV-1", "POS Next Receipt");

		const url = new URL(open.mock.calls[0][0], "http://pos.local");
		expect(url.searchParams.get("no_letterhead")).toBe("1");
		expect(url.searchParams.has("letterhead")).toBe(false);
	});

	it("when the browser blocks the window, falls back to the fetched invoice", async () => {
		open.mockReturnValue(null);
		call.mockResolvedValue({
			name: "ACC-SINV-1",
			pos_profile: "P1",
			items: [],
			payments: [],
		});

		await printInvoiceByName("ACC-SINV-1", "POS Next Receipt").catch(() => {});

		expect(call).toHaveBeenCalledWith("pos_next.api.invoices.get_invoice", {
			invoice_name: "ACC-SINV-1",
		});
	});

	it("without a known print format it still fetches the invoice and the profile (unchanged)", async () => {
		call.mockImplementation(async (method) =>
			method === "pos_next.api.invoices.get_invoice"
				? { name: "ACC-SINV-1", pos_profile: "P1", items: [] }
				: { print_format: "Custom", letter_head: null },
		);

		await printInvoiceByName("ACC-SINV-1");

		expect(call).toHaveBeenCalledTimes(2);
		const url = new URL(open.mock.calls[0][0], "http://pos.local");
		expect(url.searchParams.get("format")).toBe("Custom");
	});
});
