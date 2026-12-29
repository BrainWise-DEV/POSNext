<template>
	<Dialog v-model="showDialog" :options="{ title: __('Create Return Invoice'), size: '5xl' }">
		<template #body-content>
			<div class="flex flex-col gap-4">
				<!-- Offline Mode Warning -->
				<div
					v-if="isOffline"
					class="bg-amber-50 border border-amber-200 rounded-lg p-4 flex items-start gap-3"
				>
					<div
						class="flex-shrink-0 w-10 h-10 rounded-full bg-amber-100 flex items-center justify-center"
					>
						<FeatherIcon name="wifi-off" class="w-5 h-5 text-amber-600" />
					</div>
					<div class="flex-1 min-w-0 text-start">
						<h4 class="text-sm font-bold text-amber-900">{{ __("Offline Mode") }}</h4>
						<p class="text-xs text-amber-700 mt-1">
							{{
								__(
									"Return invoices cannot be processed while offline. Please connect to the internet to search for invoices and create returns."
								)
							}}
						</p>
					</div>
				</div>

				<!-- Recent Invoices List -->
				<div>
					<label class="block text-sm text-start font-medium text-gray-700 mb-3">
						{{ __("Select Invoice to Return") }}
					</label>

					<!-- Smart Search Input with Autocomplete -->
					<div class="mb-3 flex gap-2">
						<div class="flex-1 relative">
							<div class="relative">
								<FeatherIcon
									name="search"
									class="absolute start-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400 pointer-events-none"
								/>
								<input
									ref="invoiceSearchInput"
									v-model="invoiceListFilter"
									type="text"
									:placeholder="
										isOffline
											? __('Search unavailable offline')
											: __('Search by invoice, customer, or mobile...')
									"
									:disabled="isOffline"
									:class="[
										'w-full ps-10 pe-10 py-2 border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500',
										isOffline
											? 'bg-gray-100 border-gray-200 text-gray-400 cursor-not-allowed'
											: 'border-gray-300',
									]"
									@input="onSearchInput"
									@keydown.down.prevent="navigateSuggestion(1)"
									@keydown.up.prevent="navigateSuggestion(-1)"
									@keydown.enter.prevent="selectSuggestionOrSearch"
									@keydown.escape="closeSuggestions"
									@focus="showSuggestionsOnFocus"
									@blur="onSearchBlur"
									autocomplete="off"
								/>
								<button
									v-if="invoiceListFilter"
									@mousedown.prevent="clearSearch"
									class="absolute end-3 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600"
								>
									<FeatherIcon name="x" class="w-4 h-4" />
								</button>
							</div>

							<!-- Autocomplete Suggestions Dropdown -->
							<div
								v-if="
									showSuggestions &&
									(searchSuggestions.length > 0 ||
										searchInvoiceByNumberResource.loading)
								"
								class="absolute z-50 w-full mt-1 bg-white border border-gray-200 rounded-lg shadow-lg max-h-64 overflow-y-auto"
							>
								<!-- Loading indicator for server search -->
								<div
									v-if="searchInvoiceByNumberResource.loading"
									class="px-3 py-2 flex items-center gap-2 text-blue-600 bg-blue-50"
								>
									<FeatherIcon name="loader" class="w-4 h-4 animate-spin" />
									<span class="text-sm font-medium">{{
										__("Searching database...")
									}}</span>
								</div>
								<!-- Suggestion list -->
								<div
									v-for="(suggestion, index) in searchSuggestions"
									:key="suggestion.name"
									@mousedown.prevent="selectSuggestion(suggestion)"
									:class="[
										'px-3 py-2 cursor-pointer transition-colors border-b border-gray-100 last:border-b-0',
										index === selectedSuggestionIndex
											? 'bg-blue-50'
											: 'hover:bg-gray-50',
									]"
								>
									<div class="flex items-center justify-between">
										<div class="flex-1 min-w-0">
											<div class="flex items-center gap-2">
												<span
													class="text-sm font-medium text-gray-900"
													v-html="
														highlightSearchMatch(
															suggestion.name,
															invoiceListFilter
														)
													"
												></span>
												<span
													:class="[
														'px-1.5 py-0.5 text-xs font-medium rounded',
														getInvoiceStatusColor(suggestion),
													]"
												>
													{{ __(suggestion.status) }}
												</span>
											</div>
											<p class="text-xs text-gray-500 truncate">
												<span
													v-html="
														highlightSearchMatch(
															suggestion.customer_name,
															invoiceListFilter
														)
													"
												></span>
												<span
													v-if="suggestion.contact_mobile"
													class="text-gray-400"
												>
													•
													<span
														v-html="
															highlightSearchMatch(
																suggestion.contact_mobile,
																invoiceListFilter
															)
														"
													></span
												></span>
											</p>
										</div>
										<div class="text-end ms-2">
											<p class="text-sm font-medium text-gray-900">
												{{ formatCurrency(returnListAmount(suggestion)) }}
											</p>
											<p class="text-xs text-gray-400">
												{{ formatDate(suggestion.posting_date) }}
											</p>
										</div>
									</div>
								</div>
							</div>
						</div>
						<Button
							variant="subtle"
							@click="loadInvoicesResource.reload()"
							:loading="loadInvoicesResource.loading"
							:disabled="isOffline"
							:title="isOffline ? __('Refresh unavailable offline') : __('Refresh')"
						>
							<FeatherIcon name="refresh-cw" class="w-4 h-4" />
						</Button>
					</div>

					<!-- Loading State - Skeleton Loader -->
					<div v-if="loadInvoicesResource.loading" class="flex flex-col gap-2 pe-2">
						<div
							v-for="i in 4"
							:key="i"
							class="skeleton-card bg-white border border-gray-200 rounded-lg p-3"
						>
							<div class="flex items-start gap-3">
								<!-- Avatar skeleton -->
								<div
									class="skeleton-pulse w-10 h-10 rounded-full bg-gray-200 flex-shrink-0"
								></div>
								<!-- Content skeleton -->
								<div class="flex-1 min-w-0">
									<div class="flex items-center gap-2 mb-2">
										<div
											class="skeleton-pulse h-4 w-32 bg-gray-200 rounded"
										></div>
										<div
											class="skeleton-pulse h-5 w-16 bg-gray-200 rounded-full"
										></div>
									</div>
									<div
										class="skeleton-pulse h-3 w-24 bg-gray-200 rounded mb-1"
									></div>
									<div class="skeleton-pulse h-3 w-20 bg-gray-200 rounded"></div>
								</div>
								<!-- Amount skeleton -->
								<div
									class="skeleton-pulse h-5 w-16 bg-gray-200 rounded flex-shrink-0"
								></div>
							</div>
						</div>
					</div>

					<!-- Invoice List -->
					<div v-else class="max-h-96 overflow-y-auto flex flex-col gap-2 pe-2">
						<div
							v-for="invoice in filteredInvoiceList"
							:key="invoice.name"
							@click="openReturnModal(invoice)"
							class="bg-white border border-gray-200 rounded-lg p-3 hover:border-blue-400 hover:bg-blue-50/30 cursor-pointer transition-all"
						>
							<div class="flex items-start justify-between gap-3">
								<!-- Invoice Info (Start Side) -->
								<div class="flex-1 min-w-0">
									<div class="flex items-center gap-2 flex-wrap">
										<h4 class="text-sm font-bold text-gray-900" dir="ltr">
											{{ invoice.name }}
										</h4>
										<span
											:class="[
												'px-2 py-0.5 text-xs font-semibold rounded-full whitespace-nowrap',
												getInvoiceStatusColor(invoice),
											]"
										>
											{{ __(invoice.status) }}
										</span>
									</div>
									<p class="text-xs text-gray-600 mt-1 text-start">
										<span dir="auto">{{ invoice.customer_name }}</span>
										<span v-if="invoice.contact_mobile" class="text-gray-400">
											•
											<span dir="ltr">{{
												invoice.contact_mobile
											}}</span></span
										>
									</p>
									<p class="text-xs text-gray-500 text-start">
										{{ formatDate(invoice.posting_date) }}
									</p>
								</div>
								<!-- Amount (End Side) -->
								<div class="text-end flex-shrink-0">
									<p class="text-sm font-bold text-gray-900">
										{{ formatCurrency(returnListAmount(invoice)) }}
									</p>
								</div>
							</div>
						</div>
						<!-- Searching Indicator -->
						<div
							v-if="
								searchInvoiceByNumberResource.loading &&
								filteredInvoiceList.length === 0
							"
							class="text-center py-12"
						>
							<div
								class="w-16 h-16 bg-blue-50 rounded-full flex items-center justify-center mx-auto mb-4"
							>
								<FeatherIcon
									name="loader"
									class="w-8 h-8 text-blue-500 animate-spin"
								/>
							</div>
							<p class="text-sm font-medium text-gray-900 mb-1">
								{{ __("Searching...") }}
							</p>
							<p class="text-xs text-gray-500">
								{{ __("Looking for invoice in database") }}
							</p>
						</div>
						<!-- Enhanced Empty State -->
						<div
							v-else-if="
								!loadInvoicesResource.loading && filteredInvoiceList.length === 0
							"
							class="text-center py-12"
						>
							<!-- Offline Empty State -->
							<template v-if="isOffline">
								<div
									class="w-16 h-16 bg-amber-100 rounded-full flex items-center justify-center mx-auto mb-4"
								>
									<FeatherIcon name="wifi-off" class="w-8 h-8 text-amber-500" />
								</div>
								<p class="text-sm font-medium text-gray-900 mb-1 text-center">
									{{ __("No connection") }}
								</p>
								<p class="text-xs text-gray-500 text-center">
									{{ __("Connect to the internet to load invoices") }}
								</p>
							</template>
							<!-- Online Empty State -->
							<template v-else>
								<div
									class="w-16 h-16 bg-gray-100 rounded-full flex items-center justify-center mx-auto mb-4"
								>
									<FeatherIcon name="file-text" class="w-8 h-8 text-gray-400" />
								</div>
								<!-- Before any search: nothing recent to return, point to search -->
								<p class="text-sm font-medium text-gray-900 mb-1 text-center">
									{{
										invoiceListFilter.trim()
											? __("No invoices found")
											: __("No recent invoices to return")
									}}
								</p>
								<p class="text-xs text-gray-500 text-center">
									{{
										invoiceListFilter.trim()
											? __(
													"Try a different search term or check the invoice number"
											  )
											: __("Type an invoice number to search all invoices")
									}}
								</p>
							</template>
						</div>
					</div>
				</div>
			</div>
		</template>
		<template #actions>
			<Button variant="subtle" @click="showDialog = false">
				{{ __("Close") }}
			</Button>
		</template>
	</Dialog>

	<!-- Return Process Modal -->
	<Dialog v-model="returnModal.visible" :options="{ title: __('Process Return'), size: '5xl' }">
		<template #body-content>
			<div class="flex flex-col gap-4">
				<!-- Invoice Details -->
				<div
					v-if="originalInvoice"
					class="bg-gradient-to-r from-blue-50 to-indigo-50 rounded-xl p-4 sm:p-5 border border-blue-100 shadow-sm"
				>
					<!-- Mobile Layout -->
					<div class="sm:hidden flex flex-col gap-3">
						<div class="flex items-start gap-2">
							<FeatherIcon
								name="file-text"
								class="w-5 h-5 text-blue-600 flex-shrink-0 mt-0.5"
							/>
							<div class="flex-1 min-w-0">
								<h3 class="text-base font-bold text-gray-900">
									{{ originalInvoice.name }}
								</h3>
								<span
									:class="[
										'inline-block mt-1 px-2 py-0.5 text-xs font-semibold rounded-full',
										getInvoiceStatusColor(originalInvoice),
									]"
								>
									{{ __(originalInvoice.status) }}
								</span>
							</div>
						</div>
						<div class="flex flex-col gap-2">
							<div class="text-start">
								<p class="text-xs text-gray-500">{{ __("Customer") }}</p>
								<p class="text-sm font-semibold text-gray-900">
									{{ originalInvoice.customer_name }}
								</p>
							</div>
							<div class="flex items-center justify-between">
								<div class="text-start">
									<p class="text-xs text-gray-500">{{ __("Date") }}</p>
									<p class="text-sm font-semibold text-gray-900">
										{{ formatDate(originalInvoice.posting_date) }}
									</p>
								</div>
								<div class="text-end">
									<p class="text-xs text-gray-500 mb-1">{{ __("Total") }}</p>
									<p class="text-xl font-bold text-gray-900">
										{{ formatCurrency(originalInvoice.grand_total) }}
									</p>
								</div>
							</div>
						</div>
					</div>

					<!-- Desktop Layout -->
					<div class="hidden sm:flex items-start justify-between">
						<div class="flex-1">
							<div class="flex items-center gap-2">
								<FeatherIcon name="file-text" class="w-5 h-5 text-blue-600" />
								<h3 class="text-base font-bold text-gray-900">
									{{ originalInvoice.name }}
								</h3>
								<span
									:class="[
										'px-2 py-0.5 text-xs font-semibold rounded-full',
										getInvoiceStatusColor(originalInvoice),
									]"
								>
									{{ __(originalInvoice.status) }}
								</span>
							</div>
							<div class="mt-3 grid grid-cols-2 gap-6">
								<div class="text-start">
									<p class="text-xs text-gray-500 mb-1">{{ __("Customer") }}</p>
									<p class="text-sm font-semibold text-gray-900">
										{{ originalInvoice.customer_name }}
									</p>
								</div>
								<div class="text-start">
									<p class="text-xs text-gray-500 mb-1">{{ __("Date") }}</p>
									<p class="text-sm font-semibold text-gray-900">
										{{ formatDate(originalInvoice.posting_date) }}
									</p>
								</div>
							</div>
						</div>
						<div class="text-end ms-4">
							<p class="text-xs text-gray-500 mb-1">{{ __("Total Amount") }}</p>
							<p class="text-2xl font-bold text-gray-900">
								{{ formatCurrency(originalInvoice.grand_total) }}
							</p>
						</div>
					</div>
				</div>

				<!-- Return Items -->
				<div v-if="originalInvoice">
					<div
						class="flex flex-col sm:flex-row sm:items-center sm:justify-between mb-3 gap-2"
					>
						<label class="text-sm font-medium text-gray-700 text-start">
							{{ __("Select Items to Return") }}
						</label>
						<div class="flex gap-2 self-end sm:self-auto">
							<Button size="sm" variant="subtle" @click="selectAllFilteredItems">
								<span class="text-xs whitespace-nowrap">{{
									__("Select All")
								}}</span>
							</Button>
							<Button size="sm" variant="subtle" @click="deselectAllItems">
								<span class="text-xs whitespace-nowrap">{{
									__("Clear All")
								}}</span>
							</Button>
						</div>
					</div>

					<!-- Search bar for items (shown when more than 7 items) -->
					<div v-if="returnItems.length > 7" class="mb-3 relative">
						<input
							v-model="itemSearchFilter"
							type="text"
							:placeholder="__('Search items by name or code...')"
							class="w-full px-4 py-2.5 ps-10 border border-gray-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
						/>
						<FeatherIcon
							name="search"
							class="absolute start-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400"
						/>
					</div>

					<div class="flex flex-col gap-2 max-h-96 overflow-y-auto pe-2">
						<div
							v-for="(item, index) in filteredReturnItems"
							:key="index"
							@click="toggleItemSelection(item)"
							:class="[
								'bg-white border rounded-lg p-3 transition-all duration-200 cursor-pointer',
								item.selected
									? 'border-blue-400 shadow-md bg-blue-50/30'
									: 'border-gray-200 hover:border-gray-300 hover:shadow-sm',
							]"
						>
							<!-- Desktop Layout -->
							<div class="hidden sm:flex items-center gap-3">
								<!-- Checkbox -->
								<input
									type="checkbox"
									v-model="item.selected"
									@click.stop
									class="h-4 w-4 text-blue-600 rounded focus:ring-2 focus:ring-blue-500 cursor-pointer"
								/>

								<!-- Item Info -->
								<div class="flex-1 min-w-0 text-start">
									<h4 class="text-sm font-bold text-gray-900 truncate">
										{{ item.item_name }}
									</h4>
									<p class="text-xs text-gray-500 mt-0.5">
										{{ item.item_code }}
									</p>
									<p
										v-if="item.already_returned > 0"
										class="text-xs text-amber-600 mt-0.5"
									>
										{{
											__("⚠️ {0} already returned", [item.already_returned])
										}}
									</p>
								</div>

								<!-- Quantity Controls -->
								<div
									class="flex items-center gap-2 bg-gray-50 rounded-lg px-3 py-1.5 border border-gray-200"
									@click.stop
								>
									<span class="text-xs font-medium text-gray-600">{{
										__("Return Qty:")
									}}</span>
									<div class="flex items-center gap-1.5">
										<button
											type="button"
											@click.stop="decrementReturnQuantity(item)"
											:disabled="!item.selected || item.return_qty <= 1"
											class="flex-shrink-0 w-8 h-8 rounded-lg bg-gray-100 hover:bg-gray-200 active:bg-gray-300 text-gray-700 font-bold text-lg transition-colors flex items-center justify-center border border-gray-300 disabled:opacity-50 disabled:cursor-not-allowed"
										>
											−
										</button>
										<input
											v-model.number="item.return_qty"
											:max="item.quantity"
											:disabled="!item.selected"
											type="number"
											min="0.001"
											step="any"
											@change="normalizeItemQuantity(item)"
											@blur="normalizeItemQuantity(item)"
											class="w-12 px-1 py-1 border border-gray-300 rounded-lg text-sm text-center font-bold focus:ring-2 focus:ring-blue-500 focus:border-blue-500 [appearance:textfield] [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:appearance-none"
										/>
										<button
											type="button"
											@click.stop="incrementReturnQuantity(item)"
											:disabled="
												!item.selected || item.return_qty >= item.quantity
											"
											class="flex-shrink-0 w-8 h-8 rounded-lg bg-gray-100 hover:bg-gray-200 active:bg-gray-300 text-gray-700 font-bold text-lg transition-colors flex items-center justify-center border border-gray-300 disabled:opacity-50 disabled:cursor-not-allowed"
										>
											+
										</button>
									</div>
									<span class="text-xs font-semibold text-gray-700">{{
										__("of {0}", [item.quantity], "item qty")
									}}</span>
								</div>

								<!-- Rate & Amount -->
								<div class="text-center min-w-[100px]">
									<p class="text-sm font-bold text-gray-900">
										{{
											formatCurrency(
												(item.rate_with_tax || item.rate) * item.return_qty
											)
										}}
									</p>
									<p
										class="text-xs text-gray-500 mt-0.5 flex items-center gap-1 flex-wrap justify-center"
									>
										<span
											>@
											{{
												formatCurrency(item.price_list_rate || item.rate)
											}}/{{ item.uom }}</span
										>
										<span
											v-if="item.discount_per_unit > 0"
											class="inline-flex items-center px-1 py-0.5 rounded-full text-xs font-medium bg-green-100 text-green-700"
											>−{{ perUnitLabel(formatCurrency(item.discount_per_unit), item.uom) }}</span
										>
										<span
											v-if="
												item.tax_per_unit > 0 && item.tax_included_in_rate
											"
											class="inline-flex items-center px-1 py-0.5 rounded-full text-xs font-medium bg-orange-100 text-orange-700"
											>{{
												__("incl. {0} tax", [
													perUnitLabel(formatCurrency(item.tax_per_unit), item.uom),
												])
											}}</span
										>
										<span
											v-else-if="item.tax_per_unit > 0"
											class="inline-flex items-center px-1 py-0.5 rounded-full text-xs font-medium bg-orange-100 text-orange-700"
											>+{{ perUnitLabel(formatCurrency(item.tax_per_unit), item.uom) }}</span
										>
									</p>
								</div>
							</div>

							<!-- Mobile Layout -->
							<div class="sm:hidden flex flex-col gap-3">
								<!-- Item Header with Checkbox and Name -->
								<div class="flex items-start gap-3">
									<input
										type="checkbox"
										v-model="item.selected"
										@click.stop
										class="h-5 w-5 mt-1 text-blue-600 rounded-md focus:ring-2 focus:ring-blue-500 cursor-pointer flex-shrink-0"
									/>
									<div class="flex-1 min-w-0 text-start">
										<h4
											class="text-sm font-semibold text-gray-900 leading-tight"
										>
											{{ item.item_name }}
										</h4>
										<p class="text-xs text-gray-500 mt-1">
											{{ item.item_code }}
										</p>
										<p
											v-if="item.already_returned > 0"
											class="text-xs text-amber-600 mt-1"
										>
											{{
												__("⚠️ {0} already returned", [
													item.already_returned,
												])
											}}
										</p>
									</div>
								</div>

								<!-- Quantity Controls -->
								<div class="flex flex-col gap-2" @click.stop>
									<div class="flex items-center justify-between">
										<span
											class="text-xs font-medium text-gray-600 text-start"
											>{{ __("Return Qty:") }}</span
										>
										<span class="text-xs text-gray-500 text-end">{{
											__("of {0}", [item.quantity], "item qty")
										}}</span>
									</div>
									<div class="flex items-center gap-2">
										<button
											@click.stop="decrementReturnQuantity(item)"
											:disabled="!item.selected || item.return_qty <= 1"
											class="flex-1 h-10 rounded-lg bg-white border-2 border-gray-300 flex items-center justify-center text-gray-700 active:bg-gray-100 disabled:opacity-30 disabled:cursor-not-allowed font-bold text-xl"
										>
											−
										</button>
										<input
											v-model.number="item.return_qty"
											:max="item.quantity"
											:disabled="!item.selected"
											type="number"
											min="0.001"
											step="any"
											@change="normalizeItemQuantity(item)"
											@blur="normalizeItemQuantity(item)"
											class="w-16 h-10 px-2 border-2 border-gray-300 rounded-lg text-lg text-center font-bold focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
										/>
										<button
											@click.stop="incrementReturnQuantity(item)"
											:disabled="
												!item.selected || item.return_qty >= item.quantity
											"
											class="flex-1 h-10 rounded-lg bg-white border-2 border-gray-300 flex items-center justify-center text-gray-700 active:bg-gray-100 disabled:opacity-30 disabled:cursor-not-allowed font-bold text-xl"
										>
											+
										</button>
									</div>
								</div>

								<!-- Price -->
								<div
									class="flex items-center justify-between px-1 pt-2 border-t border-gray-100"
								>
									<span class="text-xs text-gray-600 text-start">{{
										__("Amount:")
									}}</span>
									<div class="text-end">
										<p class="text-base font-bold text-gray-900">
											{{
												formatCurrency(
													(item.rate_with_tax || item.rate) *
														item.return_qty
												)
											}}
										</p>
										<p
											class="text-xs text-gray-500 flex items-center gap-1 flex-wrap justify-end"
										>
											<span
												>@
												{{
													formatCurrency(
														item.price_list_rate || item.rate
													)
												}}/{{ item.uom }}</span
											>
											<span
												v-if="item.discount_per_unit > 0"
												class="inline-flex items-center px-1 py-0.5 rounded-full text-xs font-medium bg-green-100 text-green-700"
												>−{{
													perUnitLabel(formatCurrency(item.discount_per_unit), item.uom)
												}}</span
											>
											<span
												v-if="
													item.tax_per_unit > 0 &&
													item.tax_included_in_rate
												"
												class="inline-flex items-center px-1 py-0.5 rounded-full text-xs font-medium bg-orange-100 text-orange-700"
												>{{
													__("incl. {0} tax", [
														perUnitLabel(formatCurrency(item.tax_per_unit), item.uom),
													])
												}}</span
											>
											<span
												v-else-if="item.tax_per_unit > 0"
												class="inline-flex items-center px-1 py-0.5 rounded-full text-xs font-medium bg-orange-100 text-orange-700"
												>+{{ perUnitLabel(formatCurrency(item.tax_per_unit), item.uom) }}</span
											>
										</p>
									</div>
								</div>
							</div>
						</div>
					</div>
					<p v-if="returnItems.length === 0" class="text-center py-8 text-gray-500">
						{{ __("No items available for return") }}
					</p>
				</div>

				<!-- Payment Methods Selection -->
				<div v-if="selectedItems.length > 0">
					<!-- Credit Sale Return Notice -->
					<div
						v-if="isOriginalCreditSale"
						class="bg-amber-50 rounded-xl p-4 border border-amber-200 mb-4 text-start"
					>
						<h4 class="text-sm font-bold text-amber-900 mb-1">
							{{ __("Credit Sale Return") }}
						</h4>
						<p class="text-xs text-amber-800">
							{{
								__(
									"This invoice was paid on account (credit sale). The return will reverse the accounts receivable balance. No cash refund will be processed."
								)
							}}
						</p>
					</div>

					<!-- Add to Customer Credit Option (only for non-credit sales) -->
					<div
						v-if="!isOriginalCreditSale"
						class="bg-emerald-50 rounded-xl p-4 border border-emerald-200 mb-4"
					>
						<label class="flex items-start gap-3 cursor-pointer">
							<input
								type="checkbox"
								v-model="addToCustomerCredit"
								class="mt-0.5 w-5 h-5 rounded border-emerald-300 text-emerald-600 focus:ring-emerald-500 cursor-pointer"
							/>
							<div class="flex-1 text-start">
								<span class="text-sm font-bold text-emerald-900">{{
									__("Add to Customer Credit Balance")
								}}</span>
								<p class="text-xs text-emerald-700 mt-1">
									{{
										__(
											"Instead of cash refund, add the return amount to customer credit balance for future purchases."
										)
									}}
								</p>
							</div>
						</label>
					</div>

					<!-- Customer Credit Confirmation Notice -->
					<div
						v-if="addToCustomerCredit && !isOriginalCreditSale"
						class="bg-emerald-100 rounded-xl p-4 border border-emerald-300 mb-4 text-start"
					>
						<div class="flex items-center gap-2 mb-2">
							<FeatherIcon name="credit-card" class="w-5 h-5 text-emerald-600" />
							<h4 class="text-sm font-bold text-emerald-900">
								{{ __("Credit Balance") }}
							</h4>
						</div>
						<p class="text-xs text-emerald-800 mb-2">
							{{
								__(
									"The return amount will be added to the customer credit balance. No cash refund will be given."
								)
							}}
						</p>
						<div class="flex justify-between items-center text-sm">
							<span class="text-emerald-700">{{ __("Amount to Credit:") }}</span>
							<span class="font-bold text-emerald-900">{{
								formatCurrency(returnTotal)
							}}</span>
						</div>
					</div>

					<!-- Partially Paid Invoice Notice -->
					<div
						v-if="isPartiallyPaid && !isOriginalCreditSale && !addToCustomerCredit"
						class="bg-blue-50 rounded-xl p-4 border border-blue-200 mb-4 text-start"
					>
						<h4 class="text-sm font-bold text-blue-900 mb-1">
							{{ __("Partially Paid Invoice") }}
						</h4>
						<p class="text-xs text-blue-800 mb-2">
							{{
								__(
									"This invoice was partially paid. The refund will be split proportionally."
								)
							}}
						</p>
						<div class="flex flex-col gap-1 text-xs">
							<div class="flex justify-between items-center">
								<span class="text-blue-700">{{ __("Cash Refund:") }}</span>
								<span class="font-bold text-blue-900">{{
									formatCurrency(maxRefundableAmount)
								}}</span>
							</div>
							<div
								v-if="creditAdjustmentAmount > 0"
								class="flex justify-between items-center"
							>
								<span class="text-blue-700">{{ __("Credit Adjustment:") }}</span>
								<span class="font-bold text-blue-900">{{
									formatCurrency(creditAdjustmentAmount)
								}}</span>
							</div>
						</div>
					</div>

					<!-- Regular Payment Methods (only for non-credit sales and not adding to customer credit) -->
					<div v-if="!isOriginalCreditSale && !addToCustomerCredit">
						<div
							class="flex flex-col sm:flex-row sm:items-center sm:justify-between mb-3 gap-2"
						>
							<label class="text-sm font-medium text-gray-700 text-start">
								{{ __("Refund Payment Methods") }}
							</label>
							<Button
								size="sm"
								variant="subtle"
								@click="addPaymentRow"
								class="self-end sm:self-auto"
							>
								<span class="text-xs">{{ __("+ Add Payment") }}</span>
							</Button>
						</div>

						<div class="flex flex-col gap-3">
							<div
								v-for="(payment, index) in refundPayments"
								:key="index"
								class="bg-white border border-gray-200 rounded-xl p-3 shadow-sm"
							>
								<!-- Desktop: Single Row | Mobile: Two Rows -->
								<div class="flex flex-col sm:flex-row sm:items-center gap-3">
									<!-- Payment Method -->
									<div class="flex items-center gap-2 flex-1">
										<div
											class="flex-shrink-0 w-10 h-10 rounded-lg bg-gradient-to-br from-blue-50 to-indigo-100 flex items-center justify-center text-xl border border-blue-200"
										>
											{{
												payment.mode_of_payment
													? getPaymentIcon(payment.mode_of_payment)
													: "💰"
											}}
										</div>
										<select
											v-model="payment.mode_of_payment"
											:style="paymentSelectStyle"
											class="payment-select flex-1 py-2.5 border border-gray-300 rounded-lg text-sm font-medium focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 bg-white appearance-none cursor-pointer hover:border-gray-400 transition-colors ps-3 pe-10"
										>
											<option value="">{{ __("Select method...") }}</option>
											<option
												v-for="method in paymentMethods"
												:key="method.mode_of_payment"
												:value="method.mode_of_payment"
											>
												{{ method.mode_of_payment }}
											</option>
										</select>
									</div>
									<!-- Amount with Counter -->
									<div class="flex items-center gap-2 flex-1">
										<button
											@click="
												payment.amount = Math.max(
													0,
													(payment.amount || 0) - 1
												)
											"
											type="button"
											class="flex-shrink-0 w-10 h-10 sm:w-9 sm:h-9 rounded-lg bg-gray-100 hover:bg-gray-200 active:bg-gray-300 text-gray-700 font-bold text-xl transition-colors flex items-center justify-center border border-gray-300"
										>
											−
										</button>
										<input
											:value="payment.amount"
											@input="
												payment.amount =
													parseFloat($event.target.value) || 0
											"
											@focus="$event.target.select()"
											type="text"
											inputmode="decimal"
											:placeholder="__('Amount')"
											class="flex-1 min-w-0 px-3 py-2.5 text-base font-bold text-center border border-gray-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 hover:border-gray-400 transition-colors"
										/>
										<button
											@click="payment.amount = (payment.amount || 0) + 1"
											type="button"
											class="flex-shrink-0 w-10 h-10 sm:w-9 sm:h-9 rounded-lg bg-gray-100 hover:bg-gray-200 active:bg-gray-300 text-gray-700 font-bold text-xl transition-colors flex items-center justify-center border border-gray-300"
										>
											+
										</button>
									</div>
									<!-- Delete Button -->
									<button
										v-if="refundPayments.length > 1"
										@click="removePaymentRow(index)"
										class="hidden sm:flex flex-shrink-0 w-9 h-9 items-center justify-center text-red-500 hover:text-red-700 hover:bg-red-50 active:bg-red-100 rounded-lg transition-colors"
										:title="__('Remove')"
									>
										<FeatherIcon name="trash-2" class="w-4 h-4" />
									</button>
								</div>
								<!-- Mobile Delete Button -->
								<button
									v-if="refundPayments.length > 1"
									@click="removePaymentRow(index)"
									class="sm:hidden mt-2 w-full py-2 text-sm text-red-600 hover:bg-red-50 active:bg-red-100 rounded-lg transition-colors flex items-center justify-center gap-1"
								>
									<FeatherIcon name="trash-2" class="w-4 h-4" />
									{{ __("Remove") }}
								</button>
							</div>
						</div>

						<!-- Payment Summary -->
						<div class="mt-3 p-3 bg-gray-50 rounded-lg border border-gray-200">
							<div class="flex items-center justify-between text-sm">
								<span class="text-gray-600">{{
									isPartiallyPaid
										? __("Refundable Amount:")
										: __("Total Refund:")
								}}</span>
								<span class="font-bold text-gray-900">{{
									formatCurrency(
										maxRefundableAmount
									)
								}}</span>
							</div>
							<div class="flex items-center justify-between text-sm mt-1">
								<span class="text-gray-600">{{ __("Payment Total:") }}</span>
								<span
									:class="[
										'font-bold',
										Math.abs(
											totalPaymentAmount -
												maxRefundableAmount
										) < 0.01
											? 'text-green-600'
											: 'text-red-600',
									]"
								>
									{{ formatCurrency(totalPaymentAmount) }}
								</span>
							</div>
							<p
								v-if="
									Math.abs(
										totalPaymentAmount -
											maxRefundableAmount
									) >= 0.01
								"
								class="mt-2 text-xs text-amber-600 text-start"
							>
								{{
									isPartiallyPaid
										? __("⚠️ Payment total must equal refundable amount")
										: __("⚠️ Payment total must equal refund amount")
								}}
							</p>
						</div>
					</div>
				</div>

				<!-- Return Summary -->
				<div
					v-if="selectedItems.length > 0"
					class="bg-gradient-to-br from-red-50 to-orange-50 rounded-xl p-4 sm:p-5 border border-red-200 shadow-sm"
				>
					<div class="flex items-center gap-2 mb-3">
						<FeatherIcon
							name="corner-down-left"
							class="w-5 h-5 text-red-600 flex-shrink-0"
						/>
						<h3 class="text-sm font-bold text-gray-900">{{ __("Return Summary") }}</h3>
					</div>
					<div class="flex flex-col gap-2">
						<div class="flex justify-between items-center">
							<span class="text-sm text-gray-600">{{ __("Items to Return:") }}</span>
							<span
								class="px-2 py-1 bg-white rounded-lg text-sm font-bold text-gray-900 border border-red-200"
								>{{ selectedItems.length }}</span
							>
						</div>
						<!-- Breakdown for partially paid invoices -->
						<template v-if="showPartialBreakdown">
							<div
								class="flex justify-between items-center text-sm pt-2 border-t border-red-200"
							>
								<span class="text-gray-600">{{ __("Return Value:") }}</span>
								<span class="font-medium text-gray-700">{{
									formatCurrency(returnTotal)
								}}</span>
							</div>
							<div class="flex justify-between items-center text-sm">
								<span class="text-gray-600">{{ __("Credit Adjustment:") }}</span>
								<span class="font-medium text-gray-700"
									>-{{ formatCurrency(creditAdjustmentAmount) }}</span
								>
							</div>
						</template>
						<!-- Final refund amount -->
						<div
							class="flex justify-between items-center pt-2 border-t border-red-200"
						>
							<span class="text-sm sm:text-base font-semibold text-gray-700">{{
								__(summaryRefundLabel)
							}}</span>
							<span class="text-xl sm:text-2xl font-bold text-red-600">{{
								formatCurrency(summaryRefundAmount)
							}}</span>
						</div>
					</div>
				</div>

				<!-- Return Reason -->
				<div v-if="selectedItems.length > 0">
					<label class="block text-sm font-medium text-gray-700 mb-2 text-start">
						{{ __("Return Reason") }}
						<span class="text-gray-400">({{ __("optional") }})</span>
					</label>
					<textarea
						v-model="returnReason"
						rows="3"
						:placeholder="
							__(
								'Enter reason for return (e.g., defective product, wrong item, customer request)...'
							)
						"
						class="w-full px-4 py-3 border border-gray-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 resize-none"
					></textarea>
				</div>
			</div>
		</template>
		<template #actions>
			<div class="flex flex-col w-full gap-2">
				<p v-if="submitError" class="text-xs text-red-600">{{ submitError }}</p>
				<div
					class="flex flex-col sm:flex-row sm:items-center sm:justify-between w-full gap-2 sm:gap-3"
				>
					<p
						v-if="selectedItems.length > 0"
						class="text-xs text-gray-500 flex-shrink-0 order-2 sm:order-1"
					>
						{{ __("{0} item(s) selected", [selectedItems.length]) }}
					</p>
					<div
						class="flex gap-2 w-full sm:w-auto sm:ms-auto flex-shrink-0 order-1 sm:order-2"
					>
						<Button
							variant="subtle"
							@click="closeReturnModal"
							class="flex-1 sm:flex-initial"
						>
							<span class="text-sm">{{ __("Cancel") }}</span>
						</Button>
						<Button
							variant="solid"
							theme="red"
							@click="handleCreateReturn"
							:disabled="!canCreateReturn || isSubmitting"
							:loading="isSubmitting"
							class="flex-1 sm:flex-initial"
						>
							<span class="text-sm whitespace-nowrap">{{
								__("Create Return")
							}}</span>
						</Button>
					</div>
				</div>
			</div>
		</template>
	</Dialog>

	<!-- Error Dialog -->
	<Dialog v-model="errorDialog.visible" :options="{ title: errorDialog.title, size: 'sm' }">
		<template #body-content>
			<div
				class="flex items-start gap-3 rounded-lg border border-red-200 bg-red-50 px-4 py-3"
			>
				<FeatherIcon name="alert-triangle" class="h-5 w-5 flex-shrink-0 text-red-600" />
				<div>
					<p class="text-sm font-semibold text-red-700">{{ errorDialog.title }}</p>
					<p class="mt-1 text-sm text-red-600 whitespace-pre-line">
						{{ errorDialog.message }}
					</p>
				</div>
			</div>
		</template>
		<template #actions>
			<div class="flex justify-end w-full">
				<Button variant="solid" theme="red" @click="closeErrorDialog">{{
					__("OK")
				}}</Button>
			</div>
		</template>
	</Dialog>

	<!-- Return Period Expired Dialog -->
	<Dialog
		v-model="returnExpiredDialog.visible"
		:options="{ title: __('Return Period Expired'), size: 'md' }"
	>
		<template #body-content>
			<div class="flex flex-col items-center text-center py-4">
				<!-- Clock/Calendar Icon -->
				<div
					class="w-16 h-16 rounded-full bg-orange-100 flex items-center justify-center mb-4"
				>
					<FeatherIcon name="clock" class="w-8 h-8 text-orange-600" />
				</div>

				<!-- Invoice Number -->
				<h3 class="text-lg font-bold text-gray-900 mb-2">
					{{ returnExpiredDialog.invoiceName }}
				</h3>

				<!-- Main Message -->
				<p class="text-gray-600 mb-4">
					{{
						__(
							"This invoice cannot be returned because the return period has expired."
						)
					}}
				</p>

				<!-- Details Box -->
				<div class="w-full bg-gray-50 rounded-lg p-4 space-y-2">
					<div class="flex justify-between text-sm">
						<span class="text-start text-gray-500">{{ __("Invoice Date") }}</span>
						<span class="text-end font-medium text-gray-900">{{
							returnExpiredDialog.invoiceDate
						}}</span>
					</div>
					<div class="flex justify-between text-sm">
						<span class="text-start text-gray-500">{{
							__("Days Since Purchase")
						}}</span>
						<span class="text-end font-medium text-red-600"
							>{{ returnExpiredDialog.daysSince }} {{ __("days") }}</span
						>
					</div>
					<div class="flex justify-between text-sm">
						<span class="text-start text-gray-500">{{
							__("Return Allowed Within")
						}}</span>
						<span class="text-end font-medium text-gray-900"
							>{{ returnExpiredDialog.allowedDays }} {{ __("days") }}</span
						>
					</div>
				</div>

				<!-- Help Text -->
				<p class="text-xs text-gray-500 mt-4">
					{{ __("Please contact your manager if you need to process this return.") }}
				</p>
			</div>
		</template>
	</Dialog>
