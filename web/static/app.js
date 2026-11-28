const $ = (id) => document.getElementById(id);
const state = { city: "", charts: {} };

function pct(x) {
  if (x === null || x === undefined) return "n/a";
  return `${Math.round(x * 100)}%`;
}
function pp(x) {
  if (x === null || x === undefined) return "n/a";
  const n = Math.round(x * 100);
  return `${n > 0 ? "+" : ""}${n} pp`;
}
function fmt(n) {
  return new Intl.NumberFormat("en-IN").format(n);
}

async function get(path) {
  const r = await fetch(path);
  if (r.status === 409) return null;
  if (!r.ok) throw new Error(`${path} ${r.status}`);
  return r.json();
}

function statCard(label, value, delta) {
  const cls = delta < -0.01 ? "down" : delta > 0.01 ? "up" : "";
  return `<div class="stat ${cls}"><div class="n">${value}</div><div class="l">${label}</div></div>`;
}

function lineChart(canvas, labels, organic, sponsored) {
  if (state.charts[canvas.id]) state.charts[canvas.id].destroy();
  const nan = (arr) => arr.map((v) => (v === null || v === undefined ? NaN : Math.round(v * 1000) / 10));
  state.charts[canvas.id] = new Chart(canvas, {
    type: "line",
    data: {
      labels,
      datasets: [
        {
          label: "Organic %",
          data: nan(organic),
          borderColor: "#1f6b4a",
          backgroundColor: "transparent",
          spanGaps: false,
          tension: 0.25,
          pointRadius: 3,
        },
        {
          label: "Sponsored %",
          data: nan(sponsored),
          borderColor: "#b45309",
          backgroundColor: "transparent",
          spanGaps: false,
          tension: 0.25,
          pointRadius: 3,
          borderDash: [5, 4],
        },
      ],
    },
    options: {
      responsive: true,
      plugins: { legend: { position: "bottom" } },
      scales: {
        y: { min: 0, ticks: { callback: (v) => v + "%" } },
      },
    },
  });
}

function barChart(canvas, labels, values) {
  if (state.charts[canvas.id]) state.charts[canvas.id].destroy();
  state.charts[canvas.id] = new Chart(canvas, {
    type: "bar",
    data: {
      labels,
      datasets: [
        {
          label: "Organic occupancy (volume-weighted)",
          data: values,
          backgroundColor: labels.map((l) => (l === "Peakfuel" ? "#c4f25a" : "#161410")),
        },
      ],
    },
    options: {
      indexAxis: "y",
      plugins: { legend: { display: false } },
      scales: { x: { ticks: { display: false } } },
    },
  });
}

