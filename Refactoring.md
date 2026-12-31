# POS Next checkout refactoring

Status on 2026-11-29, branch `fix/checkout-reliability`.

This document explains what changed in the POS checkout, what is still to do, and how the Business
team can test it by hand. It is written for readers who are not developers.

## In short

- The checkout is safer against duplicate sales, lost connections and double presses of Pay.
- The server no longer trusts invoice data sent back by the browser at the moment of submission.
- POS Next no longer has its own stock check. ERPNext's standard check decides.
- Cashiers work under their normal Frappe permissions. Hidden permission bypasses were removed.
- Unused server functions were removed, including one that let any user delete draft invoices.
- Checkout speed is unchanged. The data sent over the network per sale dropped by about 95%.

## Completed work

### 1. Reliability of the checkout

| Area | What it does now |
|---|---|
| One sale per checkout | Every checkout carries a key. If the same checkout reaches the server twice (double press, retry, slow network), the server returns the first sale and does not create a second one. |
| One draft per cart | Pressing Pay again on the same unchanged cart reuses the same draft invoice. |
| Unknown outcome | When the connection drops during payment, the POS no longer guesses. It remembers the attempt, asks the server what happened, and shows a banner when the earlier sale went through. |
| Two tabs | Two browser tabs of the same cashier and shift cannot run a checkout at the same time. |
| Edited cart | If the cart was edited after a failed attempt and the server says "this sale already exists", the POS compares totals and warns when they differ. |
| Error messages | Errors are sorted into "the sale was not saved" and "we do not know yet", so the cashier is not told to retry when a retry could duplicate a sale. |
| Returns | Two returns of the same invoice are processed one after the other, and each is checked against what was really returned so far. |
| Refunds | The POS sends refund amounts as positive numbers. ERPNext stores them with the correct sign. |
| After the sale | The success screen appears first. Stock refresh and history update happen after it. Printing uses the answer of the sale itself. |

### 2. Simpler checkout, closer to standard ERPNext

- **Name only at submission.** Step 1 saves the draft and returns its name and totals. Step 2 sends
  only that name, and the server loads the draft itself. A browser cannot change the customer, the
  prices, the totals or the payments at submission.
- **Payments.** A POS sale carries its payment lines inside the invoice. ERPNext posts stock, income
  and payment together when the invoice is submitted. This is ERPNext's standard POS method and it
  was kept.
- **Stock.** POS Next's own stock check was removed. ERPNext refuses a sale that would make stock
  negative, unless negative stock is allowed in Stock Settings or on the Item.
- **Permissions.** The checkout runs under the cashier's own role (POSNext Cashier). Reading one
  invoice (`get_invoice`) now checks read permission, which it did not do reliably before.
- **Manual price edits.** The audit note for a manually edited price is now recorded by the server
  when the sale is submitted. It needs one new hidden field on Sales Invoice.

### 3. Removed server functions

| Removed | Why |
|---|---|
| `cleanup_old_drafts` | It let any logged-in user delete draft POS invoices without delete permission. There is no automatic draft cleanup any more. |
| `validate_cart_items` and the custom stock helpers | Nothing in the POS screen called it, and ERPNext already checks stock. |
| `get_draft_invoices`, `delete_invoice`, `get_invoice_for_return`, `search_invoices_for_return` | Nothing in the POS screen called them. |

### 4. Automated tests

Results of the last full run on the test site (`main`):

| Suite | Result |
|---|---|
| Server tests | 23 modules, 297 tests, all passing |
| POS screen tests | 57 files, 434 tests, all passing |
| Code style checks (pre-commit) | Passing on the changed files |

The server tests sell real stock through the real checkout and read back the stock ledger and the
accounting entries. They cover sales, returns, credit sales, partial payments, bundles, promotions,
coupons, permissions, retries and offline sync.

### 5. Measured effect

Measured on the test site with a 20-line cart:

| Measure | Before | After |
|---|---|---|
| Data sent per sale | about 115 KB | about 5.8 KB |
| Server time per sale | about 700 ms | about 700 ms (no real change) |
| Database statements per sale, negative stock not allowed | 1,349 | 1,325 |
| Database statements per sale, negative stock allowed | 1,265 | 1,265 |

The work made the checkout safer and simpler. It did not make the server faster.

## Behavior changes to know about

1. **Out-of-stock message appears at payment.** The sale is refused when the invoice is submitted,
   with ERPNext's own message ("X units of Item ... needed in Warehouse ..."). Before, POS Next
   refused a little earlier with its own message. Nothing is posted in either case.
