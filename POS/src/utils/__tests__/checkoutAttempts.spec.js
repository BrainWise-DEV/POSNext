import { describe, expect, it, vi } from "vitest";
import {
	createCheckoutAttempts,
	createIndexedDbBackend,
	createMemoryBackend,
} from "../checkoutAttempts";

const attempt = (key, extra = {}) => ({
	key,
	posProfile: "P1",
	total: 20,
	itemCount: 2,
	...extra,
});

describe("checkout attempts (memory backend)", () => {
	const make = () => {
		let t = 1000;
		return createCheckoutAttempts(createMemoryBackend(), () => (t += 10));
	};

	it("keeps an attempt until it is settled, oldest first, per POS Profile", async () => {
		const attempts = make();
		await attempts.record(attempt("k1"));
		await attempts.record(attempt("k2"));
		await attempts.record(attempt("k3", { posProfile: "P2" }));

		expect((await attempts.list("P1")).map((a) => a.key)).toEqual(["k1", "k2"]);
		await attempts.settle("k1");
		expect((await attempts.list("P1")).map((a) => a.key)).toEqual(["k2"]);
		expect((await attempts.list("P2")).map((a) => a.key)).toEqual(["k3"]);
	});

	it("recording the same key again updates one attempt and keeps when it first happened", async () => {
		const attempts = make();
		await attempts.record(attempt("k1", { total: 20 }));
		const [first] = await attempts.list("P1");
		await attempts.record(attempt("k1", { total: 25, recordedAt: first.recordedAt }));

		const rows = await attempts.list("P1");
		expect(rows).toHaveLength(1);
		expect(rows[0].total).toBe(25);
		expect(rows[0].recordedAt).toBe(first.recordedAt);
	});

	it("ignores an attempt without a key, and settling an unknown key is harmless", async () => {
		const attempts = make();
		await attempts.record({ posProfile: "P1" });
		await attempts.settle("nope");
		await attempts.settle(null);
		expect(await attempts.list("P1")).toEqual([]);
	});

	describe("recheck", () => {
		it("settles the attempts whose sale exists and keeps the ones the server does not know", async () => {
			const attempts = make();
			await attempts.record(attempt("found"));
			await attempts.record(attempt("missing"));
			const check = vi.fn(async (key) =>
				key === "found"
					? {
							synced: true,
							sales_invoice: "ACC-SINV-1",
							invoice: { name: "ACC-SINV-1" },
					  }
					: { synced: false, sales_invoice: null }
			);

			const result = await attempts.recheck("P1", check);

			expect(result.completed.map((c) => [c.attempt.key, c.invoice])).toEqual([
				["found", "ACC-SINV-1"],
			]);
			expect(result.unknown.map((a) => a.key)).toEqual(["missing"]);
			expect((await attempts.list("P1")).map((a) => a.key)).toEqual(["missing"]);
		});

		it("keeps an attempt when the check itself fails (never guesses)", async () => {
			const attempts = make();
			await attempts.record(attempt("k1"));

			const result = await attempts.recheck("P1", async () => {
				throw new Error("Failed to fetch");
			});

			expect(result.completed).toEqual([]);
			expect(result.unknown.map((a) => a.key)).toEqual(["k1"]);
			expect(await attempts.list("P1")).toHaveLength(1);
		});

		it("falls back to the invoice name in sales_invoice when no totals came back", async () => {
			const attempts = make();
			await attempts.record(attempt("k1"));

			const result = await attempts.recheck("P1", async () => ({
				synced: true,
				sales_invoice: "ACC-SINV-9",
			}));

			expect(result.completed[0].invoice).toBe("ACC-SINV-9");
		});
	});
});

describe("checkout attempts survive a broken store", () => {
	it("a failing backend never throws and the attempt is still listed for this page", async () => {
		const broken = {
			put: vi.fn().mockRejectedValue(new Error("QuotaExceededError")),
			remove: vi.fn().mockRejectedValue(new Error("boom")),
			all: vi.fn().mockRejectedValue(new Error("boom")),
		};
		const attempts = createCheckoutAttempts(broken);

		await expect(attempts.record(attempt("k1"))).resolves.toBeUndefined();
		expect((await attempts.list("P1")).map((a) => a.key)).toEqual(["k1"]);
		await attempts.settle("k1");
		expect(await attempts.list("P1")).toEqual([]);
	});
});

/** The smallest IndexedDB that does what the backend asks: enough to prove the real code path. */
function fakeIndexedDb() {
	const stores = new Map();
	let opens = 0;
	const factory = {
		opens: () => opens,
		open() {
			opens++;
			const request = {};
			queueMicrotask(() => {
				const database = {
					createObjectStore: (name) => stores.set(name, new Map()),
					transaction: (names) => {
						const store = stores.get(names[0]);
						const transaction = {};
						const make = (work) => {
							const request = {};
							queueMicrotask(() => {
								request.result = work();
								queueMicrotask(() => transaction.oncomplete?.());
							});
							return request;
						};
						transaction.objectStore = () => ({
							put: (row) => make(() => store.set(row.key, row)),
							delete: (key) => make(() => store.delete(key)),
							getAll: () => make(() => [...store.values()]),
						});
						return transaction;
					},
				};
				request.result = database;
				if (!stores.has("attempts")) request.onupgradeneeded?.();
				request.onsuccess?.();
			});
			return request;
		},
	};
	return factory;
}

describe("checkout attempts (IndexedDB backend)", () => {
	it("stores, lists and settles through the object store, opening the database once", async () => {
		const factory = fakeIndexedDb();
		const attempts = createCheckoutAttempts(createIndexedDbBackend(factory));

		await attempts.record(attempt("k1"));
		await attempts.record(attempt("k2"));
		expect((await attempts.list("P1")).map((a) => a.key)).toEqual(["k1", "k2"]);
		await attempts.settle("k1");
		expect((await attempts.list("P1")).map((a) => a.key)).toEqual(["k2"]);
		expect(factory.opens()).toBe(1);
	});

	it("a second page load sees what the first one recorded", async () => {
		const factory = fakeIndexedDb();
		await createCheckoutAttempts(createIndexedDbBackend(factory)).record(attempt("k1"));

		const reloaded = createCheckoutAttempts(createIndexedDbBackend(factory));

		expect((await reloaded.list("P1")).map((a) => a.key)).toEqual(["k1"]);
	});
});
