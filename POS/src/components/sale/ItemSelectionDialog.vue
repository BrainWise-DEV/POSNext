<template>
	<Dialog
		v-model="isOpen"
		:options="{ title: dialogTitle, size: mode === 'variant' ? '3xl' : 'md' }"
	>
		<template #body-content>
			<div class="py-4">
				<div v-if="item" class="mb-4">
					<div class="flex items-center gap-3 mb-3">
						<div
							v-if="mode !== 'variant'"
							class="w-12 h-12 bg-gray-100 rounded flex items-center justify-center overflow-hidden flex-shrink-0"
						>
							<img
								v-if="item.image"
								:src="item.image"
								loading="lazy"
								:alt="item.item_name"
								class="w-full h-full object-cover"
							/>
							<svg
								v-else
								class="h-6 w-6 text-gray-400"
								fill="none"
								stroke="currentColor"
								viewBox="0 0 24 24"
							>
								<path
									stroke-linecap="round"
									stroke-linejoin="round"
									stroke-width="2"
									d="M20 7l-8-4-8 4m16 0l-8 4m8-4v10l-8 4m0-10L4 7m8 4v10M4 7v10l8 4"
								/>
							</svg>
						</div>
						<div class="flex-1">
							<h3 class="text-sm font-semibold text-gray-900">
								{{ item.item_name }}
							</h3>
							<p class="text-xs text-gray-500">{{ item.item_code }}</p>
						</div>
					</div>
					<p class="text-xs text-gray-600 mb-3 text-start">{{ dialogDescription }}</p>
				</div>

				<!-- Loading State -->
				<div v-if="loading" class="flex items-center justify-center py-8">
					<div
						class="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-500"
					></div>
					<p class="ms-3 text-sm text-gray-500">{{ __("Loading options...") }}</p>
				</div>

				<!-- Variant Options with Attribute Selection -->
				<!-- Wide two-column picker: image and the chosen variant beside the attributes -->
				<div
					v-else-if="mode === 'variant' && options.length > 0"
					class="flex flex-col sm:flex-row gap-5"
				>
					<div class="sm:w-56 flex-shrink-0 flex flex-col items-center gap-3">
						<img
							v-if="matchedVariant?.data?.image || item?.image"
							:src="matchedVariant?.data?.image || item.image"
							loading="lazy"
							:alt="matchedVariant?.label || item.item_name"
							class="w-40 h-40 object-contain rounded-lg transition-opacity duration-300"
						/>

						<!-- Show selected variant info -->
						<div
							v-if="matchedVariant"
							class="w-full p-3 bg-green-50 border border-green-200 rounded-lg"
						>
							<div class="flex items-center justify-between">
								<div>
									<p class="text-sm font-semibold text-gray-900">
										{{ matchedVariant.label }}
									</p>
									<p class="text-xs text-gray-500">
										{{ matchedVariant.description }}
									</p>
								</div>
								<div class="text-end">
									<p class="text-sm font-bold text-blue-600">
										{{ formatCurrency(matchedVariant.rate || 0) }}
									</p>
									<p
										v-if="isItemMissingPrice(matchedVariant.data)"
										class="text-[11px] font-medium text-amber-700"
									>
										{{ __("No price") }}
									</p>
									<p
										class="text-xs"
										:class="
											(matchedVariant.stock ??
												matchedVariant.data?.actual_qty ??
												0) > 0
												? 'text-green-600'
												: 'text-red-600'
										"
									>
										{{
											__("Stock: {0}", [
												matchedVariant.stock ??
													matchedVariant.data?.actual_qty ??
													0,
											])
										}}
									</p>
								</div>
							</div>
						</div>

						<!-- Warning if combination not found -->
						<div
							v-else-if="allAttributesSelected"
							class="w-full p-3 bg-orange-50 border border-orange-200 rounded-lg"
						>
							<p class="text-xs text-orange-700">
								{{ __("This combination is not available") }}
							</p>
						</div>
					</div>

					<!-- Attribute groups side by side -->
					<div
						:class="[
							'flex-1 min-w-0 grid gap-4 content-start',
							Object.keys(variantAttributesMap).length > 1 ? 'md:grid-cols-2' : '',
						]"
					>
						<!-- Group variants by attributes -->
						<div
							v-for="(values, attrName) in variantAttributesMap"
							:key="attrName"
							class="flex flex-col gap-2"
						>
							<label class="text-sm font-semibold text-gray-900 text-start block">{{
								attrName
							}}</label>
							<div class="flex flex-wrap gap-2">
								<button
									v-for="value in values"
									:key="value"
									type="button"
									@click="selectAttribute(attrName, value)"
									:aria-pressed="selectedAttributes[attrName] === value"
									:class="[
										'min-h-[44px] px-3 py-1.5 rounded-lg border-2 text-sm font-medium transition-colors inline-flex items-center gap-2 text-start',
										selectedAttributes[attrName] === value
											? 'border-[#0b63ce] bg-[#0b63ce] text-white'
											: isChipInStock(attrName, value)
											? 'border-gray-300 bg-white text-gray-800 hover:border-[#0b63ce]/50'
											: 'border-dashed border-gray-300 bg-gray-50 text-gray-400',
									]"
								>
									<span
										v-if="swatchColor(attrName, value)"
										class="w-4 h-4 rounded-full flex-shrink-0 ring-1 ring-black/15"
										:style="{ backgroundColor: swatchColor(attrName, value) }"
										aria-hidden="true"
									></span>
									<span class="flex flex-col leading-tight">
										<span
											:class="{
												'line-through':
													!isChipInStock(attrName, value) &&
													selectedAttributes[attrName] !== value,
											}"
											>{{ value }}</span
										>
										<span
											v-if="resolveChip(attrName, value)"
											:class="[
												'text-[11px] font-normal tabular-nums',
												selectedAttributes[attrName] === value
													? 'text-white/85'
													: resolveChip(attrName, value).stock > 0
													? 'text-[#0f7a4a]'
													: 'text-gray-400',
											]"
										>
											{{ formatCurrency(resolveChip(attrName, value).rate) }}
											·
											{{
												resolveChip(attrName, value).stock > 0
													? __("Stock: {0}", [
															resolveChip(attrName, value).stock,
													  ])
													: __("Out of Stock")
											}}
										</span>
									</span>
								</button>
							</div>
						</div>
					</div>
				</div>

				<!-- UOM Options (Fast Cashier UI) -->
				<div v-else-if="mode === 'uom' && options.length > 0" class="flex flex-col gap-4">
					<!-- UOM Selection Buttons -->
					<div>
						<label class="block text-sm font-medium text-gray-700 mb-2 text-start">{{
							__("Unit of Measure")
						}}</label>
						<div
							class="grid gap-2"
							:class="options.length <= 2 ? 'grid-cols-2' : 'grid-cols-3'"
						>
							<button
								v-for="(option, index) in options"
								:key="index"
								@click="selectOption(option)"
								:class="[
									'px-4 py-3 rounded-xl font-bold text-base transition-all touch-manipulation flex flex-col items-center justify-center min-h-[60px]',
									selectedOption === option
										? 'bg-[#0b63ce] text-white shadow-lg ring-2 ring-[#0b63ce]/30'
										: 'bg-gray-100 text-gray-700 hover:bg-gray-200 active:bg-gray-300',
								]"
							>
								<span>{{ option.label }}</span>
								<span
									:class="[
										'text-xs mt-0.5',
										selectedOption === option
											? 'text-blue-100'
											: 'text-gray-500',
									]"
								>
									{{ formatCurrency(option.rate || 0) }}
								</span>
							</button>
						</div>
					</div>

					<!-- Quantity Control -->
					<div>
						<label class="block text-sm font-medium text-gray-700 mb-2 text-start">{{
							__("Quantity")
						}}</label>
						<div
							class="w-full h-10 border border-gray-300 rounded-lg bg-white flex items-center overflow-hidden"
						>
							<button
								type="button"
								@click="decrementQuantity"
								class="w-[40px] h-[40px] min-w-[40px] bg-gray-100 hover:bg-gray-200 active:bg-gray-300 text-gray-700 font-bold text-lg transition-colors flex items-center justify-center border-e border-gray-300 touch-manipulation"
								style="flex: 0 0 40px"
							>
								−
							</button>
							<div class="flex-1 h-full flex items-center justify-center px-3">
								<input
									ref="quantityInput"
									v-model.number="quantity"
									type="number"
									min="1"
									step="1"
									inputmode="numeric"
									class="w-full text-center border-0 text-sm font-semibold focus:outline-none focus:ring-0 bg-transparent [appearance:textfield] [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:appearance-none"
									@blur="validateQuantity"
									@keydown.enter="confirm"
								/>
							</div>
							<button
								type="button"
								@click="incrementQuantity"
								class="w-[40px] h-[40px] min-w-[40px] bg-gray-100 hover:bg-gray-200 active:bg-gray-300 text-gray-700 font-bold text-lg transition-colors flex items-center justify-center border-s border-gray-300 touch-manipulation"
								style="flex: 0 0 40px"
							>
								+
							</button>
						</div>

						<!-- Quick Quantity Buttons -->
						<div class="flex gap-2 mt-3">
							<button
								v-for="qty in [1, 5, 10, 20]"
								:key="qty"
								@click="quantity = qty"
								:class="[
									'flex-1 py-3 rounded-xl text-sm font-bold transition-all touch-manipulation',
									quantity === qty
										? 'bg-blue-600 text-white shadow-md'
										: 'bg-gray-100 text-gray-600 hover:bg-gray-200 active:bg-gray-300',
								]"
							>
								{{ qty }}
							</button>
						</div>
					</div>

					<!-- Price Summary -->
					<div class="bg-blue-50 rounded-xl p-4 flex items-center justify-between">
						<div>
							<p class="text-sm text-gray-600">{{ __("Total") }}</p>
							<p class="text-xs text-gray-500">
								{{ quantity }} ×
								{{ formatCurrency(selectedOption?.rate || options[0]?.rate || 0) }}
							</p>
						</div>
						<p class="text-2xl font-bold text-blue-600">
							{{
								formatCurrency(
									(selectedOption?.rate || options[0]?.rate || 0) * quantity
								)
							}}
						</p>
					</div>

					<!-- Stock Warning -->
					<p
						v-if="stockWarning"
						class="text-xs text-orange-600 flex items-center justify-center gap-1 bg-orange-50 rounded-lg p-2"
					>
						<svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
							<path
								stroke-linecap="round"
								stroke-linejoin="round"
								stroke-width="2"
								d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z"
							/>
						</svg>
						{{ stockWarning }}
					</p>
				</div>

				<!-- No Options -->
				<div v-else class="text-center py-8">
					<div
						class="mx-auto flex items-center justify-center h-12 w-12 rounded-full bg-orange-100 mb-3"
					>
						<svg
							class="h-6 w-6 text-orange-600"
							fill="none"
							stroke="currentColor"
							viewBox="0 0 24 24"
						>
							<path
								stroke-linecap="round"
								stroke-linejoin="round"
								stroke-width="2"
								d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z"
							/>
						</svg>
					</div>
					<p class="text-sm font-medium text-gray-900">
						{{
							mode === "variant"
								? __("No Variants Available")
								: __("No Options Available")
						}}
					</p>
					<p v-if="mode === 'variant'" class="text-xs text-gray-500 mt-2">
						<TranslatedHTML
							:inner="
								__(
									'This item template &lt;strong&gt;{0}&lt;strong&gt; has no variants created yet.',
									[item?.item_name]
								)
							"
						/>
					</p>
					<p v-else class="text-xs text-gray-500 mt-2">
						{{ __("No additional units of measurement configured for this item.") }}
					</p>
					<div v-if="mode === 'variant'" class="mt-4">
						<p class="text-xs text-gray-600 mb-2">{{ __("To create variants:") }}</p>
						<ol
							class="text-xs text-gray-600 text-start max-w-xs mx-auto flex flex-col gap-1"
						>
							<TranslatedHTML
								:tag="'li'"
								:inner="
									__(
										'1. Go to &lt;strong&gt;Item Master&lt;strong&gt; → &lt;strong&gt;{0}&lt;strong&gt;',
										[item?.item_code]
									)
								"
							/>
							<TranslatedHTML
								:tag="'li'"
								:inner="
									__(
										'2. Click &lt;strong&gt;&quot;Make Variants&quot;&lt;strong&gt; button'
									)
								"
							/>
							<li>{{ __("3. Select attribute combinations") }}</li>
							<TranslatedHTML
								:tag="'li'"
								:inner="
									__('4. Click &lt;strong&gt;&quot;Create&quot;&lt;strong&gt;')
								"
							/>
						</ol>
					</div>
				</div>
			</div>
		</template>

		<template #actions>
			<PickerDialogFooter :disabled="!selectedOption" @cancel="cancel" @confirm="confirm" />
		</template>
	</Dialog>
