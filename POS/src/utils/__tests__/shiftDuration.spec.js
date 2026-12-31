import { describe, expect, it } from "vitest";
import { computeShiftDurationMs, parseShiftTimestamp } from "../shiftDuration";

describe("PN-146 computeShiftDurationMs", () => {
	it("computes duration strictly from period_start_date and period_end_date", () => {
		const closingData = {
			period_start_date: "2026-12-13 12:41:00",
			period_end_date: "2026-12-13 13:00:00",
		};
		// Even when global shiftState has been zeroed out (e.g. during/after reconciliation),
		// duration must stay 19m and never flip to 0m.
		const zeroedShiftState = { _initialElapsedMs: 0, _receivedAt: 0 };
		expect(computeShiftDurationMs(closingData, zeroedShiftState)).toBe(19 * 60 * 1000);
	});

	it("handles microsecond Frappe timestamps and multi-hour shifts", () => {
		const closingData = {
			period_start_date: "2026-12-13 09:15:00.000000",
			period_end_date: "2026-12-13 11:45:30.500000",
		};
		expect(computeShiftDurationMs(closingData)).toBe((2 * 60 + 30) * 60 * 1000 + 30500);
	});

	it("clamps negative clock-skew differences to 0", () => {
		const closingData = {
			period_start_date: "2026-12-13 13:05:00",
			period_end_date: "2026-12-13 13:00:00",
		};
		expect(computeShiftDurationMs(closingData)).toBe(0);
	});

	it("returns null when period_start_date is missing", () => {
		expect(computeShiftDurationMs(null)).toBeNull();
		expect(computeShiftDurationMs({})).toBeNull();
	});

	it("falls back to shiftState only when period_end_date is absent", () => {
		const closingData = { period_start_date: "2026-12-13 12:41:00" };
		const fallback = { _initialElapsedMs: 19 * 60 * 1000, _receivedAt: Date.now() };
		const result = computeShiftDurationMs(closingData, fallback);
		expect(result).toBeGreaterThanOrEqual(19 * 60 * 1000);
	});

	it("parses space-separated timestamps cleanly", () => {
		expect(Number.isNaN(parseShiftTimestamp("2026-12-13 12:41:00"))).toBe(false);
	});
});
