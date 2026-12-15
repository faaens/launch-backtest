"use strict";

const get = id => document.getElementById(id);
const count = n => n.toLocaleString("en-US");
const dollars = n => "$" + count(n);
const signed = n => (n > 0 ? "+" : n < 0 ? "−" : "");
const percent = n => signed(n) + Math.abs(n).toFixed(1) + "%";
const date = iso => new Date(iso).toLocaleString("en-GB", {
  day: "numeric", month: "short", year: "numeric", timeZone: "UTC"
});
const groups = ["all", "survivors"];
const MIN_ALL = 30, MIN_SURV = 10;
const names = ["All pools", "Survivors"];

function overview({rules, pools, survivors, window: period, no_candles, no_candles_dead, funnel}) {
  // show the launch window down to the minute: it is hours, not days, while candles are still being fetched
  const clock = iso => new Date(iso).toISOString().slice(11, 16);
  const dates = period
    ? (date(period[0]) === date(period[1])
      ? `${date(period[0])}, ${clock(period[0])}–${clock(period[1])} UTC launches`
      : `${date(period[0])} ${clock(period[0])} – ${date(period[1])} ${clock(period[1])} UTC launches`)
    : "No launch window";
  get("context").textContent = dates + "   /   " + count(pools) + " pools   /   " +
    count(survivors) + " survivors at 6h";
  if (funnel) {
    get("funnel").textContent = `Of ${count(funnel.recorded)} new pools recorded in the window, ${count(funnel.sampled)} fell in the one-in-two sample, ` +
      `${count(funnel.fetched)} have been fetched, ${count(funnel.with_6h_check)} have their six-hour check and ` +
      `${count(funnel.with_candles)} have candles.` +
      (no_candles ? ` CoinGecko served no candles for ${count(no_candles)} (${count(no_candles_dead || 0)} of them not trading at six hours); no rule can trade them, so their losses are not in the numbers.` : "");
  }
  // a rule that fired a handful of times says nothing; count only rules with enough trades in both groups
  const paired = rules.filter(r => r.all.n >= MIN_ALL && r.survivors.n >= MIN_SURV);
  const n = paired.length;
  get("paired").textContent = count(n) + ` rules with at least ${MIN_ALL} trades on all pools and ${MIN_SURV} on survivors`;
  if (!n) {
    get("finding").textContent = "Too few trades so far for a fair comparison: no rule has enough trades in both groups yet.";
    return;
  }
  const rates = groups.map((group, i) => {
    const wins = paired.filter(r => r[group].profitable ?? r[group].mean_pct > 0).length;
    const rate = wins * 100 / n;
    get("rates").insertAdjacentHTML("beforeend", `
      <div class="${group}">
        <div class="row"><strong class="key">${names[i]}</strong>
        <span>${count(wins)} / ${count(n)}</span></div>
        <div class="row"><b>${rate.toFixed(1)}%</b>
        <div class="track"><div style="width:${rate}%"></div></div></div>
      </div>`);
    return rate;
  });
  const gap = rates[1] - rates[0];
  get("finding").innerHTML = gap === 0
    ? "Keeping only pools that survived six hours leaves the share of profitable rules unchanged."
    : `Keeping only pools that survived six hours ${gap > 0 ? "raises" : "lowers"} the share of profitable rules by <strong>${Math.abs(gap).toFixed(1)} percentage points.</strong>`;
}

