export function roundCents(amount: number): number {
  return Math.round(amount * 100) / 100;
}

export function formatMoney(amount: number, currency = "USD"): string {
  const sign = amount < 0 ? "-" : "";
  return `${sign}${currency} ${roundCents(Math.abs(amount)).toFixed(2)}`;
}