2. **Draft invoices are not deleted automatically.** A checkout that fails or is abandoned after the
   draft was saved leaves a draft Sales Invoice. Someone has to review and delete these by hand. To
   find them: Sales Invoice list, filter Status = Draft and Is POS = Yes.
3. **The profile option "block sale beyond available quantity" does not allow negative stock by
   itself.** It never did on the server. Negative stock is controlled by Stock Settings (which the
   POS Settings switch "Allow Negative Stock" changes) and by the Item.
4. **A user without read permission on Sales Invoice can no longer open an invoice in the POS.**
5. **Permission errors show Frappe's standard message**, not a POS Next message.
6. **A draft that was deleted by hand while the cashier still has the cart open** is created again
   once when the cashier presses Pay. The cashier should not notice anything.

## Before going live

- **Run `bench migrate` on every site.** It adds the hidden field `pos_manual_rate_edits` on Sales
  Invoice. Without it, manual price edits are not written to the audit note.
- **Build the POS frontend** (`bench build --app pos_next`). The built files are not stored in the
  repository. An old build still calls the removed draft cleanup when the cart is cleared; that call
  fails silently, with no effect on the cashier.
- **POSNext Promotions app.** A related fix (one-time-per-customer offers) was made in the separate
  `posnext_promotions` repository. It is not part of this branch and is deployed separately.

## Pending work

### Server functions not reviewed yet

| Function | Used by |
|---|---|
| `check_offline_invoice_synced` | The "earlier sale" banner and offline sync |
| `get_invoices` | Invoice history (already tested, needs a short final check) |
| `get_returnable_invoices`, `search_invoice_by_number`, `check_invoice_return_validity`, `prepare_return_invoice` | The return dialog |
| `validate_return_items` | Only a test uses it. Decision needed: remove or keep. |

### Open decisions

- The branch `sec/all-security-hardening` changed two of the removed functions. Merging it will
  conflict with their removal.
- Offline sync and returns still send a whole cart to the server in one request. Which fields that
  request may set is not restricted yet.
- The return dialog still sends item quantities as negative numbers.
- Role definitions need a cleanup (for example, the role "POS Next Sync Agent" is not defined
  anywhere).
- The shift closing function that deletes a shift's unprinted drafts still uses an old query style
  and has not been reviewed.
- An unused "save draft" function remains in the POS screen code.
- The Sales Order path of the checkout was not traced.

### Not started

Blocking a checkout until an unknown outcome is resolved, a supervisor override, a server-side
"cancel this attempt" marker, and a separate invoice numbering per till were discussed and are not
built.

## Manual testing guide for the Business team

Use a test site with real-looking data: at least one POS Profile, an open shift, a cashier user with
the POSNext Cashier role, items with known stock, and one item with no stock.

For every sale, check three things afterwards in ERPNext:
- the Sales Invoice is Submitted and its status is right (Paid, Unpaid, Credit Note Issued);
- the stock of each item went down (or up, for a return) by the sold quantity;
- the accounting entries of the invoice balance (General Ledger view).

### A. Everyday sales

| # | Steps | Expected result |
|---|---|---|
| A1 | Add 3 items, press Pay, pay the full amount in cash. | One invoice, status Paid. Stock reduced. Receipt prints as before. |
| A2 | Sell with two payment methods (for example cash and card). | One invoice with two payment lines. Each amount is in the right account. |
| A3 | Pay more than the total in cash. | Change is shown and recorded as before. |
| A4 | Sell a large cart (20 items or more). | Same result, no visible slowdown. |
| A5 | Sell with an invoice discount and with a line discount. | Totals match what the screen showed. |
| A6 | Edit a price by hand (if your profile allows it) and complete the sale. | The invoice has one note recording the price edit. No note exists before the sale is completed. |

### B. Stock (retest carefully, this changed)

| # | Steps | Expected result |
|---|---|---|
| B1 | With negative stock not allowed, try to sell more than the available quantity. | The sale is refused at payment with an "Insufficient Stock" message naming the item and warehouse. No stock or accounting entry is created. |
| B2 | Same as B1, but the item appears on two lines whose sum is more than the stock. | Refused, same message. |
| B3 | Turn on "Allow Negative Stock" in POS Settings, then repeat B1. | The sale goes through and stock becomes negative. |
| B4 | Turn the setting off again and mark one Item as "Allow Negative Stock". Oversell that item. | The sale goes through for that item only. |
| B5 | After B1, reduce the quantity and press Pay again. | The sale completes. Only one invoice exists for it. |

### C. Retries, double presses and lost connections (retest carefully)