</template>

<script setup>
import { perUnitLabel, returnListAmount } from "@/utils/returnDisplay";
import { useAuthorization } from "@/composables/useAuthorization";
import { isAuthorizationError } from "@/utils/authorizationError";
import { useOfflineStatus } from "@/composables/useOfflineStatus";
import { useToast } from "@/composables/useToast";
import { getPaymentIcon } from "@/utils/payment";
import {
	DEFAULT_CURRENCY,
	DEFAULT_LOCALE,
	formatCurrency as formatCurrencyUtil,
	roundCurrency,
} from "@/utils/currency";
import { getInvoiceStatusColor } from "@/utils/invoice";
import {
	capRefund,
	emptiesOriginal,
	returnRefundAmount,
	refundWeight,
	splitRefund,
} from "@/utils/returnRefund";
import { Button, Dialog, FeatherIcon, createResource } from "frappe-ui";
import { createSubmitRequestTracker, existingSaleMismatch } from "@/utils/submitRequestId";
import { computed, onMounted, onUnmounted, reactive, ref, watch } from "vue";

const { showSuccess, showError, showWarning } = useToast();
const { isOffline } = useOfflineStatus();
const { requireAuthorization } = useAuthorization();
const authorizationToken = ref(null);
const awaitingAuthorization = ref(false);
// One key per return in progress: pressing "Create return" again (a double press, or a retry after
// no answer) is answered with the return already made, never a second one.
const returnRequests = createSubmitRequestTracker();

