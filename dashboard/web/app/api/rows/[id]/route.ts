import { handle, userOf } from "@/lib/http";
import { HttpError, revertCell, setHidden, updateCell, updateCells } from "@/lib/repo/rows";

export const dynamic = "force-dynamic";

type Ctx = { params: Promise<{ id: string }> };

function rowId(id: string) {
  const n = Number(id);
  if (!Number.isInteger(n) || n <= 0) throw new HttpError(400, "Bad row id");
  return n;
}

// PATCH {key, value}  -> edit a cell
// PATCH {revert: key} -> back to the sheet value
// PATCH {hidden: bool}-> hide / restore the row
// PATCH {values: {key: value}} -> several cells at once (row form)
export async function PATCH(req: Request, { params }: Ctx) {
  const { id } = await params;
  return handle(async () => {
    const b = (await req.json().catch(() => ({}))) as { key?: string; value?: unknown; revert?: string; hidden?: boolean; values?: Record<string, string> };
    const user = await userOf(req, ["admin"]);
    if (typeof b.revert === "string") return revertCell(rowId(id), b.revert, user);
    if (typeof b.hidden === "boolean") return setHidden(rowId(id), b.hidden, user);
    if (b.values && typeof b.values === "object") return updateCells(rowId(id), b.values, user);
    if (typeof b.key === "string") return updateCell(rowId(id), b.key, String(b.value ?? ""), user);
    throw new HttpError(400, "Nothing to change");
  });
}
