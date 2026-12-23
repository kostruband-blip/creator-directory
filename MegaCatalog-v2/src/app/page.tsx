const PIPELINE_STAGES = [
  { id: "evidence", label: "Evidence Store и Fact Checker", status: "ready" },
  { id: "gates", label: "Quality Gate и Publication Gate", status: "ready" },
  { id: "release", label: "Release Builder и Exporter (Stage 12)", status: "ready" },
  { id: "site", label: "Детерминированный генератор и POSIX-адаптер (Stage 14)", status: "verified" },
] as const;

export default function HomePage() {
  return (
    <main style={{ maxWidth: 760, margin: "40px auto", padding: "0 16px", fontFamily: "system-ui, sans-serif" }}>
      <h1>Мега каталог (v2.0)</h1>
      <p>
        Конвейер публикации, экспорт релизов и детерминированная сборка статических страниц (ru / uk / en) подключены и проверены.
      </p>
      <ul>
        {PIPELINE_STAGES.map((stage) => (
          <li key={stage.id}>
            <strong>{stage.label}</strong> — {stage.status}
          </li>
        ))}
      </ul>
    </main>
  );
}
