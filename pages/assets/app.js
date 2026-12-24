"use strict";

const SVG = "http://www.w3.org/2000/svg";
const PERIODS = { train: "Train", validation: "Validation", heldout: "Held-out" };
const COSTS = { base: "0.5 % per side", stress: "1.0 % per side" };
const EXITS = { exit_signal: "10-day low", force_exit: "period end", stop_loss: "−20\u00a0% stop" };
const K2_FACTOR = 0.6; // H1.md: held-out drawdown ≤ 0.6 × buy-and-hold's
const TRADE_SCALE = 70; // fixed ±% domain for the trade bars, so runs compare
const state = { period: "heldout", cost: "base" };
let data = null;
let stats = null;
let physics = null;
// Why an optional file is absent, shown instead of a bare "not loaded".
const notLoaded = { stats: "not loaded", physics: "not loaded" };

const eur = new Intl.NumberFormat("en-GB", { style: "currency", currency: "EUR", maximumFractionDigits: 0 });
const minus = (s) => s.replace("-", "−");
const pct = (v, signed = true) => minus(`${signed && v > 0 ? "+" : ""}${v.toFixed(1)}\u00a0%`);
const runName = () => `${PERIODS[state.period]}, ${COSTS[state.cost]}`;

function el(name, attrs = {}, parent) {
  const node = document.createElementNS(SVG, name);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (parent) parent.appendChild(node);
  return node;
}

function html(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function niceTicks(min, max, count) {
  const span = max - min || 1;
  const raw = span / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= count) || 10 * mag;
  const ticks = [];
  for (let t = Math.floor(min / step) * step; t <= max + step * 1e-9; t += step) ticks.push(+t.toFixed(10));
  return ticks;
}

function drawdowns(values) {
  let peak = -Infinity;
  return values.map((v) => {
    peak = Math.max(peak, v);
    return -((peak - v) / peak) * 100;
  });
}

function positionSpans(run) {
  const index = new Map(run.dates.map((d, i) => [d, i]));
  return run.trades.map((t) => [index.get(t.open.slice(0, 10)) ?? 0, index.get(t.close.slice(0, 10)) ?? run.dates.length - 1]);
}

function yearTicks(dates) {
  const out = [];
  dates.forEach((d, i) => {
    if (d.slice(5) === "01-01" || (i > 0 && d.slice(0, 4) !== dates[i - 1].slice(0, 4))) out.push([i, d.slice(0, 4)]);
  });
  if (dates[0].slice(5, 7) === "01" && dates[0].slice(8) <= "07" && !out.some(([, y]) => y === dates[0].slice(0, 4))) {
    out.push([0, dates[0].slice(0, 4)]);
  }
  if (out.length < 2) {
    dates.forEach((d, i) => {
      if (d.slice(8) === "01" && ["01", "04", "07", "10"].includes(d.slice(5, 7)) && !out.some(([j]) => j === i)) {
        out.push([i, d.slice(0, 7)]);
      }
    });
  }
  return out.sort((a, b) => a[0] - b[0]);
}

function hours(open, close) {
  return (Date.parse(`${close.replace(" ", "T")}:00Z`) - Date.parse(`${open.replace(" ", "T")}:00Z`)) / 36e5;
}