// ============================================
// Constants (hoisted for performance)
// ============================================
const INVOICE_PATTERN = /^(ACC-SINV|SINV|SI|INV|ACC)/i;
const INVOICE_FORMAT_PATTERN = /^\d{4,}$/;
const DATE_FORMAT_OPTIONS = { year: "numeric", month: "short", day: "numeric" };
const MAX_SUGGESTIONS = 8;
const SEARCH_DEBOUNCE_MS = 300;
const MIN_SEARCH_LENGTH = 2;
const MIN_SERVER_SEARCH_LENGTH = 4;

const props = defineProps({
	modelValue: Boolean,
	posProfile: String,
	posOpeningShift: String,
	currency: { type: String, default: DEFAULT_CURRENCY },
	preselectedInvoice: { type: Object, default: null },
});

const emit = defineEmits(["update:modelValue", "return-created"]);

// Computed getter/setter for v-model pattern (per codebase standard)
const showDialog = computed({
	get: () => props.modelValue,
	set: (val) => emit("update:modelValue", val),
});

// State
const originalInvoice = ref(null);
// Stores the return document created by ERPNext's make_sales_return().
// Contains sales_team, taxes, and other child tables copied from the original invoice.
const preparedReturnDoc = ref(null);
const returnItems = ref([]);
const returnReason = ref("");
const paymentMethods = ref([]);
const refundPayments = ref([]);
const invoiceList = ref([]);
const invoiceListFilter = ref("");
const itemSearchFilter = ref("");
const submitError = ref("");
const isSubmitting = ref(false);
// When true, return amount is added to customer credit balance instead of cash refund
const addToCustomerCredit = ref(false);