</template>

<script setup>
import { DEFAULT_CURRENCY, formatCurrency as formatCurrencyUtil } from "@/utils/currency";
import { Dialog } from "frappe-ui";
import { createResource } from "frappe-ui";
import { computed, nextTick, ref, watch } from "vue";
import TranslatedHTML from "../common/TranslatedHTML.vue";
import PickerDialogFooter from "./PickerDialogFooter.vue";
import { usePickerEnter } from "@/composables/useKeyboardShortcuts";
import { getDistinctUoms } from "@/utils/itemUoms";
import { isItemMissingPrice } from "@/utils/priceValidator";
import { offlineState } from "@/utils/offline/offlineState";
import { getCachedVariants, cacheItems } from "@/utils/offline/items";

const props = defineProps({
	modelValue: Boolean,
	item: Object,
	mode: {
		type: String, // 'uom' or 'variant'
		default: "uom",
	},
	posProfile: String,
	currency: {
		type: String,
		default: DEFAULT_CURRENCY,
	},
});

const emit = defineEmits(["update:modelValue", "option-selected"]);

const isOpen = computed({
	get: () => props.modelValue,
	set: (value) => emit("update:modelValue", value),
});

const loading = ref(false);
const options = ref([]);
const selectedOption = ref(null);
const quantity = ref(1);
const selectedAttributes = ref({}); // For variant attribute selection
const quantityInput = ref(null);

