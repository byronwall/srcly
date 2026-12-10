"use server";
import { db } from "../db";

export const loadRows = async () => db.rows();