// Autocomplete state
const invoiceSearchInput = ref(null);
const showSuggestions = ref(false);
const selectedSuggestionIndex = ref(-1);

// Invoice payment tracking
const isOriginalCreditSale = ref(false);
const isPartiallyPaid = ref(false);
const originalPaidAmount = ref(0);
const originalOutstandingAmount = ref(0);

// UI state
const errorDialog = reactive({
	visible: false,
	title: __("Validation Error"),
	message: "",
});
const returnModal = reactive({ visible: false });
const returnExpiredDialog = reactive({
	visible: false,
	invoiceName: "",
	invoiceDate: "",
	daysSince: 0,
	allowedDays: 0,
});

// Resource for loading recent invoices (only those with items available for return)
const loadInvoicesResource = createResource({
	url: "pos_next.api.invoices.get_returnable_invoices",
	makeParams() {
		return {
			limit: 50,
			pos_profile: props.posProfile,
		};
	},
	auto: false,
	onSuccess(data) {
		if (data) {
			invoiceList.value = data;
		}
	},
	onError(error) {
		console.error("Error loading invoices:", error);
		showError(__("Failed to load recent invoices"));
	},
});

// Resource for searching a specific invoice by number (searches entire database)
const searchInvoiceByNumberResource = createResource({
	url: "pos_next.api.invoices.search_invoice_by_number",
	auto: false,
	onSuccess(data) {
		if (data && data.length > 0) {
			// Merge search results with existing invoice list, avoiding duplicates
			const existingNames = new Set(invoiceList.value.map((inv) => inv.name));
			const newInvoices = data.filter((inv) => !existingNames.has(inv.name));
			if (newInvoices.length > 0) {
				// Add to the beginning of the list so they appear first
				invoiceList.value = [...newInvoices, ...invoiceList.value];
			}
		}
	},
	onError(error) {
		console.error("Error searching invoice:", error);
	},
});

