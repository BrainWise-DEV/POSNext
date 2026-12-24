import { describe, expect, it } from "vitest";
import {
	fixedCouponLineDiscount,
	hasFixedCouponDiscount,
	isCouponLine,
	preCouponDiscount,
	preCouponLineDiscount,
	restorePreCouponDiscount,
	stashPreCouponDiscount,
} from "../couponLines";

const line = (overrides = {}) => ({
	discount_source: "coupon",
	coupon_code: "SAVE",
	price_list_rate: 200,
	quantity: 3,
	coupon_fixed_discount: 99.99,
	...overrides,
});

describe("couponLines", () => {
	it("recognises coupon lines only with source and code", () => {
		expect(isCouponLine(line())).toBe(true);
		expect(isCouponLine(line({ coupon_code: null }))).toBe(false);
		expect(isCouponLine(line({ discount_source: "manual_discount" }))).toBe(false);
		expect(isCouponLine(null)).toBe(false);
	});

	it("flags fixed coupon lines only when an amount was allocated", () => {
		expect(hasFixedCouponDiscount(line())).toBe(true);
		expect(hasFixedCouponDiscount(line({ coupon_fixed_discount: 0 }))).toBe(true);
		expect(hasFixedCouponDiscount(line({ coupon_fixed_discount: null }))).toBe(false);
		expect(hasFixedCouponDiscount(line({ discount_source: "manual_discount" }))).toBe(false);
	});

	it("keeps the allocated amount when quantity grows", () => {
		expect(fixedCouponLineDiscount(line({ quantity: 10 }))).toBe(99.9);
		expect(fixedCouponLineDiscount(line({ quantity: 3 }))).toBe(99.99);
	});

	it("never exceeds the line itself when quantity shrinks", () => {
		expect(fixedCouponLineDiscount(line({ quantity: 1, price_list_rate: 50 }))).toBe(50);
		expect(fixedCouponLineDiscount(line({ quantity: 0 }))).toBe(0);
	});

	it("applies the percentage cap of a capped percentage coupon", () => {
		const capped = line({ quantity: 1, coupon_fixed_discount: 40, coupon_percentage_cap: 10 });
		expect(fixedCouponLineDiscount(capped)).toBe(20);
	});

	it("rounds down to a whole per-unit amount", () => {
		const amount = fixedCouponLineDiscount(line({ quantity: 7, coupon_fixed_discount: 100 }));
		expect(amount).toBe(99.96);
		expect(Number.isInteger(Math.round((amount / 7) * 100 * 1e6) / 1e6)).toBe(true);
	});

	it("gives a promotion line its discount back when the coupon comes off", () => {
		const item = {
			price_list_rate: 100,
			quantity: 2,
			discount_percentage: 20,
			discount_amount: 40,
			discount_source: "item_level_promotion",
			is_already_discounted: 1,
		};
		stashPreCouponDiscount(item);
		Object.assign(item, {
			discount_percentage: 28,
			discount_source: "coupon",
			coupon_code: "SAVE",
		});

		expect(preCouponDiscount(item)).toMatchObject({
			discount_percentage: 20,
			discount_source: "item_level_promotion",
			is_already_discounted: 1,
		});
		expect(preCouponLineDiscount(item)).toBe(40);

		restorePreCouponDiscount(item);
		expect(item).toMatchObject({
			discount_percentage: 20,
			discount_amount: 40,
			discount_source: "item_level_promotion",
			is_already_discounted: 1,
			pre_coupon_discount: null,
		});
	});

	it("treats a coupon line without a stash as undiscounted before the coupon", () => {
		const item = line({ discount_percentage: 10 });
		expect(preCouponDiscount(item)).toMatchObject({
			discount_percentage: 0,
			discount_amount: 0,
		});
		expect(preCouponLineDiscount(item)).toBe(0);
		restorePreCouponDiscount(item);
		expect(item.discount_percentage).toBe(0);
		expect(item.discount_source).toBe("");
	});

	it("shows a line that is not a coupon line as it is", () => {
		const item = {
			discount_percentage: 5,
			discount_amount: 0,
			discount_source: "manual_discount",
		};
		expect(preCouponDiscount(item)).toMatchObject({
			discount_percentage: 5,
			discount_source: "manual_discount",
		});
	});

	it("prices the discount under a coupon per unit, as the line itself is priced (G8)", () => {
		// "buy one" on 6 × 50 under the coupon: 41.67 a unit, so 49.98 off, not 50.
		const item = line({ price_list_rate: 50, quantity: 6 });
		item.pre_coupon_discount = { discount_percentage: 100 / 6, discount_amount: 0, discount_source: "pricing_rule" };
		expect(preCouponLineDiscount(item)).toBe(49.98);
		// A fixed 10 off 3 × 50 under the coupon: 3.33 a unit.
		const fixed = line({ price_list_rate: 50, quantity: 3 });
		fixed.pre_coupon_discount = { discount_percentage: 0, discount_amount: 10, discount_source: "manual_discount" };
		expect(preCouponLineDiscount(fixed)).toBe(9.99);
	});
});
