const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
const dateOnly = new Intl.DateTimeFormat(undefined, { dateStyle: "medium" });

export function fmtDateTime(value: string | null | undefined): string {
  return value ? dateTime.format(new Date(value)) : "—";
}

export function fmtDate(value: string | null | undefined): string {
  return value ? dateOnly.format(new Date(value)) : "—";
}

export function fmtRelative(value: string | null | undefined, now = Date.now()): string {
  if (!value) return "never";
  const diff = new Date(value).getTime() - now;
  const abs = Math.abs(diff);
  const rtf = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
  const units: [Intl.RelativeTimeFormatUnit, number][] = [
    ["day", 86_400_000], ["hour", 3_600_000], ["minute", 60_000],
  ];
  for (const [unit, ms] of units) if (abs >= ms) return rtf.format(Math.round(diff / ms), unit);
  return diff >= 0 ? "in under a minute" : "just now";
}

export function fmtInterval(seconds: number): string {
  if (seconds % 86_400 === 0) {
    const d = seconds / 86_400;
    return d === 1 ? "Every day" : `Every ${d} days`;
  }
  const h = Math.round(seconds / 3600);
  return h === 1 ? "Every hour" : `Every ${h} hours`;
}

export function fmtMoneyMinor(amount: number | null | undefined, currency = "USD"): string {
  if (amount === null || amount === undefined) return "—";
  return new Intl.NumberFormat(undefined, { style: "currency", currency }).format(amount / 100);
}

export function fmtUsd(value: string | number): string {
  const n = typeof value === "string" ? Number(value) : value;
  return new Intl.NumberFormat(undefined, { style: "currency", currency: "USD", maximumFractionDigits: 4 }).format(n);
}

export function fmtPercent(ratio: number): string {
  return `${Math.round(ratio * 1000) / 10}%`;
}

export function fmtDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} min`;
  if (seconds < 86_400) return `${Math.round(seconds / 360) / 10} h`;
  return `${Math.round(seconds / 8640) / 10} d`;
}

export function pluralize(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** A price value from an event (normalized pricing field) as text. */
export function fmtPriceValue(value: Record<string, unknown> | null | undefined): string {
  if (!value) return "—";
  const amount = value.amount_minor as number | null | undefined;
  const currency = (value.currency as string | null) ?? "USD";
  const period = value.billing_period as string | undefined;
  const kind = value.price_kind as string | undefined;
  if (kind && kind !== "amount" && (amount === null || amount === undefined)) {
    return kind === "free" ? "Free" : kind === "contact" ? "Contact sales" : kind;
  }
  const price = fmtMoneyMinor(amount ?? null, currency);
  return period && period !== "unknown" && period !== "one_time" ? `${price} / ${period}` : price;
}
