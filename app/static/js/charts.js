// Dashboard charts (Day 6 step 2b), drawn with Chart.js.
//
// Each chart's numbers come from a <script type="application/json"
// data-chart="..." data-for="canvas-id"> tag the page writes. Every chart
// also has a "Show as a table" box, so nothing depends on colour or hover.
// Colours come from the CSS variables in main.css (--series-1, ...), so
// they change in one place.
//
// Money arrives in centavos and is only turned into pesos for display.

(() => {
  const css = getComputedStyle(document.documentElement);
  const color = (name) => css.getPropertyValue(name).trim();

  const pesos = (cents) =>
    "₱" + (cents / 100).toLocaleString("en-PH", { maximumFractionDigits: 0 });
  const percent = (fraction) => (fraction * 100).toFixed(1) + "%";

  // Short date labels: "2026-11-03" -> "Nov 3" (or "Nov 2026" when grouped by month).
  const dateLabel = (iso, group) => {
    const d = new Date(iso + "T00:00:00");
    return group === "month"
      ? d.toLocaleDateString("en-PH", { month: "short", year: "numeric" })
      : d.toLocaleDateString("en-PH", { month: "short", day: "numeric" });
  };

  // Shared look: quiet grid and axes, text in the page's text colours.
  const baseOptions = (formatValue) => ({
    responsive: true,
    maintainAspectRatio: false,
    animation: false,
    plugins: {
      legend: { display: false },            // legends are written in HTML next to the chart
      tooltip: {
        callbacks: { label: (ctx) => `${ctx.dataset.label || ctx.label}: ${formatValue(ctx.parsed.x ?? ctx.parsed.y)}` },
      },
    },
    scales: {
      x: { grid: { display: false }, ticks: { color: color("--color-muted") } },
      y: { grid: { color: color("--color-border") }, border: { display: false },
           ticks: { color: color("--color-muted") } },
    },
  });

  const draw = {
    // Revenue over time: tennis and pickleball stacked, one column per day/week/month.
    "over-time": (canvas, rows) => {
      const group = document.getElementById("group")?.value || "day";
      const options = baseOptions(pesos);
      options.scales.x.stacked = true;
      options.scales.y.stacked = true;
      options.scales.y.ticks.callback = (v) => pesos(v);
      options.interaction = { mode: "index", intersect: false };   // hover a column: both sports
      options.plugins.tooltip.callbacks.label = (ctx) => `${ctx.dataset.label}: ${pesos(ctx.parsed.y)}`;
      const series = (label, key, slot) => ({
        label, data: rows.map((r) => r[key]),
        backgroundColor: color(`--series-${slot}`),
        borderColor: color("--color-surface"), borderWidth: { top: 2 },  // a 2px gap between the stacked parts
        borderRadius: 4, borderSkipped: "bottom", maxBarThickness: 32,
      });
      return {
        type: "bar",
        data: { labels: rows.map((r) => dateLabel(r.bucket, group)),
                datasets: [series("Tennis", "tennis_cents", 1), series("Pickleball", "pickleball_cents", 2)] },
        options,
      };
    },

    // One measure across named things (courts, locations, channels): horizontal bars, one colour.
    bars: (canvas, data, kind) => {
      const format = kind === "money" ? pesos : percent;
      const options = baseOptions(format);
      options.indexAxis = "y";
      options.scales.x.ticks.callback = (v) => format(v);
      options.scales.x.grid = { color: color("--color-border") };
      options.scales.y.grid = { display: false };
      // Room for every bar: 28px each, plus the axis.
      canvas.parentElement.style.height = `${data.labels.length * 28 + 40}px`;
      return {
        type: "bar",
        data: { labels: data.labels,
                datasets: [{ data: data.values, backgroundColor: color("--series-1"),
                             borderRadius: 4, borderSkipped: "start", maxBarThickness: 18 }] },
        options,
      };
    },
  };

  document.addEventListener("DOMContentLoaded", () => {
    if (typeof Chart === "undefined") return;     // offline: the tables still show everything
    document.querySelectorAll("script[data-chart]").forEach((tag) => {
      const canvas = document.getElementById(tag.dataset.for);
      const config = draw[tag.dataset.chart](canvas, JSON.parse(tag.textContent), tag.dataset.kind);
      new Chart(canvas, config);
    });
  });
})();
