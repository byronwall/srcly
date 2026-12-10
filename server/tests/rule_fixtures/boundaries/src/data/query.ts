"use server";
// Not found, though a from file: its imports stay on the server.
import { db } from "../db";

export const loadRows = async () => db.rows();
