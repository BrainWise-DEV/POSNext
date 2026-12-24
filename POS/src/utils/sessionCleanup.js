import { clearAllDrafts } from "@/utils/draftManager";
import { clearAllOfflineReceiptPayloads } from "@/utils/offline/offlineReceiptCache";
import { offlineWorker } from "@/utils/offline/workerClient";
import { useCustomerSearchStore } from "@/stores/customerSearch";
import { usePOSCartStore } from "@/stores/posCart";
import { usePOSUIStore } from "@/stores/posUI";
import { useSessionLock } from "@/composables/useSessionLock";
import { shiftState } from "@/composables/useShift";

// All user-specific localStorage keys that must be cleared on logout.
// Device-level settings (pos_qz_printer_name, pos_stock_sync_settings,
// pos_performance_tier, pos_next_language, pos_next_schema_*, pos_next_cache_*)
// are intentionally NOT cleared.
const USER_KEYS = [
	"pos_session_lock",
	"pos_session_pwd_hash",
	"pos_lock_attempts",
	"pos_shift_data",
	"pos_recent_customers",
	"pos_frequent_customers",
	"pos_customers_last_sync",
	"pos_invoice_filters",
];

/**
 * Centralized cleanup of all user-specific session state.
 * Call this from every logout path to ensure consistent cleanup
 * regardless of how the user exits (logout button, shift close,
 * lock screen sign-out, or session expiry).
 */
export async function cleanupUserSession() {
	// 1. Clear all user-specific localStorage keys
	for (const key of USER_KEYS) {
		localStorage.removeItem(key);
	}

	// Clear cashier-specific sessionStorage (offline receipt cache) so the next
	// user on the same tab can't read the previous user's receipts.
	clearAllOfflineReceiptPayloads();

	// 2. Clear Pinia stores
	const cartStore = usePOSCartStore();
	const uiStore = usePOSUIStore();
	const customerSearchStore = useCustomerSearchStore();
	customerSearchStore.reset();
	// The next cashier starts without the last unanswered submit's key (Ruling 141).
	cartStore.dropPendingSubmit();
	// Clears the cart and forgets its saved copy, so the next user never sees it (D-4)
	await cartStore.stopCartPersistence();
	// Reset shift/profile refs that persist in the useInvoice singleton
	// (clearCart intentionally does NOT reset these since it's also called between transactions)
	cartStore.posOpeningShift = null;
	cartStore.posProfile = null;
	uiStore.resetAllDialogs();

	// 3. Reset composable singletons
	const { clearLock, stopActivityTracking } = useSessionLock();
	clearLock();
	stopActivityTracking();

	// Reset shift state
	shiftState.value = {
		pos_opening_shift: null,
		pos_profile: null,
		company: null,
		isOpen: false,
		_initialElapsedMs: 0,
		_receivedAt: 0,
	};

	// 4. Clear draft invoices and cached customer PII from IndexedDB
	try {
		await clearAllDrafts();
	} catch (error) {
		console.error("Failed to clear draft invoices:", error);
	}
	try {
		await offlineWorker.clearCustomersCache?.();
	} catch (error) {
		try {
			const { clearCustomersCache } = await import("@/utils/offline/items");
			await clearCustomersCache();
		} catch (fallbackError) {
			console.error("Failed to clear customer cache:", error, fallbackError);
		}
	}
}
