/**
 * Tell checkout failures apart, by the real database error number where there is one.
 *
 * They are different failures and need different handling:
 *
 * - deadlock (1213): InnoDB found a cycle and rolled back the WHOLE transaction of the
 *   victim. Frappe's request handler also rolls the request back. Repeating is safe and
 *   usually succeeds at once.
 * - snapshot_conflict (1020): newer MariaDB, REPEATABLE READ: the row changed after this
 *   transaction's snapshot. Frappe reports it as QueryDeadlockError too. Same handling.
 * - lock_wait_timeout (1205): the request waited the full innodb_lock_wait_timeout (50 s
 *   by default) for a lock another transaction still holds. It is NOT retried
 *   automatically: the cashier has already waited that long, the blocker is probably still
 *   there, and a repeat would block another 50 s inside the checkout's own 60 s limit.
 *   Pressing pay again is safe (same client_request_id).
 * - frontend_timeout: this screen gave up waiting; the server may still finish.
 * - network: no usable answer at all; the outcome is unknown.
 * - server_unavailable: the server answered 503 with a Frappe exception (read-only mode,
 *   queue overloaded): it refused the request, nothing was done.
 *
 * Every result also says what is known about the request's OUTCOME, which decides whether the
 * screen must go and ask the server what happened:
 *
 * - "rolled_back": the server returned a JSON error carrying a Frappe exception type. Frappe rolls
 *   the whole request back on any exception (app.py), so the attempt left nothing behind.
 * - "unknown": the screen gave up, the connection failed, or the answer is a server error with no
 *   exception type (a proxy page, or a failure after the commit, since Frappe commits before it
 *   builds the response). The request may have been committed.
 * - "unclassified": an error raised by this screen itself, with no HTTP answer to read.
 */

import { isSubmitTimeoutError } from "@/utils/submitRequestId";

const text = (error) =>
	[
		error?.exc_type,
		error?.resourceError?.exc_type,
		error?.exception,
		error?._error_message,
		error?.message,
	]
		.filter(Boolean)
		.join(" ");

const hasServerException = (error) => Boolean(error?.exc_type || error?.resourceError?.exc_type);

export function classifyCheckoutError(error) {
	if (!error) return { kind: "other", autoRetry: false, outcome: "unclassified" };

	const t = text(error);
	if (isSubmitTimeoutError(error))
		return { kind: "frontend_timeout", autoRetry: false, outcome: "unknown" };

	// Each of these only reaches the screen as the body of a server answer, so the request was
	// rolled back (Frappe rolls the whole request back on any exception).
	if (/\(?1213\b|deadlock found/i.test(t))
		return { kind: "deadlock", autoRetry: true, outcome: "rolled_back" };
	if (/\(?1020\b|record has changed since last read/i.test(t))
		return { kind: "snapshot_conflict", autoRetry: true, outcome: "rolled_back" };
	if (/\(?1205\b|lock wait timeout|QueryTimeoutError/i.test(t))
		return { kind: "lock_wait_timeout", autoRetry: false, outcome: "rolled_back" };
	// Frappe raises QueryDeadlockError for 1213 and 1020; trust the type when the number is absent
	if (/QueryDeadlockError/i.test(t))
		return { kind: "deadlock", autoRetry: true, outcome: "rolled_back" };

	const status = Number(error?.httpStatus);
	// A JSON error with a Frappe exception type is proof the server rejected and rolled back, even
	// when the HTTP status is 502/503/504-like (Frappe itself answers 503 for read-only mode).
	if (hasServerException(error))
		return {
			kind: status === 503 ? "server_unavailable" : "other",
			autoRetry: false,
			outcome: "rolled_back",
		};

	if (
		/failed to fetch|networkerror|network request failed|load failed|econn|timeout of \d+ms/i.test(
			t
		) ||
		status === 0 ||
		[502, 503, 504].includes(status)
	)
		return { kind: "network", autoRetry: false, outcome: "unknown" };

	// Some other server error with nothing readable in it: the commit may have happened
	if (status >= 500) return { kind: "other", autoRetry: false, outcome: "unknown" };
	// A 4xx without an exception type was refused before the checkout code ran
	if (status >= 400) return { kind: "other", autoRetry: false, outcome: "rolled_back" };

	return { kind: "other", autoRetry: false, outcome: "unclassified" };
}

/**
 * The server refused because ANOTHER request with this checkout key is still running
 * (SYNC_IN_PROGRESS). Unlike other refusals this one does not mean "no sale": the first request
 * may still commit.
 */
export function isSyncInProgress(error) {
	const text = `${error?.message || ""} ${JSON.stringify(error?.messages || "")} ${
		error?._server_messages || ""
	}`;
	return /SYNC_IN_PROGRESS|currently being processed/i.test(text);
}