// Resource for loading payment methods from POS Profile
const loadPaymentMethodsResource = createResource({
	url: "frappe.client.get",
	makeParams() {
		return {
			doctype: "POS Profile",
			name: props.posProfile,
			fields: JSON.stringify(["name", "payments"]),
		};
	},
	auto: false,
	onSuccess(data) {
		if (data && data.payments) {
			paymentMethods.value = data.payments;
			// Re-initialize refund payments now that we know the current
			// profile's modes. initializePaymentsFromInvoice() may have
			// already run (from fetchInvoiceResource.onSuccess) before
			// paymentMethods were loaded — in that case it skipped the
			// foreign mode remap. Now that modes are available, re-run
			// to validate and remap any foreign modes from cross-branch
			// returns. See initializePaymentsFromInvoice() JSDoc for details.
			if (originalInvoice.value) {
				if (refundPayments.value.length > 0) {
					const defaultMode = paymentMethods.value[0]?.mode_of_payment || "";
					const currentModes = new Set(
						paymentMethods.value.map((m) => m.mode_of_payment)
					);
					refundPayments.value.forEach((payment) => {
						if (!currentModes.has(payment.mode_of_payment)) {
							payment.mode_of_payment = defaultMode;
						}
					});
				} else {
					initializePaymentsFromInvoice();
				}
			}
		}
	},
	onError(error) {
		console.error("Error loading payment methods:", error);
	},
});

// Resource for fetching a prepared return invoice.
// Uses ERPNext's make_sales_return() which creates a properly structured return document
// with all child tables (sales_team, taxes, etc.) copied from the original invoice.
// This ensures sales commissions are correctly reversed when processing returns.
const fetchInvoiceResource = createResource({
	url: "pos_next.api.invoices.prepare_return_invoice",
	auto: false,
	onSuccess(data) {
		if (data) {
			// Store the complete return document from make_sales_return.
			// This includes sales_team entries needed for commission reversal.
			preparedReturnDoc.value = data;

			// The API returns original invoice data in _original_invoice for reference
			const origInvoice = data._original_invoice || {};

			// Filter items that still have quantity available for return.
			// The API calculates remaining_qty by subtracting previously returned quantities.
			const availableItems = data.items.filter((item) => item.remaining_qty > 0);

			if (availableItems.length === 0) {
				showWarning(__("All items from this invoice have already been returned"));
				originalInvoice.value = null;
				preparedReturnDoc.value = null;
				returnItems.value = [];
				return;
			}

			// Store original invoice data for display in the UI
			originalInvoice.value = {
				name: data.return_against,
				customer: data.customer,
				customer_name: origInvoice.customer_name || data.customer_name,
				// The status pill (D-R4-09 d)
				status: origInvoice.status || "",
				company: data.company,
				posting_date: origInvoice.posting_date,
				grand_total: origInvoice.grand_total,
				paid_amount: origInvoice.paid_amount,
				change_amount: origInvoice.change_amount,
				outstanding_amount: origInvoice.outstanding_amount,
				payments: origInvoice.payments || [],
				// The return rounds as the original did (D-R2-16)
				disable_rounded_total: origInvoice.disable_rounded_total,
				smallest_currency_fraction_value: origInvoice.smallest_currency_fraction_value,
				// Cash still refundable on it after earlier returns (Ruling 147)
				refundable_cash: origInvoice.refundable_cash,
				docstatus: 1, // Already validated by backend
				is_return: 0,
			};

			// Map items for UI display and selection.
			// - sales_invoice_item: links to original item row for accurate return tracking
			// - remaining_qty: maximum quantity user can return for this item
			returnItems.value = availableItems.map((item) => ({
				...item,
				name: item.sales_invoice_item,
				quantity: item.remaining_qty,
				selected: false,
				return_qty: item.remaining_qty,
				original_qty: item.original_qty,
			}));
			returnItems.value.forEach(normalizeItemQuantity);

			// Calculate payment totals from original invoice for refund handling
			const totalPaidFromPayments =
				origInvoice.payments?.reduce((sum, p) => sum + Math.abs(p.amount || 0), 0) || 0;
			originalPaidAmount.value = origInvoice.paid_amount || totalPaidFromPayments || 0;
			originalOutstandingAmount.value = origInvoice.outstanding_amount || 0;

			// Detect credit sale (Pay on Account): no payments recorded OR full amount outstanding.
			// Credit sales don't require cash refund - they reverse the accounts receivable.
			const hasNoPayments = !origInvoice.payments || origInvoice.payments.length === 0;
			const isFullyUnpaid =
				Math.abs(origInvoice.outstanding_amount - origInvoice.grand_total) < 0.01;
			isOriginalCreditSale.value =
				hasNoPayments || (totalPaidFromPayments < 0.01 && isFullyUnpaid);

			// Detect partial payment: some amount paid but still has outstanding balance.
			// Partial payments require proportional refund calculation.
			isPartiallyPaid.value =
				originalPaidAmount.value > 0 && originalOutstandingAmount.value > 0;

			// Load payment methods if not already loaded
			if (paymentMethods.value.length === 0 && props.posProfile) {
				loadPaymentMethodsResource.reload();
			}

			// Set up refund payment rows based on original invoice payments
			initializePaymentsFromInvoice();
		}
	},
	onError(error) {
		console.error("Error fetching invoice:", error);
		// Close the return modal since we can't proceed
		returnModal.visible = false;
		// Extract and show the actual error message (e.g., return period expired)
		const errorMsg = extractErrorMessage(error, __("Failed to load invoice details"));
		showError(errorMsg);
	},
});

