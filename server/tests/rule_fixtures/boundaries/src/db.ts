import { Pool } from "pg";

export const db = { pool: new Pool(), rows: async () => [] as string[] };
