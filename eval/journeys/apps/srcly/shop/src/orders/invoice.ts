import { shortDate } from "../common/dates";
import { formatMoney } from "../common/money";
import { cartTotal, type Line } from "./cart";

export type Invoice = { id: string; placed: string; lines: Line[]; paid: boolean };

export function invoiceHeading(invoice: Invoice): string {
  return `Invoice ${invoice.id}, ${shortDate(invoice.placed)}`;
}

export function buildInvoice(invoice: Invoice): string {
  const rows = invoice.lines.map((line) => `${line.title} x${line.quantity}`);
  const total = cartTotal(invoice.lines);
  return [invoiceHeading(invoice), ...rows, `Total ${formatMoney(total)}`].join("\n");
}
