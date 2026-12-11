export function SettingSwitch({ label, checked, onChange, disabled, describedBy, controls }: {
  label: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
  describedBy?: string;
  controls?: string;
}) {
  return (
    <button type="button" role="switch" aria-checked={checked} aria-describedby={describedBy}
      aria-controls={controls} disabled={disabled}
      className="inline-flex min-h-9 w-fit max-w-full items-center gap-2 rounded-md text-left text-sm font-medium disabled:opacity-50"
      onClick={() => onChange(!checked)}>
      <span aria-hidden="true" className={`relative h-[22px] w-[38px] shrink-0 rounded-full border ${
        checked ? "border-[var(--brand)] bg-[var(--brand)]" : "border-[var(--field-border)] bg-[var(--soft)]"
      }`}>
        <span className={`absolute top-[3px] size-[14px] rounded-full ${
          checked ? "left-[19px] bg-[var(--surface)]" : "left-[3px] bg-[var(--muted)]"
        }`} />
      </span>
      <span>{label}</span>
    </button>
  );
}