function drawChart(container, run, opts) {
  container.textContent = "";
  const width = container.clientWidth;
  const height = container.clientHeight;
  const narrow = width < 520;
  const m = {
    top: 14,
    right: narrow ? 60 : 72,
    bottom: opts.spans ? 42 : 24,
    left: narrow ? 52 : 64,
  };
  const w = width - m.left - m.right;
  const h = height - m.top - m.bottom;
  const plotW = w;
  const svg = el("svg", { viewBox: `0 0 ${width} ${height}` }, container);
  const art = el("g", { "aria-hidden": "true" }, svg);
  const n = run.dates.length;
  const series = opts.series;
  const all = series.flatMap((s) => s.values);
  let lo = Math.min(...all, opts.floor ?? Infinity);
  if (opts.tight) lo *= 0.95;
  let hi = Math.max(...all, opts.ceil ?? -Infinity);
  let ticks = niceTicks(lo, hi, narrow ? Math.max(3, opts.tickCount - 1) : opts.tickCount);
  if (opts.tight) ticks = ticks.filter((t) => t >= lo);
  else lo = Math.min(lo, ticks[0]);
  hi = Math.max(hi, ticks[ticks.length - 1]);
  const x = (i) => m.left + (i / (n - 1)) * plotW;
  const y = (v) => m.top + (1 - (v - lo) / (hi - lo)) * h;

  const grid = el("g", { class: "grid" }, art);
  for (const t of ticks) {
    el("line", { x1: m.left, x2: m.left + w, y1: y(t), y2: y(t) }, grid);
    el("text", { class: "tick", x: m.left - 8, y: y(t) + 4, "text-anchor": "end" }, art).textContent = opts.format(t);
  }
  el("line", { class: "baseline", x1: m.left, x2: m.left + plotW, y1: y(opts.baseline), y2: y(opts.baseline) }, art);
  for (const [i, label] of yearTicks(run.dates)) {
    el("text", { class: "tick", x: x(i), y: height - 5, "text-anchor": "middle" }, art).textContent = label;
  }

  if (opts.spans) {
    const g = el("g", {}, art);
    const top = m.top + h + 6;
    el("rect", { class: "flat-track", x: m.left, y: top, width: plotW, height: 8 }, g);
    for (const [a, b] of opts.spans) {
      el("rect", { class: "in-span", x: x(a), y: top, width: Math.max(1.5, x(b) - x(a)), height: 8 }, g);
    }
  }

  if (opts.limit !== undefined) {
    const ly = y(opts.limit);
    el("line", { class: "limit-line", x1: m.left, x2: m.left + plotW, y1: ly, y2: ly }, art);
    el("text", { class: "limit-label", x: m.left + 6, y: ly + 15 }, art).textContent =
      `K2 limit ${opts.format(opts.limit, true)}`;
  }

  for (const s of series) {
    const points = s.values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`);
    if (opts.area && s.key === "strategy") {
      el("path", { class: `area-${s.key}`, d: `M${x(0)},${y(opts.baseline)}L${points.join("L")}L${x(n - 1)},${y(opts.baseline)}Z` }, art);
    }
    el("path", { class: `line ${s.key}`, d: `M${points.join("L")}` }, art);
  }

  if (opts.endLabels) {
    const ends = series.map((s) => ({ s, y: y(s.values[n - 1]) })).sort((a, b) => a.y - b.y);
    if (ends.length === 2 && ends[1].y - ends[0].y < 16) {
      const mid = (ends[0].y + ends[1].y) / 2;
      ends[0].y = mid - 8;
      ends[1].y = mid + 8;
    }
    for (const e of ends) {
      el("circle", { class: `dot ${e.s.key}`, cx: x(n - 1), cy: y(e.s.values[n - 1]), r: 3.5 }, art);
      el("text", { class: `end-label ${e.s.key}`, x: x(n - 1) + 8, y: e.y + 4 }, art).textContent = opts.format(e.s.values[n - 1]);
    }
  }

  const cross = el("line", { class: "crosshair", y1: m.top, y2: m.top + h, visibility: "hidden" }, art);
  const dots = series.map((s) => el("circle", { class: `dot ${s.key}`, r: 4, visibility: "hidden" }, art));
  const hit = el("rect", { class: "hit", x: m.left, y: m.top, width: plotW, height: h, tabindex: "0", role: "slider", "aria-label": opts.aria, "aria-valuemin": 0, "aria-valuemax": n - 1 }, svg);
  let focusIndex = n - 1;
  const describe = (i) => {
    hit.setAttribute("aria-valuenow", i);
    hit.setAttribute("aria-valuetext", `${run.dates[i]}, ${series.map((s) => `${s.name} ${opts.format(s.values[i], true)}`).join(", ")}, H1 ${inTrade(run, run.dates[i]) ? "in a trade" : "in cash"}`);
  };
  describe(focusIndex);

  const show = (i) => {
    i = Math.max(0, Math.min(n - 1, i));
    focusIndex = i;
    describe(i);
    cross.setAttribute("x1", x(i));
    cross.setAttribute("x2", x(i));
    cross.setAttribute("visibility", "visible");
    series.forEach((s, k) => {
      dots[k].setAttribute("cx", x(i));
      dots[k].setAttribute("cy", y(s.values[i]));
      dots[k].setAttribute("visibility", "visible");
    });
    const box = container.getBoundingClientRect();
    showTooltip(run, i, series, opts.format, box.left + x(i), box.top + m.top);
  };
  const hide = () => {
    cross.setAttribute("visibility", "hidden");
    dots.forEach((d) => d.setAttribute("visibility", "hidden"));
    hideTooltip();
  };
  const indexAt = (clientX) => {
    const box = svg.getBoundingClientRect();
    return Math.round(((clientX - box.left - m.left) / plotW) * (n - 1));
  };
  // pointerdown first, so that the focus which follows a tap shows the tapped day.
  hit.addEventListener("pointerdown", (e) => show(indexAt(e.clientX)));
  hit.addEventListener("pointermove", (e) => show(indexAt(e.clientX)));
  hit.addEventListener("pointerleave", (e) => {
    if (e.pointerType === "mouse") hide();
  });
  hit.addEventListener("pointercancel", hide); // the finger scrolls the page instead
  hit.addEventListener("focus", () => show(focusIndex));
  hit.addEventListener("blur", hide);
  hit.addEventListener("keydown", (e) => {
    const step = e.shiftKey ? 30 : 1;
    if (e.key === "ArrowRight" || e.key === "ArrowUp") show(focusIndex + step);
    else if (e.key === "ArrowLeft" || e.key === "ArrowDown") show(focusIndex - step);
    else if (e.key === "Home") show(0);
    else if (e.key === "End") show(n - 1);
    else if (e.key === "Escape") hide();
    else return;
    e.preventDefault();
  });
}

// The exit day is no longer "in a trade": the position closes on it.
const inTrade = (run, d) => run.trades.find((t) => t.open.slice(0, 10) <= d && d < t.close.slice(0, 10));

const tooltip = document.getElementById("tooltip");

function showTooltip(run, i, series, format, cx, cy) {
  tooltip.textContent = "";
  tooltip.appendChild(html("div", "date", run.dates[i]));
  for (const s of series) {
    const row = html("div", `row ${s.key}`);
    row.append(html("strong", "", format(s.values[i], true)), html("span", "", s.name));
    tooltip.appendChild(row);
  }
  const trade = inTrade(run, run.dates[i]);
  tooltip.appendChild(html("div", "flag", trade ? `● H1 in a trade since ${trade.open.slice(0, 10)}` : "○ H1 in cash"));
  tooltip.hidden = false;
  // Document coordinates: the tooltip scrolls with its chart.
  const tw = tooltip.offsetWidth;
  const width = document.documentElement.clientWidth;
  let left = cx + 14;
  if (left + tw > width - 8) left = cx - tw - 14;
  tooltip.style.left = `${window.scrollX + Math.max(8, left)}px`;
  tooltip.style.top = `${window.scrollY + cy}px`;
}

function hideTooltip() {
  tooltip.hidden = true;
}

const mean = (xs) => xs.reduce((a, b) => a + b, 0) / xs.length;
const sd = (xs) => {
  const m = mean(xs);
  return Math.sqrt(xs.reduce((a, b) => a + (b - m) ** 2, 0) / (xs.length - 1));
};
const fixed = (v, digits = 2) => minus(v.toFixed(digits));

// Descriptive statistics from the daily series (last 4h close per UTC day).
function dailyStats(values) {
  const r = values.slice(1).map((v, i) => v / values[i] - 1);
  const m = mean(r);
  const s = sd(r);
  const downside = Math.sqrt(r.reduce((a, x) => a + Math.min(x, 0) ** 2, 0) / r.length);
  return { r, vol: s * Math.sqrt(365) * 100, sharpe: (m / s) * Math.sqrt(365), sortino: (m / downside) * Math.sqrt(365) };
}

function renderStats(run) {
  const root = document.getElementById("stats");
  const set = (field, text) => {
    root.querySelector(`[data-f="${field}"]`).textContent = text;
  };
  const h1 = dailyStats(run.strategy);
  const bh = dailyStats(run.buy_hold);
  const cov = mean(h1.r.map((x, i) => (x - mean(h1.r)) * (bh.r[i] - mean(bh.r)))) * (h1.r.length / (h1.r.length - 1));
  const beta = cov / sd(bh.r) ** 2;
  const corr = cov / (sd(h1.r) * sd(bh.r));

  set("ret", pct(run.net_return_pct));
  const closes = (run.buy_hold.at(-1) / data.notional_eur - 1) * 100;
  const withSub = (field, main, sub) => {
    set(field, main);
    root.querySelector(`[data-f="${field}"]`).append(html("span", "sub", sub));
  };
  withSub("b-ret", pct(run.buy_hold_net_return_pct), `${pct(closes)} on H1's closes`);
  set("cagr", pct(run.cagr_pct));
  set("b-cagr", pct(run.buy_hold_cagr_pct));
  set("dd", pct(run.mtm_max_drawdown_pct, false));
  set("b-dd", pct(run.buy_hold_max_drawdown_pct, false));
  set("vol", pct(h1.vol, false));
  set("b-vol", pct(bh.vol, false));
  const sharpeCi = stats?.runs?.[`${state.period}-${state.cost}`]?.bootstrap_sharpe?.sharpe_ci95;
  if (Array.isArray(sharpeCi) && ok(...sharpeCi)) withSub("sharpe", fixed(h1.sharpe), `95\u00a0% interval ${fixed(sharpeCi[0])} to ${fixed(sharpeCi[1])}`);
  else set("sharpe", fixed(h1.sharpe));
  set("b-sharpe", fixed(bh.sharpe));
  set("sortino", fixed(h1.sortino));
  set("b-sortino", fixed(bh.sortino));
  set("calmar", fixed(run.net_return_pct / run.mtm_max_drawdown_pct));
  withSub("b-calmar", fixed(run.buy_hold_net_return_pct / run.buy_hold_max_drawdown_pct), `${fixed(closes / run.buy_hold_max_drawdown_pct)} on H1's closes`);
  set("beta", `${fixed(beta)}, ${fixed(corr)}`);

  const r = run.trades.map((t) => t.return_pct);
  const wins = r.filter((x) => x > 0);
  const losses = r.filter((x) => x <= 0);
  const sum = (xs) => xs.reduce((a, b) => a + b, 0);
  const top = [...r].sort((a, b) => b - a).slice(0, 2);
  const held = run.trades.map((t) => hours(t.open, t.close)).sort((a, b) => a - b);
  const median = held.length % 2 ? held[(held.length - 1) / 2] : (held[held.length / 2 - 1] + held[held.length / 2]) / 2;
  const t = mean(r) / (sd(r) / Math.sqrt(r.length));
  set("n", `${r.length}, ${wins.length}`);
  set("mean", `${pct(mean(r))} (${pct(sd(r), false)})`);
  set("t", fixed(t));
  set("pf", losses.length ? fixed(sum(wins) / -sum(losses)) : "n/a");
  set("wl", `${wins.length ? pct(mean(wins)) : "n/a"} / ${losses.length ? pct(mean(losses)) : "n/a"}`);
  set("top2", minus(`${pct(sum(top)).replace("\u00a0%", "\u00a0pp")} / ${pct(sum(r) - sum(top)).replace("\u00a0%", "\u00a0pp")}`));
  set("hold", `${Math.round(median / 24)}\u00a0d`);
  set(
    "status",
    !Number.isFinite(t)
      ? `t is not available (n = ${r.length}).`
      : Math.abs(t) < 2
        ? `|t| < 2: the mean trade is not distinguishable from zero at conventional levels (n = ${r.length}).`
        : `|t| ≥ 2: the mean trade is distinguishable from zero at conventional levels (n = ${r.length}).`,
  );
  document.getElementById("stats-range").textContent = `${run.dates[0]} → ${run.dates.at(-1)}`;
  root.classList.remove("is-loading");
}

// Statistical assessment (statistics.json), as display strings. Pure, so it can be checked without a DOM.
const NA = "n/a";
const ok = (...vs) => vs.every((v) => typeof v === "number" && Number.isFinite(v));
const sgn = (v, digits, unit = "") => minus(`${v > 0 ? "+" : ""}${v.toFixed(digits)}${unit}`);
const share = (p) => (ok(p) ? `${(p * 100).toFixed(1)}\u00a0%` : NA);

function assessmentText(s) {
  const mci = s.bootstrap_trades.mean_ci95_pct;
  const sci = s.bootstrap_trades.sum_ci95_pp;
  const shci = s.bootstrap_sharpe.sharpe_ci95;
  const pw = s.power;
  const rt = s.random_timing;
  const ce = s.constant_exposure;
  const range = (ci, f) => (ci && ok(ci[0], ci[1]) ? `${f(ci[0])} to ${f(ci[1])}` : NA);
  const spread = (d, signed) => (d && ok(d.p50, d.p5, d.p95) ? { mid: pct(d.p50, signed), range: `[${pct(d.p5, signed)}, ${pct(d.p95, signed)}]` } : { mid: NA, range: "" });
  const years = pw.years_needed;
  const rtRet = spread(rt.net_return_pct, true);
  const rtDd = spread(rt.max_drawdown_pct, false);
  const t = s.trades.t_stat;
  const zero = mci && ok(mci[0], mci[1]) ? mci[0] <= 0 && mci[1] >= 0 : null;
  const verdict = [
    !ok(t)
      ? "The t-statistic of the mean trade is not available."
      : Math.abs(t) < 2
        ? `The mean trade is not distinguishable from zero (t ≈ ${fixed(t, 1)});`
        : `The mean trade is distinguishable from zero (t ≈ ${fixed(t, 1)});`,
    zero === null ? "" : zero ? "the 95 % interval for the mean trade includes zero." : "the 95 % interval for the mean trade excludes zero.",
    !ok(rt.p_return_ge_actual)
      ? ""
      : rt.p_return_ge_actual >= 0.05
        ? `Random timing at equal exposure did at least as well in ${share(rt.p_return_ge_actual)} of trials, so the timing itself is not shown to add value.`
        : `Random timing at equal exposure did as well in only ${share(rt.p_return_ge_actual)} of trials.`,
  ].filter(Boolean).join(" ");
  return {
    "mean-ci": range(mci, (v) => pct(v)),
    "p-mean": share(s.bootstrap_trades.p_mean_le_zero),
    "sum-ci": range(sci, (v) => sgn(v, 0, "\u00a0pp")),
    "sharpe-ci": range(shci, (v) => fixed(v)),
    power: ok(pw.trades_needed)
      ? `${pw.trades_needed}${ok(years, pw.trades_per_year_observed) ? ` (≈ ${years >= 10 ? Math.round(years) : years.toFixed(1)} years at ${pw.trades_per_year_observed.toFixed(1)} trades/year)` : ""}`
      : NA,
    "ret-h1": ok(s.strategy.net_return_pct) ? pct(s.strategy.net_return_pct) : NA,
    "ret-rt": rtRet,
    "ret-ce": ok(ce.net_return_pct) ? pct(ce.net_return_pct) : NA,
    "dd-h1": ok(s.strategy.max_drawdown_pct_daily) ? pct(s.strategy.max_drawdown_pct_daily, false) : NA,
    "dd-rt": rtDd,
    "dd-ce": ok(ce.max_drawdown_pct) ? pct(ce.max_drawdown_pct, false) : NA,
    "bench-note":
      `Random timings that did at least as well: ${share(rt.p_return_ge_actual)}; ` +
      `that had a smaller drawdown: ${share(rt.p_drawdown_le_actual)}. ` +
      `Exposure fraction used: ${ok(ce.exposure_fraction) ? pct(ce.exposure_fraction * 100, false) : NA}.`,
    verdict,
    yearly: s.yearly.map((y) => ({
      year: String(y.year),
      span: [`${y.year - 1}-12-31`, `${y.year}-01-01`].includes(y.from) && y.to === `${y.year}-12-31` ? "" : `${y.from} → ${y.to}`,
      h1: ok(y.strategy_pct) ? pct(y.strategy_pct) : NA,
      hold: ok(y.buy_hold_pct) ? pct(y.buy_hold_pct) : NA,
    })),
  };
}

// One interval row. Positions are percentages of a domain that always contains zero.
function interval(o) {
  const fig = html("figure", "iv");
  const cap = document.createElement("figcaption");
  cap.append(html("b", "", o.title), " ", html("span", "", o.kind));
  fig.append(cap);
  if (!ok(o.a, o.b, o.point, ...(o.other === undefined ? [] : [o.other]))) {
    fig.append(html("p", "iv-text", "No interval recorded for this run."));
    return fig;
  }
  const values = [0, o.a, o.b, o.point, o.other ?? 0];
  const span = Math.max(...values) - Math.min(...values);
  const lo = Math.min(...values) - span * 0.14;
  const hi = Math.max(...values) + span * 0.14;
  const x = (v) => ((v - lo) / (hi - lo)) * 100;
  const sim = o.other !== undefined;
  const plot = html("div", sim ? "iv-plot iv-two" : "iv-plot");
  plot.setAttribute("aria-hidden", "true");
  const add = (cls, vars, text) => {
    const node = html(text === undefined ? "i" : "span", cls, text);
    for (const [k, v] of Object.entries(vars)) node.style.setProperty(k, v.toFixed(2));
    // Labels near an edge grow inwards instead of leaving the plot.
    if (text !== undefined && vars["--x"] < 12) node.style.transform = "translateX(-20%)";
    if (text !== undefined && vars["--x"] > 84) node.style.transform = "translateX(-80%)";
    plot.append(node);
  };
  add("iv-zero", { "--x": x(0) });
  add(sim ? "iv-sim" : "iv-ci", { "--a": x(o.a), "--b": x(o.b) });
  if (sim) {
    add("iv-med", { "--x": x(o.median) });
    add("iv-h1", { "--x": x(o.point) });
    add("iv-ce", { "--x": x(o.other) });
    // A long label: it starts next to the zero line, on the side with more room.
    const right = x(0) <= 50;
    const label = html("span", `lb lb-sub ${right ? "right" : "left"}`, `□ constant exposure ${o.f(o.other)}`);
    label.style.setProperty("--x", (x(0) + (right ? 1 : -1)).toFixed(2));
    plot.append(label);
  } else add("iv-pt", { "--x": x(o.point) });
  add("lb lb-top", { "--x": x(o.point) }, sim ? `H1 ${o.f(o.point)}` : o.f(o.point));
  add("lb lb-end", { "--x": x(o.a) }, o.f(o.a));
  add("lb lb-end", { "--x": x(o.b) }, o.f(o.b));
  add("lb lb-zero", { "--x": x(0) }, "zero");
  const p = html("p", "iv-text");
  p.append(html("strong", "", o.lead), o.text);
  fig.append(plot, p);
  return fig;
}

function renderIntervals(s) {
  const bt = s.bootstrap_trades;
  const rt = s.random_timing;
  const sh = s.bootstrap_sharpe.sharpe_ci95;
  const mci = bt.mean_ci95_pct;
  const inside = (a, b) => (a <= 0 && b >= 0 ? "Zero lies inside." : "Zero lies outside.");
  const signed = (v) => pct(v);
  const num2 = (v) => fixed(v);
  document.getElementById("run-intervals").replaceChildren(
    interval({
      title: `Mean trade, ${s.trades.count} trades`,
      kind: "nominal 95 % confidence interval, bootstrap",
      a: mci?.[0], b: mci?.[1], point: s.trades.mean_pct, f: signed,
      lead: mci ? inside(...mci) : "",
      text: mci
        ? `Mean ${pct(s.trades.mean_pct)}, interval ${pct(mci[0])} to ${pct(mci[1])}.` +
          (state.period === "heldout" ? " With 14 skewed trades the real coverage is nearer 83 to 89 %, mainly because the upper end is too low." : "")
        : "",
    }),
    interval({
      title: "Net return against random timing",
      kind: "5–95 % simulation range at equal exposure, not a confidence interval",
      a: rt.net_return_pct?.p5, b: rt.net_return_pct?.p95, median: rt.net_return_pct?.p50,
      point: s.strategy.net_return_pct, other: s.constant_exposure.net_return_pct, f: signed,
      lead: `Random timing did at least as well in ${share(rt.p_return_ge_actual)} of trials.`,
      text: rt.net_return_pct ? `Median ${pct(rt.net_return_pct.p50)}, range ${pct(rt.net_return_pct.p5)} to ${pct(rt.net_return_pct.p95)}.` : "",
    }),
    interval({
      title: "Sharpe ratio",
      kind: "95 % confidence interval, block bootstrap",
      a: sh?.[0], b: sh?.[1], point: s.strategy.sharpe, f: num2,
      lead: sh ? inside(...sh) : "",
      text: sh ? `Sharpe ${fixed(s.strategy.sharpe)}, interval ${fixed(sh[0])} to ${fixed(sh[1])}.` : "",
    }),
  );
}

function renderAssessment() {
  const status = document.getElementById("assessment-status");
  const tables = document.getElementById("assessment-tables");
  const s = stats?.runs?.[`${state.period}-${state.cost}`];
  if (!s) {
    tables.hidden = true;
    status.hidden = false;
    status.textContent = stats ? "No statistics recorded for this run." : `statistics.json ${notLoaded.stats}.`;
    return;
  }
  const text = assessmentText(s);
  renderIntervals(s);
  const set = (field, value) => {
    tables.querySelector(`[data-s="${field}"]`).textContent = value;
  };
  for (const field of ["mean-ci", "p-mean", "sum-ci", "sharpe-ci", "power", "ret-h1", "ret-ce", "dd-h1", "dd-ce", "bench-note", "verdict"]) {
    set(field, text[field]);
  }
  for (const [field, cell] of [["ret-rt", text["ret-rt"]], ["dd-rt", text["dd-rt"]]]) {
    const td = tables.querySelector(`[data-s="${field}"]`);
    td.textContent = cell.mid;
    if (cell.range) td.append(" ", html("span", "range", cell.range));
  }
  const body = document.getElementById("yearly-body");
  body.textContent = "";
  for (const y of text.yearly) {
    const label = html("th", "", y.year);
    label.scope = "row";
    if (y.span) label.append(html("span", "range sub", y.span));
    const tr = document.createElement("tr");
    tr.append(label, html("td", "num", y.h1), html("td", "num", y.hold));
    body.appendChild(tr);
  }
  status.hidden = true;
  tables.hidden = false;
}

// Market structure and null models (physics.json), as display strings. Pure, so it can be checked without a DOM.
// A missing block gives dashes and a note, never an exception. A cell is a string or { mid, range }.
const DASH = "—";
const at = (o, ...keys) => keys.reduce((a, k) => (a === null || a === undefined ? undefined : a[k]), o);
const num = (v, digits = 2) => (ok(v) ? fixed(v, digits) : DASH);
const pc = (v, signed = true) => (ok(v) ? pct(v, signed) : DASH);
const shr = (v) => (ok(v) ? minus(`${(v * 100).toFixed(v > 0 && v < 0.1 ? 1 : 0)}\u00a0%`) : DASH); // 15 %, 4.2 %
const cnt = (v) => (ok(v) ? (v >= 10 ? String(Math.round(v)) : v.toFixed(1)) : DASH);
const span95 = (d, f) => (d && ok(d.p50, d.p5, d.p95) ? { mid: f(d.p50), range: `(${f(d.p5)} to ${f(d.p95)})` } : { mid: DASH, range: "" });
const pair = (r, f) => (Array.isArray(r) && ok(r[0], r[1]) ? `${f(r[0])} to ${f(r[1])}` : DASH);
const FACT_ROWS = [
  ["vol", "Annualised volatility"],
  ["skew", "Skewness"],
  ["kurt", "Excess kurtosis"],
  ["tail", "Tail index, left / right"],
  ["acf1", "Autocorrelation of returns, lag 1 (4h)"],
  ["acf6", "Autocorrelation of returns, lag 6 (1 day)"],
  ["aacf1", "Autocorrelation of absolute returns, lag 1 (4h)"],
  ["aacf6", "Autocorrelation of absolute returns, lag 6 (1 day)"],
  ["hurst", "Hurst exponent of returns"],
  ["hurst-abs", "Hurst exponent of absolute returns"],
  ["entropy", "Permutation entropy"],
  ["mrw", "MRW intermittency λ²"],
];

function factCells(f) {
  const withShuffle = (v, r, digits) => ({ mid: num(v, digits), range: Array.isArray(r) && ok(r[0], r[1]) ? `(shuffle ${num(r[0], digits)} to ${num(r[1], digits)})` : "" });
  const tl = at(f, "tail_index", "left");
  const tr = at(f, "tail_index", "right");
  return {
    vol: pc(at(f, "annualised_volatility_pct"), false),
    skew: num(at(f, "skewness")),
    kurt: num(at(f, "excess_kurtosis")),
    tail: ok(tl, tr) ? `${num(tl, 1)} / ${num(tr, 1)}` : DASH,
    acf1: num(at(f, "acf_returns", "1")),
    acf6: num(at(f, "acf_returns", "6")),
    aacf1: num(at(f, "acf_abs_returns", "1")),
    aacf6: num(at(f, "acf_abs_returns", "6")),
    hurst: withShuffle(at(f, "hurst", "returns"), at(f, "hurst", "shuffle_range95"), 2),
    "hurst-abs": num(at(f, "hurst", "abs_returns")),
    entropy: withShuffle(at(f, "permutation_entropy", "value"), at(f, "permutation_entropy", "shuffle_range95"), 4),
    mrw: num(at(f, "mrw_lambda2"), 3),
  };
}

function physicsText(p, period, runKey) {
  const cost = String(runKey).split("-")[1];
  const runLabel = `${PERIODS[period] ?? period}, ${COSTS[cost] ?? cost}`;
  const missing = (block) => `No ${block} block in physics.json.`;
  const span = (f) => (f && f.start && f.end ? `${f.start.slice(0, 10)} → ${f.end.slice(0, 10)}${ok(f.candles) ? `, ${f.candles} candles` : ""}` : "");

  const sel = at(p, "stylized_facts", period);
  const full = at(p, "stylized_facts", "full");
  const selCells = factCells(sel);
  const fullCells = factCells(full);
  const scales = at(sel, "hurst", "scales") ?? at(full, "hurst", "scales");
  const facts = {
    head: PERIODS[period] ?? String(period),
    selSpan: span(sel),
    fullSpan: span(full),
    rows: FACT_ROWS.map(([key, label]) => ({ label, sel: selCells[key], full: fullCells[key] })),
    note: !at(p, "stylized_facts")
      ? missing("stylized_facts")
      : !sel
        ? `No stylized facts for the ${(PERIODS[period] ?? period).toLowerCase()} period.`
        : Array.isArray(scales) && ok(scales[0], scales[1])
          ? `Hurst exponents are estimated over scales of ${scales[0]} to ${scales[1]} candles.`
          : "",
  };

  const nullRun = at(p, "null_models", runKey);
  const obs = at(nullRun, "observed");
  const blockDays = at(nullRun, "block_candles") / 6;
  const nullModels = {
    present: Boolean(nullRun),
    observed: nullRun
      ? `H1 in this run (${runLabel}): net return ${pc(at(obs, "net_return_pct"))}, marked-to-market max drawdown ${pc(at(obs, "mtm_max_drawdown_pct"), false)}, ` +
        `${ok(at(obs, "trades")) ? obs.trades : DASH} trades. ${ok(at(nullRun, "trials")) ? `${nullRun.trials} random paths per model` : "Random paths per model: " + DASH}` +
        `${ok(blockDays) ? `, blocks of ${+blockDays.toFixed(1)} days` : ""}.`
      : "",
    rows: Object.values(at(nullRun, "models") ?? {}).map((m) => ({
      label: at(m, "label") ?? DASH,
      ge: shr(at(m, "share_return_ge")),
      le: shr(at(m, "share_drawdown_le")),
      both: shr(at(m, "share_both")),
      ret: span95(at(m, "return_pct"), (v) => pc(v)),
      dd: span95(at(m, "drawdown_pct"), (v) => pc(v, false)),
      trades: cnt(at(m, "trades", "p50")),
    })),
  };
  nullModels.note = !nullRun ? "" : nullModels.rows.length ? "A share near 50 % would mean random markets match H1 as often as not." : missing("models");

  const proto = at(p, "forward_calibration", "protocol");
  const calib = {
    protocol: proto
      ? `Protocol: ${num(proto.trades_required, 0)} closed trades required, F3 drawdown limit ${num(proto.f3_drawdown_limit_pct, 2)} %, ` +
        `P2 factor ${num(proto.p2_factor, 1)}, at most ${num(proto.max_years, 0)} years, fee ${ok(proto.fee) ? `${(proto.fee * 100).toFixed(1)} %` : DASH} per side.`
      : "",
    rows: Object.values(at(p, "forward_calibration", "models") ?? {}).map((m) => ({
      label: at(m, "label") ?? DASH,
      reach: shr(at(m, "share_reached_required_trades")),
      years: span95(at(m, "years_to_required_trades"), cnt),
      perYear: span95(at(m, "trades_per_year"), cnt),
      f3: shr(at(m, "share_f3_stop")),
      p1: shr(at(m, "share_p1_pass")),
      p2: shr(at(m, "share_p2_pass")),
      go: shr(at(m, "share_go")),
    })),
  };
  calib.note = !at(p, "forward_calibration") ? missing("forward_calibration") : calib.rows.length ? "Completion and P1/P2 shares exclude F3-stopped paths. Years are conditional on completion; trades/year ignores stopping. All shares use all simulated paths." : missing("forward_calibration.models");

  const fp = at(p, "first_passage");
  const days = [...new Set([...Object.keys(at(fp, "analytic") ?? {}), ...Object.keys(at(fp, "simulated") ?? {})])].sort((a, b) => a - b);
  const stop = at(fp, "stop_pct");
  const firstPassage = {
    rows: days.map((d) => ({ days: `${d} days`, analytic: shr(at(fp, "analytic", d)), simulated: shr(at(fp, "simulated", d)), bridge: shr(at(fp, "bridge_continuous", d)) })),
    note: !fp
      ? missing("first_passage")
      : `Unconditional Brownian benchmark for touching the ${ok(stop) ? `${minus(`−${stop} %`)} ` : ""}stop with zero log drift at the held-out window's volatility (${pc(at(fp, "sigma_annualised_pct"), false)} a year)` +
        `${ok(at(fp, "trials")) ? `; ${fp.trials} simulated paths` : ""}. ` +
        `Observed median holding time (held-out run): ${ok(at(fp, "observed_median_holding_days")) ? `${cnt(fp.observed_median_holding_days)} days` : DASH}.`,
  };

  const g = at(p, "growth", runKey);
  const tl = at(g, "trade_level");
  const dl = at(g, "daily_level");
  const kl = at(tl, "kelly") ?? tl; // nested under trade_level.kelly; flat keys tolerated
  const fr = at(kl, "growth_at_fractions_pct");
  const growth = {
    run: runLabel,
    "g-mean": pc(at(tl, "mean_pct")),
    "g-time": pc(at(tl, "time_average_growth_pct")),
    "g-drag": pc(at(tl, "volatility_drag_pct"), false),
    "g-kelly": num(at(kl, "kelly_fraction")),
    "g-kelly-un": num(at(kl, "kelly_fraction_unconstrained")),
    "g-kelly-ci": pair(at(kl, "kelly_ci95"), (v) => num(v)),
    "g-zero": shr(at(kl, "share_resamples_zero")),
    "g-fractions": fr ? ["0.25", "0.5", "0.75", "1.0"].map((k) => pc(fr[k])).join(" / ") : DASH,
    "d-mean": pc(at(dl, "annualised_mean_pct")),
    "d-growth": pc(at(dl, "annualised_growth_pct")),
    "d-drag": pc(at(dl, "volatility_drag_pct"), false),
    "d-years": num(at(dl, "years"), 1),
    frontier: (at(g, "frontier") ?? []).map((f) => ({
      fraction: num(at(f, "fraction")),
      growth: pc(at(f, "annualised_growth_pct")),
      dd: pc(at(f, "max_drawdown_pct"), false),
      multiple: ok(at(f, "terminal_multiple")) ? `${num(f.terminal_multiple)}×` : DASH,
    })),
    note: !at(p, "growth") ? missing("growth") : !g ? "No growth figures for this run." : at(g, "qualification") ?? "",
  };

  const led = at(p, "ledger");
  const ledger = {
    "l-trials": ok(at(led, "trials_counted")) ? String(led.trials_counted) : DASH,
    "l-sharpe": num(at(led, "observed_sharpe_annualised")),
    "l-emax": num(at(led, "expected_max_sharpe_annualised")),
    "l-dsr": shr(at(led, "deflated_sharpe_probability")),
    entries: (at(led, "entries") ?? []).map((e) => `${at(e, "id") ?? DASH} · ${String(at(e, "kind") ?? DASH).replace(/_/g, " ")}${at(e, "counted") === false ? " (not counted)" : ""}`),
    note: !led ? missing("ledger") : at(led, "note") ?? "",
  };

  return { facts, nullModels, calib, firstPassage, growth, ledger };
}

function renderPhysics() {
  const status = document.getElementById("physics-status");
  const body = document.getElementById("physics-body");
  if (!physics) {
    body.hidden = true;
    status.hidden = false;
    status.textContent = `physics.json ${notLoaded.physics}.`;
    return;
  }
  const t = physicsText(physics, state.period, `${state.period}-${state.cost}`);
  const set = (field, value) => {
    for (const node of body.querySelectorAll(`[data-p="${field}"]`)) node.textContent = value;
  };
  const cell = (tag, className, value) => {
    const node = html(tag, className);
    if (typeof value === "string") node.textContent = value;
    else {
      node.textContent = value.mid;
      if (value.range) node.append(" ", html("span", "range", value.range));
    }
    return node;
  };
  const fill = (id, rows, width, build) => {
    const tbody = document.getElementById(id);
    tbody.textContent = "";
    for (const row of rows.length ? rows.map(build) : [[DASH, ...Array(width - 1).fill(DASH)]]) {
      const tr = document.createElement("tr");
      row.forEach((value, i) => {
        const c = cell(i === 0 ? "th" : "td", i === 0 ? "" : "num", value);
        if (i === 0) c.scope = "row";
        tr.appendChild(c);
      });
      tbody.appendChild(tr);
    }
  };

  set("facts-sel-head", t.facts.head);
  set("facts-sel-span", t.facts.selSpan);
  set("facts-full-span", t.facts.fullSpan);
  set("facts-note", t.facts.note);
  fill("physics-facts-body", t.facts.rows, 3, (r) => [r.label, r.sel, r.full]);

  const nullStatus = document.getElementById("physics-null-status");
  document.getElementById("physics-null-wrap").hidden = !t.nullModels.present;
  nullStatus.hidden = t.nullModels.present;
  nullStatus.textContent = t.nullModels.present ? "" : "No null-model run for this cost level.";
  set("null-observed", t.nullModels.observed);
  set("null-note", t.nullModels.note);
  fill("physics-null-body", t.nullModels.rows, 7, (r) => [r.label, r.ge, r.le, r.both, r.ret, r.dd, r.trades]);

  set("calib-protocol", t.calib.protocol);
  set("calib-note", t.calib.note);
  fill("physics-calib-body", t.calib.rows, 8, (r) => [r.label, r.go, r.reach, r.years, r.perYear, r.f3, r.p1, r.p2]);

  set("fp-note", t.firstPassage.note);
  fill("physics-fp-body", t.firstPassage.rows, 4, (r) => [r.days, r.analytic, r.simulated, r.bridge]);

  for (const key of ["g-mean", "g-time", "g-drag", "g-kelly", "g-kelly-un", "g-kelly-ci", "g-zero", "g-fractions", "d-mean", "d-growth", "d-drag", "d-years"]) {
    set(key, t.growth[key]);
  }
  set("growth-run", `(${t.growth.run})`);
  set("growth-note", t.growth.note);
  fill("physics-frontier-body", t.growth.frontier, 4, (r) => [r.fraction, r.growth, r.dd, r.multiple]);

  for (const key of ["l-trials", "l-sharpe", "l-emax", "l-dsr"]) set(key, t.ledger[key]);
  set("ledger-note", t.ledger.note);
  const list = document.getElementById("physics-ledger-list");
  list.textContent = "";
  for (const entry of t.ledger.entries) list.appendChild(html("li", "", entry));

  renderAnswers();
  status.hidden = true;
  body.hidden = false;
}

// The few answers above the full tables: the same recorded values, drawn.
function renderAnswers() {
  const key = `${state.period}-${state.cost}`;
  const shares = (id, models, field, none) => {
    const list = document.getElementById(id);
    list.textContent = "";
    for (const m of Object.values(models ?? {})) {
      const bar = document.createElement("i");
      bar.setAttribute("aria-hidden", "true");
      bar.style.setProperty("--w", `${(at(m, field) ?? 0) * 100}%`);
      const li = html("li");
      li.append(html("span", "", at(m, "label") ?? DASH), html("b", "", shr(at(m, field))), bar);
      list.append(li);
    }
    if (!list.children.length) list.append(html("li", "", none));
  };
  shares("answer-null", at(physics, "null_models", key, "models"), "share_return_ge", "No null-model run for this cost level.");
  shares("answer-go", at(physics, "forward_calibration", "models"), "share_go", "No calibration in physics.json.");
  document.getElementById("answer-stop").textContent = shr(at(physics, "first_passage", "analytic", "30"));
  const kelly = at(physics, "growth", key, "trade_level", "kelly", "kelly_ci95");
  document.getElementById("answer-kelly").textContent = pair(kelly, (v) => num(v));
}

function renderTrades(run) {
  document.getElementById("trades-title").textContent = `Trades (${run.trades.length}), ${runName()}`;
  document.getElementById("force-note").hidden = !run.trades.some((t) => t.exit === "force_exit");
  const body = document.getElementById("trades-body");
  body.textContent = "";
  run.trades.forEach((t, i) => {
    const tr = document.createElement("tr");
    const held = hours(t.open, t.close);
    const bar = html("div", "bar");
    const fill = html("i", t.return_pct < 0 ? "neg" : "");
    const share = (Math.min(Math.abs(t.return_pct), TRADE_SCALE) / TRADE_SCALE) * 50;
    fill.style.left = t.return_pct < 0 ? `${50 - share}%` : "50%";
    fill.style.width = `${Math.max(share, 0.4)}%`;
    bar.appendChild(fill);
    const barCell = html("td");
    barCell.setAttribute("aria-hidden", "true");
    barCell.appendChild(bar);
    const why = EXITS[t.exit] ?? t.exit.replace(/_/g, " ");
    const exit = html("td", "c-why", why);
    const entry = html("td", "", t.open);
    entry.append(html("span", "narrow", `→\u00a0${t.close.replace(" ", "\u00a0")}, ${why.replace(" ", "\u00a0")}`)); // phones have no room for the exit columns
    const ret = html("td", "num", pct(t.return_pct));
    if (t.exit === "force_exit") {
      const mark = html("span", "", "\u00a0†");
      mark.setAttribute("aria-hidden", "true");
      ret.append(mark, html("span", "visually-hidden", ", closed at period end"));
    }
    tr.append(
      html("td", "num", String(i + 1)),
      entry,
      html("td", "c-exit", t.close),
      html("td", "num", held < 48 ? `${Math.round(held)}\u00a0h` : `${Math.round(held / 24)}\u00a0d`),
      ret,
      barCell,
      exit,
    );
    body.appendChild(tr);
  });
}

// An optional block that cannot be rendered says so; it never takes the charts with it.
function optional(fn, statusId, bodyId, name) {
  try {
    fn();
  } catch (err) {
    document.getElementById(bodyId).hidden = true;
    const status = document.getElementById(statusId);
    status.hidden = false;
    status.textContent = `${name} could not be shown (${err.message}).`;
  }
}

function renderRunNames() {
  for (const node of document.querySelectorAll("[data-run]")) node.textContent = runName();
}

// Shows the chosen run, or says why it cannot; never the figures of another run.
function render() {
  if (!data) return;
  hideTooltip();
  syncControls();
  renderRunNames();
  try {
    renderRun(data.runs[`${state.period}-${state.cost}`]);
  } catch (err) {
    showError(`Could not show this run (${err.message}).`);
  }
}

function renderRun(run) {
  if (!run) throw new Error("not in equity-curves.json");
  document.querySelector(".trades").hidden = false;
  renderCharts();
  renderStats(run);
  renderTrades(run);
  optional(renderAssessment, "assessment-status", "assessment-tables", "statistics.json");
  optional(renderPhysics, "physics-status", "physics-body", "physics.json");
}

function renderCharts() {
  if (!data) return;
  const run = data.runs[`${state.period}-${state.cost}`];
  const focused = document.activeElement?.closest?.(".chart")?.id;
  const heldout = state.period === "heldout";
  document.getElementById("equity-sub").textContent =
    `${runName()}, ${run.dates[0]} → ${run.dates.at(-1)}; buy and hold at 0.5\u00a0% per side; daily marks.`;
  drawChart(document.getElementById("equity-chart"), run, {
    series: [
      { key: "strategy", name: "H1", values: run.strategy },
      { key: "hold", name: "buy and hold", values: run.buy_hold },
    ],
    spans: positionSpans(run),
    baseline: 1000,
    tight: true,
    tickCount: 5,
    endLabels: true,
    format: (v) => eur.format(v),
    aria: `Equity, ${runName()}: H1 ends at ${eur.format(run.strategy.at(-1))}, buy and hold at ${eur.format(run.buy_hold.at(-1))}. Arrow keys read daily values.`,
  });

  const limit = heldout && state.cost === "base" ? -K2_FACTOR * run.buy_hold_max_drawdown_pct : undefined;
  document.getElementById("drawdown-sub").textContent =
    `${runName()}. Daily marks, so troughs can be shallower than the 4h figures in the table.` +
    (limit === undefined ? "" : " Dotted: the K2 limit.");
  drawChart(document.getElementById("drawdown-chart"), run, {
    series: [
      { key: "strategy", name: "H1", values: drawdowns(run.strategy) },
      { key: "hold", name: "buy and hold", values: drawdowns(run.buy_hold) },
    ],
    baseline: 0,
    ceil: 0,
    floor: limit,
    limit,
    tickCount: 3,
    area: true,
    format: (v, exact) => (Math.abs(v) < 0.05 ? "0\u00a0%" : minus(`${v.toFixed(exact ? 1 : 0)}\u00a0%`)),
    aria: `Drawdown, ${runName()}. Arrow keys read daily values.`,
  });
  if (focused) document.querySelector(`#${focused} .hit`).focus({ preventScroll: true });
}

function syncControls() {
  for (const group of document.querySelectorAll(".choice")) {
    for (const b of group.querySelectorAll("button")) {
      const on = b.dataset.value === state[group.dataset.key];
      b.setAttribute("aria-checked", String(on));
      b.tabIndex = on ? 0 : -1;
    }
  }
}

function readUrl() {
  const params = new URLSearchParams(location.search);
  // Own keys only: `in` also accepts inherited names such as "constructor".
  if (Object.hasOwn(PERIODS, params.get("period"))) state.period = params.get("period");
  if (Object.hasOwn(COSTS, params.get("cost"))) state.cost = params.get("cost");
  const theme = params.get("theme");
  if (theme === "dark" || theme === "light") document.documentElement.dataset.theme = theme;
}

function writeUrl() {
  const params = new URLSearchParams(location.search);
  params.set("period", state.period);
  params.set("cost", state.cost);
  history.replaceState(null, "", `?${params}${location.hash}`);
}

function showError(message) {
  for (const id of ["equity-chart", "drawdown-chart"]) {
    const chart = document.getElementById(id);
    chart.textContent = "";
    chart.appendChild(html("p", "chart-state error", message));
  }
  document.querySelector(".trades").hidden = true;
  for (const cell of document.querySelectorAll("#stats [data-f]")) cell.textContent = "—";
  document.getElementById("stats-range").textContent = "";
  for (const b of document.querySelectorAll(".choice button")) b.disabled = !data;
  document.getElementById("stats").classList.remove("is-loading");
  optional(renderAssessment, "assessment-status", "assessment-tables", "statistics.json");
  optional(renderPhysics, "physics-status", "physics-body", "physics.json");
  document.querySelector('#stats [data-f="status"]').textContent =
    "No run loaded. The decision rule above comes from the experiment record and is unaffected.";
}

for (const group of document.querySelectorAll(".choice")) {
  const buttons = [...group.querySelectorAll("button")];
  buttons.forEach((b, i) => {
    b.addEventListener("click", () => {
      if (state[group.dataset.key] === b.dataset.value) return;
      state[group.dataset.key] = b.dataset.value;
      writeUrl();
      syncControls();
      render();
      document.getElementById("announce").textContent = `Showing ${runName()}.`;
    });
    b.addEventListener("keydown", (e) => {
      const d = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
      if (!d) return;
      const next = buttons[(i + d + buttons.length) % buttons.length];
      next.focus();
      next.click();
      e.preventDefault();
    });
  });
}

let resizeTimer;
let lastWidth = window.innerWidth;
window.addEventListener("resize", () => {
  if (window.innerWidth === lastWidth) return; // mobile URL-bar resizes change only the height
  lastWidth = window.innerWidth;
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => {
    hideTooltip();
    renderCharts();
  }, 120);
});