// Computed properties for dialog customization
const dialogTitle = computed(() => {
	return props.mode === "variant" ? __("Select Item Variant") : __("Select Unit of Measure");
});

const dialogDescription = computed(() => {
	return props.mode === "variant"
		? __("Choose a variant of this item:")
		: __("Select the unit of measure for this item:");
});

// Common colour names (English / Arabic) for variant swatches
const COLOUR_SWATCHES = {
	white: "#ffffff",
	ابيض: "#ffffff",
	black: "#111827",
	اسود: "#111827",
	blue: "#2563eb",
	ازرق: "#2563eb",
	red: "#dc2626",
	احمر: "#dc2626",
	green: "#16a34a",
	اخضر: "#16a34a",
	yellow: "#facc15",
	اصفر: "#facc15",
	gray: "#9ca3af",
	grey: "#9ca3af",
	رمادي: "#9ca3af",
	silver: "#d1d5db",
	فضي: "#d1d5db",
	gold: "#d4a017",
	ذهبي: "#d4a017",
	pink: "#f472b6",
	وردي: "#f472b6",
	بمبي: "#f472b6",
	purple: "#9333ea",
	بنفسجي: "#9333ea",
	orange: "#f97316",
	برتقالي: "#f97316",
	brown: "#92400e",
	بني: "#92400e",
	navy: "#1e3a8a",
	كحلي: "#1e3a8a",
	beige: "#e7d8b9",
	بيج: "#e7d8b9",
};

