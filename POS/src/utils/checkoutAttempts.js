/**
 * Checkout attempts whose outcome the cashier was never told.
 *
 * When a submit ends without an answer (timeout, network failure, proxy error) the sale may or
 * may not exist on the server. The key of that attempt is kept here, in a database of its own
 * (not the offline database: its version is untouched, and logging out does not wipe it), so
 * that after a reload or a restart the cashier can still be shown "this sale may exist" and the
 * server can be asked about it by its key.
 *
 * Nothing here blocks a sale. Every function resolves, never throws: if the browser has no
 * IndexedDB (or it is blocked), a per-page in-memory list is used, and the checkout carries on.
 */
import { logger } from "@/utils/logger";

const log = logger.create("CheckoutAttempts");

const DB_NAME = "pos_next_checkout_attempts";
const DB_VERSION = 1;
const STORE = "attempts";

/** In-memory backend: the fallback, and what the tests use. */
export function createMemoryBackend() {
	const rows = new Map();
	return {
		async put(row) {
			rows.set(row.key, structuredCloneSafe(row));
		},
		async remove(key) {
			rows.delete(key);
		},
		async all() {
			return [...rows.values()].map(structuredCloneSafe);
		},
	};
}

function structuredCloneSafe(value) {
	return JSON.parse(JSON.stringify(value));
}

/** IndexedDB backend: one object store keyed by the checkout key. */
export function createIndexedDbBackend(factory = globalThis.indexedDB) {
	let opened = null;

	const open = () => {
		if (!opened) {
			opened = new Promise((resolve, reject) => {
				const request = factory.open(DB_NAME, DB_VERSION);
				request.onupgradeneeded = () => {
					request.result.createObjectStore(STORE, { keyPath: "key" });
				};
				request.onsuccess = () => resolve(request.result);
				request.onerror = () => reject(request.error);
				request.onblocked = () => reject(new Error("IndexedDB open blocked"));
			});
			opened.catch(() => {
				opened = null; // allow a later retry
			});
		}
		return opened;
	};

	const run = async (mode, action) => {
		const database = await open();
		return new Promise((resolve, reject) => {
			const transaction = database.transaction([STORE], mode);
			const request = action(transaction.objectStore(STORE));
			transaction.oncomplete = () => resolve(request?.result);
			transaction.onerror = () => reject(transaction.error);
			transaction.onabort = () => reject(transaction.error || new Error("aborted"));
		});
	};

	return {
		put: (row) => run("readwrite", (store) => store.put(structuredCloneSafe(row))),
		remove: (key) => run("readwrite", (store) => store.delete(key)),
		all: async () => (await run("readonly", (store) => store.getAll())) || [],
	};
}

function defaultBackend() {
	if (typeof globalThis.indexedDB !== "undefined" && globalThis.indexedDB) {
		return createIndexedDbBackend();
	}
	return createMemoryBackend();
}

/**
 * @param {{put: Function, remove: Function, all: Function}} [backend]
 * @param {() => number} [now]
 */
export function createCheckoutAttempts(backend = defaultBackend(), now = Date.now) {
	// Used only when the main backend fails, so a broken IndexedDB never loses the attempt for
	// this page's lifetime.
	const fallback = createMemoryBackend();
	const listeners = new Set();
	const changed = () => {
		for (const listener of listeners) {
			try {
				listener();
			} catch (error) {
				log.warn("Checkout attempt listener failed", error);
			}
		}
	};

	async function guarded(name, primary, secondary, fallbackResult) {
		try {
			return await primary();
		} catch (error) {
			log.warn(`Checkout attempt store: ${name} failed, using memory`, error);
			try {
				return await secondary();
			} catch {
				return fallbackResult;
			}
		}
	}

	return {
		/** Be told after the list changed (an attempt recorded or settled). Returns the unsubscribe. */
		onChange(listener) {
			listeners.add(listener);
			return () => listeners.delete(listener);
		},

		/**
		 * Remember an attempt whose outcome is unknown. Keyed by the checkout key, so recording the
		 * same attempt again updates it.
		 * @param {{key: string, posProfile: string, total?: number, itemCount?: number,
		 *   customer?: string, doctype?: string}} attempt
		 */
		async record(attempt) {
			if (!attempt?.key) return;
			const row = { ...attempt, recordedAt: attempt.recordedAt || now(), updatedAt: now() };
			await guarded(
				"record",
				async () => {
					await backend.put(row);
					await fallback.remove(row.key);
				},
				() => fallback.put(row)
			);
			changed();
		},

		/** The checkout is settled (sale exists, or the cashier dismissed it). */
		async settle(key) {
			if (!key) return;
			await guarded(
				"settle",
				() => backend.remove(key),
				async () => {}
			);
			await fallback.remove(key);
			changed();
		},

		/** Unsettled attempts of this POS Profile, oldest first. */
		async list(posProfile) {
			const stored = await guarded(
				"list",
				() => backend.all(),
				async () => [],
				[]
			);
			const byKey = new Map();
			for (const row of [...stored, ...(await fallback.all())]) byKey.set(row.key, row);
			return [...byKey.values()]
				.filter((row) => !posProfile || row.posProfile === posProfile)
				.sort((a, b) => a.recordedAt - b.recordedAt);
		},

		/**
		 * Ask the server about every unsettled attempt of this profile. An attempt whose sale
		 * exists is settled; one that is not found stays (the server may still be working on it, or
		 * it never arrived: only the cashier can tell, by Invoice History).
		 * @param {string} posProfile
		 * @param {(key: string) => Promise<{synced?: boolean, sales_invoice?: string, invoice?: Object}>} check
		 * @param {(attempt: Object) => Promise<boolean>|boolean} [include] Attempts to leave alone
		 *   (one still running in a live tab) return false.
		 * @returns {Promise<{completed: Array<{attempt: Object, invoice: string}>, unknown: Array<Object>}>}
		 */
		async recheck(posProfile, check, include = () => true) {
			const completed = [];
			const unknown = [];
			for (const attempt of await this.list(posProfile)) {
				if (!(await include(attempt))) continue;
				let invoice = null;
				try {
					const result = await check(attempt.key);
					if (result?.synced)
						invoice = result.invoice?.name || result.sales_invoice || null;
				} catch (error) {
					log.warn("Could not check a checkout attempt, keeping it", {
						key: attempt.key,
						error,
					});
				}
				if (invoice) {
					await this.settle(attempt.key);
					completed.push({ attempt, invoice });
				} else {
					unknown.push(attempt);
				}
			}
			return { completed, unknown };
		},
	};
}

/** The attempts of this page, in the browser's own database. */
export const checkoutAttempts = createCheckoutAttempts();
