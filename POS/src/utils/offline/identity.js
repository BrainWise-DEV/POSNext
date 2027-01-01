import { queuedOfflineId } from "./uuid";

export const normalizeSaleNumber = (value) => {
	const n = Number(value || 0);
	if (!Number.isFinite(n)) throw new Error("Invalid offline sale number");
	const [, sign, whole, fraction = "", exponent = "0"] = String(n).match(/^(-?)(\d+)(?:\.(\d+))?(?:e([+-]?\d+))?$/i);
	const scale = fraction.length - Number(exponent) - 6;
	let digits = whole + fraction;
	if (scale > 0) {
		const padded = digits.padStart(scale + 1, "0");
		const cut = padded.length - scale;
		digits = padded.slice(0, cut);
		if (padded[cut] >= "5") {
			const rounded = digits.split("");
			let index = rounded.length - 1;
			while (index >= 0 && rounded[index] === "9") rounded[index--] = "0";
			if (index < 0) rounded.unshift("1");
			else rounded[index] = String(Number(rounded[index]) + 1);
			digits = rounded.join("");
		}
	} else if (scale < 0) {
		digits += "0".repeat(-scale);
	}
	digits = digits.replace(/^0+(?=\d)/, "");
	const padded = digits.padStart(7, "0");
	const result = `${padded.slice(0, -6)}.${padded.slice(-6)}`.replace(/\.?0+$/, "");
	return sign && digits !== "0" ? `-${result}` : result;
};
const number = normalizeSaleNumber;
const value = (v) => String(v ?? "");
const serials = (v) => Array.isArray(v) ? v.join("\n") : value(v);

export const saleFacts = (sale) => [
	value(sale.pos_profile), value(sale.posa_pos_opening_shift || sale.pos_opening_shift),
	value(sale.customer), Boolean(sale.is_return),
	(sale.items || []).map((item) => [
		value(item.item_code), value(item.uom), number(item.qty ?? item.quantity),
		number(item.rate), number(item.discount_percentage), number(item.discount_amount),
		serials(item.serial_no), value(item.batch_no),
	]),
	number(sale.discount_amount), number(sale.additional_discount_percentage),
	number(sale.total_discount), value(sale.apply_discount_on),
	(sale.payments || []).map((payment) => [value(payment.mode_of_payment), number(payment.amount)]),
	number(sale.grand_total),
];

// SHA-256 over UTF-8, synchronous in workers and browsers without crypto.subtle.
const primes = [];
for (let candidate = 2; primes.length < 64; candidate++) {
	if (primes.every((prime) => candidate % prime)) primes.push(candidate);
}
const fractionBits = (number) => (Math.floor((number % 1) * 0x100000000) >>> 0);
const roundConstants = primes.map((prime) => fractionBits(Math.cbrt(prime)));
const initialHash = primes.slice(0, 8).map((prime) => fractionBits(Math.sqrt(prime)));
const rotate = (word, bits) => (word >>> bits) | (word << (32 - bits));

export const identityHash = (text) => {
	const input = new TextEncoder().encode(text);
	const size = Math.ceil((input.length + 9) / 64) * 64;
	const padded = new Uint8Array(size);
	padded.set(input);
	padded[input.length] = 0x80;
	const view = new DataView(padded.buffer);
	view.setUint32(size - 4, input.length * 8);
	view.setUint32(size - 8, Math.floor(input.length / 0x20000000));
	const hash = initialHash.slice();
	const words = new Uint32Array(64);
	for (let block = 0; block < size; block += 64) {
		for (let index = 0; index < 16; index++) words[index] = view.getUint32(block + index * 4);
		for (let index = 16; index < 64; index++) {
			const before = words[index - 15];
			const last = words[index - 2];
			const s0 = rotate(before, 7) ^ rotate(before, 18) ^ (before >>> 3);
			const s1 = rotate(last, 17) ^ rotate(last, 19) ^ (last >>> 10);
			words[index] = (words[index - 16] + s0 + words[index - 7] + s1) >>> 0;
		}
		let [a, b, c, d, e, f, g, h] = hash;
		for (let index = 0; index < 64; index++) {
			const s1 = rotate(e, 6) ^ rotate(e, 11) ^ rotate(e, 25);
			const choose = (e & f) ^ (~e & g);
			const t1 = (h + s1 + choose + roundConstants[index] + words[index]) >>> 0;
			const s0 = rotate(a, 2) ^ rotate(a, 13) ^ rotate(a, 22);
			const majority = (a & b) ^ (a & c) ^ (b & c);
			const t2 = (s0 + majority) >>> 0;
			[h, g, f, e, d, c, b, a] = [g, f, e, (d + t1) >>> 0, c, b, a, (t1 + t2) >>> 0];
		}
		for (const [index, word] of [a, b, c, d, e, f, g, h].entries()) hash[index] = (hash[index] + word) >>> 0;
	}
	return hash.map((word) => word.toString(16).padStart(8, "0")).join("").slice(0, 20);
};

export const createSaleIdentity = (sale, nonce = queuedOfflineId(sale)) => {
	const text = JSON.stringify([1, saleFacts(sale), nonce]);
	return { offline_id: `${nonce}-${identityHash(text)}`, identity_text: text };
};

export const verifySaleIdentity = (row) => {
	const text = row.identity_text;
	if (!text) {
		if (/^pos_offline_[\w-]+-[0-9a-f]{20}$/.test(row.offline_id || "")) throw new Error("OFFLINE_IDENTITY_CONFLICT");
		return; // Rows created by older tabs use opaque IDs.
	}
	const [version, facts, nonce] = JSON.parse(text);
	if (version !== 1 || JSON.stringify([version, facts, nonce]) !== text ||
		JSON.stringify(facts) !== JSON.stringify(saleFacts(row.data)) ||
		row.offline_id !== `${nonce}-${identityHash(text)}` ||
		row.data.offline_id !== row.offline_id || row.data.identity_text !== text) {
		throw new Error("OFFLINE_IDENTITY_CONFLICT");
	}
};
