import { promoApi } from "@/utils/promoApi";
import { createResource } from "frappe-ui";
import { computed, ref, toRaw } from "vue";
import { isOffline, getCachedItem } from "@/utils/offline";
import { useSerialNumberStore } from "@/stores/serialNumber";
import { shiftState } from "@/composables/useShift";
import { SKIPPED, SkipIfBusyMutex } from "@/utils/mutex";
import { call } from "@/utils/apiWrapper";
import { logger } from "@/utils/logger";
import {
	formatCurrency,
	roundCurrency,
	unitRateLineDiscount,
	unitRoundedAmountDiscount,
} from "@/utils/currency";
import { fnfLockedDiscountAmount } from "@/utils/friendsAndFamily";
import { preCouponLineDiscount } from "@/utils/couponLines";
import { checkoutAttempts } from "@/utils/checkoutAttempts";
import { checkoutGuardName, currentUserId } from "@/utils/checkoutTabGuard";
import {
	checkoutKeyPayload,
	createSubmitRequestTracker,
	isSubmitTimeoutError,
} from "@/utils/submitRequestId";
import { classifyCheckoutError, isSyncInProgress } from "@/utils/checkoutErrors";
import { retryOnDeadlock } from "@/utils/retryOnDeadlock";
import { recoverTimedOutSubmit } from "@/utils/submitTimeoutRecovery";

const log = logger.create("Invoice");

// Shared gate for invoice submission across all useInvoice instances.
// A submit that arrives while another is in flight is dropped (returns null), never
// queued: queuing would re-run it after the first finishes, against an already
// cleared cart.
const submitGate = new SkipIfBusyMutex({
	timeout: 60000,
	name: "InvoiceSubmit",
});

function logDeadlockRetry(attempt, error) {
	const { kind } = classifyCheckoutError(error);
	log.warn(`Database ${kind} during checkout (attempt ${attempt}); retrying automatically`, {
		kind,
	});
}

// One idempotency key per unchanged checkout payload, shared by all instances.
const submitRequests = createSubmitRequestTracker();

