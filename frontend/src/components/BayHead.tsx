export function BayHead({ n, title, label }: { n: string; title: string; label: string }) {
  return (
    <header className="bay-head">
      <span className="bay-no">{n}</span>
      <div>
        <small>{label}</small>
        <h2>{title}</h2>
      </div>
      <i aria-hidden="true" />
    </header>
  );
}
