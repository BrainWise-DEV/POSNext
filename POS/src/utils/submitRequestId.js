/**
 * Idempotency key for online invoice checkout.
 *
 * The client gives up on a submit after 60s (see CoalescingMutex) but the server
 * keeps working and may still commit the invoice. If the cashier retries, the
 * retry must carry the same key so the server returns the invoice that was
 * created instead of creating a second one.
 *
 * The key belongs to the cart session, not to one payload: it stays the same through
 * edits of the cart and ends only when the sale completes or the cart is cleared. Editing
 * the cart after an attempt whose outcome is unknown must NOT mint a new key: the first
 * attempt may have committed, and a new key would then sell the basket twice. The server
 * answers such a retry with the sale it already has; `edited()` tells the caller that the
 * answer may be for a different basket than the one on screen, so it can compare the two.
 * The payload fingerprint only detects edits (a draft belongs to one payload only).
 */

/**
 * A random v4 UUID. `crypto.randomUUID` exists only in secure contexts (https or localhost): on a
 * POS served over plain http it is undefined, and calling it would stop every checkout before the
 * first request.
 */
export function randomUuid() {
	const cryptoApi = globalThis.crypto;
	if (typeof cryptoApi?.randomUUID === "function") return cryptoApi.randomUUID();

	const bytes = new Uint8Array(16);
	if (typeof cryptoApi?.getRandomValues === "function") {
		cryptoApi.getRandomValues(bytes);
	} else {
		for (let i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256);
	}
	bytes[6] = (bytes[6] & 0x0f) | 0x40; // version 4
	bytes[8] = (bytes[8] & 0x3f) | 0x80; // variant
	const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
	return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(
		16,
		20
	)}-${hex.slice(20)}`;
}

const defaultMakeId = () => `pos_online_${randomUuid()}`;

/**
 * What identifies a checkout for the retry key: every field the server reads when it builds the
 * invoice, and nothing else. Fields the server never reads, or values that change between two
 * presses of Pay on the same cart, would rotate the key and let a retry create a second sale:
 *
 * - `receivable_account`: no server code reads it (it is not applied to the invoice);
 * - `change_amount`: the server recomputes the change, it never reads this value;
 * - the credit rows: only `type`, `credit_origin` and `credit_to_redeem` are read; the rest
 *   (`available_credit`, `total_credit`, ...) is re-fetched and can differ between attempts.
 */
export function checkoutKeyPayload(invoiceData, submitData) {
	const { receivable_account: _receivable, ...invoice } = invoiceData || {};
	const {
		change_amount: _change,
		client_request_id: _key,
		customer_credit_dict,
		...submit
	} = submitData || {};
	const payload = { invoiceData: invoice, submitData: submit };
	if (customer_credit_dict) {
		payload.submitData.customer_credit_dict = customer_credit_dict.map((row) => ({
			type: row.type,
			credit_origin: row.credit_origin,
			credit_to_redeem: row.credit_to_redeem,
		}));
	}
	return payload;
}

export function createSubmitRequestTracker(makeId = defaultMakeId) {
	let currentId = null;
	let currentFingerprint = null;
	let currentDraft = null;
	let fingerprints = new Set();

	return {
		/** The key of this cart session. An edited payload keeps the key and drops the draft. */
		idFor(payload) {
			const fingerprint = JSON.stringify(payload);
			if (currentId === null) {
				currentId = makeId();
				fingerprints = new Set();
			}
			if (fingerprint !== currentFingerprint) {
				currentFingerprint = fingerprint;
				currentDraft = null; // a draft belongs to one payload only
			}
			fingerprints.add(fingerprint);
			return currentId;
		},
		/**
		 * The draft-stage key of the current payload: the checkout key plus the number of this
		 * payload among the ones sent under it. An edited cart gets its own draft slot on the
		 * server; going back to an earlier payload finds that payload's draft again.
		 */
		draftKey() {
			if (currentId === null) return null;
			return `${currentId}:d${[...fingerprints].indexOf(currentFingerprint)}`;
		},
		/**
		 * True when more than one payload has been sent under the current key: a server answer
		 * "this sale already exists" may then describe an earlier basket, not the one on screen.
		 */
		edited() {
			return fingerprints.size > 1;
		},
		/**
		 * Remember the server draft created for the current payload, so a manual retry of the
		 * SAME unchanged cart goes straight to submit instead of creating (and orphaning) another
		 * draft and taking another invoice-number lock.
		 */
		rememberDraft(draft) {
			currentDraft = draft || null;
		},
		/** The draft created for the current payload, or null. */
		draft() {
			return currentDraft;
		},
		/** The key of the checkout in progress (null before the first submit / after reset). */
		current() {
			return currentId;
		},
		/** Call after a confirmed success (or when the cart is cleared). */
		reset() {
			currentId = null;
			currentFingerprint = null;
			currentDraft = null;
			fingerprints = new Set();
		},
	};
}

/**
 * The server answered "this checkout already exists" (duplicate prevented) for a cart that was
 * edited after an earlier attempt under the same key: that sale may be a different basket. True
 * when its total disagrees with the one on screen (compared by size: a return's total is negative).
 */
export function existingSaleMismatch(existing, screenTotal, edited, tolerance = 0.01) {
	if (!edited || !existing?.duplicate_prevented) return false;
	const existingTotal = Number(existing.grand_total);
	if (!Number.isFinite(existingTotal)) return false;
	return Math.abs(Math.abs(existingTotal) - Math.abs(Number(screenTotal) || 0)) > tolerance;
}

/** True for the "Operation timed out after Nms" error raised by the submit mutex. */
export function isSubmitTimeoutError(error) {
	return /timed out after \d+ms/i.test(error?.message || "");
}
