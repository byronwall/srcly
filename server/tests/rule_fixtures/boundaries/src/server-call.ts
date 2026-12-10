// Not found: query.ts holds "use server", so its import of db.ts stays on the server.
import { loadRows } from "./data/query";

export const rows = () => loadRows();
