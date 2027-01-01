import { describe, expect, it } from "vitest";
import { findCachedBarcodeItem } from "../barcodeLookup";
import serverBarcodeItem from "./serverBarcodeItem.json";

describe("findCachedBarcodeItem", () => {
	const cached = [
		{ item_code: "ITEM-1", item_name: "Exact barcode", item_barcode: [{ barcode: "12345", uom: "Box" }] },
		{ item_code: "ITEM-2", item_name: "Barcode name 12345", item_barcode: [{ barcode: "67890", uom: "Unit" }] },
	];

	it("returns the exact cached barcode and its mapped unit", () => {
		expect(findCachedBarcodeItem(cached, "12345")).toEqual({ ...cached[0], uom: "Box" });
	});

	it("does not fall back to a name or partial barcode match", () => {
		expect(findCachedBarcodeItem(cached, "1234")).toBeNull();
		expect(findCachedBarcodeItem(cached, "12345 ")).toBeNull();
	});
});

describe("server cache barcode shapes", () => {
	it("matches a row returned by get_items_bulk", () => {
		const code = serverBarcodeItem.item_barcode[0].barcode;
		expect(findCachedBarcodeItem([serverBarcodeItem], code)).toMatchObject({ item_code: serverBarcodeItem.item_code, uom: serverBarcodeItem.uom });
		expect(findCachedBarcodeItem([serverBarcodeItem], code.toLowerCase())).toBeNull();
	});

	it("matches the bulk server barcode field exactly, including zero and case", () => {
		const serverRow = { item_code: "ITEM-3", uom: "Unit", barcode: "00AbC123", barcode_uoms: "Box" };
		expect(findCachedBarcodeItem([serverRow], "00AbC123")).toMatchObject({ item_code: "ITEM-3", uom: "Box" });
		expect(findCachedBarcodeItem([serverRow], "00abc123")).toBeNull();
		expect(findCachedBarcodeItem([serverRow], "AbC123")).toBeNull();
	});

	it("supports barcode lists with mapped units", () => {
		const row = { item_code: "ITEM-4", uom: "Unit", barcodes: [{ barcode: "0001", uom: "Pack" }] };
		expect(findCachedBarcodeItem([row], "0001")).toMatchObject({ item_code: "ITEM-4", uom: "Pack" });
	});
});
