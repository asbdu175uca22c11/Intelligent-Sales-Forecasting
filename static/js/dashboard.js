// Draws charts with Chart.js. Data is supplied by the server inside the page.
(function () {
  const navy = '#14305c', teal = '#1a9aa0', orange = '#e08a1e';

  if (typeof DASH_DATA !== 'undefined') {
    new Chart(document.getElementById('trendChart'), {
      type: 'line',
      data: { labels: DASH_DATA.dates,
              datasets: [{ label: 'Daily sales', data: DASH_DATA.sales, borderColor: navy,
                           backgroundColor: 'rgba(20,48,92,0.08)', fill: true, pointRadius: 0, tension: 0.2 }] },
      options: { responsive: true, scales: { x: { ticks: { maxTicksLimit: 10 } } } }
    });
    const row = document.getElementById('breakdownRow');
    Object.keys(DASH_DATA.breakdowns).forEach(function (key) {
      const b = DASH_DATA.breakdowns[key];
      const col = document.createElement('div');
      col.className = key === 'Monthly' ? 'col-12' : 'col-md-6';
      col.innerHTML = '<div class="card"><div class="card-body"><h6>' +
        (key === 'Monthly' ? 'Monthly sales' : 'Sales by ' + key) + '</h6><canvas></canvas></div></div>';
      row.appendChild(col);
      new Chart(col.querySelector('canvas'), {
        type: 'bar',
        data: { labels: b.labels, datasets: [{ label: 'Sales', data: b.values, backgroundColor: teal }] },
        options: { plugins: { legend: { display: false } } }
      });
    });
  }

  if (typeof FORECAST_DATA !== 'undefined') {
    const d = FORECAST_DATA;
    const labels = d.history_dates.concat(d.forecast_dates);
    const padH = new Array(d.forecast_dates.length).fill(null);
    const padF = new Array(d.history_dates.length).fill(null);
    new Chart(document.getElementById('forecastChart'), {
      type: 'line',
      data: { labels: labels, datasets: [
        { label: 'Historical sales', data: d.history.concat(padH), borderColor: navy, pointRadius: 0 },
        { label: 'Forecast', data: padF.concat(d.forecast), borderColor: orange, borderDash: [6, 4], pointRadius: 0 }] },
      options: { responsive: true, scales: { x: { ticks: { maxTicksLimit: 10 } } } }
    });
    new Chart(document.getElementById('testChart'), {
      type: 'line',
      data: { labels: d.details.test.dates, datasets: [
        { label: 'Actual', data: d.details.test.actual, borderColor: navy, pointRadius: 2 },
        { label: 'Predicted', data: d.details.test.predicted, borderColor: teal, borderDash: [6, 4], pointRadius: 2 }] },
      options: { responsive: true }
    });
  }
})();