export function useInvoice() {
	// Serial Number Store for returning serials when items are removed
	const serialStore = useSerialNumberStore();

	function resolveCustomerName() {
		return customer.value?.name || customer.value || defaultCustomerName.value || null;
	}

	// State
	const invoiceItems = ref([]);
	const customer = ref(null);
	const defaultCustomerName = ref(null);
	const payments = ref([]);
	const salesTeam = ref([]); // Sales team for Sales Invoice
	const posProfile = ref(null);
	const posOpeningShift = ref(null); // POS Opening Shift name
	const additionalDiscount = ref(0);
	const couponCode = ref(null);
	const taxRules = ref([]); // Tax rules from POS Profile
	const taxInclusive = ref(false); // Tax inclusive setting from POS Settings

	// Submission state - prevents duplicate submissions
	const isSubmitting = ref(false);

	// Performance: Incrementally maintained aggregates (updated on add/remove/change)
	// This avoids O(n) array reductions on every reactive change
	const _cachedSubtotal = ref(0);
	const _cachedTotalTax = ref(0);
	const _cachedTotalDiscount = ref(0);
	const _cachedTotalPaid = ref(0);

	// Resources
	const updateInvoiceResource = createResource({
		url: "pos_next.api.invoices.update_invoice",
		makeParams(params) {
			return { data: JSON.stringify(params.data) };
		},
		auto: false,
	});

	const submitInvoiceResource = createResource({
		url: "pos_next.api.invoices.submit_invoice",
		makeParams(params) {
			return {
				invoice: JSON.stringify(params.invoice),
				data: JSON.stringify(params.data || {}),
			};
		},
		auto: false,
		onError(error) {
			// Store the full error details for later access
			console.error("submitInvoiceResource onError:", error);

			// Attach the resource's error data to the error object
			if (submitInvoiceResource.error) {
				error.resourceError = submitInvoiceResource.error;
			}
		},
	});

	const applyOffersResource = createResource({
		url: promoApi.applyOffers(),
		makeParams({ invoice_data, selected_offers }) {
			const params = {
				invoice_data: JSON.stringify(invoice_data),
			};

			if (selected_offers && selected_offers.length) {
				params.selected_offers = JSON.stringify(selected_offers);
			}

			return params;
		},
		auto: false,
	});

	const getItemDetailsResource = createResource({
		url: "pos_next.api.items.get_item_details",
		auto: false,
	});

	/**
	 * Resolve UOM pricing from IndexedDB or server.
	 * Offline: reads item from IndexedDB for persisted uom_prices and conversion data.
	 * Online: fetches from server for customer-specific rates.
	 * @param {Object} item - Item with item_code, rate, price_list_rate
	 * @param {string} uom - Target UOM
	 * @param {number} conversionFactor - UOM conversion factor
	 * @param {number} qty - Quantity for pricing
	 * @returns {Promise<{rate: number, price_list_rate: number}>}
	 */
	async function resolveUomPricing(item, uom, conversionFactor, qty) {
		// When online, fetch server pricing for customer-specific rates
		if (!isOffline()) {
			try {
				const itemDetails = await getItemDetailsResource.submit({
					item_code: item.item_code,
					pos_profile: posProfile.value,
					customer: resolveCustomerName(),
					qty,
					uom,
				});
				return {
					rate: itemDetails.price_list_rate || itemDetails.rate,
					price_list_rate: itemDetails.price_list_rate,
				};
			} catch (err) {
				log.warn("Server UOM pricing unavailable, resolving from IndexedDB", err);
			}
		}

		// Offline: resolve from IndexedDB
		const cachedItem = await getCachedItem(item.item_code);
		const source = cachedItem || item;

		let rate;
		if (source.uom_prices?.[uom]) {
			rate = source.uom_prices[uom];
		} else {
			const baseRate = source.price_list_rate || source.rate || 0;
			const currentConversion = source.conversion_factor || 1;
			rate = (baseRate / currentConversion) * conversionFactor;
		}

		return { rate, price_list_rate: rate };
	}

	const getTaxesResource = createResource({
		url: "pos_next.api.pos_profile.get_taxes",
		auto: false,
	});

	const getDefaultCustomerResource = createResource({
		url: "pos_next.api.pos_profile.get_default_customer",
		makeParams({ pos_profile }) {
			return { pos_profile };
		},
		auto: false,
	});

	// ========================================================================
	// COMPUTED TOTALS - IMPORTANT: Subtotal uses price_list_rate (original price)
	// ========================================================================
	// Formula depends on tax_inclusive mode:
	//
	// TAX EXCLUSIVE (default):
	// - Subtotal: Sum of (price_list_rate × quantity) = net amounts
	// - Tax: Calculated and added on top
	// - Grand Total = Subtotal - Discount + Tax
	//
	// TAX INCLUSIVE:
	// - Subtotal: Sum of (price_list_rate × quantity) = gross amounts (includes tax)
	// - Tax: Extracted from prices (for display only)
	// - Grand Total = Subtotal - Discount (tax already included!)
	//
	// This ensures tax is not double-counted in inclusive mode!
	// ========================================================================
	// Use roundCurrency for monetary totals to match ERPNext's currency precision (from System Settings)
	const subtotal = computed(() => roundCurrency(_cachedSubtotal.value));
	const totalTax = computed(() => roundCurrency(_cachedTotalTax.value));
	const totalDiscount = computed(() =>
		roundCurrency(_cachedTotalDiscount.value + (additionalDiscount.value || 0))
	);
	const grandTotal = computed(() => {
		const discount = _cachedTotalDiscount.value + (additionalDiscount.value || 0);

		if (taxInclusive.value) {
			// Tax inclusive: Subtotal already includes tax, so don't add it again
			// Use roundCurrency to match ERPNext's currency precision (from System Settings)
			return roundCurrency(_cachedSubtotal.value - discount);
		} else {
			// Tax exclusive: Add tax on top of subtotal
			// Use roundCurrency to match ERPNext's currency precision (from System Settings)
			return roundCurrency(_cachedSubtotal.value + _cachedTotalTax.value - discount);
		}
	});
	const totalPaid = computed(() => _cachedTotalPaid.value);

	const remainingAmount = computed(() => {
		return grandTotal.value - totalPaid.value;
	});

	const canSubmit = computed(() => {
		return (
			invoiceItems.value.length > 0 && remainingAmount.value <= 0.01 // Allow small rounding differences
		);
	});

	// Actions
	function addItem(item, quantity = 1) {
		const itemUom = item.uom || item.stock_uom;
		const existingItem = invoiceItems.value.find(
			(i) => !i.is_free_item && i.item_code === item.item_code && i.uom === itemUom
		);

		if (existingItem) {
			// Store old values before update for incremental cache adjustment
			// Use price_list_rate for subtotal calculations (before discount)
			// IMPORTANT: Calculate oldAmount using same rounding as cache to ensure consistency
			const oldPriceListRate = existingItem.price_list_rate || existingItem.rate;
			const oldAmount = roundCurrency(
				existingItem.quantity * roundCurrency(oldPriceListRate)
			);
			const oldTax = existingItem.tax_amount || 0;
			const oldDiscount = existingItem.discount_amount || 0;

			// For serial items, merge the serial numbers
			if (existingItem.has_serial_no && item.serial_no) {
				const existingSerials = existingItem.serial_no
					? existingItem.serial_no.split("\n").filter((s) => s.trim())
					: [];
				const newSerials = item.serial_no.split("\n").filter((s) => s.trim());
				// Combine serials (avoid duplicates)
				const allSerials = [...new Set([...existingSerials, ...newSerials])];
				existingItem.serial_no = allSerials.join("\n");
				// For serial items, quantity must match serial count
				existingItem.quantity = allSerials.length;
			} else {
				existingItem.quantity += quantity;
			}
			recalculateItem(existingItem);

			// Update cache incrementally (new values - old values)
			// Use rounded price_list_rate for subtotal to match ERPNext
			const priceListRate = existingItem.price_list_rate || existingItem.rate;
			_cachedSubtotal.value +=
				roundCurrency(existingItem.quantity * roundCurrency(priceListRate)) - oldAmount;
			_cachedTotalTax.value += (existingItem.tax_amount || 0) - oldTax;
			_cachedTotalDiscount.value += (existingItem.discount_amount || 0) - oldDiscount;
		} else {
			const newItem = {
				item_code: item.item_code,
				item_name: item.item_name,
				rate: item.rate || item.price_list_rate || 0,
				price_list_rate: item.price_list_rate || item.rate || 0,
				quantity: quantity,
				discount_amount: 0,
				discount_percentage: 0,
				tax_amount: 0,
				amount: quantity * (item.rate || item.price_list_rate || 0),
				stock_qty: item.stock_qty || 0,
				image: item.image,
				uom: item.uom || item.stock_uom,
				stock_uom: item.stock_uom,
				conversion_factor: item.conversion_factor || 1,
				warehouse: item.warehouse,
				actual_batch_qty: item.actual_batch_qty || 0,
				has_batch_no: item.has_batch_no || 0,
				has_serial_no: item.has_serial_no || 0,
				batch_no: item.batch_no,
				batch_expiry_date: item.batch_expiry_date, // Cart meta row only, not sent to the server
				serial_no: item.serial_no,
				item_uoms: item.item_uoms || [], // Available UOMs for this item
				// Add item_group and brand for offer eligibility checking
				item_group: item.item_group,
				brand: item.brand,
				// Resolved barcode flag - prevents editing qty/uom/rate for weighted/priced barcodes
				is_resolved_barcode: item.is_resolved_barcode || false,
				// Stock validation fields — needed for qty increase checks in cart
				// Prefer Bin qty (original_stock). Grid actual_qty is remaining after cart reserve.
				actual_qty: item.original_stock ?? item.actual_qty ?? 0,
				original_stock: item.original_stock ?? item.actual_qty ?? 0,
				is_stock_item: item.is_stock_item ?? 1,
				is_bundle: item.is_bundle || false,
				allow_negative_stock: item.allow_negative_stock || 0,
				// Optional item-level Sales Person (commission attribution)
				sales_person: item.sales_person || null,
				sales_person_name: item.sales_person_name || null,
			};
			invoiceItems.value.push(newItem);
			// Recalculate the newly added item to apply taxes
			recalculateItem(newItem);

			// Update cache incrementally (add new item values)
			// Use rounded price_list_rate for subtotal to match ERPNext
			const priceListRate = newItem.price_list_rate || newItem.rate;
			_cachedSubtotal.value += roundCurrency(
				newItem.quantity * roundCurrency(priceListRate)
			);
			_cachedTotalTax.value += newItem.tax_amount || 0;
			_cachedTotalDiscount.value += newItem.discount_amount || 0;
		}
	}

	/**
	 * Removes an item from the invoice
	 * @param {string} itemCode - The item code to remove
	 * @param {string|null} uom - Optional UOM to match when same item exists with different UOMs.
	 *                            If provided, only removes the item with matching item_code AND uom.
	 *                            If null, removes the first item matching item_code.
	 */
	function removeItem(itemCode, uom = null) {
		let itemToRemove;
		if (uom) {
			itemToRemove = invoiceItems.value.find(
				(i) => i.item_code === itemCode && i.uom === uom
			);
		} else {
			itemToRemove = invoiceItems.value.find((i) => i.item_code === itemCode);
		}

		if (itemToRemove) {
			// Update cache incrementally (subtract removed item values)
			// Use effective rate (manually edited rate or price_list_rate)
			const isManuallyEdited = itemToRemove.is_rate_manually_edited === 1;
			const effectiveRate = isManuallyEdited
				? itemToRemove.rate
				: itemToRemove.price_list_rate || itemToRemove.rate;
			_cachedSubtotal.value -= roundCurrency(
				itemToRemove.quantity * roundCurrency(effectiveRate)
			);
			_cachedTotalTax.value -= itemToRemove.tax_amount || 0;
			_cachedTotalDiscount.value -= itemToRemove.discount_amount || 0;

			// Return serial numbers back to cache if item has serials
			if (itemToRemove.serial_no && itemToRemove.has_serial_no) {
				serialStore.returnSerials(itemCode, itemToRemove.serial_no);
			}
		}

		if (uom) {
			invoiceItems.value = invoiceItems.value.filter(
				(i) => !(i.item_code === itemCode && i.uom === uom)
			);
		} else {
			invoiceItems.value = invoiceItems.value.filter((i) => i.item_code !== itemCode);
		}
	}

	/**
	 * Updates the quantity of an item in the invoice
	 * @param {string} itemCode - The item code to update
	 * @param {number} quantity - The new quantity value
	 * @param {string|null} uom - Optional UOM to match when same item exists with different UOMs.
	 *                            If provided, only updates the item with matching item_code AND uom.
	 *                            If null, updates the first item matching item_code.
	 */
	function updateItemQuantity(itemCode, quantity, uom = null) {
		let item;
		if (uom) {
			item = invoiceItems.value.find(
				(i) => i.item_code === itemCode && i.uom === uom && !i.is_free_item
			);
		} else {
			item = invoiceItems.value.find((i) => i.item_code === itemCode && !i.is_free_item);
		}

		if (item) {
			// Store old values before update for incremental cache adjustment
			// Use effective rate (manually edited rate or price_list_rate)
			const isManuallyEdited = item.is_rate_manually_edited === 1;
			const effectiveRate = isManuallyEdited ? item.rate : item.price_list_rate || item.rate;
			const oldAmount = roundCurrency(item.quantity * roundCurrency(effectiveRate));
			const oldTax = item.tax_amount || 0;
			const oldDiscount = item.discount_amount || 0;
			const oldQuantity = item.quantity;

			const newQuantity = Number.parseFloat(quantity) || 1;

			// Handle serial number items - adjust serials when quantity changes
			if (item.has_serial_no && item.serial_no) {
				const serialList = item.serial_no.split("\n").filter((s) => s.trim());

				if (newQuantity < oldQuantity) {
					// Quantity decreased - return excess serials to cache
					const serialsToReturn = serialList.slice(newQuantity);
					const serialsToKeep = serialList.slice(0, newQuantity);

					if (serialsToReturn.length > 0) {
						serialStore.returnSerials(itemCode, serialsToReturn);
						item.serial_no = serialsToKeep.join("\n");
					}
				}
				// Note: Increasing quantity for serial items requires selecting new serials
				// which should be handled by reopening the serial dialog
			}

			item.quantity = newQuantity;
			recalculateItem(item);

			// Update cache incrementally (new values - old values)
			// Use effective rate for manually edited items
			_cachedSubtotal.value +=
				roundCurrency(item.quantity * roundCurrency(effectiveRate)) - oldAmount;
			_cachedTotalTax.value += (item.tax_amount || 0) - oldTax;
			_cachedTotalDiscount.value += (item.discount_amount || 0) - oldDiscount;
		}
	}

	function updateItemRate(itemCode, rate, isManualEdit = false) {
		const item = invoiceItems.value.find((i) => i.item_code === itemCode);
		if (item) {
			// Store old values before update for incremental cache adjustment
			// Use effective rate (manually edited rate or price_list_rate)
			const wasManuallyEdited = item.is_rate_manually_edited === 1;
			const oldEffectiveRate = wasManuallyEdited
				? item.rate
				: item.price_list_rate || item.rate;
			const oldAmount = roundCurrency(item.quantity * roundCurrency(oldEffectiveRate));
			const oldTax = item.tax_amount || 0;
			const oldDiscount = item.discount_amount || 0;

			const newRate = Number.parseFloat(rate) || 0;

			// Update rate but PRESERVE price_list_rate (original catalog price)
			// This maintains auditability - we can always see the original price
			item.rate = newRate;
			// price_list_rate is NOT updated - it remains the original catalog price

			// Track manual rate edits for audit purposes
			const originalPriceListRate = item.price_list_rate || oldEffectiveRate;
			if (isManualEdit && newRate !== originalPriceListRate) {
				item.is_rate_manually_edited = 1;
				item.original_rate = originalPriceListRate;
			}

			recalculateItem(item);

			// Update cache incrementally (new values - old values)
			// Use the new rate for manually edited items
			const isNowManuallyEdited = item.is_rate_manually_edited === 1;
			const newEffectiveRate = isNowManuallyEdited
				? item.rate
				: item.price_list_rate || item.rate;
			_cachedSubtotal.value +=
				roundCurrency(item.quantity * roundCurrency(newEffectiveRate)) - oldAmount;
			_cachedTotalTax.value += (item.tax_amount || 0) - oldTax;
			_cachedTotalDiscount.value += (item.discount_amount || 0) - oldDiscount;
		}
	}

	function updateItemDiscount(itemCode, discountPercentage) {
		const item = invoiceItems.value.find((i) => i.item_code === itemCode);
		if (item) {
			// Validate discount percentage (0-100)
			let validDiscount = Number.parseFloat(discountPercentage) || 0;
			if (validDiscount < 0) validDiscount = 0;
			if (validDiscount > 100) validDiscount = 100;

			// Store old values before update for incremental cache adjustment
			// Use effective rate (manually edited rate or price_list_rate)
			const isManuallyEdited = item.is_rate_manually_edited === 1;
			const effectiveRate = isManuallyEdited ? item.rate : item.price_list_rate || item.rate;
			const oldAmount = roundCurrency(item.quantity * roundCurrency(effectiveRate));
			const oldTax = item.tax_amount || 0;
			const oldDiscount = item.discount_amount || 0;

			item.discount_percentage = validDiscount;
			item.discount_amount = 0; // Let recalculateItem compute it
			recalculateItem(item);

			// Update cache incrementally (new values - old values)
			// Use effective rate for manually edited items
			_cachedSubtotal.value +=
				roundCurrency(item.quantity * roundCurrency(effectiveRate)) - oldAmount;
			_cachedTotalTax.value += (item.tax_amount || 0) - oldTax;
			_cachedTotalDiscount.value += (item.discount_amount || 0) - oldDiscount;
		}
	}

	function calculateDiscountAmount(discount, baseAmount = null) {
		/**
		 * ⭐ SINGLE SOURCE OF TRUTH FOR ALL DISCOUNT CALCULATIONS ⭐
		 *
		 * This function centralizes discount calculation logic.
		 * All components should use this for consistency.
		 *
		 * IMPORTANT: Discounts are ALWAYS calculated on SUBTOTAL (before tax)
		 * This ensures tax is applied AFTER discount, which is the correct order.
		 *
		 * Calculation Order:
		 * 1. Subtotal (item total)
		 * 2. - Discount (calculated here)
		 * 3. = Net Amount
		 * 4. + Tax (on net amount)
		 * 5. = Grand Total
		 *
		 * @param {Object} discount - { percentage, amount, offer }
		 * @param {Number} baseAmount - Base amount to calculate on (defaults to subtotal)
		 * @returns {Number} Calculated discount amount
		 */
		if (!discount) return 0;

		const base = baseAmount !== null ? baseAmount : subtotal.value;

		if (discount.percentage > 0) {
			// Percentage discount on SUBTOTAL (before tax)
			return roundCurrency((base * discount.percentage) / 100);
		} else if (discount.amount > 0) {
			// Fixed amount discount
			return roundCurrency(discount.amount);
		}

		return 0;
	}

	function applyDiscount(discount) {
		/**
		 * Apply discount as Additional Discount (grand total level)
		 * This prevents conflicts with item-level pricing rules
		 * @param {Object} discount - { percentage, amount, name, code, apply_on }
		 */
		if (!discount) return;

		// Store coupon code for tracking
		couponCode.value = discount.code || discount.name;

		const baseAmount =
			typeof discount.base_amount === "number" ? discount.base_amount : subtotal.value;

		// Use centralized calculation to handle percentage/amount and clamping
		let discountAmount = calculateDiscountAmount(discount, baseAmount);

		// Clamp discount to the same base the coupon was calculated against
		if (discountAmount > baseAmount) {
			discountAmount = baseAmount;
		}

		// Ensure non-negative
		if (discountAmount < 0) {
			discountAmount = 0;
		}

		// Apply discount as Additional Discount on grand total
		// This preserves item-level pricing rules while applying coupon discount
		additionalDiscount.value = discountAmount;

		// Rebuild cache after applying additional discount
		rebuildIncrementalCache();
	}

	function removeDiscount() {
		/**
		 * Remove additional discount (coupon discount)
		 */
		// Clear additional discount
		additionalDiscount.value = 0;

		// Clear coupon code
		couponCode.value = null;

		// Rebuild cache after removing discount
		rebuildIncrementalCache();
	}

	// Performance: Cache tax calculation to avoid repeated loops
	let cachedTaxRate = 0;
	let taxRulesCacheKey = "";

	function calculateTotalTaxRate() {
		// Create cache key from tax rules
		const currentKey = JSON.stringify(taxRules.value);

		// Return cached value if tax rules haven't changed
		if (currentKey === taxRulesCacheKey && cachedTaxRate !== 0) {
			return cachedTaxRate;
		}

		// Calculate total tax rate
		let totalRate = 0;
		if (taxRules.value && taxRules.value.length > 0) {
			for (const taxRule of taxRules.value) {
				if (
					taxRule.charge_type === "On Net Total" ||
					taxRule.charge_type === "On Previous Row Total"
				) {
					totalRate += taxRule.rate || 0;
				}
			}
		}

		// Cache the result
		cachedTaxRate = totalRate;
		taxRulesCacheKey = currentKey;

		return totalRate;
	}

	function rebuildIncrementalCache() {
		/**
		 * Rebuild cache from scratch - used when bulk operations modify all items
		 * (e.g., loading tax rules, applying discounts to all items)
		 */
		_cachedSubtotal.value = 0;
		_cachedTotalTax.value = 0;
		_cachedTotalDiscount.value = 0;

		for (const item of invoiceItems.value) {
			// Use manually edited rate if set, otherwise use price_list_rate
			const isManuallyEdited = item.is_rate_manually_edited === 1;
			const effectiveRate = isManuallyEdited ? item.rate : item.price_list_rate || item.rate;
			_cachedSubtotal.value += roundCurrency(item.quantity * roundCurrency(effectiveRate));
			_cachedTotalTax.value += item.tax_amount || 0;
			_cachedTotalDiscount.value += item.discount_amount || 0;
		}

		_cachedTotalPaid.value = 0;
		for (const payment of payments.value) {
			_cachedTotalPaid.value += payment.amount || 0;
		}
	}

	/**
	 * Recalculates all pricing fields for an invoice item.
	 *
	 * This function is the single source of truth for item-level calculations,
	 * ensuring consistency between UI display and backend invoice data.
	 *
	 * Calculation Flow:
	 * 1. Base Amount    = price_list_rate × quantity
	 * 2. Discount       = Applied based on percentage or fixed amount
	 * 3. Net Amount     = Base Amount - Discount (may include/exclude tax)
	 * 4. Tax Amount     = Calculated based on tax_inclusive mode
	 * 5. Final Amount   = Stored in item.amount for backend processing
	 *
	 * Important Design Decisions:
	 * - item.rate always reflects the original list price (price_list_rate)
	 * - Discounts are stored separately (discount_amount, discount_percentage)
	 * - This allows UI to display original prices with clear discount visibility
	 * - Backend receives calculated net rate (amount/quantity) for accurate totals
	 *
	 * Tax Modes:
	 * - Tax Inclusive: Price includes tax. Extract net = gross / (1 + tax_rate)
	 * - Tax Exclusive: Tax added on top. Tax = net × tax_rate
	 *
	 * @param {Object} item - Invoice item object with quantity, rates, and discount fields
	 */
	function recalculateItem(item) {
		// Determine the base unit price
		// If rate was manually edited, use the edited rate; otherwise use price_list_rate
		const isManuallyEdited = item.is_rate_manually_edited === 1;
		const effectiveRate = isManuallyEdited ? item.rate : item.price_list_rate || item.rate;
		const roundedRate = roundCurrency(effectiveRate);
		const baseAmount = roundCurrency(item.quantity * roundedRate);

		// Calculate discount from either percentage or fixed amount
		// A fixed-amount discount also gets a derived percentage (for display and
		// the payload). Remember that the percentage was derived, so the next
		// recalc (e.g. a qty change) keeps the fixed amount instead of re-reading
		// the stale percentage as a real percentage discount. Any caller that
		// writes a different percentage, or clears the amount, leaves amount mode.
		const amountMode =
			item.discount_mode === "amount" &&
			item.discount_amount > 0 &&
			(!(item.discount_percentage > 0) ||
				item.discount_percentage === item._derived_discount_percentage);
		let discountAmount = 0;
		// Friends & Family (PN-130): the server's line amount is authoritative —
		// a capped line carries an unrounded %, so recomputing would drift.
		const fnfAmount = isManuallyEdited ? null : fnfLockedDiscountAmount(item, baseAmount);
		if (fnfAmount !== null) {
			discountAmount = fnfAmount;
		} else if (!amountMode && item.discount_percentage > 0) {
			// The invoice saves the unit rate the cart sends, so every discount is priced
			// per unit: a % as a unit rate at currency precision, times qty, as apply_offers
			// prices it. The cart then shows and collects what the invoice saves (G6, G8).
			discountAmount = unitRateLineDiscount(roundedRate, item.quantity, item.discount_percentage);
			// Stacked percentages stop at the line's value (100%), never beyond it.
			if (item.discount_percentage > 100) item.discount_percentage = 100;
			item.discount_mode = "percentage";
			item._unit_discount_amount = null;
		} else if (item.discount_amount > 0) {
			// A fixed amount is taken as whole cents a unit (G8). What was asked for is
			// kept, so a qty change splits the asked amount again, not the last rounding.
			const requested =
				item._requested_discount_amount > 0 && item.discount_amount === item._unit_discount_amount
					? item._requested_discount_amount
					: item.discount_amount;
			discountAmount = unitRoundedAmountDiscount(requested, item.quantity, baseAmount);
			item._requested_discount_amount = requested;
			item._unit_discount_amount = discountAmount;
			// Sync percentage when amount is provided directly
			item.discount_percentage = baseAmount > 0 ? (discountAmount / baseAmount) * 100 : 0;
			item.discount_mode = "amount";
			item._derived_discount_percentage = item.discount_percentage;
		} else {
			item.discount_mode = null;
			item._unit_discount_amount = null;
		}
		// Stacked discounts stop at the line's value (100%), never beyond it.
		if (discountAmount > baseAmount) {
			discountAmount = baseAmount;
		}
		item.discount_amount = discountAmount;

		// Calculate tax based on inclusive/exclusive mode
		// Use currency precision for all monetary calculations to match ERPNext
		const totalTaxRate = calculateTotalTaxRate();
		let netAmount = 0;
		let taxAmount = 0;

		if (taxInclusive.value && totalTaxRate > 0) {
			// Tax-inclusive: Work backwards from gross to extract net and tax
			const grossAmount = roundCurrency(baseAmount - discountAmount);
			netAmount = roundCurrency(grossAmount / (1 + totalTaxRate / 100));
			taxAmount = roundCurrency(grossAmount - netAmount);
		} else {
			// Tax-exclusive: Calculate tax on top of net amount
			netAmount = roundCurrency(baseAmount - discountAmount);
			taxAmount = roundCurrency((netAmount * totalTaxRate) / 100);
		}

		// Update item fields with rounded values
		item.tax_amount = taxAmount;
		// For manually edited rates, preserve the edited rate; otherwise use price_list_rate
		if (!isManuallyEdited) {
			item.rate = effectiveRate; // Preserve original price for display
		}
		// If manually edited, item.rate is already set to the edited value
		item.amount = netAmount; // Net amount for backend calculations
	}

	/**
	 * Compute the rate to send to ERPNext based on tax mode.
	 * - Tax-inclusive: gross rate (price - discount, before tax extraction)
	 * - Tax-exclusive: net rate (amount / qty, after discount)
	 */
	function computeBackendRate(item) {
		const qty = item.quantity || item.qty || 1;
		const priceListRate = item.price_list_rate || item.rate || 0;
		const discountAmount = item.discount_amount || 0;

		if (taxInclusive.value) {
			// Gross rate: price minus per-unit discount
			return roundCurrency(priceListRate - discountAmount / qty);
		}
		// Net rate: total amount divided by quantity
		return qty > 0 ? roundCurrency((item.amount || 0) / qty) : item.rate || 0;
	}

	/**
	 * Convert pricing_rules to comma-separated string.
	 * Handles: array, string, or empty value.
	 */
	function stringifyPricingRules(pricingRules) {
		if (!pricingRules) return "";
		if (Array.isArray(pricingRules)) return pricingRules.join(",");
		return String(pricingRules);
	}

	/**
	 * Format cart items for server submission.
	 * Used by both online and offline flows for consistent formatting.
	 *
	 * Legacy carts could mark same-item BOGO only via `free_qty` on the paid line.
	 * Sales Invoice Item has no `free_qty` field — ERPNext expects a second row with
	 * is_free_item=1. When there is no matching dedicated free row, synthesize one.
	 *
	 * @param {Array} items - Raw cart items
	 * @returns {Array} Items formatted for ERPNext Sales Invoice
	 */
	function formatItemsForSubmission(items) {
		const isAppliedCouponLine = (item) =>
			item.discount_source === "coupon" &&
			item.coupon_code &&
			item.coupon_code === couponCode.value;
		const mapRow = (item) => ({
			item_code: item.item_code,
			item_name: item.item_name,
			qty: item.quantity || item.qty || 1,
			rate: item.is_free_item ? 0 : computeBackendRate(item),
			price_list_rate: item.is_free_item
				? 0
				: roundCurrency(item.price_list_rate || item.rate),
			uom: item.uom,
			warehouse: item.warehouse,
			batch_no: item.batch_no,
			serial_no: item.serial_no,
			use_serial_batch_fields: item.batch_no || item.serial_no ? 1 : 0,
			conversion_factor: item.conversion_factor || 1,
			discount_percentage: roundCurrency(item.discount_percentage || 0),
			discount_amount: roundCurrency(item.discount_amount || 0),
			pricing_rules: stringifyPricingRules(item.pricing_rules),
			// Manual rate edit tracking for audit logging
			is_rate_manually_edited: item.is_rate_manually_edited || 0,
			original_rate: item.original_rate || null,
			is_free_item: item.is_free_item || 0,
			// Lines discounted by a line-level coupon; posnext_promotions re-checks them on validate.
			posnext_coupon_code: isAppliedCouponLine(item) ? item.coupon_code : null,
			posnext_coupon_discount: isAppliedCouponLine(item)
				? Math.max(
						roundCurrency((item.discount_amount || 0) - preCouponLineDiscount(item)),
						0
				  )
				: 0,
			sales_person: item.sales_person || null,
		});

		const out = [];
		for (const item of items) {
			out.push(mapRow(item));
			const fq = Number.parseFloat(item.free_qty) || 0;
			if (!item.is_free_item && fq > 0) {
				const u = item.uom || item.stock_uom;
				const hasDedicatedFree = items.some(
					(i) =>
						i.is_free_item &&
						i.item_code === item.item_code &&
						(i.uom || i.stock_uom) === u
				);
				if (!hasDedicatedFree) {
					out.push({
						item_code: item.item_code,
						item_name: item.item_name,
						qty: fq,
						rate: 0,
						price_list_rate: 0,
						uom: item.uom,
						warehouse: item.warehouse,
						batch_no: item.batch_no,
						serial_no: item.serial_no,
						use_serial_batch_fields: item.batch_no || item.serial_no ? 1 : 0,
						conversion_factor: item.conversion_factor || 1,
						discount_percentage: 0,
						discount_amount: 0,
						pricing_rules: stringifyPricingRules(item.pricing_rules),
						is_rate_manually_edited: 0,
						original_rate: null,
						is_free_item: 1,
						// Inherit parent line SP so free rows never block coverage
						sales_person: item.sales_person || null,
					});
				}
			}
		}
		return out;
	}

	function addPayment(payment) {
		const amount = Number.parseFloat(payment.amount) || 0;
		payments.value.push({
			mode_of_payment: payment.mode_of_payment,
			amount: amount,
			type: payment.type,
		});
		// Update cache incrementally
		_cachedTotalPaid.value += amount;
	}

	function removePayment(index) {
		if (payments.value[index]) {
			// Update cache incrementally (subtract removed payment)
			_cachedTotalPaid.value -= payments.value[index].amount || 0;
		}
		payments.value.splice(index, 1);
	}

	function updatePayment(index, amount) {
		if (payments.value[index]) {
			// Store old value before update for incremental cache adjustment
			const oldAmount = payments.value[index].amount || 0;
			const newAmount = Number.parseFloat(amount) || 0;

			payments.value[index].amount = newAmount;

			// Update cache incrementally (new value - old value)
			_cachedTotalPaid.value += newAmount - oldAmount;
		}
	}

	function serializeInvoicePayments(rawPayments) {
		return rawPayments
			.filter((payment) => !payment?.is_customer_credit)
			.map((payment) => ({
				mode_of_payment: payment.mode_of_payment,
				amount: payment.amount,
				type: payment.type,
			}));
	}

	function buildCustomerCreditPayload(rawPayments) {
		const creditPayments = rawPayments.filter((payment) => payment?.is_customer_credit);

		if (!creditPayments.length) {
			return {
				invoicePayments: serializeInvoicePayments(rawPayments),
				redeemedCustomerCredit: 0,
				customerCreditDict: [],
			};
		}

		const creditSources = new Map();
		for (const payment of creditPayments) {
			for (const credit of payment.credit_details || []) {
				if (!credit?.type || !credit?.credit_origin) continue;
				const key = `${credit.type}:${credit.credit_origin}`;
				if (!creditSources.has(key)) {
					creditSources.set(key, credit);
				}
			}
		}

		const redeemedCustomerCredit = roundCurrency(
			creditPayments.reduce((sum, payment) => sum + Number(payment.amount || 0), 0)
		);

		let remainingCreditToAllocate = redeemedCustomerCredit;
		const customerCreditDict = [];

		for (const credit of creditSources.values()) {
			if (remainingCreditToAllocate <= 0) break;

			const availableCredit = roundCurrency(
				Number(credit.available_credit ?? credit.total_credit ?? 0)
			);
			if (availableCredit <= 0) continue;

			const creditToRedeem = Math.min(availableCredit, remainingCreditToAllocate);
			if (creditToRedeem <= 0) continue;

			customerCreditDict.push({
				...credit,
				credit_to_redeem: roundCurrency(creditToRedeem),
			});
			remainingCreditToAllocate = roundCurrency(remainingCreditToAllocate - creditToRedeem);
		}

		if (remainingCreditToAllocate > 0.01) {
			throw new Error("Unable to allocate the selected customer credit");
		}

		return {
			invoicePayments: serializeInvoicePayments(rawPayments),
			redeemedCustomerCredit,
			customerCreditDict,
		};
	}

	async function saveDraft(targetDoctype = "Sales Invoice") {
		/**
		 * Save invoice as draft (Step 1)
		 * This creates the invoice with docstatus=0
		 */
		// Use toRaw() to ensure we get current, non-reactive values (prevents stale cached quantities)
		const rawItems = toRaw(invoiceItems.value);
		const rawPayments = toRaw(payments.value);
		const { invoicePayments } = buildCustomerCreditPayload(rawPayments);

		const invoiceData = {
			doctype: targetDoctype,
			pos_profile: posProfile.value,
			posa_pos_opening_shift: posOpeningShift.value,
			customer: resolveCustomerName(),
			items: formatItemsForSubmission(rawItems),
			payments: invoicePayments,
			discount_amount: additionalDiscount.value || 0,
			coupon_code: couponCode.value,
			is_pos: 1,
			update_stock: 1,
		};

		if (targetDoctype === "Sales Order") {
			const today = new Date().toISOString().split("T")[0];
			invoiceData.delivery_date = today;
			invoiceData.transaction_date = today;
		}

		const result = await updateInvoiceResource.submit({ data: invoiceData });
		return result?.data || result;
	}

	/**
	 * The server answered "this sale already exists" (or the recovery check found it). If the cart
	 * was edited after an attempt under this key, that sale may be a different basket than the one
	 * on screen. Returns the error to show when the totals disagree, otherwise null.
	 */
	function mismatchWithExistingSale(existing) {
		if (!submitRequests.edited()) return null;
		const existingTotal = Number(existing?.grand_total);
		if (!Number.isFinite(existingTotal)) return null;
		const cartTotal = grandTotal.value;
		if (Math.abs(roundCurrency(existingTotal) - roundCurrency(cartTotal)) < 0.005) {
			log.warn("An edited cart matched the earlier sale by total", { name: existing.name });
			return null;
		}
		const error = new Error(
			`Invoice ${existing.name} (total ${formatCurrency(
				existingTotal
			)}) was already created from an earlier attempt of this sale, but the cart now totals ${formatCurrency(
				cartTotal
			)}. Check Invoice History. If that invoice is correct, clear the cart. If it is not, cancel it there and press pay again.`
		);
		error.duplicateMismatch = true;
		error.existingInvoice = existing.name;
		return error;
	}

	async function submitInvoice(
		targetDoctype = "Sales Invoice",
		deliveryDate = null,
		writeOffAmount = 0,
		isCreditSale = false,
		receivableAccount = null
	) {
		/**
		 * Two-step submission process with mutex protection:
		 * 1. Create/update draft invoice
		 * 2. Validate stock and submit
		 *
		 * The mutex prevents duplicate invoice creation from:
		 * - Rapid double-clicks on payment buttons
		 * - Concurrent submissions from multiple UI interactions
		 * - Credit sales where full amount goes on account
		 *
		 * @param {string} targetDoctype - The document type to create (Sales Invoice or Sales Order)
		 * @param {string|null} deliveryDate - Delivery date for Sales Orders
		 * @param {number} writeOffAmount - Amount to write off (small remaining balances)
		 */
		// Set once the cashier has been told this attempt timed out: the request may still
		// finish later, and must then leave the (possibly new) cart and guard alone.
		const attempt = { abandoned: false, key: null, summary: null };
		return await submitGate
			.run(async () => {
				// Check if already submitting (belt and suspenders with mutex)
				if (isSubmitting.value) {
					log.warn("Invoice submission already in progress, skipping duplicate request");
					return null;
				}

				isSubmitting.value = true;

				try {
					// Step 1: Create invoice draft
					// Use toRaw() to ensure we get current, non-reactive values (prevents stale cached quantities)
					const rawItems = toRaw(invoiceItems.value);
					const rawPayments = toRaw(payments.value);
					const rawSalesTeam = toRaw(salesTeam.value);
					const { invoicePayments, redeemedCustomerCredit, customerCreditDict } =
						buildCustomerCreditPayload(rawPayments);

					const invoiceData = {
						doctype: targetDoctype,
						pos_profile: posProfile.value,
						posa_pos_opening_shift: posOpeningShift.value,
						customer: resolveCustomerName(),
						items: formatItemsForSubmission(rawItems),
						payments: invoicePayments,
						discount_amount: additionalDiscount.value || 0,
						coupon_code: couponCode.value,
						is_pos: 1,
						update_stock: 1, // Critical: Ensures stock is updated
					};

					// "Pay on Receivable Account": route the invoice's debit_to to a chosen AR
					if (receivableAccount) {
						invoiceData.receivable_account = receivableAccount;
					}

					if (targetDoctype === "Sales Order" && deliveryDate) {
						invoiceData.delivery_date = deliveryDate;
					}

					// Add sales_team if provided
					if (rawSalesTeam && rawSalesTeam.length > 0) {
						invoiceData.sales_team = rawSalesTeam.map((member) => ({
							sales_person: member.sales_person,
							allocated_percentage: member.allocated_percentage || 0,
						}));
					}

					const submitData = {
						change_amount:
							remainingAmount.value < 0 ? Math.abs(remainingAmount.value) : 0,
						write_off_amount: writeOffAmount || 0,
						// Pass cashier invoice-level team explicitly — never rely on the
						// draft's rebuilt sales_team (item-level SPs aggregated in).
						sales_team:
							rawSalesTeam && rawSalesTeam.length > 0
								? rawSalesTeam.map((member) => ({
										sales_person: member.sales_person,
										allocated_percentage: member.allocated_percentage || 0,
								  }))
								: [],
					};

					if (redeemedCustomerCredit > 0 && customerCreditDict.length > 0) {
						submitData.redeemed_customer_credit = redeemedCustomerCredit;
						submitData.customer_credit_dict = customerCreditDict;
					}
					if (isCreditSale && invoicePayments.length === 0) {
						submitData.is_credit_sale = 1;
					}

					// Same payload => same key, so a retry after a client timeout is
					// de-duplicated by the server instead of creating a second invoice.
					submitData.client_request_id = submitRequests.idFor(
						checkoutKeyPayload(invoiceData, submitData)
					);
					attempt.key = submitData.client_request_id;
					// Not part of the fingerprint above: it is derived from it. The server uses it to
					// give this cart one draft, however many times the request arrives.
					invoiceData.draft_key = submitRequests.draftKey();
					attempt.summary = {
						posProfile: posProfile.value,
						total: grandTotal.value,
						itemCount: rawItems.length,
						customer: resolveCustomerName(),
						doctype: targetDoctype,
						guardName: checkoutGuardName({
							posProfile: posProfile.value,
							user: currentUserId(),
							shift: posOpeningShift.value,
						}),
					};
					// Written BEFORE the request: if this tab dies mid-sale, the next page still
					// knows which key to ask the server about. While this tab (or any live tab)
					// holds the checkout slot the banner leaves it alone.
					checkoutAttempts.record({
						key: attempt.key,
						...attempt.summary,
						inFlight: true,
					});

					// The draft of this cart: its name and totals come back, never the document. Each press of
					// Pay on the same unchanged cart (same key) reuses the draft of the first attempt: no second
					// draft, no second invoice-number lock.
					const createDraft = async () => {
						const draftInvoice = await retryOnDeadlock(
							() => updateInvoiceResource.submit({ data: invoiceData }),
							{ onRetry: logDeadlockRetry }
						);

						const draft =
							draftInvoice &&
							typeof draftInvoice === "object" &&
							"data" in draftInvoice
								? draftInvoice.data
								: draftInvoice;
						if (!draft || !draft.name) {
							throw new Error(
								"Failed to create draft invoice - no invoice name returned"
							);
						}

						submitRequests.rememberDraft(draft);
						return draft;
					};

					// The server loads the draft by name: that name is all it is sent
					const submitDraft = (draft) =>
						retryOnDeadlock(
							() =>
								submitInvoiceResource.submit({
									invoice: { doctype: targetDoctype, name: draft.name },
									data: submitData,
								}),
							{ onRetry: logDeadlockRetry }
						);

					let invoiceDoc = submitRequests.draft();
					const reusedDraft = Boolean(invoiceDoc);
					if (reusedDraft) {
						log.info("Reusing the draft of the previous attempt", {
							name: invoiceDoc.name,
						});
					} else {
						invoiceDoc = await createDraft();
					}

					try {
						let result;
						try {
							result = await submitDraft(invoiceDoc);
						} catch (error) {
							// A remembered draft may have been deleted since:
							// make it again from the cart, once, and submit that, under the same key
							const type = error?.exc_type || submitInvoiceResource.error?.exc_type;
							if (!reusedDraft || type !== "DoesNotExistError") throw error;
							log.warn("The remembered draft is gone; creating it again", {
								name: invoiceDoc.name,
							});
							invoiceDoc = await createDraft();
							result = await submitDraft(invoiceDoc);
						}

						// Check if resource has error (frappe-ui pattern)
						if (submitInvoiceResource.error) {
							const resourceError = submitInvoiceResource.error;
							console.error("Submit invoice resource error:", resourceError);

							// Create a detailed error object
							const detailedError = new Error(
								resourceError.message || "Invoice submission failed"
							);
							detailedError.exc_type = resourceError.exc_type;
							detailedError._server_messages = resourceError._server_messages;
							detailedError.httpStatus = resourceError.httpStatus;
							detailedError.messages = resourceError.messages;

							throw detailedError;
						}

						// The sale exists, whether or not this screen still waits for it: an earlier
						// attempt with this key that was left "unknown" is now settled.
						checkoutAttempts.settle(attempt.key);
						// "Duplicate prevented" after the cart was edited: that sale may be a different
						// basket. Keep the cart and the key; the cashier decides.
						if (result?.duplicate_prevented) {
							const mismatch = mismatchWithExistingSale(result);
							if (mismatch) throw mismatch;
						}
						if (!attempt.abandoned) {
							submitRequests.reset();
							resetInvoice({ refreshCustomer: false });
						}
						return result;
					} catch (error) {
						// Preserve original error object with all its properties
						console.error("Submit invoice error:", error);
						console.log("submitInvoiceResource.error:", submitInvoiceResource.error);

						// If resource has error data, extract and attach it
						if (submitInvoiceResource.error) {
							const resourceError = submitInvoiceResource.error;
							console.log("Resource error details:", {
								exc_type: resourceError.exc_type,
								_server_messages: resourceError._server_messages,
								httpStatus: resourceError.httpStatus,
								messages: resourceError.messages,
								messagesContent: JSON.stringify(resourceError.messages),
								data: resourceError.data,
								exception: resourceError.exception,
								keys: Object.keys(resourceError),
							});

							// The messages array likely contains the detailed error info
							if (resourceError.messages && resourceError.messages.length > 0) {
								console.log("First message:", resourceError.messages[0]);
							}

							// Attach all resource error properties to the error
							error.exc_type = resourceError.exc_type || error.exc_type;
							error._server_messages = resourceError._server_messages;
							error.httpStatus = resourceError.httpStatus;
							error.messages = resourceError.messages;
							error.exception = resourceError.exception;
							error.data = resourceError.data;

							console.log("After attaching, error.messages:", error.messages);
						}

						throw error;
					}
				} catch (error) {
					// Outer catch to ensure error propagates
					console.error("Submit invoice outer error:", error);
					throw error;
				} finally {
					if (!attempt.abandoned) isSubmitting.value = false;
				}
			})
			.then((outcome) => (outcome === SKIPPED ? null : outcome))
			.catch(async (error) => {
				const { kind, outcome } = classifyCheckoutError(error);
				if (kind !== "other") log.warn("Checkout failed", { kind, type: error?.exc_type });
				// Only an UNKNOWN outcome needs the server asked. A server error with an exception
				// type was rolled back (nothing to recover); an error raised by this screen never
				// reached the server.
				if (outcome !== "unknown") {
					// A refusal that carries an exception type means this request did not commit,
					// except "still being processed": then the FIRST request may yet commit.
					if (outcome === "rolled_back" && !isSyncInProgress(error)) {
						checkoutAttempts.settle(attempt.key);
					}
					throw error;
				}

				const timedOut = isSubmitTimeoutError(error);
				if (timedOut) {
					// The gate gave up, but the first request keeps running on the server.
					// Release the guard so the cashier is never stuck.
					attempt.abandoned = true;
					isSubmitting.value = false;
				}
				const requestId = attempt.key || submitRequests.current();
				log.warn("Checkout outcome unknown; checking the server", { requestId, kind });

				// Offline, the server cannot be asked. The key stays, so a retry is still safe.
				const recovered = isOffline()
					? null
					: await recoverTimedOutSubmit(requestId, {
							check: (id) =>
								call("pos_next.api.invoices.check_offline_invoice_synced", {
									offline_id: id,
								}),
					  });
				if (recovered) {
					checkoutAttempts.settle(requestId);
					const mismatch = mismatchWithExistingSale(recovered);
					if (mismatch) throw mismatch;
					submitRequests.reset();
					resetInvoice({ refreshCustomer: false });
					return recovered;
				}

				// Not found (yet). Pressing pay again with the SAME cart is safe: the same key makes
				// the server return the invoice if it completes, rather than creating a second one.
				// An edited cart is a different sale and is not covered by that promise.
				error.outcomeUnknown = true;
				if (timedOut) error.timeoutUnresolved = true;
				// Remember it beyond this page: a reload or a restart must not lose the fact that this
				// sale may exist. Never waits for the browser's storage and never fails the checkout.
				if (requestId && attempt.summary) {
					checkoutAttempts.record({
						key: requestId,
						...attempt.summary,
						inFlight: false,
					});
				}
				error.message = `${error.message}. The sale may still be processing on the server: check Invoice History before retrying. Pressing pay again with the same cart will not create a duplicate.`;
				throw error;
			}); // End of submitGate.run
	}

	/**
	 * Sets the default customer from POS Profile if available.
	 * This is called when resetting/clearing the cart to auto-select
	 * the default customer configured in the POS Profile.
	 *
	 * @param {string|null} profileCustomer - Optional customer from the active shift profile (sync seed)
	 */
	async function setDefaultCustomer(profileCustomer = null) {
		customer.value = null;
		defaultCustomerName.value = profileCustomer || null;

		if (profileCustomer) {
			customer.value = {
				name: profileCustomer,
				customer_name: profileCustomer,
			};
		}

		// Only fetch default customer if we have a POS Profile
		if (!posProfile.value) {
			return;
		}

		try {
			const result = await getDefaultCustomerResource.submit({
				pos_profile: posProfile.value,
			});

			// Set the default customer if one is configured
			if (result && result.customer) {
				defaultCustomerName.value = result.customer;
				// Create customer object matching the structure from customer selection
				customer.value = {
					name: result.customer,
					customer_name: result.customer_name || result.customer,
					customer_group: result.customer_group,
				};
			}
		} catch (error) {
			// Offline or request failed: use the default customer from the cached POS Profile
			const fallback = shiftState.value.pos_profile?.customer;
			if (fallback) {
				customer.value = { name: fallback, customer_name: fallback };
			} else {
				console.log("No default customer set in POS Profile");
			}
		}
	}

	/**
	 * Resets the invoice to a clean state.
	 * If a POS Profile is active and has a default customer, it will be pre-selected.
	 */
	/**
	 * @param {{ refreshCustomer?: boolean }} [options] A completed sale passes false: the screen
	 *   clears the cart right after, which reloads the default customer once.
	 */
	function resetInvoice({ refreshCustomer = true } = {}) {
		// A cleared or completed cart ends the checkout in progress: its retry key and its draft must
		// not be inherited by a later, identical-looking cart.
		submitRequests.reset();
		invoiceItems.value = [];
		payments.value = [];
		additionalDiscount.value = 0;
		couponCode.value = null;

		// Reset incremental cache
		_cachedSubtotal.value = 0;
		_cachedTotalTax.value = 0;
		_cachedTotalDiscount.value = 0;
		_cachedTotalPaid.value = 0;

		// Set default customer from POS Profile if available
		if (refreshCustomer) setDefaultCustomer();
	}

	/**
	 * Clears the cart and resets to default state.
	 * If a POS Profile is active and has a default customer, it will be pre-selected.
	 * @param {{ returnSerials?: boolean }} [options]
	 *   When false (post-submit), sold serials stay consumed in durable cache.
	 *   Default true restores serials for abandoned / cleared carts.
	 */
	async function clearCart({ returnSerials = true } = {}) {
		// A cleared cart ends the checkout in progress: its key and draft must not be inherited by a
		// later cart that happens to look the same.
		submitRequests.reset();
		// Return serials only when the cart is abandoned — not after a successful sale
		if (returnSerials) {
			for (const item of invoiceItems.value) {
				if (item.has_serial_no && item.serial_no) {
					serialStore.returnSerials(item.item_code, item.serial_no);
				}
			}
		}

		invoiceItems.value = [];
		payments.value = [];
		additionalDiscount.value = 0;
		couponCode.value = null;

		// Reset incremental cache
		_cachedSubtotal.value = 0;
		_cachedTotalTax.value = 0;
		_cachedTotalDiscount.value = 0;
		_cachedTotalPaid.value = 0;

		// Set default customer from POS Profile if available
		setDefaultCustomer();
	}

	async function loadTaxRules(profileName, posSettings = null) {
		/**
		 * Load tax rules from POS Profile and tax inclusive setting from POS Settings
		 */
		try {
			const result = await getTaxesResource.submit({ pos_profile: profileName });
			taxRules.value = result?.data || result || [];

			// Load tax inclusive setting from POS Settings if provided
			if (posSettings && posSettings.tax_inclusive !== undefined) {
				taxInclusive.value = posSettings.tax_inclusive || false;
			}

			// Recalculate all items with new tax rules and tax inclusive setting
			invoiceItems.value.forEach((item) => recalculateItem(item));

			// Rebuild cache after bulk operation
			rebuildIncrementalCache();

			return taxRules.value;
		} catch (error) {
			console.error("Error loading tax rules:", error);
			taxRules.value = [];
			return [];
		}
	}

	function setTaxInclusive(value) {
		/**
		 * Set tax inclusive mode and recalculate all items
		 */
		taxInclusive.value = value;

		// Recalculate all items with new tax inclusive setting
		invoiceItems.value.forEach((item) => recalculateItem(item));

		// Rebuild cache after bulk operation
		rebuildIncrementalCache();
	}

	return {
		// State
		invoiceItems,
		customer,
		payments,
		salesTeam,
		posProfile,
		posOpeningShift,
		additionalDiscount,
		couponCode,
		taxRules,
		taxInclusive,
		isSubmitting,

		// Computed
		subtotal,
		totalTax,
		totalDiscount,
		grandTotal,
		totalPaid,
		remainingAmount,
		canSubmit,

		// Actions
		addItem,
		removeItem,
		updateItemQuantity,
		updateItemRate,
		updateItemDiscount,
		calculateDiscountAmount,
		applyDiscount,
		removeDiscount,
		addPayment,
		removePayment,
		updatePayment,
		saveDraft,
		submitInvoice,
		resetInvoice,
		clearCart,
		setDefaultCustomer,
		loadTaxRules,
		setTaxInclusive,
		recalculateItem,
		rebuildIncrementalCache,
		formatItemsForSubmission,
		resolveUomPricing,

		// Resources
		updateInvoiceResource,
		submitInvoiceResource,
		applyOffersResource,
		getItemDetailsResource,
		getTaxesResource,
	};
}