// Resource for submitting the return invoice to the server
const createReturnResource = createResource({
	url: "pos_next.api.invoices.submit_invoice",
	makeParams() {
		// Use the prepared return document as the base.
		// This document was created by ERPNext's make_sales_return() and contains
		// the sales_team entries from the original invoice.
		const baseDoc = preparedReturnDoc.value || {};

		const invoiceData = {
			doctype: "Sales Invoice",
			pos_profile: props.posProfile,
			posa_pos_opening_shift: props.posOpeningShift,
			customer: baseDoc.customer || originalInvoice.value?.customer,
			company: baseDoc.company || originalInvoice.value?.company,
			is_return: 1,
			return_against: baseDoc.return_against || originalInvoice.value?.name,
			// Setting to 0 ensures GL entries point to original invoice,
			// which reduces its outstanding amount and updates its status
			update_outstanding_for_self: 0,
			is_pos: 1,
			update_stock: 1,
			// Include sales_team from the prepared document.
			// This ensures sales commission is reversed for the returned items.
			sales_team:
				baseDoc.sales_team?.map((member) => ({
					sales_person: member.sales_person,
					allocated_percentage: member.allocated_percentage || 0,
				})) || [],
			// Build items array from user's selection with negative quantities for return
			items: selectedItems.value.map((item) => ({
				item_code: item.item_code,
				item_name: item.item_name,
				qty: -Math.abs(item.return_qty),
				rate: item.rate,
				warehouse: item.warehouse,
				uom: item.uom,
				conversion_factor: item.conversion_factor || 1,
				// Link to original invoice item row for accurate return tracking in ERPNext
				sales_invoice_item: item.name,
				// Preserve item-level sales person for commission reversal
				sales_person: item.sales_person || null,
			})),
			// Flag to indicate return amount should be added to customer credit balance
			add_to_customer_balance: addToCustomerCredit.value,
			// A refund is sent as the positive amount handed back; the invoice controller stores it with the return's sign
			// If addToCustomerCredit is true, send empty payments array so outstanding stays negative
			// This negative outstanding becomes customer credit balance
			payments: addToCustomerCredit.value
				? []
				: refundPayments.value.map((payment) => ({
						mode_of_payment: payment.mode_of_payment,
						amount: Math.abs(payment.amount),
				  })),
			remarks: returnReason.value || __("Return against {0}", [originalInvoice.value?.name]),
			authorization_token: authorizationToken.value,
		};

		// The key identifies the return itself. The authorization grant is new on every attempt and
		// is not part of it.
		const { authorization_token: _grant, ...returnPayload } = invoiceData;
		const requestId = returnRequests.idFor(returnPayload);

		// Return in the correct format: invoice as JSON string
		return {
			invoice: JSON.stringify(invoiceData),
			data: JSON.stringify({ client_request_id: requestId }),
		};
	},
	auto: false,
	transform(data) {
		// Check if the response contains an error even on "success"
		if (data && data.exc) {
			throw data;
		}
		return data;
	},
	onSuccess(data) {
		isSubmitting.value = false;
		// An edited return that meets the earlier one made under the same key: do not report this
		// one as done when the other is a different return.
		if (existingSaleMismatch(data, returnTotal.value, returnRequests.edited())) {
			const message = __(
				"Return {0} was already created from an earlier attempt, with a different total. Check Invoice History before creating another return.",
				[data.name]
			);
			submitError.value = message;
			openErrorDialog(message);
			return;
		}
		submitError.value = "";
		returnRequests.reset();
		emit("return-created", data);

		// Reload the invoice list to remove fully returned invoices
		loadInvoicesResource.reload();

		// Close return modal and go back to invoice list
		closeReturnModal();
		showSuccess(__("Return invoice {0} created successfully", [data.name]));
	},
	onError(error) {
		isSubmitting.value = false;
		const errorMsg = extractErrorMessage(error);
		submitError.value = errorMsg;
		console.error("Error creating return - full error object:", error);
		openErrorDialog(errorMsg);
	},
});

// Lifecycle hooks
onMounted(() => {
	if (props.posProfile) {
		loadPaymentMethodsResource.reload();
	}
	document.addEventListener("keydown", handleKeyboardShortcuts);
});

onUnmounted(() => {
	document.removeEventListener("keydown", handleKeyboardShortcuts);
	// Clean up any pending debounced search
	if (serverSearchTimeout) {
		clearTimeout(serverSearchTimeout);
		serverSearchTimeout = null;
	}
});

// Watchers
watch(
	() => props.modelValue,
	(val) => {
		if (val) {
			// If a preselected invoice is provided, skip showing the invoice list dialog
			// and go directly to the Process Return modal
			if (props.preselectedInvoice?.name) {
				// Don't show the main dialog with invoice list - go directly to return modal
				showDialog.value = false;
				checkValidityAndOpenModal(props.preselectedInvoice.name, true);
			} else {
				// Normal flow - show the invoice selection dialog
				loadInvoicesResource.reload();
			}
		} else {
			resetForm();
		}
	}
);

// Watch for preselectedInvoice changes to handle subsequent return requests
// This handles the case when the dialog is opened again with a different invoice
watch(
	() => props.preselectedInvoice,
	(newInvoice, oldInvoice) => {
		// Only trigger if modelValue is true and we have a new invoice
		if (props.modelValue && newInvoice?.name && newInvoice.name !== oldInvoice?.name) {
			showDialog.value = false;
			checkValidityAndOpenModal(newInvoice.name, true);
		}
	}
);

// Clear search input when expired dialog closes
watch(
	() => returnExpiredDialog.visible,
	(val) => {
		if (!val) {
			invoiceListFilter.value = "";
		}
	}
);

// Computed properties
const selectedItems = computed(() =>
	returnItems.value.filter((item) => item.selected && item.return_qty > 0)
);

const filteredReturnItems = computed(() => {
	if (!itemSearchFilter.value) return returnItems.value;
	const searchTerm = itemSearchFilter.value.toLowerCase();
	return returnItems.value.filter(
		(item) =>
			item.item_name?.toLowerCase().includes(searchTerm) ||
			item.item_code?.toLowerCase().includes(searchTerm)
	);
});

const hasOpenShift = computed(() => Boolean(props.posOpeningShift));

// Use rate_with_tax (includes tax) for accurate refund calculation, rounded as
// the server rounds the return (D-R2-16): what the customer gets back
const returnTotal = computed(() =>
	returnRefundAmount(
		selectedItems.value.reduce(
			(sum, item) =>
				sum + roundCurrency(item.return_qty * (item.rate_with_tax || item.rate)),
			0
		),
		originalInvoice.value
	)
);

const totalPaymentAmount = computed(() =>
	roundCurrency(
		refundPayments.value.reduce((sum, payment) => sum + (Number(payment.amount) || 0), 0)
	)
);

// The refund due: never more than is still refundable on the original (Ruling 147)
const maxRefundableAmount = computed(() => {
	if (!originalInvoice.value) return 0;
	const refundable = originalInvoice.value.refundable_cash;
	// Everything left of a fully paid original: the paid remainder (Ruling 151)
	if (!isPartiallyPaid.value && !isOriginalCreditSale.value)
		return capRefund(returnTotal.value, refundable, emptiesOriginal(returnItems.value));

	const grandTotal = Math.abs(originalInvoice.value.grand_total) || 1;
	const returnRatio = returnTotal.value / grandTotal;
	return capRefund(
		roundCurrency(Math.min(returnTotal.value, originalPaidAmount.value * returnRatio)),
		refundable
	);
});

// Amount that goes toward credit balance (for partially paid invoices)
const creditAdjustmentAmount = computed(() =>
	isPartiallyPaid.value
		? roundCurrency(Math.max(0, returnTotal.value - maxRefundableAmount.value))
		: 0
);

// Summary display helpers for the Return Summary section
const showPartialBreakdown = computed(() => isPartiallyPaid.value && !isOriginalCreditSale.value);
const summaryRefundLabel = computed(() =>
	showPartialBreakdown.value ? "Cash Refund:" : "Refund Amount:"
);
const summaryRefundAmount = computed(() =>
	maxRefundableAmount.value
);

// Cache RTL direction check (only needs to run once per session)
const isRTL = document.documentElement.dir === "rtl";
const paymentSelectStyle = {
	backgroundPosition: isRTL ? "left 12px center" : "right 12px center",
};

const canCreateReturn = computed(() => {
	const hasSelectedItems = selectedItems.value.length > 0;
	if (!hasSelectedItems || !hasOpenShift.value) return false;
	// Credit sale returns and "add to customer credit" returns don't need payment validation
	if (isOriginalCreditSale.value || addToCustomerCredit.value) return true;

	const payments = refundPayments.value;
	if (isPartiallyPaid.value) {
		if (!payments.length) return true;
		const hasValidPayments = payments.every(
			(payment) => payment.mode_of_payment && payment.amount >= 0
		);
		return (
			hasValidPayments &&
			Math.abs(totalPaymentAmount.value - maxRefundableAmount.value) < 0.01
		);
	}

	if (!payments.length) return false;
	const hasValidPayments = payments.every(
		(payment) => payment.mode_of_payment && payment.amount > 0
	);
	return (
		hasValidPayments && Math.abs(totalPaymentAmount.value - maxRefundableAmount.value) < 0.01
	);
});

