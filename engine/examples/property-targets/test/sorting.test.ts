import { byNameLength, compareSize } from "../app/sorting";
import { decodeRange, encodeRange } from "../app/codec";

export const checks = [compareSize({ name: "a", size: 1 }, { name: "b", size: 2 }) < 0, decodeRange(encodeRange({ start: 1, end: 2 })).end === 2, byNameLength([]).length === 0];
