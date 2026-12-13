/**
 * Price Validation Utility
 *
 * Distinguishes unpriced items (no active general Item Price in the POS Profile's
 * selling price list, indicated by `has_price === false`) from intentionally
 * zero-priced items (samples/freebies with an explicit 0.000 Item Price, where
 * `has_price === true`, or promotional `is_free_item` gift rows).
 */

/**
 * Return true when an item has no active Item Price in the POS Profile's price list.
 *
 * - Promotional free gift lines (`is_free_item`) are never flagged.
 * - Template items (`has_variants`) are not flagged at the grid level because the
 *   concrete variant is validated once selected.
 * - Legacy/cached items without `has_price` (`undefined`) are not flagged to remain
 *   backward-compatible with existing offline caches and fixtures.
 *
 * @param {Object} item
 * @returns {boolean}
 */
export function isItemMissingPrice(item) {
	if (!item) return false
	if (item.is_free_item) return false
	if (item.has_variants) return false
	return item.has_price === false || item.has_price === 0
}

/**
 * Evaluate whether an item can be added to the POS cart based on its price status.
 *
 * - Priced items (including explicit 0.000 samples/freebies) → allowed, no warning.
 * - Unpriced items when `allowUserToEditRate` is false → blocked.
 * - Unpriced items when `allowUserToEditRate` is true → allowed with a warning so
 *   the cashier can set the rate in the cart.
 *
 * @param {Object} item
 * @param {{ allowUserToEditRate?: boolean }} [options]
 * @returns {{ allowed: boolean, isWarning: boolean, missingPrice: boolean, reason: string | null }}
 */
export function checkItemPrice(item, { allowUserToEditRate = false } = {}) {
	if (!isItemMissingPrice(item)) {
		return {
			allowed: true,
			isWarning: false,
			missingPrice: false,
			reason: null,
		}
	}

	if (allowUserToEditRate) {
		return {
			allowed: true,
			isWarning: true,
			missingPrice: true,
			reason: "missing_price_warn",
		}
	}

	return {
		allowed: false,
		isWarning: false,
		missingPrice: true,
		reason: "missing_price_block",
	}
}