// Computed: Stock warning when quantity exceeds available stock
const stockWarning = computed(() => {
	if (props.mode !== "uom" || !selectedOption.value) return null;

	const availableStock =
		selectedOption.value.stock_qty ?? selectedOption.value.actual_qty ?? null;
	if (availableStock === null) return null;

	if (quantity.value > availableStock) {
		return __("Requested quantity ({0}) exceeds available stock ({1})", [
			quantity.value,
			Math.floor(availableStock),
		]);
	}
	return null;
});

/**
 * Validates quantity input ensuring it's a valid positive integer
 */
function validateQuantity() {
	// Handle invalid, negative, or decimal values
	if (!quantity.value || isNaN(quantity.value) || quantity.value < 1) {
		quantity.value = 1;
	} else {
		// Round to nearest integer for UOM quantities
		quantity.value = Math.max(1, Math.round(quantity.value));
	}
}

// Quantity counter functions
function incrementQuantity() {
	quantity.value = Math.max(1, quantity.value + 1);
}

function decrementQuantity() {
	if (quantity.value > 1) {
		quantity.value = quantity.value - 1;
	}
}

// Computed: Build a map of all available attribute values
const variantAttributesMap = computed(() => {
	if (props.mode !== "variant" || options.value.length === 0) return {};

	const attrMap = {};
	options.value.forEach((option) => {
		Object.entries(option.attributes || {}).forEach(([key, value]) => {
			if (!attrMap[key]) {
				attrMap[key] = new Set();
			}
			attrMap[key].add(value);
		});
	});

	// Convert Sets to sorted Arrays
	const result = {};
	Object.keys(attrMap).forEach((key) => {
		result[key] = Array.from(attrMap[key]).sort();
	});

	return result;
});