// Shared filter function to avoid duplicate code
const filterInvoicesByTerm = (invoices, searchTerm) => {
	if (!searchTerm) return invoices;
	const term = searchTerm.toLowerCase();
	return invoices.filter(
		(invoice) =>
			invoice.name.toLowerCase().includes(term) ||
			invoice.customer_name?.toLowerCase().includes(term) ||
			invoice.contact_mobile?.toLowerCase().includes(term)
	);
};

// Memoized search term to avoid recalculating in multiple computeds
const normalizedSearchTerm = computed(() => invoiceListFilter.value?.trim() || "");

const filteredInvoiceList = computed(() => {
	return filterInvoicesByTerm(invoiceList.value, normalizedSearchTerm.value);
});

// Autocomplete suggestions - reuses filtered list, just limits results
const searchSuggestions = computed(() => {
	if (normalizedSearchTerm.value.length < MIN_SEARCH_LENGTH) return [];
	return filteredInvoiceList.value.slice(0, MAX_SUGGESTIONS);
});

// Debounce timer for server search (will be cleaned up on unmount)
let serverSearchTimeout = null;

// Helper to check if search term looks like an invoice number
const looksLikeInvoiceNumber = (term) =>
	INVOICE_PATTERN.test(term) || INVOICE_FORMAT_PATTERN.test(term) || term.includes("-");

// Watch for search input changes and auto-search server when no local matches
watch(normalizedSearchTerm, (searchTerm) => {
	// Clear any pending search
	if (serverSearchTimeout) {
		clearTimeout(serverSearchTimeout);
		serverSearchTimeout = null;
	}

	// Early exit conditions
	if (!searchTerm || searchTerm.length < MIN_SERVER_SEARCH_LENGTH) return;
	if (!looksLikeInvoiceNumber(searchTerm)) return;

	// Check if we already have this in local results (reuse filtered list)
	if (filteredInvoiceList.value.length > 0) return;

	// Debounce server search
	serverSearchTimeout = setTimeout(() => {
		searchInvoiceByNumberResource.submit({
			search_term: searchTerm,
			pos_profile: props.posProfile,
		});
	}, SEARCH_DEBOUNCE_MS);
});

// Auto-populate payment amounts when return total changes: a single row takes it
// all, rows from the original invoice share it as the customer paid
watch(returnTotal, (newTotal) => {
	if (
		!returnModal.visible ||
		!showDialog.value ||
		isOriginalCreditSale.value ||
		addToCustomerCredit.value
	)
		return;
	if (!refundPayments.value.length) return;
	const rows = refundPayments.value;
	if (newTotal <= 0) {
		rows.forEach((row) => {
			row.amount = 0;
		});
		return;
	}
	if (rows.length > 1 && !rows.some((row) => row.weight > 0)) return;

	const refund = maxRefundableAmount.value;
	splitRefund(
		refund,
		rows.map((row) => row.weight || 0)
	).forEach((amount, index) => {
		rows[index].amount = amount;
	});
});

// Methods
function extractErrorMessage(error, fallbackMessage = __("Failed to create return invoice")) {
	if (!error) return fallbackMessage;
	if (error.messages?.length) return error.messages.join(", ");

	if (error._server_messages) {
		try {
			const serverMessages = JSON.parse(error._server_messages);
			const firstMessage = serverMessages[0] && JSON.parse(serverMessages[0]);
			if (firstMessage?.message) return firstMessage.message;
		} catch (parseError) {
			// Ignore JSON parse errors, continue to other extraction methods
		}
	}

	if (typeof error.exc === "string") {
		const validationMatch = error.exc.match(/ValidationError: (.+?)\\n/);
		if (validationMatch) return validationMatch[1];
	}

	if (error.httpStatusText && error.httpStatusText !== "Expectation Failed")
		return error.httpStatusText;
	if (error.message && error.message !== "ValidationError") return error.message;
	return fallbackMessage;
}

function openErrorDialog(message, title = __("Validation Error")) {
	Object.assign(errorDialog, { visible: true, title, message });
}

function closeErrorDialog() {
	errorDialog.visible = false;
}

function normalizeItemQuantity(item) {
	const maxQuantity = Number(item.quantity) || 0;
	const currentQuantity = Number(item.return_qty);
	if (!Number.isFinite(currentQuantity) || currentQuantity <= 0) {
		item.return_qty = maxQuantity > 0 ? Math.min(1, maxQuantity) : 1;
		return;
	}
	const clamped = maxQuantity > 0 ? Math.min(currentQuantity, maxQuantity) : currentQuantity;
	item.return_qty = Math.round(clamped * 1e6) / 1e6;
}

function validateSelectedItems() {
	const invalidItems = selectedItems.value.filter((item) => item.return_qty > item.quantity);
	if (!invalidItems.length) return true;

	invalidItems.forEach(normalizeItemQuantity);
	const errorDetails = invalidItems
		.map((item) => __("{0}: maximum {1}", [item.item_name || item.item_code, item.quantity]))
		.join("\n");
	const errorMessage = __("Adjust return quantities before submitting.\n\n{0}", [errorDetails]);
	submitError.value = errorMessage;
	openErrorDialog(errorMessage);
	return false;
}

function addPaymentRow() {
	refundPayments.value.push({ mode_of_payment: "", amount: 0 });
}

function removePaymentRow(paymentIndex) {
	refundPayments.value.splice(paymentIndex, 1);
}

/**
 * Cross-branch return — frontend safety net (Layer 2).
 *
 * Pre-fills refund payment rows from the original invoice's payments.
 * The backend (prepare_return_invoice) already remaps foreign payment modes
 * by type (Cash→Cash, Bank→Bank) via _remap_foreign_payment_modes. This
 * function provides a second line of defense: if a mode in the original
 * invoice doesn't exist in the current POS profile's paymentMethods, it
 * falls back to the profile's default (first) mode.
 *
 * Timing:
 *   - Called from fetchInvoiceResource.onSuccess (may run before
 *     paymentMethods are loaded from the async profile fetch).
 *   - If paymentMethods is empty, we skip the remap and trust the
 *     backend's remapped values. loadPaymentMethodsResource.onSuccess
 *     will re-call this function once methods are available.
 *
 * The payment mode dropdown (<select>) only shows modes from the current
 * profile's paymentMethods. A foreign mode would appear as an unselectable
 * value, so this remap also ensures the dropdown works correctly.
 */
function initializePaymentsFromInvoice() {
	if (isOriginalCreditSale.value) {
		refundPayments.value = [];
		return;
	}

	const defaultMode = paymentMethods.value[0]?.mode_of_payment || "";

	const invoicePayments = (originalInvoice.value?.payments || []).filter(
		(payment) => Math.abs(Number(payment.amount) || 0) > 0
	);
	const targetRefundAmount = isPartiallyPaid.value
		? roundCurrency(maxRefundableAmount.value)
		: roundCurrency(returnTotal.value);

	if (invoicePayments.length) {
		// Only remap when paymentMethods are loaded. When null (not yet loaded),
		// the backend has already remapped via _remap_foreign_payment_modes,
		// so the modes are safe to use as-is.
		const currentModes = paymentMethods.value.length
			? new Set(paymentMethods.value.map((m) => m.mode_of_payment))
			: null;

		refundPayments.value = invoicePayments.map((payment) => ({
			mode_of_payment:
				currentModes && !currentModes.has(payment.mode_of_payment)
					? defaultMode
					: payment.mode_of_payment,
			amount:
				invoicePayments.length === 1
					? targetRefundAmount
					: isPartiallyPaid.value
						? 0
						: roundCurrency(Math.abs(payment.amount)),
			// What this mode still has to refund: its share of the refund (D-R3-03)
			weight: refundWeight(payment),
		}));
	} else {
		refundPayments.value = [
			{
				mode_of_payment: defaultMode,
				amount: targetRefundAmount,
			},
		];
	}
}

// Resource for checking invoice return validity (defined early for use in helpers)
const checkInvoiceValidityResource = createResource({
	url: "pos_next.api.invoices.check_invoice_return_validity",
	auto: false,
});

/**
 * Shared validity handler - processes validity response and shows appropriate UI
 * Returns true if invoice is valid, false otherwise
 */
function handleValidityResponse(validity) {
	if (validity.valid) return true;

	if (validity.error_type === "return_period_expired") {
		Object.assign(returnExpiredDialog, {
			invoiceName: validity.invoice_name,
			invoiceDate: validity.invoice_date,
			daysSince: validity.days_since,
			allowedDays: validity.allowed_days,
			visible: true,
		});
	} else if (validity.error_type === "not_found") {
		showError(validity.message || __("Invoice not found"));
	} else {
		showError(validity.message || __("Cannot process return for this invoice"));
	}
	return false;
}

/**
 * Opens return modal after fetching invoice details
 */
function openReturnModal(invoice) {
	submitError.value = "";
	fetchInvoiceResource.fetch({
		invoice_name: invoice.name,
		pos_opening_shift: props.posOpeningShift,
	});
	returnModal.visible = true;
}

/**
 * Check validity and open return modal if valid
 * @param {string} invoiceName - Invoice name to check
 * @param {boolean} fallbackOnError - If true, opens modal directly on validity check error
 */
async function checkValidityAndOpenModal(invoiceName, fallbackOnError = false) {
	try {
		const validity = await checkInvoiceValidityResource.fetch({
			invoice_name: invoiceName,
		});
		if (handleValidityResponse(validity)) {
			fetchInvoiceResource.fetch({
				invoice_name: invoiceName,
				pos_opening_shift: props.posOpeningShift,
			});
			returnModal.visible = true;
		}
	} catch (error) {
		console.error("Error checking invoice validity:", error);
		if (fallbackOnError) {
			// Fallback to direct open if validity check fails
			openReturnModal({ name: invoiceName });
		} else {
			showError(__("Failed to check invoice"));
		}
	}
}