async function load() {
  const meta = await get("/api/meta");
  if (!meta || !meta.ready) {
    $("empty").classList.remove("hidden");
    $("empty").hidden = false;
    document.querySelectorAll("header, section, .grid, footer").forEach((el) => (el.style.display = "none"));
    return;
  }
  const citySel = $("city");
  if (citySel.options.length === 1) {
    meta.cities.forEach((c) => {
      const o = document.createElement("option");
      o.value = c;
      o.textContent = c;
      citySel.appendChild(o);
    });
  }
  $("title").textContent = `Morning of ${meta.latest_day}`;
  const qs = state.city ? `?city=${encodeURIComponent(state.city)}` : "";

  const [brief, vis, kws, comps, stock, cov] = await Promise.all([
    get("/api/brief" + qs),
    get("/api/visibility" + qs),
    get("/api/keywords" + qs),
    get("/api/competitors" + qs),
    get("/api/stock" + qs),
    get("/api/coverage"),
  ]);

  $("headline").textContent = brief.headline;
  $("stats").innerHTML = [
    statCard("Organic now", pct(brief.organic_recent), brief.organic_delta),
    statCard("vs week one", pp(brief.organic_delta), brief.organic_delta),
    statCard("Sponsored now", pct(brief.sponsored_recent), brief.sponsored_delta),
    statCard("OOS on page 1 today", String((brief.stock_flips || []).length), 0),
  ].join("");

  const days = vis.organic.map((p) => p.day.slice(5));
  lineChart(
    $("trend"),
    days,
    vis.organic.map((p) => p.share),
    vis.sponsored.map((p) => p.share)
  );

  $("kw-body").innerHTML = kws.rows
    .map((r) => {
      const dcls = r.organic_delta < -0.01 ? "neg" : r.organic_delta > 0.01 ? "pos" : "";
      return `<tr>
        <td>${r.keyword}</td>
        <td>${fmt(r.monthly_searches)}</td>
        <td>${pct(r.organic_recent)}</td>
        <td class="delta ${dcls}">${pp(r.organic_delta)}</td>
        <td>${pct(r.sponsored_recent)}</td>
      </tr>`;
    })
    .join("");

  const recent = comps.brands.map((b) => ({ name: b.brand, v: b.organic_recent }));
  recent.sort((a, b) => b.v - a.v);
  barChart(
    $("comp"),
    recent.map((b) => b.name),
    recent.map((b) => b.v)
  );
  const gainer = comps.brands.filter((b) => !b.is_us).sort((a, b) => (b.organic_recent - b.organic_baseline) - (a.organic_recent - a.organic_baseline))[0];
  $("comp-note").textContent = gainer
    ? `${gainer.brand} gained the most organic occupancy vs week one in this view.`
    : "";

  const latestDay = vis.organic.map((p) => p.day).filter(Boolean).pop();
  const today = stock.rows.filter((r) => r.day === latestDay);
  const flipped = stock.rows.filter((r) => r.flipped_to_oos);
  const pool = today.length ? today : flipped;
  const uniq = [];
  const seen = new Set();
  for (const r of pool) {
    const k = `${r.product_id}|${r.store_id}`;
    if (seen.has(k)) continue;
    seen.add(k);
    uniq.push(r);
  }
  const show = uniq.slice(0, 12);
  $("stock-body").innerHTML = show.length
    ? show
        .map(
          (r) => `<tr>
            <td>${r.day}</td>
            <td>${r.store_name}<br><span class="fine">${r.city}</span></td>
            <td>${r.title}</td>
            <td>${r.keyword}</td>
            <td>${r.position}${r.sponsored ? " ad" : ""}</td>
          </tr>`
        )
        .join("")
    : `<tr><td colspan="5" class="na">No page-1 Peakfuel stock issues in this view.</td></tr>`;

  $("findings").innerHTML = cov.findings
    .map((f) => `<li class="${f.severity}"><strong>${f.code}</strong> — ${f.message}</li>`)
    .join("");
  const p1 = cov.findings.find((f) => f.code === "page1_coverage");
  if (p1 && p1.context) {
    $("coverage-pill").textContent = `page 1  ${p1.context.done}/${p1.context.expected}`;
  }
}

async function ask(question) {
  $("ask-out").classList.remove("hidden");
  $("ask-answer").textContent = "Looking at the data…";
  $("ask-ev").textContent = "";
  $("ask-mode").textContent = "";
  const r = await fetch("/api/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  });
  const data = await r.json();
  $("ask-answer").textContent = data.answer;
  $("ask-mode").textContent = data.mode === "llm" ? `Answered by ${data.model}, grounded in the tools below.` : "Answered by the same data tools (no LLM key set, or LLM failed).";
  $("ask-ev").textContent = JSON.stringify(data.evidence, null, 2);
}

$("city").addEventListener("change", (e) => {
  state.city = e.target.value;
  load().catch((err) => console.error(err));
});
$("ask-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const q = $("q").value.trim();
  if (q) ask(q);
});
$("chips").addEventListener("click", (e) => {
  if (e.target.tagName !== "BUTTON") return;
  $("q").value = e.target.textContent;
  ask(e.target.textContent);
});

load().catch((err) => {
  console.error(err);
  $("headline").textContent = "Could not load the page. Is the server running?";
});
