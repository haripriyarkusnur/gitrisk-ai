import { formatMoney } from "./money";

export function Receipt({ total }: { total: number }) {
  return <p className="receipt">Total: {formatMoney(total)}</p>;
}