/**
 * Search for an invoice directly by invoice number.
 */
async function searchInvoiceDirectly() {
	const searchTerm = normalizedSearchTerm.value;
	if (!searchTerm || !looksLikeInvoiceNumber(searchTerm)) return;
	await checkValidityAndOpenModal(searchTerm, false);
}

function closeReturnModal() {
	returnModal.visible = false;
	resetForm();
	// Notify parent that the return dialog is closed
	emit("update:modelValue", false);
}

function selectAllFilteredItems() {
	filteredReturnItems.value.forEach((item) => {
		item.selected = true;
		item.return_qty = item.quantity;
	});
}

function deselectAllItems() {
	returnItems.value.forEach((item) => {
		item.selected = false;
	});
}

function toggleItemSelection(item) {
	item.selected = !item.selected;
	if (item.selected && item.return_qty === 0) {
		item.return_qty = item.quantity;
	}
}

function handleKeyboardShortcuts(event) {
	if (!returnModal.visible) return;

	const isModifierPressed = event.ctrlKey || event.metaKey;

	// Ctrl/Cmd+A selects all filtered items (respects search filter)
	if (isModifierPressed && event.key === "a") {
		event.preventDefault();
		selectAllFilteredItems();
	}
	if (
		isModifierPressed &&
		event.key === "Enter" &&
		canCreateReturn.value &&
		!isSubmitting.value
	) {
		event.preventDefault();
		handleCreateReturn();
	}
	if (event.key === "Escape" && !awaitingAuthorization.value) closeReturnModal();
}

function incrementReturnQuantity(item) {
	const maxQuantity = Number(item.quantity) || 0;
	const current = Number(item.return_qty) || 0;
	if (current < maxQuantity) {
		item.return_qty = Math.min(maxQuantity, Math.round((current + 1) * 1e6) / 1e6);
	}
}

function decrementReturnQuantity(item) {
	const current = Number(item.return_qty) || 0;
	if (current > 1) {
		item.return_qty = Math.round((current - 1) * 1e6) / 1e6;
	}
}

async function handleCreateReturn() {
	// awaitingAuthorization: a second press while the manager's approval is open would start a
	// second approval and a second return
	if (!canCreateReturn.value || isSubmitting.value || awaitingAuthorization.value) return;
	if (!hasOpenShift.value) {
		const message = __("Open a shift before creating a return invoice.");
		submitError.value = message;
		openErrorDialog(message);
		return;
	}

	if (!validateSelectedItems()) {
		return;
	}

	submitError.value = "";

	const returnAgainst = preparedReturnDoc.value?.return_against || originalInvoice.value?.name;
	const action = returnAgainst ? "Sales Invoice Return" : "Sales Return Without Invoice";

	authorizationToken.value = null;
	awaitingAuthorization.value = true;
	let grant;
	try {
		grant = await requireAuthorization(action, {
			pos_profile: props.posProfile,
			return_against: returnAgainst,
			customer: preparedReturnDoc.value?.customer || originalInvoice.value?.customer,
			amount: returnTotal.value,
		});
	} finally {
		awaitingAuthorization.value = false;
	}

	if (!grant) return;

	if (!originalInvoice.value) {
		openErrorDialog(
			__("This return was closed before authorization completed. Please start again.")
		);
		return;
	}

	authorizationToken.value = grant.grant_token || null;
	isSubmitting.value = true;

	try {
		await submitReturnOnce();
	} catch (error) {
		let failure = error;

		if (isAuthorizationError(failure) && !authorizationToken.value) {
			try {
				const retryGrant = await requireAuthorization(
					action,
					{
						pos_profile: props.posProfile,
						return_against: returnAgainst,
						customer:
							preparedReturnDoc.value?.customer || originalInvoice.value?.customer,
						amount: returnTotal.value,
					},
					{ force: true }
				);

				if (!retryGrant) return;
				if (retryGrant.grant_token) {
					authorizationToken.value = retryGrant.grant_token;
					await submitReturnOnce();
					return;
				}
			} catch (retryError) {
				failure = retryError;
			}
		}

		console.error("Caught error in handleCreateReturn:", failure);
		if (!submitError.value) {
			const errorMsg = extractErrorMessage(failure);
			submitError.value = errorMsg;
			openErrorDialog(errorMsg);
		}
	} finally {
		isSubmitting.value = false;
		authorizationToken.value = null;
	}
}

async function submitReturnOnce() {
	const result = await createReturnResource.submit();

	if (result && result.exc) {
		throw result;
	}
	return result;
}

function resetForm() {
	returnRequests.reset(); // a new return, a new key
	// Reset invoice and return document state
	originalInvoice.value = null;
	preparedReturnDoc.value = null;
	returnItems.value = [];
	returnReason.value = "";
	refundPayments.value = [];

	// Reset list and search state
	invoiceList.value = [];
	invoiceListFilter.value = "";
	itemSearchFilter.value = "";

	// Reset submission state
	submitError.value = "";
	isSubmitting.value = false;

	// Reset modal/dialog state
	returnModal.visible = false;
	errorDialog.visible = false;
	errorDialog.message = "";

	// Reset payment tracking state
	isOriginalCreditSale.value = false;
	isPartiallyPaid.value = false;
	originalPaidAmount.value = 0;
	originalOutstandingAmount.value = 0;

	// Reset customer credit option
	addToCustomerCredit.value = false;
}

// Date formatter instance (reused for performance)
const dateFormatter = new Intl.DateTimeFormat(DEFAULT_LOCALE, DATE_FORMAT_OPTIONS);

function formatDate(dateStr) {
	if (!dateStr) return "";
	return dateFormatter.format(new Date(dateStr));
}

function formatCurrency(amount) {
	return formatCurrencyUtil(Number.parseFloat(amount || 0), props.currency);
}

// Autocomplete handler functions
function onSearchInput() {
	showSuggestions.value = true;
	selectedSuggestionIndex.value = -1;
}

function showSuggestionsOnFocus() {
	if (normalizedSearchTerm.value.length >= MIN_SEARCH_LENGTH) {
		showSuggestions.value = true;
	}
}

function onSearchBlur() {
	// Delay to allow click on suggestion to register
	setTimeout(() => {
		showSuggestions.value = false;
		selectedSuggestionIndex.value = -1;
	}, 200);
}

function navigateSuggestion(direction) {
	if (!showSuggestions.value || searchSuggestions.value.length === 0) return;

	const maxIndex = searchSuggestions.value.length - 1;
	let newIndex = selectedSuggestionIndex.value + direction;

	if (newIndex < -1) newIndex = maxIndex;
	if (newIndex > maxIndex) newIndex = -1;

	selectedSuggestionIndex.value = newIndex;
}

function selectSuggestionOrSearch() {
	if (
		selectedSuggestionIndex.value >= 0 &&
		selectedSuggestionIndex.value < searchSuggestions.value.length
	) {
		// Select the highlighted suggestion
		selectSuggestion(searchSuggestions.value[selectedSuggestionIndex.value]);
	} else if (invoiceListFilter.value?.trim()) {
		// No suggestion selected, try direct search
		closeSuggestions();
		searchInvoiceDirectly();
	}
}

async function selectSuggestion(invoice) {
	closeSuggestions();
	invoiceListFilter.value = invoice.name;
	// Check validity first, with fallback to direct open on error
	await checkValidityAndOpenModal(invoice.name, true);
}

function closeSuggestions() {
	showSuggestions.value = false;
	selectedSuggestionIndex.value = -1;
}

function clearSearch() {
	invoiceListFilter.value = "";
	closeSuggestions();
	invoiceSearchInput.value?.focus();
}

// ============================================
// UX Enhancement Helper Functions
// ============================================

/**
 * Escape special regex characters in a string
 */
function escapeRegex(str) {
	return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/**
 * Highlight search matches in text with yellow background
 */
function highlightSearchMatch(text, searchTerm) {
	if (!text || !searchTerm) return text;
	const escaped = escapeRegex(searchTerm.trim());
	if (!escaped) return text;
	const regex = new RegExp(`(${escaped})`, "gi");
	return text.replace(regex, '<mark class="search-highlight">$1</mark>');
}
</script>

<style scoped>
/* Custom scrollbar for items list */
.overflow-y-auto::-webkit-scrollbar {
	width: 8px;
}

.overflow-y-auto::-webkit-scrollbar-track {
	background: #f1f1f1;
	border-radius: 4px;
}

.overflow-y-auto::-webkit-scrollbar-thumb {
	background: #cbd5e1;
	border-radius: 4px;
}

.overflow-y-auto::-webkit-scrollbar-thumb:hover {
	background: #94a3b8;
}

/* Smooth transitions */
input[type="number"]::-webkit-inner-spin-button,
input[type="number"]::-webkit-outer-spin-button {
	opacity: 1;
}

/* Payment select dropdown - arrow icon via background-image, position handled by inline style */
.payment-select {
	background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' fill='none' viewBox='0 0 24 24' stroke='%236B7280'%3E%3Cpath stroke-linecap='round' stroke-linejoin='round' stroke-width='2' d='M19 9l-7 7-7-7'/%3E%3C/svg%3E");
	background-repeat: no-repeat;
	background-size: 20px;
}

/* Skeleton loading animation */
.skeleton-pulse {
	animation: skeleton-pulse 1.5s ease-in-out infinite;
}

@keyframes skeleton-pulse {
	0%,
	100% {
		opacity: 1;
	}
	50% {
		opacity: 0.4;
	}
}

.skeleton-card {
	animation: skeleton-fade-in 0.3s ease-out;
}

@keyframes skeleton-fade-in {
	from {
		opacity: 0;
		transform: translateY(4px);
	}
	to {
		opacity: 1;
		transform: translateY(0);
	}
}

/* Search highlight styling */
:deep(.search-highlight) {
	background-color: #fef08a;
	padding: 0 2px;
	border-radius: 2px;
	font-weight: 600;
}
</style>
