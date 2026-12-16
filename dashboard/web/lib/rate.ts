const UM: Record<string, string> = {
  NO: "NOS", NOS: "NOS", PC: "NOS", PCS: "NOS", PIECE: "NOS", PIECES: "NOS", EA: "NOS",
  MTR: "MTR", MTRS: "MTR", METER: "MTR", METERS: "MTR", M: "MTR", KG: "KG", KGS: "KG", LTR: "LTR", LTRS: "LTR", LT: "LTR", L: "LTR",
  BAG: "BAG", BAGS: "BAG", SET: "SET", SETS: "SET", SQFT: "SFT", SFT: "SFT", MT: "MT", TON: "MT",
};
const unit = (u: string | null) => { const k = (u ?? "").toUpperCase().replace(/[^A-Z]/g, ""); return UM[k] ?? k; };

/** % change of the new rate against the last one. Not compared when the unit or the currency is different. */
export function rateDiff(x: { now: number | null; last: number | null; um: string | null; lastUm: string | null; foreign: boolean }):
  { diff: number | null; why: string | null } {
  if (x.foreign) return { diff: null, why: "Rate is not in rupees" };
  if (x.now == null) return { diff: null, why: "No rate in the request" };
  if (!x.last) return { diff: null, why: null };
  if (x.um && x.lastUm && unit(x.um) !== unit(x.lastUm)) return { diff: null, why: `Unit is different (${x.um} / ${x.lastUm})` };
  return { diff: Math.round(((x.now - x.last) / x.last) * 1000) / 10, why: null };
}
