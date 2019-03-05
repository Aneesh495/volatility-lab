const colors = ["#63e6c7", "#8baeff", "#efbf79", "#e294e6"];

function niceRange(values, minimum) {
  const lo = Math.min(...values), hi = Math.max(...values);
  const padding = Math.max((hi - lo) * 0.12, minimum);
  return [lo - padding, hi + padding];
}

function chart(canvas, data, options) {
  const dpr = window.devicePixelRatio || 1;
  const width = Math.max(100, canvas.clientWidth - 8);
  const height = Math.max(100, canvas.clientHeight - 10);
  canvas.width = Math.round(width * dpr);
  canvas.height = Math.round(height * dpr);
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.font = "10px ui-monospace, monospace";
  if (!data.length) {
    ctx.textAlign = "center";
    ctx.fillStyle = "#a3b0c4";
    ctx.fillText(options.empty, width / 2, height / 2);
    return;
  }
  const left = width < 410 ? 61 : 74;
  const right = width - 21, top = 13, bottom = height - 31;
  const all = data.flatMap(item => item.line.concat(item.points || []));
  const [xmin, xmax] = niceRange(all.map(item => item[0]), 0.001);
  const vertical = all.map(item => item[1]);
  if (options.zero) vertical.push(0);
  const [ymin, ymax] = niceRange(vertical, 0.002);
  const cx = x => left + (x - xmin) / (xmax - xmin) * (right - left);
  const cy = y => bottom - (y - ymin) / (ymax - ymin) * (bottom - top);

  for (let tick = 0; tick <= 4; tick += 1) {
    const y = ymin + (ymax - ymin) * tick / 4;
    ctx.beginPath();
    ctx.strokeStyle = "#2a3549";
    ctx.setLineDash([]);
    ctx.moveTo(left, cy(y));
    ctx.lineTo(right, cy(y));
    ctx.stroke();
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    ctx.fillStyle = "#a3b0c4";
    ctx.fillText(options.formatY(y), left - 10, cy(y));

    const x = xmin + (xmax - xmin) * tick / 4;
    ctx.textAlign = "center";
    ctx.fillText(options.formatX(x), cx(x), bottom + 15);
    ctx.beginPath();
    ctx.strokeStyle = "#242e3f";
    ctx.moveTo(cx(x), top);
    ctx.lineTo(cx(x), bottom);
    ctx.stroke();
  }
  if (options.zero && ymin < 0 && 0 < ymax) {
    ctx.beginPath();
    ctx.strokeStyle = "#7c8ca6";
    ctx.setLineDash([4, 4]);
    ctx.moveTo(left, cy(0));
    ctx.lineTo(right, cy(0));
    ctx.stroke();
    ctx.setLineDash([]);
  }
  data.forEach((series, index) => {
    const color = colors[index % colors.length];
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.strokeStyle = color;
    series.line.forEach(([x, y], i) => {
      if (i === 0) ctx.moveTo(cx(x), cy(y)); else ctx.lineTo(cx(x), cy(y));
    });
    ctx.stroke();
    ctx.lineWidth = 1;
    for (const [x, y] of series.points || []) {
      ctx.beginPath();
      ctx.fillStyle = color + "a6";
      ctx.arc(cx(x), cy(y), 2.3, 0, Math.PI * 2);
      ctx.fill();
    }
  });
}

export function smile(canvas, slices) {
  const series = slices.map(item => ({line: item.curve, points: item.observations}));
  chart(canvas, series, {
    formatX: value => value.toFixed(2),
    formatY: value => (value * 100).toFixed(1) + "%",
    empty: "Insufficient supported strikes",
  });
}

export function payoff(canvas, grid) {
  chart(canvas, grid.length ? [{line: grid}] : [], {
    formatX: value => (value / 100).toFixed(0),
    formatY: value => "$" + Math.round(value / 100).toLocaleString("en-US"),
    zero: true, empty: "No single-expiry payoff available",
  });
}
