import { daysBetween } from "../common/dates";
import { formatMoney } from "../common/money";

export function refundAllowed(placed: string, today: string, opened: boolean): boolean {
  if (opened) return daysBetween(placed, today) <= 14;
  return daysBetween(placed, today) <= 30;
}

export function refundNotice(amount: number, reason: string): string {
  return `We sent ${formatMoney(amount)} back to your card. Reason: ${reason}`;
}