// Computed: Check if all attributes are selected
const allAttributesSelected = computed(() => {
	const attrKeys = Object.keys(variantAttributesMap.value);
	return attrKeys.length > 0 && attrKeys.every((key) => selectedAttributes.value[key]);
});

// Computed: Find variant that matches selected attributes
const matchedVariant = computed(() => {
	if (!allAttributesSelected.value) return null;

	return options.value.find((option) => {
		return Object.entries(selectedAttributes.value).every(([key, value]) => {
			return option.attributes[key] === value;
		});
	});
});

/** Variants matching the current pick with one attribute set to `value` */
function variantsWith(attributeName, value) {
	const pick = { ...selectedAttributes.value, [attributeName]: value };
	return options.value.filter((o) =>
		Object.entries(pick).every(([k, v]) => o.attributes[k] === v)
	);
}

/** True when the chip can form an in-stock variant with the other picked attributes */
function isChipInStock(attributeName, value) {
	return variantsWith(attributeName, value).some((o) => o.stock > 0);
}

/** The single variant this chip resolves to when every other attribute is picked */
function resolveChip(attributeName, value) {
	const others = Object.keys(variantAttributesMap.value).filter((k) => k !== attributeName);
	return others.every((k) => selectedAttributes.value[k])
		? variantsWith(attributeName, value)[0] || null
		: null;
}

/** Swatch colour for a colour attribute value, matched on the full value or its first word */
function swatchColor(attributeName, value) {
	if (!/colou?r|لون/i.test(attributeName)) return null;
	const name = String(value).toLowerCase().replace(/[أإآ]/g, "ا").trim();
	return COLOUR_SWATCHES[name] || COLOUR_SWATCHES[name.split(/\s+/)[0]] || null;
}

/**
 * Transform raw variant data into option format for the UI
 */
function mapVariantsToOptions(variants) {
	return variants.map((v) => ({
		type: "variant",
		item_code: v.item_code,
		label: v.item_name,
		description: v.item_code,
		attributes: v.attributes || {},
		rate: v.rate || v.price_list_rate || 0,
		priceLabel: __("per {0}", [v.stock_uom]),
		stock: v.actual_qty ?? 0,
		data: v,
	}));
}

/**
 * Load variants from IndexedDB cache (for offline mode or API fallback)
 */
async function loadVariantsFromCache() {
	try {
		const cachedVariants = await getCachedVariants(props.item?.item_code);
		options.value = cachedVariants?.length > 0 ? mapVariantsToOptions(cachedVariants) : [];
	} catch (error) {
		console.error("Error loading variants from cache:", error);
		options.value = [];
	} finally {
		loading.value = false;
	}
}

// Resource for fetching variants from API
const variantsResource = createResource({
	url: "pos_next.api.items.get_item_variants",
	makeParams() {
		return {
			template_item: props.item?.item_code,
			pos_profile: props.posProfile,
		};
	},
	auto: false,
	async onSuccess(data) {
		const variants = data?.message || data || [];
		options.value = mapVariantsToOptions(variants);
		loading.value = false;

		// Cache variants for offline use
		if (variants.length > 0) {
			cacheItems(variants).catch((err) => console.error("Error caching variants:", err));
		}
	},
	async onError(error) {
		console.error("Error loading variants:", error);
		// Try cache as fallback (user might have just gone offline)
		await loadVariantsFromCache();
	},
});

// Load options when dialog opens
watch(
	() => props.modelValue,
	(isOpen) => {
		if (isOpen && props.item) {
			loadOptions();
		}
		if (isOpen && props.mode === "uom") {
			nextTick(() => {
				setTimeout(() => {
					quantityInput.value?.focus();
					quantityInput.value?.select();
				}, 100);
			});
		}
	}
);

