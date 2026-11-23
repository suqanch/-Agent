/* 与样例3相同的Chart.js 4.4.1。只读取内联数据，不发起网络请求。 */
(() => {
  'use strict';
  const palette = {
    primary: '#4F46E5', high_intent: '#10B981', medium_intent: '#3B82F6',
    positive: '#4F46E5', low_intent: '#F59E0B'
  };
  const categoriesPalette = ['#4F46E5', '#3B82F6', '#10B981', '#F59E0B', '#8B5CF6', '#06B6D4', '#EC4899'];
  const finite = value => typeof value === 'number' && Number.isFinite(value);
  const format = (value, percent = false) => !finite(value) ? '未提供' :
    percent ? (value * 100).toFixed(1) + '%' : value.toLocaleString('zh-CN');
  const wrap = (value, length) => {
    const chars = Array.from(String(value));
    const lines = [];
    for (let i = 0; i < chars.length; i += length) lines.push(chars.slice(i, i + length).join(''));
    return lines;
  };
  window.reportChartErrors = [];
  window.reportCharts = Object.create(null);
  const data = document.getElementById('report-chart-data');
  if (!data) return;
  const report = JSON.parse(data.textContent);
  const fail = (spec, error) => {
    window.reportChartErrors.push({id: spec.id, message: String(error)});
    const gap = document.getElementById(spec.id)?.querySelector('.chart-runtime-gap');
    if (gap) { gap.hidden = false; gap.textContent = '图表暂不可绘制，完整数据见下方核对表。'; }
  };
  if (typeof Chart === 'undefined') { report.forEach(spec => fail(spec, 'Chart.js不可用')); return; }
  Chart.defaults.font.family = "-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif";
  Chart.defaults.font.size = 12;
  Chart.defaults.color = '#64748B';
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;

  for (const spec of report) {
    try {
      const card = document.getElementById(spec.id);
      const canvas = document.getElementById('canvas-' + spec.id);
      const controls = card.querySelector('.chart-toolbar');
      const rows = spec.rows;
      const categoryField = spec.category.field;
      const pageSize = 12;
      const state = {view: spec.default_view, series: 'all', page: 0, chart: null};
      const button = (text, key, selected, onClick) => {
        const el = document.createElement('button');
        el.type = 'button'; el.textContent = text; el.dataset.control = key;
        el.setAttribute('aria-pressed', String(selected));
        el.addEventListener('click', onClick);
        return el;
      };
      const draw = () => {
        const focusKey = controls.contains(document.activeElement) ? document.activeElement.dataset.control : null;
        const view = spec.views.find(v => v.id === state.view);
        const series = state.series === 'all' ? view.series : view.series.filter(s => s.field === state.series);
        const visible = rows.slice(state.page * pageSize, (state.page + 1) * pageSize);
        const ring = spec.type === 'doughnut';
        // 方向由完整类别决定，翻页或切换指标时保持相同方向、顺序。
        const horizontal = !ring && (spec.type === 'bar_horizontal' ||
          (spec.type === 'grouped_bar' && (rows.length > 6 || rows.some(r => Array.from(String(r[categoryField])).length > 12))));
        const holder = canvas.parentElement;
        holder.style.height = horizontal ? Math.max(300, visible.length * (series.length > 1 ? 78 : 38) + 70) + 'px' : '300px';
        controls.replaceChildren();
        const viewGroup = document.createElement('div'); viewGroup.className = 'chart-button-group';
        if (spec.views.length > 1) {
          spec.views.forEach(v => viewGroup.append(button(v.label, 'view-' + v.id, state.view === v.id, () => {
            state.view = v.id; state.series = 'all'; draw();
          })));
          controls.append(viewGroup);
        }
        if (view.series.length > 1) {
          const group = document.createElement('div'); group.className = 'chart-button-group';
          group.append(button('全部', 'series-all', state.series === 'all', () => { state.series = 'all'; draw(); }));
          view.series.forEach(s => group.append(button(s.label, 'series-' + s.field, state.series === s.field, () => {
            state.series = s.field; draw();
          })));
          controls.append(group);
        }
        if (rows.length > pageSize) {
          const group = document.createElement('div'); group.className = 'chart-button-group chart-pagination';
          const previous = button('上一页', 'previous', false, () => { state.page--; draw(); });
          previous.disabled = state.page === 0;
          const next = button('下一页', 'next', false, () => { state.page++; draw(); });
          next.disabled = (state.page + 1) * pageSize >= rows.length;
          const status = document.createElement('span'); status.setAttribute('aria-live', 'polite');
          status.textContent = `${state.page + 1} / ${Math.ceil(rows.length / pageSize)} 页`;
          group.append(previous, status, next); controls.append(group);
        }
        const hasValues = visible.some(r => series.some(s => finite(r[s.field])));
        const gap = card.querySelector('.chart-runtime-gap');
        gap.hidden = hasValues;
        gap.textContent = hasValues ? '' : '当前视图没有可计算数值；缺失值未按零绘制。';
        const datasets = series.map(s => ({
          label: s.label,
          data: visible.map(r => finite(r[s.field]) ? r[s.field] * (s.format === 'percent_1' ? 100 : 1) : null),
          backgroundColor: ring ? visible.map((_, i) => categoriesPalette[i % categoriesPalette.length]) :
            spec.dataset_id === 'customer_intent' || spec.dataset_id === 'wechat_intent' ?
              visible.map(r => ({HIGH: palette.high_intent, MEDIUM: palette.medium_intent, LOW: palette.low_intent})[r.intentLevel] || '#8B5CF6') : palette[s.color_key],
          borderColor: ring ? '#FFFFFF' : undefined, borderWidth: ring ? 2 : 0, borderRadius: ring ? 0 : 5,
          maxBarThickness: 38
        }));
        const percentView = view.unit === '%';
        const globalMaximum = Math.max(0, ...rows.flatMap(row => series.map(measure =>
          finite(row[measure.field]) ? row[measure.field] * (measure.format === 'percent_1' ? 100 : 1) : 0)));
        const stableMaximum = percentView ? 100 : globalMaximum > 0 ? Math.ceil(globalMaximum * 1.1) : undefined;
        const valueAxis = {beginAtZero: true, max: stableMaximum,
          title: {display: true, text: view.unit}, grid: {color: '#F1F5F9'},
          ticks: {precision: percentView ? 1 : 0, callback: v => v.toLocaleString('zh-CN') + (percentView ? '%' : '')}};
        const categoryAxis = {grid: {display: false}, ticks: {autoSkip: false, maxRotation: 0, minRotation: 0}};
        const center = {
          id: 'compositionTotal', afterDraw(chart) {
            if (!ring || !chart.chartArea) return;
            const {ctx, chartArea: {left, right, top, bottom}} = chart;
            ctx.save(); ctx.textAlign = 'center'; ctx.fillStyle = '#1E293B';
            ctx.font = 'bold 22px sans-serif'; ctx.fillText(format(spec.composition_total), (left + right) / 2, (top + bottom) / 2);
            ctx.font = '12px sans-serif'; ctx.fillText('业务通话 / 通', (left + right) / 2, (top + bottom) / 2 + 22); ctx.restore();
          }
        };
        if (state.chart) state.chart.destroy();
        state.chart = new Chart(canvas, {
          type: ring ? 'doughnut' : 'bar',
          data: {labels: visible.map(r => wrap(r[categoryField], horizontal ? (innerWidth < 600 ? 9 : 18) : 8)), datasets},
          plugins: [center],
          options: {
            responsive: true, maintainAspectRatio: false, animation: reduced ? false : {duration: 250},
            indexAxis: horizontal ? 'y' : 'x', cutout: ring ? '58%' : undefined,
            layout: {padding: 4},
            scales: ring ? {} : horizontal ? {x: valueAxis, y: categoryAxis} : {x: categoryAxis, y: valueAxis},
            plugins: {
              legend: {display: ring || series.length > 1, position: ring && innerWidth > 600 ? 'right' : 'bottom',
                labels: {boxWidth: 12, padding: 12, generateLabels: ring ? chart =>
                  Chart.overrides.doughnut.plugins.legend.labels.generateLabels(chart).map((label, i) => ({...label,
                    text: String(visible[i][categoryField]) + ' ' + format(visible[i].call_count) + '通 / ' + format(visible[i].composition_rate, true)})) :
                  Chart.defaults.plugins.legend.labels.generateLabels}},
              tooltip: {callbacks: {
                title: items => items.length ? String(visible[items[0].dataIndex][categoryField]) : '',
                label: context => {
                  const row = visible[context.dataIndex]; const measure = series[context.datasetIndex];
                  if (measure.numerator_field) return `${measure.label}：${format(row[measure.numerator_field])} / ${format(row[measure.denominator_field])} = ${format(row[measure.field], true)}`;
                  return `${measure.label}：${format(row[measure.field])} ${view.unit}` + (ring ? `；${format(row.composition_rate, true)}` : '');
                },
                afterLabel: context => {
                  const row = visible[context.dataIndex];
                  if (spec.dataset_id === 'touch_intent') return `该档客户 ${format(row.customer_count)}；贡献通话 ${format(row.call_count)} 通`;
                  return finite(row.call_count) && view.unit === '%' ? `该分类通话数：${format(row.call_count)} 通` : '';
                }
              }}
            }
          }
        });
        window.reportCharts[spec.id] = state.chart;
        if (focusKey) Array.from(controls.querySelectorAll('button')).find(b => b.dataset.control === focusKey)?.focus();
      };
      draw();
      let width = innerWidth;
      window.addEventListener('resize', () => {
        if (innerWidth === width) return;
        width = innerWidth;
        try { draw(); } catch (error) { fail(spec, error); }
      });
    } catch (error) { fail(spec, error); }
  }
})();
