// Folded into job.ts's "jobs never touch the database" finding: both imports land on src/db.ts, one fix.
import { db } from "../db";

export const tick = () => db.rows();
