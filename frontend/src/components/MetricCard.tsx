import type { LucideIcon } from "lucide-react";

type MetricCardProps = {
  icon: LucideIcon;
  label: string;
  value: string;
  tone: "green" | "blue" | "red";
};

export function MetricCard({ icon: Icon, label, value, tone }: MetricCardProps) {
  return (
    <section className={`metric-card metric-card--${tone}`} aria-label={label}>
      <Icon aria-hidden="true" size={20} />
      <div>
        <p>{label}</p>
        <strong>{value}</strong>
      </div>
    </section>
  );
}

