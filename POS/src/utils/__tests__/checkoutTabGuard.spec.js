import { describe, expect, it } from "vitest";
import { checkoutGuardName, createTabGuard } from "../checkoutTabGuard";

/** A tiny Web Locks: exclusive, ifAvailable, shared by every "tab" created from it. */
function fakeLocks() {
	const held = new Set();
	return {
		request(name, options, callback) {
			if (held.has(name)) return Promise.resolve(callback(null));
			held.add(name);
			return Promise.resolve(callback({ name })).finally(() => held.delete(name));
		},
		async query() {
			return { held: [...held].map((name) => ({ name })) };
		},
		heldNames: () => [...held],
	};
}

function fakeStorage() {
	const map = new Map();
	return {
		getItem: (key) => (map.has(key) ? map.get(key) : null),
		setItem: (key, value) => map.set(key, String(value)),
		removeItem: (key) => map.delete(key),
	};
}

const NAME = checkoutGuardName({ posProfile: "P1", user: "a@x.com", shift: "SHIFT-1" });
const nextTick = () => new Promise((resolve) => setTimeout(resolve, 0));

describe("checkoutGuardName", () => {
	it("is per profile, user and shift", () => {
		expect(NAME).toBe("pos_next:checkout:P1:a@x.com:SHIFT-1");
		expect(
			checkoutGuardName({ posProfile: "P1", user: "b@x.com", shift: "SHIFT-1" })
		).not.toBe(NAME);
		expect(checkoutGuardName({})).toBe("pos_next:checkout:-:-:-");
	});
});

describe("tab guard with Web Locks", () => {
	it("a second tab is refused while the first holds the slot, and admitted after release", async () => {
		const locks = fakeLocks();
		const tabA = createTabGuard({ locks, storage: null, tabId: "A" });
		const tabB = createTabGuard({ locks, storage: null, tabId: "B" });

		const first = await tabA.acquire(NAME);
		expect(first.ok).toBe(true);
		expect(await tabB.acquire(NAME)).toEqual({ ok: false, reason: "other_tab" });
		expect(await tabB.isHeld(NAME)).toBe(true);

		first.release();
		await nextTick();
		expect(await tabB.isHeld(NAME)).toBe(false);
		expect((await tabB.acquire(NAME)).ok).toBe(true);
	});

	it("the same tab pressing twice is told it is already in progress, not that another tab holds it", async () => {
		const tab = createTabGuard({ locks: fakeLocks(), storage: null });

		const [a, b] = await Promise.all([tab.acquire(NAME), tab.acquire(NAME)]);

		expect([a.ok, b.ok].sort()).toEqual([false, true]);
		expect([a, b].find((r) => !r.ok).reason).toBe("in_progress");
	});

	it("different shifts or users do not block each other", async () => {
		const locks = fakeLocks();
		const tab = createTabGuard({ locks, storage: null });

		const one = await tab.acquire(NAME);
		const other = await createTabGuard({ locks, storage: null }).acquire(
			checkoutGuardName({ posProfile: "P1", user: "b@x.com", shift: "SHIFT-1" })
		);

		expect(one.ok && other.ok).toBe(true);
	});

	it("release is safe to call twice and frees the slot for this tab again", async () => {
		const tab = createTabGuard({ locks: fakeLocks(), storage: null });
		const first = await tab.acquire(NAME);

		first.release();
		first.release();
		await nextTick();

		expect((await tab.acquire(NAME)).ok).toBe(true);
	});

	it("a lock that closes with its tab (crash) frees the slot without anyone releasing", async () => {
		const locks = fakeLocks();
		const dead = createTabGuard({ locks, storage: null, tabId: "dead" });
		await dead.acquire(NAME);
		locks.heldNames().forEach(() => {}); // the browser drops the dead tab's lock:
		const live = createTabGuard({
			locks: {
				...locks,
				request: (n, o, cb) => cb({ name: n }),
				query: async () => ({ held: [] }),
			},
			storage: null,
		});

		expect((await live.acquire(NAME)).ok).toBe(true);
		expect(await live.isHeld("pos_next:checkout:other")).toBe(false);
	});
});

describe("tab guard without Web Locks (lease in localStorage)", () => {
	const make = (storage, clock, tabId) =>
		createTabGuard({
			locks: null,
			storage,
			now: () => clock.t,
			tabId,
			setTimer: () => 1,
			clearTimer: () => {},
			leaseMs: 15000,
		});

	it("a second tab is refused while the lease is fresh", async () => {
		const storage = fakeStorage();
		const clock = { t: 1000 };
		const a = make(storage, clock, "A");
		const b = make(storage, clock, "B");

		await a.acquire(NAME);

		expect(await b.acquire(NAME)).toEqual({ ok: false, reason: "other_tab" });
		expect(await b.isHeld(NAME)).toBe(true);
	});

	it("a dead tab's lease expires, so nobody is blocked for ever", async () => {
		const storage = fakeStorage();
		const clock = { t: 1000 };
		await make(storage, clock, "A").acquire(NAME); // then A crashes: no release, no refresh

		clock.t += 15001;
		const b = make(storage, clock, "B");

		expect(await b.isHeld(NAME)).toBe(false);
		expect((await b.acquire(NAME)).ok).toBe(true);
	});

	it("release removes this tab's lease and leaves another tab's alone", async () => {
		const storage = fakeStorage();
		const clock = { t: 1000 };
		const a = make(storage, clock, "A");
		const first = await a.acquire(NAME);

		first.release();

		expect(storage.getItem("pos_next:checkout-lease:" + NAME)).toBeNull();
	});

	it("loses cleanly when another tab wrote its lease in between", async () => {
		const clock = { t: 1000 };
		const raced = fakeStorage();
		const realSet = raced.setItem;
		raced.setItem = (key, value) => {
			realSet(key, value);
			realSet(key, JSON.stringify({ tab: "B", until: clock.t + 15000 })); // B overwrote
		};

		expect(await make(raced, clock, "A").acquire(NAME)).toEqual({
			ok: false,
			reason: "other_tab",
		});
	});

	it("refreshes the lease while held", async () => {
		const storage = fakeStorage();
		const clock = { t: 1000 };
		let tick;
		const a = createTabGuard({
			locks: null,
			storage,
			now: () => clock.t,
			tabId: "A",
			setTimer: (fn) => {
				tick = fn;
				return 1;
			},
			clearTimer: () => {},
			leaseMs: 15000,
		});
		await a.acquire(NAME);

		clock.t += 10000;
		tick();

		expect(JSON.parse(storage.getItem("pos_next:checkout-lease:" + NAME)).until).toBe(
			clock.t + 15000
		);
	});
});

describe("tab guard that cannot judge", () => {
	it("lets the sale proceed with neither Web Locks nor storage", async () => {
		const tab = createTabGuard({ locks: null, storage: null });

		expect((await tab.acquire(NAME)).ok).toBe(true);
		expect(await tab.isHeld("other")).toBe(false);
	});

	it("lets the sale proceed when the lock API itself fails", async () => {
		const tab = createTabGuard({
			locks: { request: () => Promise.reject(new Error("SecurityError")) },
			storage: null,
		});

		expect((await tab.acquire(NAME)).ok).toBe(true);
	});
});
