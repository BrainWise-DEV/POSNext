# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [3.0.0] - 2026-11-30

A major version because the checkout API changed and unused server functions were removed.
Run `bench migrate` and rebuild the POS frontend when upgrading.

### Breaking changes
- **Checkout API** (#453)
  - `update_invoice` returns only the draft's name and totals, not the whole document
  - `submit_invoice` receives the draft's name and loads the draft on the server; invoice fields sent by the client with a draft name are ignored
  - Offline sync and returns still send a whole cart in one request
- **Removed server functions** (#453): `cleanup_old_drafts`, `validate_cart_items`, `get_draft_invoices`, `delete_invoice`, `get_invoice_for_return`, `search_invoices_for_return`. None was called by the POS screen
- **No automatic draft cleanup** (#453): a checkout that fails after its draft was saved leaves a draft Sales Invoice. Review and delete these by hand (Sales Invoice list: Draft, Is POS)
- **Stock check** (#453): POS Next's own stock check is removed. ERPNext refuses a sale that would make stock negative when the invoice is submitted, unless Stock Settings or the Item allow negative stock

### Added
- **Checkout reliability** (#448, #449, #453)
  - One sale per checkout: a retry, a double press or a late request returns the first sale instead of creating a second one (`client_request_id`)
  - One draft per cart: pressing Pay again on an unchanged cart reuses its draft
  - A lost connection during payment is remembered and re-checked; a banner reports when the earlier sale went through
  - Two tabs of the same cashier and shift cannot check out at the same time
  - Returns of the same invoice are processed one after the other and checked against what was already returned
  - Step timing log for slow submits (`pos_next_perf.log`)
- **Expenses in the POS screen** (#318), with a redesigned expense dialog, manager-authorized void and Shift History UI (#389)
- **Offline batch and serial number selection** (#359)
- **Coupons limited to specific Items, Item Groups or Brands** (#409)
- **Friends & Family discount integration** (#439)
- **Keyboard shortcuts** F4, F8 and F9 (#366), and a faster scanner and keyboard flow with clearer variant, batch and serial pickers (#426)
- **Cart order setting**: newest item on top (#362)
- **Sales person and coupon details** on the invoice display and print format (#381)
- **Arabic translations that take priority in the POS**, and locale-aware dates and money (#424)
- **Visual refresh**: readable product grid and a layout that fills the screen (#425); clearer cart lines, savings, gifts, coupons, payment and held invoices (#427)
- **Optional apps** are detected on `/pos` through `window.posnext_app_flags` (#412), following the split of optional modules out of the core app (#360)

### Changed
- **Permissions** (#453): the checkout runs under the cashier's own permissions; `get_invoice` checks read permission on the invoice
- **Refunds** (#453): clients send refund amounts as positive numbers; the sign is applied on the server
- **Manual rate edits** (#453): the audit note is written by the server when the sale is submitted (new hidden field `pos_manual_rate_edits` on Sales Invoice)
- **Coupon usage** is counted after the sale is final and no longer commits in the middle of a submit (#448)
- **Sign-in requires HTTPS**, except in developer mode (#428)
- Staging-only extras brought into develop: customer validation, report filter and a patch fix (#407)
- README: instructions for installing the dependency apps (#378)

### Fixed
- **Database lock errors were swallowed during checkout** (#448): a deadlock could return success while the invoice was still a draft with no stock or accounting entries. Lock errors now fail the request and roll everything back
- **Shift closing**: payments of partially paid invoices are counted in the reconciliation (#361)
- **Credit**: a linked POS return credit was booked on the wrong invoice; session lock after shift open (#388)
- **Offers and coupons**
  - Line-level coupons stack on already discounted lines (#415)
  - Coupon maximum discount cap is honoured on header coupons (#421)
  - Same-item free gift is kept when the cart holds exactly the minimum quantity (#420, #429)
  - Offer re-application loop (#416)
  - Fixed-amount line discount stays fixed when the quantity changes (#431)
  - Pricing rules and discounts are cleared for items without a valid promotion (#442)
  - Stale offer state is cleared and Friends & Family is restored after a buy-X-get-Y offer stops applying (#445)
  - The edit dialog sends the line's warehouse when checking for an active promotion (#450)
  - Coupon filter dropdowns show above the overlay (#376)
- **Cart and screen**
  - The image of free gift items is shown in the cart (#422)
  - The till no longer hangs off the bottom of the screen (#380)
  - Item code settings are reflected in the POS screen (#377)
  - The demo banner is loaded by its hashed URL (#379)
- **Product management**: unchanged image paths no longer block saving a product (#371)
- **POS Profile**: missing `cint` import for the credit sale setting (#373)
- **Expenses**: the expense cache is not preloaded when POS expenses are disabled (#423)
- **Translations**: Arabic rows for the new checkout messages (#453)

### Security
- `cleanup_old_drafts` let any logged-in user delete draft POS invoices without delete permission. It is removed (#453)
- `get_invoice` returned an invoice to users without read permission and accepted filters in place of a name. Both are fixed (#453)
- A browser can no longer change the customer, prices, totals or payments of a draft at submission (#453)

### DevOps
- CI runs on Python 3.11 (#451), the Node LTS and current GitHub actions (#454), pinned to Ubuntu 24.04 (#433), with `apt-get update` before installing the MariaDB client (#410)
- Test-site-only benchmark tooling removed from the app (#452)
- vite, vitest and vite-plugin-static-copy bumped to clear 6 Dependabot alerts (#418)

## [2.0.0] - 2026-09-08

### Added
- **POS Shift History dialog** with filters and CSV export (#186, #357)
- **POS product management** (#314)
- Mobile number is mandatory when creating a customer (#336)
- Coupon validation and customer selection improvements in the coupon dialog (#333)

### Changed
- Shift closing: payment counts default to 0 instead of empty (#299)
- CI uses Node 22 (#369)

### Fixed
- Shift closing total reflects money collected, not invoiced (#312)

## [1.17.0] - 2026-07-21

### Added
- **Credit sales** in invoice submission (#291) and pay on receivable accounts (#298, #302)
- **One-time-per-customer offers** with tracking and redemption (#307, #319)
- **Minimum and maximum discount** for pricing rules and promotional schemes (#329)
- **Offline receipts** and improved invoice printing (#232)
- Bank deposit information in the Payments and Cash Control report (#296)
- Payment mode in the invoice listing (#286)
- `allow_customer_credit_payment` in the settings (#305)
- Default customer group and territory resolved from Selling Settings when creating a customer (#282, #284)
- POS customizations (#297, #303), new hooks and manager desk setup (#290)

### Changed
- Single-database multi-company isolation removed in favour of ERPNext's own (#262, #270)
- Permission query conditions updated for several doctypes (#252)

### Fixed
- POS Profile item scope hardened, with opt-in global items (#246)
- Available credit is refetched when the dialog opens and no longer double-counted (#247)
- Duplicate Product Bundle rows in Packed Items during save and submit (#248, #254)
- Transaction-level promotional schemes apply in the POS, and item discounts are preserved on submit (#257, #263)
- Date filtering in the Sales vs Shifts report (#189)
- Customer dialog behaviour (#287) and demo banner 404s (#279)

## [1.16.0] - 2026-04-01

### Added
- **Brands Filter** (#180)
  - Filter items by brand in the POS item selector
  - Brand handling integrated with POS Profile configuration
  - Offline brand filtering support in IndexedDB cache

- **Credit Return to Wallet** (#181)
  - Return invoices can credit the refund amount to customer wallet
  - Auto-create wallet on customer insert if wallet feature is enabled
  - Reverse wallet transactions for return invoices (full and partial returns)

- **POS-Only Pricing Rules** (#169)
  - New "POS Only" checkbox for Promotional Schemes and Pricing Rules
  - POS-only rules are automatically excluded from non-POS documents (desk, website)
  - Module-level monkey-patch for `get_other_conditions` since no Frappe hook exists

- **Sales Persons Offline Caching** (#174)
  - Sales persons list cached for offline use
  - Refresh button to manually reload sales persons

- **POS Reports Suite** (#158, #171, #172)
  - Sales vs Shifts Report with advanced analytics and chart visualization
  - Payments and Cash Control Report with expected amounts and per-shift rows
  - Inventory Impact and Fast Movers Report with improved filters
  - Cashier Performance Report
  - Offline Sync and System Health Report
  - Eliminated double-counting across all reports by using Sales Invoice Reference

- **Session Lock Screen** (#161)
  - Configurable session lock with password protection
  - Brute-force protection with progressive lockout
  - Offline unlock fallback
  - Persistence across page reloads via localStorage
  - Disabled by default in POS Settings

- **QZ Tray Silent Printing** (#143)
  - Self-signed certificate generation and server-side signing
  - Silent printing integration for receipt printers
  - Arabic translations for QZ Tray UI

- **Cart Sort & Filter** (#145)
  - Sort dropdown for cart items

- **Show Variants as Items** (#150, #153)
  - New POS setting to display item variants directly in the item grid
  - Configurable per POS Profile

- **Require Actual Closing Amounts** (#159)
  - Manual entry of actual closing amounts when closing shift (no auto-fill from expected)

- **Shift Reopen Initialization** (#160)
  - Default customer, warehouse, and offline cache properly initialized on shift reopen

- **Overpayment Confirmation** (#187)
  - Confirmation dialog when cashier enters payment amount exceeding invoice total
  - Closing shift reconciliation fixes

- **Allow User to Edit Rate** (#128)
  - Backend validation and audit logging for manual rate edits
  - Frontend rate tracking

- **Draft Invoice Printing** (#213, #223)
  - Print draft invoices from the Drafts dialog
  - Customizable print header and footer

- **Hide POS Actions When Shift is Closed** (#212, #226)
  - POS action buttons and print hidden when no active shift

- **Auto-Select Quantity in UOM Dialog** (#222)
  - Quantity input auto-selected when UOM dialog opens for faster editing

- **UOM Handling Refactor** (#225)
  - Refactored UOM handling in EditItemDialog for better price and factor display

- **Nexus POS Manager Role**
  - New role for desk switching functionality
  - "Switch To Desk" button in POS Sale page

- **Ignore Pricing Rule Setting** (#185)
  - `ignore_pricing_rule` configurable in POS Profile

- **Item Group Search** (#183)
  - Search items by item group name in POS search

- **Custom Fields Migration** (#179)
  - Convert custom fields and print format from fixtures to exported customizations

### Changed
- **Customer Search** (#208)
  - Server-side search filtering on name, customer_name, mobile_no, email_id (was browse-only before)
  - Customer creation routed through `pos_next.api.customers.create_customer` instead of generic `frappe.client.insert`

- **Loyalty Program Assignment** (#208)
  - Context-aware loyalty assignment using explicit company/POS Profile
  - Ambiguity guard: skips auto-assignment when multiple different loyalty programs exist for the same company

- **Coupon Discount Base** (#219)
  - Coupon dialog now respects `apply_on` setting (Grand Total vs Net Total)
  - Previously all coupons calculated against subtotal regardless of configuration

- **Partial Payments** (#216)
  - Payment Entry creation now uses ERPNext core `get_payment_entry()` instead of manual field construction
  - Multi-currency support via core currency setup
  - Batch payment creation wrapped in database savepoint for atomic rollback on failure

- **Return Invoice Performance** (#174)
  - Optimized return invoice creation path

### Fixed
- **Payment Amount Preservation** (#228)
  - ERPNext's `set_missing_values()` no longer wipes cashier-entered payment amounts during invoice creation
  - Root cause: ERPNext removed the `if not self.get("payments")` guard in `set_pos_fields()`, causing `update_multi_mode_option()` to run unconditionally
  - Fix: use `set_missing_values(for_validate=True)` to skip the destructive payment rebuild

- **Customer Credit Redemption** (#218)
  - Frontend now preserves customer credit metadata through the POS submit flow
  - `customer_credit_dict` and `redeemed_customer_credit` properly sent to backend
  - Pure customer-credit POS sales (no cash/card payment) now submit correctly

- **Credit Source Ownership Validation** (#221)
  - Validates that credit source invoices/advances belong to the same customer and company as the target invoice
  - Defense-in-depth checks at both validation and mutation layers
  - Rejects non-Customer or non-Receive payment entries before advance allocation

- **One-Use Coupon Enforcement** (#205)
  - Coupon usage counted across both Sales Invoice and legacy POS Invoice doctypes
  - Prevents reuse of one-use coupons even when previous usage was on a different document type

- **Cross-Branch Return Payment Modes** (#177)
  - Foreign payment modes remapped on cross-branch return invoices
  - Desk form closing shift path also handles remapping

- **Stock Validation** (#168)
  - Stock validation enforced across all cart entry paths (manual add, barcode, offers)

- **Barcode Matching** (#129)
  - Changed barcode matching to exact match (was substring match, causing false positives)
  - Barcode scan queue prevents lost items at rapid scanning speeds

- **Free Item Handling** (#151, #152, #154, #155)
  - Warehouse assignment from POS Profile for free items
  - Free items that are different products handled correctly
  - Deduplicate free items from `mixed_conditions` pricing rules
  - Promotions list filtered to only show selling schemes

- **Pricing Rule Filter** (#155)
  - Guard `pos_only` pricing rule filter for sites without POS Next installed

- **Discount Calculation**
  - Fixed discount calculation for fixed amount coupons
  - Draft cleanup restricted to only POS Sales Invoices

- **POS Profile Cache**
  - Cache invalidation when POS Profile is updated

- **Warehouse Settings**
  - Warehouse change event uses event bus instead of emit (fixes settings propagation)

- **Inclusive Tax Returns**
  - Return invoice processing correctly handles inclusive taxes

### Security
- **Credit Source Validation** (#221) — Prevents cross-customer/cross-company credit theft via client-supplied document names
- **Atomic Coupon Consumption** — Coupon usage increment protected by `SELECT FOR UPDATE` row locking (merged via #205)
- **Session Lock** — Brute-force protection with progressive lockout for session lock screen

## [1.15.0] - 2026-02-06

### Added
- **Customer Credit Balance as Payment Method**
  - New "Add to Customer Credit Balance" option in return dialog — cashiers can choose between cash refund or adding credit to customer balance
  - Customer credit payment method — use positive credit balance (from returns/advances) as payment
  - New `allow_customer_credit_payment` POS Setting to enable credit balance payments
  - Race condition protection using SELECT FOR UPDATE for concurrent credit redemption
  - Optimistic locking with modified timestamps to prevent stale credit usage
  - Return type indicators in Invoice Details: blue "Added to Customer Credit" vs green "Cash Refund"
  - Separated credit calculation: regular invoice outstanding (debt) vs return invoice credit, preventing double-counting

- **Shift Duration Improvements**
  - Timezone-safe shift duration calculation — server sends `server_now` timestamp, frontend computes elapsed time without timezone mismatch
  - Multi-day shift display with proper formatting (e.g., "2 Days 3 Hours 15 Minutes")
  - Full word time labels on desktop: Hours, Minutes, Seconds with proper singular/plural handling
  - Shift timer pauses automatically when closing dialog is open
  - Idle warning when shift closing dialog stays open for over 1 minute

- **Enhanced Mobile Payment UI**
  - Physical keyboard input support (0-9, decimal, backspace, Enter) for payment numpad
  - Consistent payment method layout across cash and non-cash payment types
  - Context-aware quick amounts: ceiling/rounded denominations for cash, exact fractional amounts for non-cash
  - Quick amounts always visible with proper disabled states

### Changed
- **Sidebar Navigation**
  - Settings button moved to bottom of sidebar for better visual hierarchy
  - Removed empty Dashboard and Reports placeholder components

- **Code Quality**
  - Centralized `DEFAULT_CURRENCY` and `DEFAULT_LOCALE` constants, eliminating hardcoded "USD" and "en-US" strings
  - Removed redundant credit sale check from `get_available_credit` API — fetching existing credit no longer requires credit sale to be enabled
  - Removed duplicate return success message (was showing twice from both dialog and parent)

### Fixed
- **Returns & Refunds**
  - Use `net_rate` for accurate return refund calculation, properly accounting for coupon and invoice-level discounts
  - Display customer name and posting date in return dialog
  - Calculate effective rate for refunds including taxes and discounts — customers refunded exactly what they paid

- **Monetary Calculations**
  - Use `roundCurrency` consistently across all payment, return, edit, and draft dialogs
  - 3-decimal precision (`round3`) for rate calculations preventing floating-point rounding discrepancies
  - Backend uses `flt(..., 3)` for rate calculations matching frontend precision
  - Fixed decimal precision issues causing incorrect "PARTIAL PAYMENT" status on fully paid invoices

- **Write-Off Feature**
  - Implemented write-off for small remaining payment amounts with visual toggle UI
  - Centralized currency rounding using Frappe's `flt()` as single source of truth

- **Invoice History**
  - Integrated ReturnInvoiceDialog directly into InvoiceHistoryDialog (no nested modals)
  - Fixed pagination — "Load More" button now correctly appends results
  - Changed invoice sorting from creation date to modified date
  - Added `canCreateReturn()` check to hide return button for fully returned invoices

- **Barcode**
  - Handle absent barcode UOM price with proper conversion factor calculation
  - Cache calculated prices for consistency across barcode operations

- **ERPNext v15/v16 Compatibility**
  - Support both `post_change_gl_entries` field locations (Accounts Settings vs Singles table)
  - Support both v15 `make_gle_for_change_amount()` and v16 `get_gle_for_change_amount()` methods
  - Convert `get_stock_availability` from SQL string to Query Builder for Frappe 16

- **Shift Timer**
  - Fixed negative shift duration (-1 Hours -60 Minutes) caused by timezone mismatch between server and browser

- **Translations**
  - Added Arabic, Indonesian, and Portuguese translations for all new features

## [1.14.0] - 2026-01-25

### Added
- **Frappe 16 Compatibility**
  - Converted SQL queries to Query Builder for full Frappe 16 support
  - Updated item filtering conditions using Query Builder patterns
  - Replaced pypika date functions with frappe.utils for date filtering

- **Enhanced Barcode Support**
  - Added POS Barcode Rules DocType for configurable barcode parsing
  - Integrated barcode rules into POS Settings for centralized management
  - Implemented resolved barcode handling for weighted and priced items
  - Auto-select UOM based on single barcode presence
  - Enhanced barcode resolution with POS profile settings integration
  - Warehouse availability now supports barcode UOM conversion

- **Offline Mode Enhancements**
  - Added offline support for invoice history and unpaid invoices
  - Cache batch/serial data for offline selection
  - Enhanced Return Invoice dialog with offline support and optimizations
  - Eager variant caching with offline verification
  - Disable clear cache button when offline mode is active

- **Sales Person Management**
  - Enhanced sales person selection with validation and dropdown support
  - Keep dropdown open for multiple sales person selection

- **Permissions & Roles**
  - Added new roles and permissions for system and sales managers
  - Correct POS Settings permissions with create for managers
  - Moved POSNext Cashier permissions from fixtures to DocType definitions

- **Payment Improvements**
  - Added exact amount mode for payment processing
  - Optimized payment queries for better performance
  - Added Arabic translations for payment dialog
  - Extract shared constants and add payment composables
  - Add toast queue system for better notification management

- **Localization**
  - Added Indonesian translations
  - Updated terminology and translations
  - Corrected CSV escaping and RTL toast positioning

- **POS Settings**
  - Added use_exact_amount field with validation

### Changed
- **Promotions UX**
  - Improved item selection UX with searchable dropdowns
  - Added clear all functionality for promotion items
  - Expanded template items to include variants in eligibility check

- **Code Quality**
  - Improved code quality with shared utilities and consistent patterns
  - Standardized pricing and submission functions across frontend and backend
  - Replaced console.warn with logger utility
  - Replaced silent exception handling with proper error logging

### Fixed
- **InvoiceCart**
  - Prevented event propagation on quantity buttons and input fields

- **Returns**
  - Use ERPNext make_sales_return for proper sales_team handling
  - Set update_outstanding_for_self=0 for proper credit note handling

- **Batch Display**
  - Show actual batch quantities instead of hardcoded 999

- **Offers**
  - Expanded template items to include variants in eligibility check

- **Permissions**
  - Preserve standard ERPNext role permissions in Custom DocPerm fixtures

- **Payment**
  - Added mutex protection to prevent duplicate invoice submissions

- **User Display**
  - Prevent undefined initials when name has trailing spaces

- **Localization**
  - Removed 'id' from default locales in get_allowed_locales_from_settings
  - Fixed RTL toast positioning

- **Info Toast**
  - Added info toast type for informational messages

### DevOps
- Added stale issue/PR automation workflow
- Added comprehensive issue templates
- Added .claude/settings.json to gitignore

## [1.13.0] - 2026-01-07

### Added
- **POSNext Cashier Role & Permissions**
  - Created dedicated POSNext Cashier role for POS operations
  - Added custom permissions for Customer, Bin, Item, and Warehouse doctypes
  - Proper role-based access control for POS users

- **Offline Invoice Sync Enhancement**
  - Added deduplication mechanism for offline invoice synchronization
  - Prevents duplicate invoice creation during sync recovery
  - Defensive type checks and mutex for concurrent sync operations

- **Return Invoice Improvements**
  - Added item search functionality in Return Invoice Dialog
  - Improved code quality and user experience for returns

- **Shift Closing Enhancement**
  - Return invoices now included in shift closing calculations
  - More accurate end-of-day reporting

### Changed
- **Offers & Promotions Optimization**
  - Optimized apply_offers with batch queries for better performance
  - Added dynamic debounce for offer application
  - Support for standalone pricing rules in apply_offers
  - Validate min_qty against eligible item quantity instead of total cart
  - Ensures offers fetched before processing in mobile view
  - Added offline support for promotions with mixed conditions

- **Cart & Payment Improvements**
  - Corrected subtotal display for tax-inclusive mode
  - Enhanced mobile responsiveness and dynamic sizing in PaymentDialog
  - Restored Hold Order button functionality

- **Internationalization**
  - Fixed translation API and added missing translations
  - Improved i18n coverage across the application

- **Build & Dependencies**
  - Updated frappe-ui imports to use proper exports
  - Improved build compatibility

### Fixed
- **Offers System**
  - Fixed min_qty validation to check eligible item quantity, not total cart
  - Fixed standalone pricing rules not being applied correctly
  - Fixed offers not being fetched before processing in mobile view

- **Cart Display**
  - Fixed subtotal display in tax-inclusive mode showing incorrect values

- **Offline Sync**
  - Added defensive type checks preventing sync errors
  - Added mutex to prevent concurrent sync race conditions

- **UI/UX**
  - Fixed Hold Order button missing from cart (regression fix)
  - Enhanced mobile responsiveness in PaymentDialog

## [1.12.0] - 2025-12-18

### Added
- **Wallet & Loyalty Program System**
  - Implement wallet functionality with loyalty points conversion
  - Auto-assignment of loyalty programs for new customers
  - Auto-assignment of loyalty program on sales invoice validation
  - Partial payment support for wallet/loyalty points redemption
  - Enable Loyalty Program as master switch in Wallet & Loyalty settings
  - Comprehensive technical documentation for Wallet System

- **Customer Search Enhancements**
  - Enhanced customer search with autocomplete functionality
  - Frequent customers display for quick selection
  - Optimized click handler for instant response on frequent customers

- **Sales Order Support in POS**
  - Sales order settings and store methods exposure
  - Delivery date selection integrated into payment flow
  - Delivery date dialogue for order scheduling
  - Dropdown menu for selecting between sales order and sales invoice

- **POS Profile Management**
  - Create, update, and delete POS profiles via API
  - Whitelist decorators for POS profile functions
  - Enforce user company association on profile creation
  - Enhanced parameter parsing for profile operations

- **Customer Management**
  - Edit customer functionality directly from cart

- **Payment Dialog Improvements**
  - Two-column layout redesign with invoice summary
  - Long-press payment with new composable
  - Dynamic sizing and responsive design adjustments
  - Enhanced credit balance and additional discount display
  - Improved mobile UX

- **Localization**
  - Configurable language settings
  - Brazilian Portuguese (pt-BR) support
  - RTL-friendly SelectInput component

- **Warehouse & Stock**
  - Loading state and improved stock availability logic in WarehouseAvailabilityDialog
  - Optimized bundle availability calculation across warehouses
  - Improved stock visibility and translation in warehouse dialogs

- **Draft Invoice Features**
  - Print button for draft invoices
  - Auto-save active cart when switching drafts

- **Coupon Management**
  - Validate coupon endpoint for gift cards
  - Enhanced customer selection in coupon management

- **Settings Organization**
  - Split POS Settings into organized tabs

### Changed
- **Cart Operations**
  - Refactored updateQuantity function to improve item removal logic
  - Improved UOM selection UI and cart item handling

- **POS Profile Handling**
  - User company check utility moved to pos_next utilities
  - Refactored payment, user, item group, and customer group handling in profile update
  - Simplified profile creation with enhanced parameter parsing
  - Cleaned up imports in POS profile API

### Fixed
- **Offers & Promotions**
  - Race condition causing offers applied but cart not updating
  - Made offer processing more dynamic and robust
  - Enhanced offer management with automatic application and improved notifications

- **Stock Validation**
  - Fixed stock validation and double-add issue in ItemsSelector
  - Skip stock validation for non-stock items

- **RTL & Translation**
  - RTL alignment and translation in ShiftOpeningDialog
  - RTL overlap in OffersDialog badge positioning

- **Drafts**
  - Prevent draft deletion on load
  - Populate drafts store to show drafts in Invoice Management

- **Sales Order Compatibility**
  - Fixed 'SalesOrder' object attribute errors (outstanding_amount, is_return, payments)
  - Fixed "Value missing for Sales Order: Customer" error
  - Fixed ReferenceError issues (usePOSCartStore, cartStore not defined)
  - Fixed TypeError for NoneType multiplication with float
  - Fixed sales order submission on checkout

- **Payment Dialog RTL**
  - Improved RTL support and mobile responsiveness in PaymentDialog

## [1.11.0] - 2025-12-07

### Added
- **Multi-UOM Cart Support**
  - Support for adding same item with different Units of Measure (UOMs) to cart
  - Each UOM line is tracked independently with its own quantity and rate
  - Quantity input field in UOM selection dialog for faster item entry

- **Enhanced Stock Display**
  - Real-time available stock now subtracts cart quantities from displayed stock
  - Stock display accounts for conversion factors when using different UOMs
  - Defensive checks for stock reservation calculations

- **Stock Lookup Across Warehouses**
  - New stock lookup dialog for checking item availability across all warehouses
  - Variant selection support in warehouse availability dialog

- **Speed Enhancements**
  - Clear customer search input field on click for faster customer selection
  - Clear item search bar on click for faster item search
  - Improved search UX for high-volume POS operations

### Changed
- **Subtotal Calculation**
  - Fixed subtotal recalculation when UOM changes mid-transaction
  - Cache rebuild after UOM change ensures accurate totals

- **RTL/LTR Compatibility**
  - Fixed contradicting RTL patterns in InvoiceDetailDialog
  - Added text-start class for proper RTL text alignment in ReturnInvoiceDialog
  - Removed manual RTL overrides that prevented natural mirroring

- **Invoice Display**
  - Show actual paid amount instead of grand total in invoice confirmation
  - Enhanced InvoiceCart layout for improved alignment of financial summaries

### Fixed
- **Pay on Account & Partial Payment**
  - Improved Pay on Account and Partial Payment handling in returns
  - Fixed payment flow for credit sale returns

- **Cart Operations with UOM**
  - Remove item by UOM works correctly for multi-UOM carts
  - Update quantity targets correct item line with same item_code but different UOM
  - Quantity validation ensures positive integer values

- **Customer Selection**
  - Prevent auto-select when clearing customer search field

- **Arabic Translations**
  - Fixed truncated translation key for cart requirements message
  - Keep POS Next brand name consistent across translations
  - Fixed "Apply Coupon" and "serials" translations for clarity

## [1.10.0] - 2025-11-28

### Added
- **Comprehensive Localization System**
  - Added locale management with Arabic translations for the entire POS application
  - Implemented LanguageSwitcher component integrated into POSHeader
  - User language change API with locale management in useLocale composable
  - Translation caching with IndexedDB for improved performance
  - Dynamic translation updates ensuring components re-render with selected language
  - Page reload mechanism to apply new translations consistently
  - Translation function calls added throughout the codebase for full i18n support

- **Sales Person Feature**
  - Implemented sales person selection and allocation in payment dialog
  - Sales person tracking in invoice processing for commission management

- **Enhanced Stock Validation**
  - Improved stock validation and item handling in cart and selection dialogs
  - Better error handling for stock-related operations

### Changed
- **RTL/LTR Support Improvements**
  - Enhanced RTL support for TextInput components with better layout alignment
  - Improved InvoiceDetailDialog RTL/mobile support with currency formatting
  - Standardized invoice status colors for both LTR and RTL layouts
  - Fixed RTL support for resizing behavior in POSSale component
  - Adjusted cache tooltip positioning and styling for RTL direction in POSHeader

- **Language Switcher UX**
  - Moved language switcher to user menu on mobile for a more compact header
  - Improved button and dropdown styles for better UI consistency

- **Serial Number Management**
  - Enhanced serial number management in POS for better tracking and selection

- **Layout and Spacing Improvements**
  - Refactored layout and spacing across UserMenu, POSHeader, ItemsSelector, and POSSale components
  - Improved overall UI consistency throughout the application

### Fixed
- **Dependency Updates**
  - Fixed frappe-ui dependency version format in package.json

- **POS Settings Configuration**
  - Removed problematic autoname field from POS settings configuration

- **Arabic Translations**
  - Updated Arabic translations for improved clarity and accuracy
  - Enhanced Arabic translations for invoices and item sorting functionality

## [1.9.0] - 2025-11-23

### Added
- **Country Code Selector for Customer Phone Numbers**
  - Added country code selector with flag icons for customer phone input
  - Visual country flag display for better user experience
  - Support for international phone number formats
- **Invoice Detail View**
  - Implemented comprehensive invoice detail view with proper API endpoints
  - Enhanced invoice information display and navigation
- **User Profile Management**
  - Added user profile image display in POS header
  - Implemented reactive user data management system
  - Real-time user information updates

### Changed
- **Print Functionality**
  - Updated print endpoint to use printview for better browser compatibility
  - Improved cross-browser printing experience
- **Node.js Version Update**
  - Updated Node.js version to 20 in CI workflow for better performance and security

### Fixed
- **Warehouse Availability Check**
  - Added warehouse availability check for out-of-stock items
  - Prevents selection of items not available in selected warehouse
- **Disabled Items Filtering**
  - Filter disabled items from Items Selector and search results
  - Only show active items available for sale
- **Customer API**
  - Fixed indentation in customer API for better code readability
  - Load all customers without hardcoded limit for better scalability
- **Return Invoice Dialog**
  - Enhanced return invoice dialog layout and status display
  - Adjusted dialog sizes for better UX across different screen sizes
  - Improved mobile responsiveness for return invoice dialog
- **Shift Dialog Navigation**
  - Navigate to POSSale when shift dialog is closed via X button
  - Better user flow when dismissing shift dialog
- **User Authentication Race Condition**
  - Resolved race condition where user appears as Guest after login
  - Fixed authentication state synchronization issues
- **Automatic Offer Validation**
  - Added automatic offer validation and removal when cart conditions change
  - Ensures promotional offers remain valid based on current cart state
- **Login Error Messages**
  - Show descriptive error message when inputting wrong credentials
  - Navigate to /pos when clicking cancel button of ShiftDialog

### Improved
- **Return Invoice UI**
  - Extracted payment icon utility for better code reusability
  - Improved return invoice UI consistency and styling
- **Cart UX Improvements**
  - **Customer Section:**
    - Added quick customer creation button next to search input
    - Large touch-friendly button (44px+) with user-plus icon
    - Improved search input with better sizing and rounded corners
    - Professional customer card design with gradient avatar
  - **Empty Cart Quick Actions:**
    - Implemented 2x3 grid with 6 action buttons
    - Quick access to: View Shift, Draft Invoices, Invoice History, Return Invoice, Close Shift, Create Customer
    - Icon backgrounds with subtle hover effects
    - Touch-friendly sizing meeting accessibility standards
  - **Cart Items Section:**
    - Relocated Offers & Coupon buttons to dedicated section below customer bar
    - Larger buttons with improved styling and badge visibility
    - Better spacing and padding throughout
  - **Action Buttons:**
    - Checkout and Hold Order now side-by-side (50/50 width)
    - Saves ~70px vertical space for more cart visibility
    - Consistent sizing and rounded styling
  - **Touch & Mobile Improvements:**
    - All buttons meet 44px+ minimum touch target
    - Increased padding and better text sizes
    - Consistent rounded styling and proper hover/active states

### Removed
- **POS Profile Feature Cleanup**
  - Removed create_pos_invoice_instead_of_sales_invoice feature from POS Profile
  - Simplified POS Profile configuration

## [1.8.0] - 2025-11-17

### Added
- **User-Controlled Sorting UI**
  - Added interactive sort dropdown with adjustments icon next to view controls
  - Toggle-based sorting: click to cycle between ascending/descending/none
  - Sort by name, quantity, item group, price, and item code
  - Visual feedback with active state icons and tooltips
  - Conditional sorting: only sorts when user explicitly triggers
  - Easy to extend with new sort fields
- **First/Last Page Navigation**
  - Added First/Last page navigation buttons to both grid and list views
  - First button (« on mobile) jumps to page 1
  - Last button (» on mobile) jumps to last page
  - Buttons disabled when already on first/last page

### Changed
- **Payment Methods Preloading**
  - Payment methods now always load at application startup
  - Ensures payment modes are available for offline mode
  - Removed conditional cache check that could skip loading
  - Added comprehensive logging for payment methods caching
  - Better offline reliability for payment processing

### Fixed
- **Payment Dialog UX Improvements**
  - Fixed payment amount increment step from 0.01 to 5 for better user experience
  - Changed increment applies to both payment entry inputs and custom amount fields
  - More logical increments for typical payment amounts
- **Payment Dialog Layout**
  - Fixed button alignment in payment dialog footer
  - All action buttons now appear on the same row
  - "Clear All" button positioned on left, action buttons on right
  - Improved visual consistency and professional appearance
- **Print Format Discount Display**
  - Fixed print format condition to handle negative discount_amount values
  - Changed condition from `> 0` to checking if discount exists
  - Added absolute value filter for correct display regardless of sign
  - Fixed issue where Frappe's print pipeline negates discount_amount causing display failure
- **Pagination Display Logic**
  - Fixed "All items loaded" message to only show on last page or when all items fit in one page
  - Previously showed incorrectly on first page
- **Browser Compatibility**
  - Fixed "crypto.randomUUID is not a function" error in POS Events Store
  - Implemented multi-tier UUID generation strategy for older browsers
  - RFC4122 v4 compliant fallback using Crypto API and Math.random()
  - Support for globalThis, window.crypto, and legacy environments

### Improved
- **Shift Closing Dialog Performance & Accessibility**
  - Fixed hideExpectedAmount reactivity bug using storeToRefs
  - Added comprehensive prop validation with type checking
  - Converted template function calls to computed properties for better performance
  - Extracted complex nested conditions to readable computed properties
  - Added ARIA labels for screen readers and keyboard navigation
  - Improved error handling with user-friendly messages and dismiss action
  - Added loading states and input validation
- **Item Sorting Implementation**
  - Refactored from 265 lines of repetitive code to 78 lines using v-for loop
  - 70% code reduction in dropdown implementation
  - Extracted sort configuration into SORT_OPTIONS and SORT_ICONS constants
  - O(n log n) sorting only on user action, not every render
  - Improved maintainability: new sort options require single array entry
- **Quantity-Based Sorting**
  - Items sorted by stock quantity in descending order (highest first)
  - Out-of-stock items automatically move to the bottom
  - Uses JavaScript's native Timsort algorithm for optimal performance
  - O(n log n) worst case, O(n) best case for nearly-sorted data
  - Performance: 100 items ~1ms, 500 items ~3ms, 1000 items ~5ms
  - Works for regular stock items and Product Bundles
- **Bundle Stock Display**
  - Show stock badge only for stock items and bundles
  - Display "N/A" for non-stock items in list view
  - Add bundle-specific UOM label in tooltips
  - Skip validation for batch/serial items (handled in dialog)
  - Differentiate error messages between bundles and regular items

## [1.7.1] - 2025-11-13

### Added
- **Workspace Reinstallation Migration**
  - Added migration hook to automatically reinstall workspace with latest configuration
  - Dynamic auto-discovery of all workspace JSON files in the workspace directory
  - Ensures workspace updates are applied during app upgrades
  - Comprehensive error handling and logging for workspace operations
- **Community Support Enhancement**
  - Added Telegram community link for real-time user communication and support
  - Reorganized Support & Community section in README for better visibility

### Fixed
- **Workspace Configuration**
  - Resolved workspace URL link validation error
  - Removed problematic Start POS URL link from workspace links section
  - URL links now properly supported only in shortcuts section

## [1.7.0] - 2025-11-11

### Added
- **Proactive Filter-Aware Caching with Real-time Sync**
  - Filter-aware caching strategy that checks POS Profile item group filters before loading
  - Fetches and caches ONLY items from filtered groups (90% reduction in data transfer)
  - Real-time cache synchronization via Socket.IO when POS Profile changes
  - Smart delta calculation for surgical cache updates (added/removed groups)
  - No manual cache clearing or page reload required
  - Transaction batching in offline worker (10x performance boost)
  - Query result caching with LRU eviction (5x faster repeated queries)
  - Index-optimized IndexedDB operations
  - Circuit breaker pattern for fault tolerance with exponential backoff retry
- **Free Items Support for Promotional Offers**
  - Added processFreeItems() to handle free item quantities from backend
  - Display free item badge (+X FREE) in cart UI
  - Include free items in total quantity count
  - Minimum quantity validation for offer eligibility
  - Reactive offer eligibility based on cart changes
- **Professional Documentation Enhancement**
  - Added 5 high-quality screenshots showcasing POS features
  - Created animated sales cycle GIF demonstrating complete workflow
  - Enhanced README with visual elements and comprehensive documentation

### Fixed
- **Item Group Filter and Toast Notifications**
  - Fixed empty items display when updating item group filters
  - Added forceServerFetch parameter to bypass cache and fetch fresh data
  - Migrated from frappe-ui toast to custom useToast composable
  - Reduced notification noise by removing low-value success notifications
  - Kept critical error and warning notifications only
- **IndexedDB and Caching Issues**
  - Fixed item_prices IndexedDB constraint violations
  - Added default "Standard" price_list for items missing one
  - Graceful error handling with individual record recovery
  - Fixed Dexie transaction API syntax

### Changed
- **Offers Module Refactoring**
  - Refactored offers.py with type hints and data classes
  - Removed unused coupon functions and pos_offer references
  - Fixed database column checks in promotions.py

## [1.6.1] - 2025-11-08

### Fixed
- **Tax-Inclusive Calculation**
  - Fixed issue where tax amounts were incorrectly shown as discounts in tax-inclusive mode
  - Frontend now sends correct gross amount (after discount, before tax extraction) to ERPNext
  - Proper tax calculation based on included_in_print_rate flag
  - Fixed both scenarios: items without discounts and items with discounts

## [1.6.0] - 2025-11-07

### Added
- **Overdue Invoice Status Support**
  - Added Overdue status filter with warning icon in Invoice Management
  - Overdue invoices now clearly identified with red styling
  - Separate filter button for quick access to overdue invoices
  - Added Overdue status to invoice filters component
- **Payment Source Audit Trail**
  - Payment history now shows source (POS vs Back Office) for better tracking
  - Differentiate between POS-created payments and back-office Payment Entries
  - Enhanced payment cards with color-coded source labels (blue for Back Office)
  - Added posting date to payment history for complete audit trail

### Changed
- **Time and Date Formatting**
  - Improved time formatting to handle both Date objects and time strings (HH:MM:SS format)
  - Standardized date format to DD/MM/YY across all invoice displays
  - Enhanced `formatTime()` composable with better string parsing
  - Added comprehensive JSDoc documentation for formatter functions
- **Status Display Refactoring**
  - Consolidated status display with reusable helper functions (`getStatusLabel`, `getStatusClass`)
  - Consistent status styling across all invoice components
  - Status labels now use proper terminology ("Partially Paid" instead of "Partly Paid")

### Improved
- **Backend Performance & Architecture (partial_payments.py)**
  - **Critical N+1 Query Fix**: Reduced payment history queries from O(n) to O(1) using batch fetching
  - **48x Performance Improvement**: Optimized invoice list loading with batch queries
  - Added company filter to Payment Ledger queries for multi-company performance (10-100x faster)
  - Implemented optional metadata fetching for 2x faster dashboard views
  - SQL queries now use COALESCE for NULL safety and proper aggregation
- **Security & Validation**
  - Comprehensive input validation on all API endpoints
  - POS Profile and Mode of Payment existence validation
  - String length limits to prevent DoS attacks
  - Query limit caps to prevent resource exhaustion (max 500 invoices)
  - Payment account validation before Payment Entry creation
- **Business Logic Validations**
  - Payment date cannot be before invoice date
  - Invoice state validation (submitted, not cancelled)
  - Total payment amount validation across multiple payments
  - Currency consistency checks
  - Amount tolerance for floating-point comparisons (0.01)
- **Error Handling & Reliability**
  - Transactional rollback for atomic payment operations
  - Automatic cancellation of partially-created payments on failure
  - Structured error logging with full context for debugging
  - Graceful degradation when payment metadata unavailable
  - Missing Payment Entry detection and logging
- **Code Quality & Maintainability**
  - Added constants and Enum for configuration (PaymentSource, AMOUNT_TOLERANCE, limits)
  - Comprehensive documentation with docstrings for all functions
  - Full type hints throughout Python API (typing.Dict, List, Optional)
  - Inline comments explaining business logic and ERPNext concepts
  - Performance notes for critical operations
  - Usage examples in docstrings

### Technical Details
- Payment Ledger now used as single source of truth for all payment tracking
- Batch fetching eliminates N+1 query problem in `get_payment_history()`
- Added `include_metadata` parameter for performance optimization
- Error recovery with automatic rollback on Payment Entry creation failure
- Module docstring with architecture explanation and best practices

### Performance Metrics
- Payment history for invoice with 10 payments: 21 queries → 3 queries (7x faster)
- Load 50 partial invoices: 2,550+ queries → 53 queries (48x faster)
- Summary statistics: O(n) → O(1) (constant time)
- Multi-company Payment Ledger query: 100x+ faster with proper indexing

## [1.5.0] - 2025-11-06

### Added
- **Default Customer Auto-Loading**
  - New `get_default_customer` API endpoint in POS Profile
  - Automatically loads default customer when POS opens if configured in POS Profile
  - Customer appears in cart immediately without manual selection
  - Maintains proper customer object structure matching manual selection

### Fixed
- **Original Price Display in Receipts and UI**
  - Fixed discount handling to preserve original `price_list_rate` in both UI and created invoices
  - Receipts now clearly show: quantity × original price = subtotal, then discount line, then final total
  - Backend receives correct net rate for accurate invoice totals
  - Print format updated to 80mm thermal receipt size instead of A4
  - Discount percentages now display with 2 decimal precision (was showing many decimal places)
  - Added comprehensive JSDoc documentation for pricing and discount calculation logic

### Changed
- **Dependency Version Pinning**
  - Pinned Vue version to exact 3.5.13 (removed caret) for better stability and reproducible builds

### Improved
- **Edit Item Dialog Decimal Quantity Support**
  - Quantity field now accepts decimal values (e.g., 0.5, 1.25, 2.75) matching cart behavior
  - Added smart step increment/decrement based on current quantity value
  - Improved input handling allowing free editing with validation only on blur
  - Supports very small quantities down to 0.0001
  - Added mobile-friendly decimal keyboard input mode
- **Currency Formatting in Edit Item Dialog**
  - Replaced raw currency codes (SAR, EGP, etc.) with proper currency symbols
  - All amounts now use consistent formatCurrency utility across the dialog
  - Rate field prefix displays currency symbol instead of code
  - Subtotal, discount, and total now properly formatted with locale support

## [1.4.0] - 2025-11-06

### Fixed
- **Item Query Function Whitelisting**
  - Fixed "Function not whitelisted" error when adding Tax Rules
  - Added `@frappe.whitelist()` decorator to `item_query` function
  - Parse JSON filters parameter when called from frontend
  - Remove mandatory company validation to allow global items
  - Set `custom_company` to empty string for new items without company
  - Fix demo data setup which creates items without company
  - Enabled global item selection across POS profiles
- **Mobile UI Layout**
  - Make footer fixed at bottom to prevent scrolling issues on mobile
  - Add responsive column widths to list view for better mobile experience
  - Fix vertical scrolling in ItemsSelector with proper min-height constraints
  - Move status messages inside table rows to span full width
  - Adjust floating cart button position to sit above fixed footer
  - Optimize column sizing: mobile (120px name, 70px rate/qty), tablet (180px), desktop (200px)

## [1.3.0] - 2025-11-05

### Added
- **BrainWise Branding API**
  - Implemented secure branding configuration API with validation
  - Centralized branding management system
- **POS Profile Custom Fields**
  - Added "Cash Mode of Payment" field to specify default cash payment method
  - Added "Block Sale Beyond Available Qty" field for stock control
  - Added "Allow Delete Draft Invoices" field for draft management permissions
- **Saudi Riyal Font Support**
  - Updated CSS to properly render Saudi Riyal currency symbol (ر.س)
  - Improved font rendering for Arabic text

## [1.2.0] - 2025-11-04

### Added
- **CSRF Token Synchronization**
  - Implemented CSRF token sync with offline worker for enhanced security
  - Ensures secure API calls from background workers
- **POSNext Workspace Configuration**
  - Added workspace links for enhanced navigation
  - Improved accessibility to POS features

### Changed
- **Project Documentation**
  - Updated project references for clarity and consistency
  - Improved inline documentation across codebase

### Fixed
- **Cart Data Processing**
  - Use `toRaw()` to prevent stale cached quantities in invoice data
  - Ensures fresh data is always used in calculations
- **Header Layout**
  - Removed `overflow-x-hidden` class from POSHeader for improved responsiveness

## [1.1.1] - 2025-10-29

### Added
- **Payment Dialog: Customer Credit/Outstanding Balance Display**
  - Real-time customer balance display with color-coded indicators
  - Green indicator for available credit
  - Red indicator for outstanding balance (amount owed)
  - Gray indicator for zero balance
  - Comprehensive balance information showing total outstanding, total credit, and net position
- **New API Endpoint: `get_customer_balance`**
  - Returns detailed customer balance including total outstanding, total credit, and net balance
  - Calculates from Sales Invoices and Payment Entries
  - Supports company-specific filtering
- **Payment Dialog: Dynamic Button States**
  - "Pay on Account" button automatically disables when payment entries are added
  - Button re-enables when all payments are removed
  - Prevents mixing regular payments with credit sales

### Changed
- **Payment Dialog Layout Reorganization**
  - Information section moved to top (payment summary, customer credit, discount, payment breakdown)
  - All payment action buttons consolidated at bottom
  - Clear visual separation between information and actions
  - "Pay on Account" button matches "Complete Payment" button styling
  - Button color scheme changed to warm orange tones (orange-600 enabled, orange-400 disabled)
- **Customer Credit Display**
  - Now fetches both available credit sources and overall balance
  - Shows comprehensive credit position instead of just available credit
  - Displays appropriate message based on balance status
- Payment action buttons positioned in dialog footer for better UX

### Fixed
- **Critical: Double discount bug** - Discounts were being applied twice (once in item rate, once in total calculation)
  - Frontend now correctly uses `price_list_rate` for subtotal calculations
  - Backend reverse-calculates `price_list_rate` from discounted rate to prevent double application
  - Example: Item with 10% discount now correctly shows 90.00 instead of 81.00
- **Customer credit not displaying correctly** - Credit was only showing available credit, not outstanding balance
- **"Disable Rounded Total" setting not working** - Backend was checking POS Profile instead of POS Settings
- **ReferenceError: couponCode is not defined** - Fixed undefined couponCode error in posCart.js when re-applying offers
  - Changed reference from non-existent `couponCode.value` to `appliedCoupon.value?.name`
- Subtotal calculation now uses original price before discount (fixes display inconsistency)
- "Pay on Account" button styling now matches other action buttons

### Improved
- Improved discount calculation logic with comprehensive documentation
- Added validation to prevent invalid discount percentages (now clamped to 0-100%)
- Enhanced error handling for rounding setting retrieval
- Added data integrity checks (price_list_rate must be >= rate)
- Added detailed inline documentation for discount calculation flow
- Code cleanup with better comments explaining critical logic
- Separated discount calculation into clearly documented sections
- Payment dialog now provides clearer visual feedback for button states

## [1.1.0] - 2025-10-28

### Added
- Real-time settings updates without page reload using Pinia event system
- Event-driven architecture for settings changes (pricing, sales operations, display)
- Missing fields to POS Settings DocType: `allow_user_to_edit_item_discount` and `disable_rounded_total`
- Settings event listeners in POSSale component for immediate UI updates
- Display settings change detection and event emission
- Toast notifications for settings changes to provide user feedback
- Comprehensive CHANGELOG.md following Keep a Changelog format

### Changed
- Settings now update immediately in all components without requiring page refresh
- POS Settings store now includes `reloadSettings()` method for forced refresh
- Event detection system now includes all pricing and display fields

### Fixed
- "Allow Item Discount" setting not persisting to database
- "Disable Rounded Total" setting not persisting to database
- Settings reverting to defaults after page refresh

## [1.0.2] - 2025-10-28

### Added
- App version display in POS header with enhanced styling
- UOM pricing logic with conversion factor support

### Changed
- Enhanced POS header to display current application version
- Updated UOM pricing calculations to account for conversion factors

## [1.0.1] - 2025-10-27

### Added
- Invoice filtering logic and store management
- Partial Payments feature in POS
- Stock validation and event-driven settings management
- Word-order independent search for cached items
- Referral code management with validation and coupon generation
- Fuzzy word-order independent item search
- Periodic stock sync functionality
- Performance optimizations for low-end devices
- Developer tooling for debugging

### Changed
- Improved search functionality with fuzzy matching and relevance scoring
- Enhanced offline mode and UI responsiveness
- Optimized ItemsSelector component for better performance
- Improved list view functionality

### Fixed
- Stock badge synchronization issue
- Stock reservations preservation during refresh
- Warehouse change detection
- Logger.success error in Web Worker context
- High-priority performance and memory issues

## [1.0.0] - Initial Release

### Added
- Core POS functionality
- Offline mode support
- Invoice management
- Customer management
- Item search and selection
- Payment processing
- Shift management
- Stock tracking

[Unreleased]: https://github.com/BrainWise-DEV/POSNext/compare/v3.0.0...HEAD
[3.0.0]: https://github.com/BrainWise-DEV/POSNext/compare/v2.0.0...v3.0.0
[2.0.0]: https://github.com/BrainWise-DEV/POSNext/compare/v1.17.0...v2.0.0
[1.17.0]: https://github.com/BrainWise-DEV/POSNext/compare/v1.16.0...v1.17.0
[1.16.0]: https://github.com/BrainWise-DEV/POSNext/compare/v1.15.0...v1.16.0
[1.15.0]: https://github.com/BrainWise-DEV/POSNext/compare/v1.14.0...v1.15.0
[1.14.0]: https://github.com/BrainWise-DEV/POSNext/compare/v1.13.0...v1.14.0
[1.13.0]: https://github.com/BrainWise-DEV/POSNext/compare/v1.12.0...v1.13.0
[1.12.0]: https://github.com/BrainWise-DEV/POSNext/compare/v1.11.0...v1.12.0
[1.11.0]: https://github.com/BrainWise-DEV/POSNext/compare/v1.10.0...v1.11.0
[1.10.0]: https://github.com/BrainWise-DEV/POSNext/compare/v1.9.0...v1.10.0
[1.9.0]: https://github.com/BrainWise-DEV/POSNext/compare/v1.8.0...v1.9.0
[1.8.0]: https://github.com/BrainWise-DEV/POSNext/compare/v1.7.1...v1.8.0
[1.7.1]: https://github.com/BrainWise-DEV/POSNext/compare/v1.7.0...v1.7.1
[1.7.0]: https://github.com/BrainWise-DEV/POSNext/compare/v1.6.1...v1.7.0
[1.6.1]: https://github.com/BrainWise-DEV/POSNext/compare/v1.6.0...v1.6.1
[1.6.0]: https://github.com/BrainWise-DEV/POSNext/compare/v1.5.0...v1.6.0
[1.5.0]: https://github.com/BrainWise-DEV/POSNext/compare/v1.4.0...v1.5.0
[1.4.0]: https://github.com/BrainWise-DEV/POSNext/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/BrainWise-DEV/POSNext/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/BrainWise-DEV/POSNext/compare/v1.1.1...v1.2.0
[1.1.1]: https://github.com/BrainWise-DEV/POSNext/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/BrainWise-DEV/POSNext/compare/v1.0.2...v1.1.0
[1.0.2]: https://github.com/BrainWise-DEV/POSNext/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/BrainWise-DEV/POSNext/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/BrainWise-DEV/POSNext/releases/tag/v1.0.0
