import { useRealtimeCustomers } from "@/composables/useRealtimeCustomers";
import { call } from "@/utils/apiWrapper";
import { logger } from "@/utils/logger";
import { isOffline } from "@/utils/offline";
import { offlineWorker } from "@/utils/offline/workerClient";
import { defineStore } from "pinia";
import { computed, ref } from "vue";

const log = logger.create("CustomerSearch");

export const DEFAULT_SEARCH_LIMIT = 20;
export const MAX_OFFLINE_CACHE_SIZE = 50;
export const SEARCH_DEBOUNCE_MS = 250;

function unwrapCustomers(response) {
	const list = response?.message ?? response;
	return Array.isArray(list) ? list : [];
}

export const useCustomerSearchStore = defineStore("customerSearch", () => {
	// State
	const activePosProfile = ref(null);
	const allCustomers = ref([]); // Bounded initial/recent cache (max MAX_OFFLINE_CACHE_SIZE)
	const searchResults = ref([]); // Results for the active search term
	const searchTerm = ref("");
	const loading = ref(false);
	const searching = ref(false);
	const hasSearched = ref(false);
	const selectedIndex = ref(-1);
	const recentSearches = ref([]);
	const frequentCustomers = ref([]);

	// Internal request/debounce coordination
	let debounceTimer = null;
	let activeRequestId = 0;
	let initializedProfile = null;

	function clearDebounce() {
		if (debounceTimer) {
			clearTimeout(debounceTimer);
			debounceTimer = null;
		}
	}

	function mergeBoundedCustomers(incoming, existing = allCustomers.value) {
		const merged = [];
		const seen = new Set();

		for (const cust of incoming || []) {
			if (!cust?.name || cust.disabled || seen.has(cust.name)) continue;
			seen.add(cust.name);
			merged.push(cust);
			if (merged.length >= MAX_OFFLINE_CACHE_SIZE) return merged;
		}

		for (const cust of existing || []) {
			if (!cust?.name || cust.disabled || seen.has(cust.name)) continue;
			seen.add(cust.name);
			merged.push(cust);
			if (merged.length >= MAX_OFFLINE_CACHE_SIZE) return merged;
		}

		return merged;
	}

	// Getters
	const filteredCustomers = computed(() => {
		const term = searchTerm.value.trim();

		// When search is empty, return bounded recent/frequent/default suggestions
		if (!term) {
			const recentSet = new Set(recentSearches.value);
			const frequentSet = new Set(frequentCustomers.value);
			const recent = [];
			const frequent = [];
			const other = [];

			for (const c of allCustomers.value) {
				if (recentSet.has(c.name)) recent.push(c);
				else if (frequentSet.has(c.name)) frequent.push(c);
				else other.push(c);
			}

			return [...recent, ...frequent, ...other].slice(0, DEFAULT_SEARCH_LIMIT);
		}

		return searchResults.value;
	});

	// Recommendations based on search patterns
	const recommendations = computed(() => {
		const term = searchTerm.value.trim().toLowerCase();
		if (!term || term.length < 2) return [];

		const recs = [];

		if (/^\d+$/.test(term)) {
			recs.push({
				type: "phone",
				text: __("Search by phone: {0}", [term]),
				icon: "📱",
			});
		}

		if (term.includes("@")) {
			recs.push({
				type: "email",
				text: __("Search by email: {0}", [term]),
				icon: "✉️",
			});
		}

		const exactMatch = filteredCustomers.value.some(
			(c) => c.customer_name?.toLowerCase() === term
		);
		if (hasSearched.value && !searching.value && !exactMatch && filteredCustomers.value.length < 5) {
			recs.push({
				type: "create",
				text: __("Create new customer: {0}", [term]),
				icon: "➕",
			});
		}

		return recs;
	});

	async function executeSearch(trimmedTerm, posProfile, limit = DEFAULT_SEARCH_LIMIT) {
		const requestId = ++activeRequestId;
		const profile = posProfile || activePosProfile.value;
		const safeLimit = Math.min(Math.max(Number(limit) || DEFAULT_SEARCH_LIMIT, 1), MAX_OFFLINE_CACHE_SIZE);

		if (!profile) {
			searchResults.value = [];
			loading.value = false;
			searching.value = false;
			hasSearched.value = true;
			return [];
		}

		loading.value = true;
		searching.value = true;

		try {
			if (!isOffline()) {
				const response = await call("pos_next.api.customers.get_customers", {
					pos_profile: profile,
					search_term: trimmedTerm,
					limit: safeLimit,
				});
				if (requestId !== activeRequestId) return [];
				const active = unwrapCustomers(response).filter((c) => !c.disabled);
				searchResults.value = active;
				return active;
			}

			const cached = await offlineWorker.searchCachedCustomers(trimmedTerm, safeLimit);
			if (requestId !== activeRequestId) return [];
			const active = (Array.isArray(cached) ? cached : []).filter((c) => !c.disabled);
			searchResults.value = active;
			return active;
		} catch (error) {
			if (requestId !== activeRequestId) return [];
			log.error("Error searching customers:", error);
			// Graceful fallback to bounded offline cache on transient network errors
			try {
				const cached = await offlineWorker.searchCachedCustomers(trimmedTerm, safeLimit);
				if (requestId !== activeRequestId) return [];
				const active = (Array.isArray(cached) ? cached : []).filter((c) => !c.disabled);
				searchResults.value = active;
				return active;
			} catch {
				searchResults.value = [];
				return [];
			}
		} finally {
			if (requestId === activeRequestId) {
				loading.value = false;
				searching.value = false;
				hasSearched.value = true;
			}
		}
	}

	/**
	 * Search customers on the server (with debounce) or in the bounded offline cache when offline.
	 */
	function searchCustomers(
		term,
		posProfile = null,
		{ immediate = false, limit = DEFAULT_SEARCH_LIMIT, debounceMs = SEARCH_DEBOUNCE_MS } = {}
	) {
		if (posProfile) {
			activePosProfile.value = posProfile;
		}
		const raw = term ?? "";
		searchTerm.value = raw;
		selectedIndex.value = -1;
		clearDebounce();

		const trimmed = raw.trim();
		if (!trimmed) {
			activeRequestId++;
			searchResults.value = [];
			loading.value = false;
			searching.value = false;
			hasSearched.value = false;
			return Promise.resolve(filteredCustomers.value);
		}

		searching.value = true;
		hasSearched.value = false;

		if (immediate) {
			return executeSearch(trimmed, posProfile || activePosProfile.value, limit);
		}

		return new Promise((resolve) => {
			debounceTimer = setTimeout(async () => {
				debounceTimer = null;
				const results = await executeSearch(trimmed, posProfile || activePosProfile.value, limit);
				resolve(results);
			}, debounceMs);
		});
	}

	/**
	 * Load a small, bounded initial page of customers for default suggestions and offline fallback.
	 * Never dumps the full ERPNext Customer table into IndexedDB.
	 */
	async function loadAllCustomers(posProfile, forceReload = false) {
		if (!posProfile) {
			return;
		}

		activePosProfile.value = posProfile;

		if (!forceReload && initializedProfile === posProfile && allCustomers.value.length > 0) {
			return;
		}

		loading.value = true;
		try {
			// Step 1: Hydrate bounded offline cache for instant suggestions / offline fallback
			const cachedCustomers = await offlineWorker.searchCachedCustomers("", MAX_OFFLINE_CACHE_SIZE);
			if (Array.isArray(cachedCustomers) && cachedCustomers.length > 0) {
				allCustomers.value = mergeBoundedCustomers(cachedCustomers, []);
			}

			// Step 2: If online, fetch only a bounded initial page (never limit=0)
			if (!isOffline()) {
				const response = await call("pos_next.api.customers.get_customers", {
					pos_profile: posProfile,
					search_term: "",
					limit: DEFAULT_SEARCH_LIMIT,
				});
				const fetched = unwrapCustomers(response).filter((c) => !c.disabled);
				const merged = mergeBoundedCustomers(fetched, allCustomers.value);
				allCustomers.value = merged;

				if (merged.length > 0) {
					await offlineWorker.cacheCustomers(merged);
				}

				initializedProfile = posProfile;
				log.debug(`Loaded ${fetched.length} initial customers (bounded cache: ${merged.length})`);
			} else if (allCustomers.value.length === 0) {
				log.warn("Offline mode: No cached customers available");
			}

			// On explicit refresh, also re-run any active search term against the server
			if (forceReload && searchTerm.value.trim()) {
				await executeSearch(searchTerm.value.trim(), posProfile, DEFAULT_SEARCH_LIMIT);
			}
		} catch (error) {
			log.error("Error loading initial customers:", error);
		} finally {
			loading.value = false;
		}
	}

	async function addCustomerToCache(customer) {
		if (!customer?.name) return;
		try {
			allCustomers.value = mergeBoundedCustomers([customer], allCustomers.value);

			// Keep active search results in sync if this customer is already shown
			const idx = searchResults.value.findIndex((c) => c.name === customer.name);
			if (idx >= 0) {
				const next = [...searchResults.value];
				next[idx] = { ...next[idx], ...customer };
				searchResults.value = next;
			}

			await offlineWorker.cacheCustomers([customer]);
			log.success(`Customer cached locally: ${customer.customer_name || customer.name}`);
		} catch (error) {
			log.error("Error caching customer:", error);
		}
	}

	// Real-time Push Integration: only update/purge entries already present in local view/cache
	const { onCustomerUpdate } = useRealtimeCustomers();
	onCustomerUpdate(async (data) => {
		const {
			name,
			action,
			customer_name,
			mobile_no,
			email_id,
			disabled,
			custom_email_verified,
			custom_verified_email,
			custom_email_verified_on,
		} = data;

		if (action === "delete" || disabled) {
			allCustomers.value = allCustomers.value.filter((c) => c.name !== name);
			searchResults.value = searchResults.value.filter((c) => c.name !== name);
			await offlineWorker.deleteCustomers?.([name]);
			log.info(`Customer removed/disabled via real-time: ${name}`);
			return;
		}

		const inLocal = allCustomers.value.some((c) => c.name === name);
		const inResults = searchResults.value.some((c) => c.name === name);
		if (!inLocal && !inResults) {
			// Do not grow the local cache unboundedly for customers from other branches/sessions;
			// server-side search will return them immediately when queried.
			return;
		}

		const customer = {
			name,
			customer_name,
			mobile_no,
			email_id,
			custom_email_verified,
			custom_verified_email,
			custom_email_verified_on,
			disabled: !!disabled,
		};
		await addCustomerToCache(customer);
	});

	function setSearchTerm(term, posProfile = null) {
		return searchCustomers(term, posProfile);
	}

	function clearSearch() {
		clearDebounce();
		activeRequestId++;
		searchTerm.value = "";
		searchResults.value = [];
		selectedIndex.value = -1;
		loading.value = false;
		searching.value = false;
		hasSearched.value = false;
	}

	function setSelectedIndex(index) {
		selectedIndex.value = index;
	}

	function resetSelectedIndex() {
		selectedIndex.value = -1;
	}

	function trackCustomerSelection(customerOrId) {
		const customerId = typeof customerOrId === "object" ? customerOrId?.name : customerOrId;
		if (!customerId) return;

		recentSearches.value = [
			customerId,
			...recentSearches.value.filter((id) => id !== customerId),
		].slice(0, 10);

		const index = frequentCustomers.value.indexOf(customerId);
		if (index > -1) {
			frequentCustomers.value.splice(index, 1);
		}
		frequentCustomers.value = [customerId, ...frequentCustomers.value].slice(0, 20);

		// Keep recently selected customers in the bounded offline cache
		const customerObj =
			typeof customerOrId === "object" && customerOrId?.name
				? customerOrId
				: searchResults.value.find((c) => c.name === customerId) ||
					allCustomers.value.find((c) => c.name === customerId);
		if (customerObj) {
			addCustomerToCache(customerObj);
		}

		try {
			localStorage.setItem("pos_recent_customers", JSON.stringify(recentSearches.value));
			localStorage.setItem(
				"pos_frequent_customers",
				JSON.stringify(frequentCustomers.value)
			);
		} catch (e) {
			log.warn("Failed to persist customer history:", e);
		}
	}

	function loadCustomerHistory() {
		try {
			const recent = localStorage.getItem("pos_recent_customers");
			const frequent = localStorage.getItem("pos_frequent_customers");

			if (recent) recentSearches.value = JSON.parse(recent);
			if (frequent) frequentCustomers.value = JSON.parse(frequent);
		} catch (e) {
			log.warn("Failed to load customer history:", e);
		}
	}

	function reset() {
		clearDebounce();
		activeRequestId++;
		activePosProfile.value = null;
		initializedProfile = null;
		allCustomers.value = [];
		searchResults.value = [];
		searchTerm.value = "";
		loading.value = false;
		searching.value = false;
		hasSearched.value = false;
		selectedIndex.value = -1;
		recentSearches.value = [];
		frequentCustomers.value = [];
	}

	return {
		// State
		activePosProfile,
		allCustomers,
		searchResults,
		searchTerm,
		loading,
		searching,
		hasSearched,
		selectedIndex,
		recentSearches,
		frequentCustomers,

		// Getters
		filteredCustomers,
		recommendations,

		// Actions
		loadAllCustomers,
		searchCustomers,
		addCustomerToCache,
		setSearchTerm,
		clearSearch,
		setSelectedIndex,
		resetSelectedIndex,
		trackCustomerSelection,
		loadCustomerHistory,
		reset,
	};
});
