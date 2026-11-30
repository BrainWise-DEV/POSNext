<template>
	<div v-if="attempts.length || completed.length" class="px-3 pt-2 space-y-2" role="status">
		<!-- A sale the cashier was never told about, now found on the server -->
		<div
			v-for="note in completed"
			:key="note.key"
			class="flex items-start gap-3 rounded-md border border-green-200 bg-green-50 px-3 py-2 text-sm text-green-900"
		>
			<span class="flex-1">
				{{
					__("The earlier sale of {0} went through: invoice {1}.", [
						formatTotal(note.total),
						note.invoice,
					])
				}}
			</span>
			<button type="button" class="font-medium underline" @click="dismissNote(note.key)">
				{{ __("OK") }}
			</button>
		</div>

		<!-- A sale whose outcome is not known -->
		<div
			v-for="attempt in attempts"
			:key="attempt.key"
			class="flex items-start gap-3 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900"
		>
			<span class="flex-1">
				{{
					__(
						"A sale of {0} at {1} may have been saved: the server did not answer. Check Invoice History before charging again. Pressing pay again with the same cart will not create a duplicate.",
						[formatTotal(attempt.total), formatTime(attempt.recordedAt)]
					)
				}}
			</span>
			<button
				type="button"
				class="font-medium underline disabled:opacity-50"
				:disabled="checking || isOffline"
				@click="check"
			>
				{{ checking ? __("Checking...") : __("Check again") }}
			</button>
			<button type="button" class="font-medium underline" @click="dismiss(attempt.key)">
				{{ __("Dismiss") }}
			</button>
		</div>
	</div>
</template>

<script setup>
import { call } from "@/utils/apiWrapper";
import { checkoutAttempts } from "@/utils/checkoutAttempts";
import { checkoutTabGuard } from "@/utils/checkoutTabGuard";
import { formatCurrency } from "@/utils/currency";
import { onMounted, onUnmounted, ref, watch } from "vue";

/**
 * Shows the checkout attempts whose outcome the cashier was never told (see checkoutAttempts.js)
 * and asks the server about them by their key. It never blocks a sale: it only informs.
 */
const props = defineProps({
	posProfile: { type: String, default: null },
	isOffline: { type: Boolean, default: false },
	currency: { type: String, default: undefined },
});

const attempts = ref([]);
const completed = ref([]);
const checking = ref(false);

const formatTotal = (value) =>
	typeof value === "number" ? formatCurrency(value, props.currency) : "";
const formatTime = (millis) =>
	millis ? new Date(millis).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";

// An attempt still running in a live tab (this one or another) is not unknown yet: its tab will
// settle it or record the outcome. Once the tab is gone its lock is gone with it.
const isLive = async (attempt) =>
	Boolean(
		attempt.inFlight && attempt.guardName && (await checkoutTabGuard.isHeld(attempt.guardName))
	);

async function load() {
	const rows = props.posProfile ? await checkoutAttempts.list(props.posProfile) : [];
	const visible = [];
	for (const row of rows) if (!(await isLive(row))) visible.push(row);
	attempts.value = visible;
}

async function check() {
	if (checking.value || props.isOffline || !props.posProfile) return;
	checking.value = true;
	try {
		const result = await checkoutAttempts.recheck(
			props.posProfile,
			(key) =>
				call("pos_next.api.invoices.check_offline_invoice_synced", { offline_id: key }),
			async (attempt) => !(await isLive(attempt))
		);
		for (const { attempt, invoice } of result.completed) {
			completed.value.push({ key: attempt.key, total: attempt.total, invoice });
		}
	} finally {
		checking.value = false;
		await load();
	}
}

async function dismiss(key) {
	await checkoutAttempts.settle(key);
}

function dismissNote(key) {
	completed.value = completed.value.filter((note) => note.key !== key);
}

let unsubscribe = null;

onMounted(async () => {
	unsubscribe = checkoutAttempts.onChange(load);
	await load();
	await check(); // after a reload: ask the server once
});

onUnmounted(() => unsubscribe?.());

watch(
	() => props.posProfile,
	async () => {
		await load();
		await check();
	}
);

// Back online: ask again
watch(
	() => props.isOffline,
	(offline) => {
		if (!offline) check();
	}
);
</script>