// Equal-width bins include every reported mean, even for unpaired rules.
function histogram(all) {
  // same rules as the headline: a rule that fired a handful of times would stretch the tails
  const rules = all.filter(r => r.all.n >= MIN_ALL && r.survivors.n >= MIN_SURV);
  const series = groups.map(g => rules.filter(r => r[g].n).map(r => r[g].mean_pct));
  const values = series.flat();
  const plot = get("plot");
  if (!values.length) {
    plot.textContent = "No trades to plot.";
    return;
  }
  const low = Math.min(0, ...values), high = Math.max(0, ...values);
  const raw = (high - low || 1) / 72;
  const unit = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].find(v => v * unit >= raw) * unit;
  const first = Math.min(-1, Math.floor(low / step));
  const length = Math.max(1, Math.floor(high / step) + 1) - first;
  const bins = Array.from({length}, () => [0, 0]);
  series.forEach((list, g) => list.forEach(v => bins[Math.floor(v / step) - first][g]++));
  const tick = Math.ceil(Math.max(...bins.flat()) / 4);
  const label = i => Number(((i + first) * step).toPrecision(6)) + "%";
  const caption = get("caption");
  const note = `Rules per ${Number(step.toPrecision(6))} pp interval · The ${count(rules.length)} rules with at least ${MIN_ALL} trades on all pools and ${MIN_SURV} on survivors`;
  caption.textContent = note;
  function draw() {
    const w = plot.clientWidth;
    if (!w) return;
    const dx = (w - 56) / length;
    const x = i => 32 + dx * i;
    const y = v => 174 - v * 39 / tick;
    const stride = Math.ceil(59 / dx);
    let svg = "";
    for (let j = 0; j <= 4; j++) {
      const cy = y(j * tick);
      svg += `<path d="M30 ${cy}H${w-22}" stroke="#dce2e2"/><text x="22" y="${cy+4}" text-anchor="end">${j*tick}</text>`;
    }
    bins.forEach((pair, i) => {
      if ((i + first) % stride === 0) {
        svg += `<text x="${x(i)}" y="194" text-anchor="middle">${label(i)}</text>`;
      }
      pair.forEach((v, g) => {
        svg += `<rect class="${groups[g]}" x="${x(i)+dx*(0.07+g*0.44)}" width="${dx*0.42}" y="${y(v)}" height="${174-y(v)}" fill="currentColor"/>`;
      });
    });
    svg += `<path d="M${x(-first)} 8V176" stroke="#313b3d" stroke-dasharray="4 3"/>`;
    plot.innerHTML = `<svg width="${w}" height="204" role="img" aria-label="Histogram of mean net returns. The dashed line marks break-even.">${svg}</svg>`;
    plot.onpointermove = event => {
      const i = Math.floor((event.clientX - plot.getBoundingClientRect().left - 32) / dx);
      caption.textContent = bins[i] ? `${label(i)} to < ${label(i+1)} · All pools ${bins[i][0]} · Survivors ${bins[i][1]}` : note;
    };
    plot.onpointerleave = () => caption.textContent = note;
  }
  new ResizeObserver(draw).observe(plot);
}

function results(rule, size) {
  const summaries = groups.map(k => rule[k]);
  function row(title, read, style = "") {
    return `<tr class="${style}"><th scope="row">${title}</th>` +
      summaries.map(s => {
        if (!s.n && title !== "Trades") return "<td>—</td>";
        const v = read(s);
        return `<td>${/NaN|undefined/.test(v) ? "—" : v}</td>`;
      }).join("") + "</tr>";
  }
  const colored = (v, value = percent(v)) =>
    `<span class="${v < 0 ? "loss" : v > 0 ? "gain" : ""}">${value}</span>`;
  const money = s => {
    const pnl = s.total_on_100 * size / 100;
    return colored(pnl, signed(pnl) + "$" + Math.abs(pnl).toLocaleString("en-US",
      {minimumFractionDigits: 2, maximumFractionDigits: 2}));
  };
  const exits = {target:"Target", stop:"Stop", time:"Time limit", "sold to the curve":"Sold back to the curve", "dead pool":"Dead pool", "no buyer":"No buyer (total loss)"};
  const ci = s => s.mean_ci_pct ? percent(s.mean_ci_pct[0]) + " to " + percent(s.mean_ci_pct[1]) : "—";
  const warn = summaries.some(s => s.n && s.n < 30)
    ? `<p class="meta">Fewer than 30 trades in a group: treat its numbers as anecdotes.</p>` : "";
  get("outcome").innerHTML = `<table>
    <thead><tr><th scope="col">Net results</th><th scope="col" class="all key">All pools</th><th scope="col" class="survivors key">Survivors</th></tr></thead>
    <tbody>
    ${row("Trades", s => count(s.n))}
    ${row("Win rate", s => s.win_rate.toFixed(1) + "%")}
    ${row("Mean return", s => colored(s.mean_pct), "mean")}
    ${row("95% range of the mean", ci)}
    ${row("Median", s => percent(s.median_pct))}
    ${row("Worst trade", s => colored(s.worst_pct))}
    ${row("Lost half or more", s => s.lost_half_pct == null ? "—" : s.lost_half_pct.toFixed(1) + "%")}
    ${row("P10", s => percent(s.p10_pct))}
    ${row("P90", s => percent(s.p90_pct))}
    ${row("Total P&amp;L", money, "total")}
    ${row("Max realised drawdown", s => s.max_drawdown == null ? "—" : "−$" + (s.max_drawdown * size / 100).toLocaleString("en-US", {minimumFractionDigits: 2, maximumFractionDigits: 2}))}
    <tr><th colspan="3" class="exit">Exit reasons</th></tr>
    ${Object.entries(exits).map(([k, title]) => row(title, s => count(s.exits[k] ?? 0))).join("")}
    </tbody></table>${warn}`;
}

