import { money } from "./format";

export function BankLine({ label, amount, id }: { label: "Bank" | "Bank after"; amount: number; id?: string }) {
  return <span id={id} className={amount < 0 ? "bank-line bank-negative" : "bank-line"}>{label} {money(amount)}</span>;
}

export function overBudgetReason(bankAfter: number): string | undefined {
  if (bankAfter >= 0) return undefined;
  const amount = money(-bankAfter);
  return `${amount} over budget: replace players to free at least ${amount}`;
}
