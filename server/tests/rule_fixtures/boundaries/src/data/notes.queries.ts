// Found once: react's `cache` runs in the browser too. db.ts is used only inside the "use server" function.
import { cache } from "react";
import { db } from "../db";

export const getNotes = cache(async () => {
  "use server";
  return db.rows();
});