| # | Steps | Expected result |
|---|---|---|
| C1 | Press the final payment button twice quickly. | One invoice only. |
| C2 | Start a payment, then cut the network before it finishes (unplug or switch off Wi-Fi). Reconnect. | The POS does not say the sale failed. It shows a banner about the earlier sale and, after checking, says whether it went through. No duplicate invoice. |
| C3 | After C2, press "Check again" on the banner. | The banner reports the invoice number if the sale went through. |
| C4 | After a failed payment, change the cart (add an item) and pay again. | One invoice for the new cart. If the POS warns that an earlier invoice with a different total exists, check Invoice History before continuing. |
| C5 | Open the POS in two browser tabs with the same user and shift. Start a payment in one and try to pay in the other. | The second tab does not process a checkout at the same time. |
| C6 | Reload the page in the middle of a payment. | After reload the POS still knows about the attempt and reports its result. |

### D. Held invoices and clearing the cart

| # | Steps | Expected result |
|---|---|---|
| D1 | Add items and hold the invoice. Open it again and pay. | Works as before. One invoice. |
| D2 | Hold an invoice, then delete it from the held list. | It disappears from the list. Nothing appears in ERPNext, because held invoices live only in the browser. |
| D3 | Clear a cart. | The cart empties immediately. |
| D4 | Cause a failed payment (for example B1) and then clear the cart. Look at the Sales Invoice list filtered by Draft and Is POS. | A draft from the failed payment is there. It is no longer deleted automatically. Report how many of these you see during testing. |

### E. Returns and refunds (retest carefully)

| # | Steps | Expected result |
|---|---|---|
| E1 | Return a full invoice and refund in cash. | A return invoice is created. Stock comes back. The original invoice shows Credit Note Issued. The refund amount is recorded as money going out. |
| E2 | Return part of an invoice, then return the rest later. | Both returns succeed. Together they equal the sold quantity. |
| E3 | Try to return more than what remains. | Refused. |
| E4 | Press the return button twice quickly. | One return only. |
| E5 | Return an invoice that was paid with customer wallet or credit, if you use these. | The wallet or credit balance is restored as before. |
| E6 | Try to return an invoice older than the allowed return period. | Refused with the usual message. |

### F. Credit, wallet, write-off

| # | Steps | Expected result |
|---|---|---|
| F1 | Make a credit sale (pay on account) with a profile that allows it. | Invoice status Unpaid, full amount outstanding on the customer. |
| F2 | Try F1 with a profile that does not allow credit sales. | Refused. |
| F3 | Pay part of an invoice now and leave the rest on account. | Paid and outstanding amounts are correct. |
| F4 | Pay an invoice using the customer's existing credit. | The credit is reduced by the amount used. |
| F5 | Use a small write-off within the profile's limit, then try one above the limit. | The first is accepted, the second is refused. |

### G. Promotions and coupons

| # | Steps | Expected result |
|---|---|---|
| G1 | Sell items that trigger a promotion. | Discount or free item applied as before. |
| G2 | Use a valid coupon. | Applied. Its usage count goes up by one after the sale. |
| G3 | Start a sale with a coupon, make the payment fail, then complete it. | The coupon usage goes up by one only. |
| G4 | Use a one-time-per-customer offer twice for the same customer. | The second time it is not applied. |

### H. Offline

| # | Steps | Expected result |
|---|---|---|
| H1 | Go offline, make two sales, go back online and let them sync. | Two invoices are created, each once. |
| H2 | Sync the same offline sale twice (for example by reloading during sync). | Still one invoice. |
| H3 | Make an offline sale for more than the available stock, with negative stock not allowed, then sync. | That sale is not created on the server and the sync reports a stock error. Note what the POS shows for it and whether the sale stays in the offline queue. |

### I. History, printing and permissions

| # | Steps | Expected result |
|---|---|---|
| I1 | Open Invoice History and open one invoice. | Items and payments are shown. |
| I2 | Reprint an invoice from history. | Prints as before. |
| I3 | Log in as a user without the cashier role and try to open the POS and view an invoice. | Access is refused. |
| I4 | As a cashier, complete a normal sale, a return and a credit sale. | All work without an administrator role. |
| I5 | Close the shift. | Totals per payment method match the sales and returns made in the tests. |

### What to report

For any problem, please note the invoice number (if one was created), the time, the cashier, what
you pressed, and the exact message on screen. Pay special attention to:

- any case where one checkout produced two invoices, or none while money was taken;
- stock or accounting figures that do not match the sale;
- a cashier blocked by a permission message during normal work;
- how many draft POS invoices accumulate, since they are now cleaned up by hand.
