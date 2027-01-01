/** Preserve exact barcode text and its UOM across all cache payload shapes. */
export function getCachedBarcodeMappings(item) {
	const mappings = [];
	for (const field of [item.item_barcode, item.barcodes, item.barcode]) {
		if (!field) continue;
		const entries = Array.isArray(field) ? field : [field];
		for (const entry of entries) {
			if (typeof entry === "string") {
				const values = field === item.barcode ? entry.split(",") : [entry];
				for (const value of values) {
					// GROUP_CONCAT barcodes and UOMs are not pairwise aligned.
					const singleUom = values.length === 1 && !item.barcode_uoms?.includes(",") ? item.barcode_uoms : null;
					mappings.push({ barcode: value, uom: singleUom || item.uom });
				}
			} else if (entry?.barcode) {
				mappings.push({ barcode: entry.barcode, uom: entry.uom || item.uom });
			}
		}
	}
	return mappings;
}

/** Find a cached item by exact barcode and carry its mapped unit into the cart. */
export function findCachedBarcodeItem(items, barcode) {
	if (typeof barcode !== "string" || !barcode) return null;
	for (const item of items || []) {
		const match = getCachedBarcodeMappings(item).find((entry) => entry.barcode === barcode);
		if (match) return { ...item, uom: match.uom };
	}
	return null;
}