// Watch mode and item changes to reload options
watch([() => props.mode, () => props.item], ([, newItem]) => {
	if (props.modelValue && newItem) {
		loadOptions();
	}
});

/**
 * Load options based on mode (variant or UOM)
 */
async function loadOptions() {
	selectedOption.value = null;
	quantity.value = props.item.resolved_qty || 1;
	selectedAttributes.value = {}; // Reset attribute selection

	if (props.mode === "variant") {
		loading.value = true;

		if (offlineState.isOffline) {
			await loadVariantsFromCache();
		} else {
			variantsResource.reload();
		}
	} else {
		// Load UOM options
		options.value = buildUomOptions();
		if (options.value.length > 0) {
			// Check if item has a single barcode UOM to auto-select
			const barcodeUoms = props.item?.barcode_uoms
				? props.item.barcode_uoms.split(",").filter(Boolean)
				: [];

			if (barcodeUoms.length === 1) {
				// Find and select the matching UOM option
				const uom = props.item.resolved_uom || barcodeUoms[0];
				const matchingOption = options.value.find((opt) => opt.uom === uom);
				selectedOption.value = matchingOption || options.value[0];
			} else {
				// Default to first option (stock UOM)
				selectedOption.value = options.value[0];
			}
		}
		loading.value = false;
	}
}

// Pre-select the first in-stock variant so Enter adds it
watch(options, (list) => {
	if (props.mode === "variant") {
		selectedAttributes.value = { ...(list.find((o) => o.stock > 0)?.attributes || {}) };
	}
});

// Watch matched variant and auto-select it
watch(matchedVariant, (variant) => {
	if (variant) {
		selectedOption.value = variant;
	} else {
		selectedOption.value = null;
	}
});

function buildUomOptions() {
	if (!props.item) return [];

	// Stock UOM first, then additional UOMs, each unit once
	return getDistinctUoms(props.item).map((uomData, index) => ({
		type: "uom",
		uom: uomData.uom,
		conversion_factor: uomData.conversion_factor,
		label: uomData.uom,
		description:
			index === 0
				? __("Stock unit")
				: __("1 {0} = {1} {2}", [
						uomData.uom,
						uomData.conversion_factor,
						props.item.stock_uom,
				  ]),
		rate: getUomPrice(uomData.uom, uomData.conversion_factor),
		priceLabel: __("per {0}", [uomData.uom]),
	}));
}

function getUomPrice(uom, conversionFactor) {
	if (!props.item) return 0;

	// Check if we have UOM-specific prices (preserve explicit 0.0 prices)
	if (props.item.uom_prices && Object.hasOwn(props.item.uom_prices, uom)) {
		return props.item.uom_prices[uom];
	}

	// Calculate price based on conversion factor
	// If 1 Gram = 0.001 Kg, then price per Gram = price per Kg * 0.001
	const baseRate = props.item.rate || 0;
	return baseRate * conversionFactor;
}

function selectAttribute(attributeName, value) {
	// No variant with the other picks: switch them to the best variant with this value
	if (!variantsWith(attributeName, value).length) {
		const withValue = options.value.filter((o) => o.attributes[attributeName] === value);
		const best = withValue.find((o) => o.stock > 0) || withValue[0];
		if (best) {
			selectedAttributes.value = { ...best.attributes };
			return;
		}
	}
	selectedAttributes.value[attributeName] = value;
	// Force reactivity
	selectedAttributes.value = { ...selectedAttributes.value };
}

function selectOption(option) {
	selectedOption.value = option;
}

function confirm() {
	if (selectedOption.value) {
		// Emit first, let parent decide if dialog should close
		// Parent can keep dialog open by switching mode (variant → UOM)
		const option = { ...selectedOption.value };
		if (props.mode === "uom") {
			option.quantity = quantity.value;
		}
		emit("option-selected", option);
	}
}

// Enter outside an input adds the selected option (the quantity input has its own Enter)
usePickerEnter(isOpen, () => confirm());

function cancel() {
	selectedOption.value = null;
	selectedAttributes.value = {};
	isOpen.value = false;
}

function formatCurrency(amount) {
	return formatCurrencyUtil(Number.parseFloat(amount || 0), props.currency);
}
</script>