// A printed page shows the folded tables too.
window.addEventListener("beforeprint", () => {
  for (const d of document.querySelectorAll("details")) d.open = true;
});

readUrl();
syncControls();
document.getElementById("stats").classList.add("is-loading");
const getJson = (url) =>
  fetch(url).then((r) => {
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return r.json().catch((err) => {
      throw new Error(`malformed JSON: ${err.message}`);
    });
  });
// An optional file: a missing one (HTTP 404) and a malformed one are told apart.
const optionalJson = (key, name) =>
  getJson(`data/${name}`).catch((err) => {
    if (err.message === "HTTP 404") notLoaded[key] = "not found (HTTP 404)";
    else if (err.message.startsWith("malformed")) notLoaded[key] = `is ${err.message}`;
    else notLoaded[key] = `not loaded (${err.message})`;
    return null; // the rest of the page renders without it
  });
Promise.all([
  getJson("data/equity-curves.json"),
  optionalJson("stats", "statistics.json"), // the assessment is optional
  optionalJson("physics", "physics.json"), // so are the market-structure diagnostics
]).then(
  ([json, statistics, diagnostics]) => {
    data = json;
    stats = statistics;
    physics = diagnostics;
    render();
    // The data changed the page's height: go to the linked section again.
    if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
  },
  (err) =>
    showError(
      `Could not load data/equity-curves.json (${err.message}).` +
        (location.protocol === "file:" ? " Serve the folder instead of opening the file, e.g. python3 -m http.server --directory build/pages." : ""),
    ),
);
