import { formatMoney as show } from "../common/money";

export type Lamp = { title: string; price: number; was?: number; stock: number };

export function stockLabel(lamp: Lamp): string {
  if (lamp.stock === 0) return "Sold out";
  return lamp.stock < 5 ? `Only ${lamp.stock} left` : "In stock";
}

export function shelfTag(lamp: Lamp): string {
  return lamp.was ? `${show(lamp.price)}, was ${show(lamp.was)}` : show(lamp.price);
}
