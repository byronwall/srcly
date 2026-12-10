// Found once per rule: react's `cache` runs in the browser too; db.ts runs only inside the "use server" function, but the file still imports it.
import { cache } from "react";
import { db } from "../db";

export const getNotes = cache(async () => {
  "use server";
  return db.rows();
});
