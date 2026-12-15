/**
 * One checkout at a time per cashier, shift and POS Profile, across all browser tabs.
 *
 * Two tabs with the same draft or the same cashier can both press Pay. The server key protects
 * the data, but the cashier would be charged twice for one basket and shown two receipts. This
 * guard makes the second tab wait with a clear message instead.
 *
 * - Web Locks (`navigator.locks`) where they exist: the browser releases the lock by itself when
 *   the tab closes or crashes, so a dead holder can never block anyone.
 * - Otherwise a lease in localStorage, refreshed while held and ignored once it expires. It is
 *   best effort: the write is not atomic, so it is read back before the checkout proceeds.
 * - If neither exists the checkout simply proceeds. The guard never stops a sale it cannot judge.
 *
 * A lock held by another page is also how a stale in-flight attempt is told from a live one:
 * see `isHeld`.
 */
import { randomUuid } from "@/utils/submitRequestId";

const LEASE_MS = 15000;
const LEASE_PREFIX = "pos_next:checkout-lease:";

/** The lock name: one per POS Profile, user and shift. */
export function checkoutGuardName({ posProfile, user, shift }) {
	return `pos_next:checkout:${posProfile || "-"}:${user || "-"}:${shift || "-"}`;
}

/** The logged-in user, as Frappe sets it in a cookie (same source as `@/data/user`). */
export function currentUserId() {
	try {
		const match = document.cookie.match(/(?:^|;\s*)user_id=([^;]*)/);
		return match ? decodeURIComponent(match[1]) : null;
	} catch {
		return null;
	}
}

function browserStorage() {
	try {
		const storage = globalThis.localStorage;
		const probe = "pos_next:probe";
		storage.setItem(probe, "1");
		storage.removeItem(probe);
		return storage;
	} catch {
		return null;
	}
}

/**
 * @param {Object} [deps] Injected by the tests.
 * @returns {{ acquire: (name: string) => Promise<{ok: boolean, reason?: string, release?: Function}>,
 *   isHeld: (name: string) => Promise<boolean>, tabId: string }}
 */
export function createTabGuard({
	locks = globalThis.navigator?.locks,
	storage = browserStorage(),
	now = Date.now,
	tabId = randomUuid(),
	setTimer = (fn, ms) => setInterval(fn, ms),
	clearTimer = (handle) => clearInterval(handle),
	leaseMs = LEASE_MS,
} = {}) {
	const heldHere = new Set();

	async function acquireWithLocks(name) {
		let release;
		const held = new Promise((resolve) => {
			release = resolve;
		});
		const granted = await new Promise((resolve, reject) => {
			locks
				.request(name, { ifAvailable: true }, (lock) => {
					if (!lock) {
						resolve(false);
						return undefined;
					}
					resolve(true);
					return held; // the lock is kept until this promise settles
				})
				.catch(reject);
		});
		return granted
			? { ok: true, release: () => release() }
			: { ok: false, reason: "other_tab" };
	}

	function readLease(name) {
		try {
			return JSON.parse(storage.getItem(LEASE_PREFIX + name) || "null");
		} catch {
			return null;
		}
	}

	function acquireWithLease(name) {
		const current = readLease(name);
		if (current && current.until > now() && current.tab !== tabId) {
			return { ok: false, reason: "other_tab" };
		}
		const write = () =>
			storage.setItem(
				LEASE_PREFIX + name,
				JSON.stringify({ tab: tabId, until: now() + leaseMs })
			);
		write();
		if (readLease(name)?.tab !== tabId) return { ok: false, reason: "other_tab" }; // lost the race
		const timer = setTimer(write, Math.floor(leaseMs / 3));
		return {
			ok: true,
			release: () => {
				clearTimer(timer);
				if (readLease(name)?.tab === tabId) storage.removeItem(LEASE_PREFIX + name);
			},
		};
	}

	return {
		tabId,

		/**
		 * Take the checkout slot. `ok: false` with `reason: "other_tab"` when another tab holds it,
		 * or `"in_progress"` when this tab already does (a double press of Pay).
		 */
		async acquire(name) {
			if (heldHere.has(name)) return { ok: false, reason: "in_progress" };
			heldHere.add(name); // before any await: a second call in the same tick sees it

			let result;
			try {
				if (locks?.request) result = await acquireWithLocks(name);
				else if (storage) result = acquireWithLease(name);
				else result = { ok: true, release: () => {} };
			} catch {
				result = { ok: true, release: () => {} }; // a guard that cannot judge never stops a sale
			}

			if (!result.ok) {
				heldHere.delete(name);
				return result;
			}
			let released = false;
			return {
				ok: true,
				release: () => {
					if (released) return;
					released = true;
					heldHere.delete(name);
					result.release();
				},
			};
		},

		/** True while some tab (this one included) holds the slot. */
		async isHeld(name) {
			if (heldHere.has(name)) return true;
			try {
				if (locks?.query) {
					const state = await locks.query();
					return (state?.held || []).some((lock) => lock.name === name);
				}
				if (storage) {
					const lease = readLease(name);
					return Boolean(lease && lease.until > now());
				}
			} catch {
				// fall through
			}
			return false;
		},
	};
}

export const checkoutTabGuard = createTabGuard();
