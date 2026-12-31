# Display variants directly in POSNext

Open **Settings → Stock Management → Item Display**, enable **Show Variants as Items**, and click **Save Changes**. Close Settings and refresh the items list.

- Enabled: individual variants appear with their own item code, price, and warehouse quantity; parent templates are hidden.
- Disabled (default): templates appear and selecting one opens the variant selector. Standalone items remain available in both modes.

The option is saved per POS Profile using the existing POS Settings field. It is also available in the back-office POS Settings form under Display Settings. Existing browsing, search, item counts, and offline filtering use the same saved mode.

Changing this option does not modify items, stock, prices, or cart lines. Offline terminals need to have synced the required items before browsing them offline.
