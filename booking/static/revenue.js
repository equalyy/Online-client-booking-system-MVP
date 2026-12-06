const rubles = new Intl.NumberFormat("ru-RU", { style: "currency", currency: "RUB" });
const axisRubles = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
const ink = "#f7f5f0";
const muted = "#c9c0ad";
const grid = "#514942";

for (const canvas of document.querySelectorAll("canvas[data-chart]")) {
  const { labels, values } = JSON.parse(canvas.dataset.series);
  const isDaily = canvas.dataset.chart === "day";
  const amountAxis = {
    beginAtZero: true,
    ticks: { color: muted, callback: (value) => axisRubles.format(value) },
    grid: { color: grid },
    title: { display: true, color: muted, text: "₽" },
  };
  const labelsAxis = {
    ticks: { color: muted, maxTicksLimit: isDaily ? 7 : undefined },
    grid: { display: false },
  };

  new Chart(canvas, {
    type: isDaily ? "line" : "bar",
    data: {
      labels,
      datasets: [{
        data: values.map((value) => value / 100),
        borderColor: ink,
        backgroundColor: isDaily ? ink : "#b9ad9b",
        borderWidth: isDaily ? 2 : 0,
        pointRadius: 3,
        pointHoverRadius: 5,
        maxBarThickness: 26,
      }],
    },
    options: {
      indexAxis: isDaily ? "x" : "y",
      maintainAspectRatio: false,
      locale: "ru-RU",
      scales: isDaily ? { x: labelsAxis, y: amountAxis } : { x: amountAxis, y: labelsAxis },
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: (context) => rubles.format(context.raw) } },
      },
    },
  });
}