function explorer({grid, moves, rules, costs}) {
  const fields = [
    ["entry_minute", "Entry after launch", v => v + " min"],
    ["min_liquidity", "Minimum liquidity", v => v ? dollars(v) : dollars(costs.dead_liquidity) + " (tradable floor)"],
    ["move", "Price move before entry", v => v[0].toUpperCase() + v.slice(1)],
    ["take_profit", "Take profit", v => "+" + v + "%"],
    ["stop_loss", "Stop loss", v => "−" + v + "%"],
    ["hold_minutes", "Maximum hold", v => v + " min"]
  ];
  const form = document.querySelector("form");
  if (!rules.length) {
    form.hidden = true;
    get("outcome").textContent = "No rules available.";
    return;
  }
  const options = {...grid, move: moves};
  fields.forEach(([key, title, format]) => {
    const field = document.createElement("fieldset");
    field.innerHTML = `<legend>${title}</legend><div></div>`;
    options[key].forEach((value, i) => {
      const label = document.createElement("label");
      label.innerHTML = `<input type="radio" name="${key}" value="${i}"><span></span>`;
      label.firstChild.defaultChecked = value === rules[0][key];
      label.lastChild.textContent = format(value);
      field.lastChild.append(label);
    });
    get("controls").append(field);
  });
  function update() {
    const selected = new FormData(form);
    const i = rules.findIndex(r => fields.every(([key]) => r[key] === options[key][selected.get(key)]));
    get("index").textContent = i < 0 ? "" : `Rule ${i+1} / ${count(rules.length)}`;
    if (i < 0) get("outcome").textContent = "This combination is unavailable.";
    else results(rules[i], costs.size);
  }
  form.onchange = update;
  form.onreset = () => setTimeout(update, 0);
  update();
}

async function loadReport() {
  const response = await fetch("results.json");
  if (!response.ok) throw Error(response.statusText);
  const data = await response.json();
  get("sample").hidden = !data.sample;
  const {size, fee, dead_liquidity: cutoff} = data.costs;
  document.querySelectorAll(".costs").forEach(el => {
    el.textContent = `${dollars(size)} per trade   ·   ${Number((fee*100).toPrecision(8))}% fee per side   ·   Constant-product impact   ·   Below ${dollars(cutoff)} liquidity, dead-pool exits cap gross proceeds at half the liquidity.`;
  });
  get("threshold").textContent = "Survivors still had trades in the half hour before they turned six hours old.";
  get("venues").textContent = data.dex.map(([dex,n]) => dex + " (" + count(n) + ")").join(" · ");
  get("time").textContent = "Generated " + new Date(data.generated_at).toUTCString();
  overview(data);
  explorer(data);
  histogram(data.rules);
  get("status").hidden = true;
  document.querySelector("main").hidden = false;
}
loadReport().catch(error => {
  get("status").textContent = "Could not load results.json. Serve docs/ over HTTP and check the report file.";
  console.error(error);
});
