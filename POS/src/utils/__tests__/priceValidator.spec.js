import { describe, expect, it } from "vitest"
import { checkItemPrice, isItemMissingPrice } from "@/utils/priceValidator"

describe("isItemMissingPrice", () => {
	it("flags concrete items whose has_price is explicitly false or 0", () => {
		expect(
			isItemMissingPrice({ item_code: "NO-PRICE", rate: 0, has_price: false }),
		).toBe(true)
		expect(
			isItemMissingPrice({ item_code: "NO-PRICE", rate: 0, has_price: 0 }),
		).toBe(true)
	})

	it("allows intentionally zero-priced samples with an active 0.000 Item Price (has_price: true)", () => {
		expect(
			isItemMissingPrice({
				item_code: "CERAVE-SAMPLE",
				item_name: "Cerave Sample",
				rate: 0,
				price_list_rate: 0,
				has_price: true,
			}),
		).toBe(false)
	})

	it("allows normally priced items", () => {
		expect(
			isItemMissingPrice({ item_code: "ITEM-1", rate: 15.5, has_price: true }),
		).toBe(false)
	})

	it("never flags promotional free gift lines", () => {
		expect(
			isItemMissingPrice({
				item_code: "GIFT-1",
				rate: 0,
				is_free_item: 1,
				has_price: false,
			}),
		).toBe(false)
	})

	it("never flags template items at grid level (variants are checked on selection)", () => {
		expect(
			isItemMissingPrice({
				item_code: "TPL-1",
				rate: 0,
				has_variants: 1,
				has_price: false,
			}),
		).toBe(false)
	})

	it("remains backward-compatible when has_price is absent on legacy cached items", () => {
		expect(isItemMissingPrice({ item_code: "CACHED-1", rate: 0 })).toBe(false)
		expect(isItemMissingPrice(null)).toBe(false)
	})
})

describe("checkItemPrice", () => {
	const unpricedItem = {
		item_code: "UNPRICED-1",
		item_name: "Unpriced Lotion",
		rate: 0,
		has_price: false,
	}

	const sampleItem = {
		item_code: "CERAVE-SAMPLE",
		item_name: "Cerave Sample",
		rate: 0,
		has_price: true,
	}

	it("blocks unpriced items when cashier cannot edit rates", () => {
		const result = checkItemPrice(unpricedItem, { allowUserToEditRate: false })
		expect(result).toEqual({
			allowed: false,
			isWarning: false,
			missingPrice: true,
			reason: "missing_price_block",
		})
	})

	it("allows unpriced items with a warning when rate editing is enabled", () => {
		const result = checkItemPrice(unpricedItem, { allowUserToEditRate: true })
		expect(result).toEqual({
			allowed: true,
			isWarning: true,
			missingPrice: true,
			reason: "missing_price_warn",
		})
	})

	it("allows explicit 0.000 sample items without blocking or warning", () => {
		const result = checkItemPrice(sampleItem, { allowUserToEditRate: false })
		expect(result).toEqual({
			allowed: true,
			isWarning: false,
			missingPrice: false,
			reason: null,
		})
	})
})
