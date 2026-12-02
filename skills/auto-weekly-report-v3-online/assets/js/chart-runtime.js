(() => {
  "use strict";

  const palette = ["#4f46e5", "#10b981", "#f59e0b", "#3b82f6", "#8b5cf6", "#ef4444"];
  const number = (value) => value == null ? "—" : new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 }).format(value);
  const display = (value, field, unit) => {
    if (value == null) return "—";
    if (field.endsWith("_rate")) return `${(value * 100).toFixed(1)}%`;
    return `${number(value)}${unit || ""}`;
  };

  function chartOptions(spec, horizontal = false) {
    return {
      responsive: true,
      maintainAspectRatio: false,
      indexAxis: horizontal ? "y" : "x",
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { display: spec.interactions.legend, position: "bottom", labels: { usePointStyle: true, boxWidth: 8 } },
        tooltip: {
          enabled: spec.interactions.tooltip,
          callbacks: {
            label(context) {
              const series = spec.series[context.datasetIndex] || spec.series[0];
              return `${context.dataset.label}: ${display(context.raw, series.field, series.unit)}`;
            }
          }
        }
      },
      scales: {
        x: { stacked: spec.type === "stacked-bar", grid: { display: false }, ticks: { color: "#64748b" } },
        y: { stacked: spec.type === "stacked-bar", beginAtZero: true, grid: { color: "rgba(226,232,240,.72)" }, ticks: { color: "#64748b" } }
      }
    };
  }

  function renderKpi(card, spec) {
    const target = card.querySelector("[data-custom-chart]");
    const series = spec.series[0];
    target.className = "v3-custom-chart v3-kpi-grid";
    target.innerHTML = spec.rows.map((row) => `
      <div class="v3-kpi">
        <div class="v3-kpi-label">${escapeHtml(row[spec.category])}</div>
        <div class="v3-kpi-value">${escapeHtml(display(row[series.field], series.field, series.unit))}</div>
      </div>`).join("");
    card.querySelector("canvas").hidden = true;
  }

  function renderFunnel(card, spec) {
    const target = card.querySelector("[data-custom-chart]");
    const series = spec.series[0];
    const max = Math.max(...spec.rows.map((row) => Number(row[series.field]) || 0), 1);
    target.className = "v3-custom-chart v3-funnel";
    target.innerHTML = spec.rows.map((row) => {
      const value = Number(row[series.field]);
      const width = Number.isFinite(value) ? Math.max(2, value / max * 100) : 0;
      return `<div class="v3-funnel-row">
        <div class="v3-funnel-label">${escapeHtml(row[spec.category])}</div>
        <div class="v3-funnel-track"><div class="v3-funnel-bar" style="width:${width}%"></div>
        <div class="v3-funnel-number">${escapeHtml(display(row[series.field], series.field, series.unit))}</div></div>
      </div>`;
    }).join("");
    card.querySelector("canvas").hidden = true;
  }

  function escapeHtml(value) {
    const node = document.createElement("span");
    node.textContent = value == null ? "" : String(value);
    return node.innerHTML;
  }

  function renderChart(card, spec) {
    card.dataset.chartKind = spec.type;
    if (spec.type === "table") return;
    if (spec.type === "kpi") return renderKpi(card, spec);
    if (spec.type === "funnel") return renderFunnel(card, spec);
    if (typeof Chart === "undefined") {
      card.dataset.activeView = "table";
      return;
    }
    const labels = spec.rows.map((row) => row[spec.category]);
    let type = "bar";
    if (["line", "area"].includes(spec.type)) type = "line";
    if (spec.type === "doughnut") type = "doughnut";
    const datasets = spec.series.map((series, index) => ({
      label: series.label,
      data: spec.rows.map((row) => row[series.field]),
      borderColor: palette[index % palette.length],
      backgroundColor: spec.type === "area" ? `${palette[index % palette.length]}24` : `${palette[index % palette.length]}c9`,
      borderWidth: 2,
      pointRadius: type === "line" ? 3 : 0,
      pointHoverRadius: 5,
      tension: 0.32,
      fill: spec.type === "area"
    }));
    if (spec.type === "pareto") {
      const values = datasets[0].data.map((value) => Number(value) || 0);
      const total = values.reduce((sum, value) => sum + value, 0);
      let running = 0;
      datasets.push({
        label: "累计占比",
        data: values.map((value) => total ? (running += value) / total * 100 : null),
        type: "line",
        yAxisID: "y1",
        borderColor: palette[5],
        backgroundColor: palette[5],
        tension: 0.25
      });
    }
    const options = chartOptions(spec, spec.type === "horizontal-bar");
    if (spec.type === "doughnut") delete options.scales;
    if (spec.type === "pareto") {
      options.scales.y1 = { position: "right", min: 0, max: 100, grid: { drawOnChartArea: false }, ticks: { callback: (value) => `${value}%` } };
    }
    new Chart(card.querySelector("canvas"), { type, data: { labels, datasets }, options });
  }

  function activateToolbar(card, spec) {
    if (!spec.interactions.view_switch) card.querySelector(".v3-chart-toolbar").hidden = true;
    card.querySelectorAll("[data-view]").forEach((button) => button.addEventListener("click", () => {
      card.dataset.activeView = button.dataset.view;
      card.querySelectorAll("[data-view]").forEach((item) => item.classList.toggle("is-active", item === button));
    }));
  }

  document.querySelectorAll("[data-v3-chart]").forEach((card) => {
    try {
      const spec = JSON.parse(card.querySelector(".v3-chart-spec").textContent);
      activateToolbar(card, spec);
      renderChart(card, spec);
    } catch (error) {
      card.dataset.activeView = "table";
      console.error("V3 chart failed", error);
    }
  });
})();
