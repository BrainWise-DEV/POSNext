/**
 * Parse a Frappe datetime string ("YYYY-MM-DD HH:mm:ss" or ISO) into epoch ms.
 * Replacing space with "T" ensures Safari / WebKit compatibility.
 */
export function parseShiftTimestamp(value) {
	if (!value) return Number.NaN;
	if (value instanceof Date) return value.getTime();
	const normalized = String(value).trim().replace(" ", "T");
	return new Date(normalized).getTime();
}

/**
 * Compute elapsed shift duration in milliseconds from server timestamps.
 * Prefers period_start_date and period_end_date (both server-timezone values)
 * so duration stays stable across UI edits and never resets when global
 * shiftState changes.
 */
export function computeShiftDurationMs(closingData, fallbackShiftState = null) {
	if (!closingData?.period_start_date) return null;

	const startMs = parseShiftTimestamp(closingData.period_start_date);
	if (closingData.period_end_date) {
		const endMs = parseShiftTimestamp(closingData.period_end_date);
		if (!Number.isNaN(startMs) && !Number.isNaN(endMs)) {
			return Math.max(0, endMs - startMs);
		}
	}

	if (fallbackShiftState) {
		const initialElapsed = Number(fallbackShiftState._initialElapsedMs || 0);
		const receivedAt = Number(fallbackShiftState._receivedAt || 0);
		const elapsedSinceReceive = receivedAt > 0 ? Math.max(0, Date.now() - receivedAt) : 0;
		const diff = initialElapsed + elapsedSinceReceive;
		return diff >= 0 ? diff : null;
	}

	return null;
}
