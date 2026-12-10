// Found twice: src/db.ts, and pg behind it.
import { db } from "./db";

export const run = () => db.rows();
