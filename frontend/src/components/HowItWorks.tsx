const STEPS = [
  "Your question",
  "Claude writes SQL",
  "SQL guard checks it",
  "Read-only DuckDB runs it",
  "Chart",
];

export default function HowItWorks() {
  return (
    <section className="how-it-works" aria-labelledby="how-it-works-title">
      <h2 id="how-it-works-title">How it works</h2>
      <ol>
        {STEPS.map((s) => (
          <li key={s}>{s}</li>
        ))}
      </ol>
    </section>
  );
}
