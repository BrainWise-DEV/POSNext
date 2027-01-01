import { describe, expect, it } from "vitest";
import { execFileSync } from "node:child_process";
import { resolve } from "node:path";
import fixture from "../../../../../pos_next/pos_next/utils/tests/offline_identity_fixture.json";
import { createSaleIdentity, identityHash, normalizeSaleNumber, saleFacts, verifySaleIdentity } from "../identity";

describe("offline sale identity", () => {
	it("normalizes the shared decimal edge cases", () => {
		for (const { value, text } of fixture.numbers) expect(normalizeSaleNumber(value)).toBe(text);
	});

	it("matches Python for 5,000 seeded numbers and 300 seeded invoices", () => {
		let seed = 0x6019ef57;
		const next = () => (seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0);
		const randomNumber = () => (next() & 1 ? -1 : 1) * (next() / 0xffffffff) * 10 ** (next() % 30 - 10);
		const numbers = Array.from({ length: 5000 }, randomNumber);
		const sales = Array.from({ length: 300 }, (_, index) => ({
			pos_profile: "PROFILE", posa_pos_opening_shift: "SHIFT", customer: `CUSTOMER-${index}`,
			items: [{ item_code: `ITEM-${index}`, uom: "Unit", qty: randomNumber(), rate: randomNumber(),
				discount_percentage: randomNumber(), discount_amount: String(randomNumber()) }],
			payments: [{ mode_of_payment: "Cash", amount: randomNumber() }],
			grand_total: randomNumber(), discount_amount: randomNumber(),
		}));
		const actual = JSON.parse(execFileSync("python3", [
			resolve("src/utils/offline/__tests__/identity_parity.py"),
			resolve("../pos_next/api/offline_identity.py"),
		], { input: JSON.stringify({ numbers, sales, nonce: fixture.nonce }) }).toString());
		expect(actual.numbers).toEqual(numbers.map(normalizeSaleNumber));
		expect(actual.identities).toEqual(sales.map((sale) => createSaleIdentity(sale, fixture.nonce)));
	}, 20000);

	it("matches the server fixture with Arabic and 0.1 + 0.2 without crypto.subtle", () => {
			expect(JSON.stringify([1, saleFacts(fixture.sale), fixture.nonce])).toBe(fixture.text);
			expect(identityHash(fixture.text)).toBe(fixture.offline_id.slice(-20));
			const identity = createSaleIdentity(fixture.sale);
			expect(identity.offline_id).toBe(fixture.offline_id);
			expect(identity.offline_id).toMatch(/^pos_offline_.+-[0-9a-f]{20}$/);
			verifySaleIdentity({ ...identity, data: { ...fixture.sale, ...identity } });
	});

	it("refuses changed text, data, or ID before a send or confirmation", () => {
		const identity = createSaleIdentity(fixture.sale);
		const row = { ...identity, data: { ...fixture.sale, ...identity } };
		for (const changed of [
			{ ...row, offline_id: row.offline_id.slice(0, -1) + "0" },
			{ ...row, identity_text: row.identity_text + " " },
			{ ...row, data: { ...row.data, grand_total: 99 } },
			{ ...row, data: { ...row.data, payments: [{ mode_of_payment: "Card", amount: 12.5 }] } },
		]) expect(() => verifySaleIdentity(changed)).toThrow("OFFLINE_IDENTITY_CONFLICT");
	});

	it("gives an edited sale a new ID and keeps its ID on a lost-reply retry", () => {
		const original = createSaleIdentity(fixture.sale, fixture.nonce);
		const edited = { ...fixture.sale, grand_total: 13 };
		const newNonce = "pos_offline_87654321-1234-4123-8123-123456789abc";
		const first = createSaleIdentity(edited, newNonce);
		expect(first.offline_id).not.toBe(original.offline_id);
		expect(createSaleIdentity(edited, newNonce)).toEqual(first);
	});
});
