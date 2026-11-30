import { describe, expect, it } from "vitest";
import { classifyCheckoutError, isSyncInProgress } from "../checkoutErrors";
import { isDeadlockError } from "../retryOnDeadlock";

const err = (message, extra = {}) => Object.assign(new Error(message), extra);

describe("classifyCheckoutError", () => {
	it("1213 is a deadlock and may be retried automatically", () => {
		const e = err(
			"(1213, 'Deadlock found when trying to get lock; try restarting transaction')",
			{
				exc_type: "QueryDeadlockError",
			}
		);
		expect(classifyCheckoutError(e)).toEqual({
			kind: "deadlock",
			autoRetry: true,
			outcome: "rolled_back",
		});
	});

	it("1020 (snapshot conflict) reaches the screen as QueryDeadlockError and is retried too", () => {
		const e = err("(1020, 'Record has changed since last read in table')", {
			exc_type: "QueryDeadlockError",
		});
		expect(classifyCheckoutError(e)).toEqual({
			kind: "snapshot_conflict",
			autoRetry: true,
			outcome: "rolled_back",
		});
	});

	it("1205 is a lock wait timeout and is NEVER retried automatically", () => {
		const e = err("(1205, 'Lock wait timeout exceeded; try restarting transaction')", {
			exc_type: "QueryTimeoutError",
		});
		expect(classifyCheckoutError(e)).toEqual({
			kind: "lock_wait_timeout",
			autoRetry: false,
			outcome: "rolled_back",
		});
		expect(isDeadlockError(e)).toBe(false);
	});

	it("the exception type alone is enough when the number is missing", () => {
		expect(
			classifyCheckoutError(err("Internal Server Error", { exc_type: "QueryTimeoutError" }))
				.kind
		).toBe("lock_wait_timeout");
		expect(
			classifyCheckoutError(err("Internal Server Error", { exc_type: "QueryDeadlockError" }))
				.kind
		).toBe("deadlock");
	});

	it("the screen's own 60 s limit is its own kind and its outcome is unknown", () => {
		const timeout = err("InvoiceSubmit: Operation timed out after 60000ms");
		expect(classifyCheckoutError(timeout)).toEqual({
			kind: "frontend_timeout",
			autoRetry: false,
			outcome: "unknown",
		});
	});

	it("network failures are their own kind, never auto-retried, and their outcome is unknown", () => {
		for (const e of [
			err("Failed to fetch"), // Chrome
			err("NetworkError when attempting to fetch resource."), // Firefox
			err("Load failed"), // Safari
			err("x", { httpStatus: 502 }),
			err("x", { httpStatus: 503 }),
			err("x", { httpStatus: 504 }),
			err("x", { httpStatus: 0 }),
		]) {
			expect(classifyCheckoutError(e)).toEqual({
				kind: "network",
				autoRetry: false,
				outcome: "unknown",
			});
		}
	});

	describe("outcome: what is known about the request", () => {
		it("a server answer with an exception type was rolled back, whatever the type", () => {
			for (const exc_type of [
				"ValidationError",
				"NegativeStockError",
				"PermissionError",
				"TimestampMismatchError",
				"DuplicateEntryError",
			]) {
				const e = err("rejected", { exc_type, httpStatus: 417 });
				expect(classifyCheckoutError(e)).toEqual({
					kind: "other",
					autoRetry: false,
					outcome: "rolled_back",
				});
			}
		});

		it("Frappe's own 503 answers (read-only mode, queue overloaded) are refusals, not network failures", () => {
			for (const exc_type of ["InReadOnlyMode", "QueueOverloaded"]) {
				const e = err("busy", { exc_type, httpStatus: 503 });
				expect(classifyCheckoutError(e)).toEqual({
					kind: "server_unavailable",
					autoRetry: false,
					outcome: "rolled_back",
				});
			}
		});

		it("a 503 page from a proxy has no exception type, so it stays unknown", () => {
			const e = err("Service Unavailable", { httpStatus: 503 });
			expect(classifyCheckoutError(e).outcome).toBe("unknown");
		});

		it("a 500 without an exception type may have committed (Frappe commits before it builds the response)", () => {
			const e = err("Internal Server Error", { httpStatus: 500 });
			expect(classifyCheckoutError(e)).toEqual({
				kind: "other",
				autoRetry: false,
				outcome: "unknown",
			});
		});

		it("a 500 that carries an exception type was rolled back", () => {
			const e = err("boom", { httpStatus: 500, exc_type: "OperationalError" });
			expect(classifyCheckoutError(e).outcome).toBe("rolled_back");
		});

		it("a 4xx with no exception type was refused before the checkout code ran", () => {
			const e = err("Request Entity Too Large", { httpStatus: 413 });
			expect(classifyCheckoutError(e)).toEqual({
				kind: "other",
				autoRetry: false,
				outcome: "rolled_back",
			});
		});

		it("an error raised by this screen itself is not a network failure and has no outcome to recover", () => {
			const bug = new TypeError("Cannot read properties of undefined (reading 'name')");
			expect(classifyCheckoutError(bug)).toEqual({
				kind: "other",
				autoRetry: false,
				outcome: "unclassified",
			});
			expect(classifyCheckoutError(err("Failed to create draft invoice")).outcome).toBe(
				"unclassified"
			);
		});

		it("nothing at all is unclassified", () => {
			expect(classifyCheckoutError(null)).toEqual({
				kind: "other",
				autoRetry: false,
				outcome: "unclassified",
			});
		});

		it("only 1213 and 1020 may be retried automatically, whatever the outcome", () => {
			const all = [
				err("(1213, 'x')"),
				err("(1020, 'x')"),
				err("(1205, 'x')"),
				err("Failed to fetch"),
				err("rejected", { exc_type: "ValidationError" }),
				err("Internal Server Error", { httpStatus: 500 }),
			];
			expect(all.map((e) => classifyCheckoutError(e).autoRetry)).toEqual([
				true,
				true,
				false,
				false,
				false,
				false,
			]);
		});
	});
});

describe("isSyncInProgress", () => {
	it("recognises the server's 'still being processed' refusal, in any place it can arrive", () => {
		expect(
			isSyncInProgress(err("This invoice is currently being processed. Please wait."))
		).toBe(true);
		expect(isSyncInProgress(err("x", { messages: ["SYNC_IN_PROGRESS"] }))).toBe(true);
		expect(
			isSyncInProgress(
				err("x", {
					_server_messages: '["{\\"message\\": \\"currently being processed\\"}"]',
				})
			)
		).toBe(true);
	});

	it("does not match other refusals or empty input", () => {
		expect(isSyncInProgress(err("Insufficient stock"))).toBe(false);
		expect(isSyncInProgress(null)).toBe(false);
		expect(isSyncInProgress(undefined)).toBe(false);
	});
});
