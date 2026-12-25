// Frontend controller for Gold Spot & Thai Gold Analyzer

let currentTab = "market";
let currentTimeframe = "1h";
let currentMarket = "thai";
let priceChart = null;
let candleSeries = null;
let ema9Series = null;
let ema21Series = null;
let bbUpperSeries = null;
let bbLowerSeries = null;
let equityChart = null;
let eqASeries = null;
let eqBSeries = null;

const fmt = (n, dec = 2) =>
  n === null || n === undefined || Number.isNaN(Number(n))
    ? "--"
    : Number(n).toLocaleString("th-TH", {
        minimumFractionDigits: dec,
        maximumFractionDigits: dec,
      });

// Tab navigation
document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    currentTab = btn.dataset.tab;
    document.querySelectorAll(".tab-btn").forEach((b) => {
      b.classList.remove("active");
      b.classList.add("text-slate-300");
    });
    btn.classList.add("active");
    btn.classList.remove("text-slate-300");

    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.add("hidden"));
    document.getElementById(`tab-${currentTab}`).classList.remove("hidden");

    if (currentTab === "market" && priceChart) {
      priceChart.applyOptions({ width: document.getElementById("price-chart").clientWidth });
    }
    if (currentTab === "paper" && equityChart) {
      equityChart.applyOptions({ width: document.getElementById("equity-chart").clientWidth });
    }
  });
});

// Timeframe & market selectors
document.querySelectorAll(".tf-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    currentTimeframe = btn.dataset.tf;
    document.querySelectorAll(".tf-btn").forEach((b) => {
      b.classList.remove("bg-amber-500", "text-slate-950", "font-bold");
      b.classList.add("text-slate-400");
    });
    btn.classList.add("bg-amber-500", "text-slate-950", "font-bold");
    btn.classList.remove("text-slate-400");
    loadCandles();
  });
});

document.getElementById("sel-market").addEventListener("change", (e) => {
  currentMarket = e.target.value;
  loadCandles();
});

function initCharts() {
  const chartEl = document.getElementById("price-chart");
  priceChart = LightweightCharts.createChart(chartEl, {
    width: chartEl.clientWidth,
    height: 440,
    layout: { background: { color: "#131a26" }, textColor: "#94a3b8" },
    grid: { vertLines: { color: "#1e293b" }, horzLines: { color: "#1e293b" } },
    timeScale: { timeVisible: true, secondsVisible: false },
  });
  candleSeries = priceChart.addCandlestickSeries({
    upColor: "#10b981",
    downColor: "#ef4444",
    borderVisible: false,
    wickUpColor: "#10b981",
    wickDownColor: "#ef4444",
  });
  ema9Series = priceChart.addLineSeries({ color: "#f59e0b", lineWidth: 1.5 });
  ema21Series = priceChart.addLineSeries({ color: "#38bdf8", lineWidth: 1.5 });
  bbUpperSeries = priceChart.addLineSeries({ color: "#a855f7", lineWidth: 1, lineStyle: 2 });
  bbLowerSeries = priceChart.addLineSeries({ color: "#a855f7", lineWidth: 1, lineStyle: 2 });

  const eqEl = document.getElementById("equity-chart");
  equityChart = LightweightCharts.createChart(eqEl, {
    width: eqEl.clientWidth || 700,
    height: 260,
    layout: { background: { color: "#131a26" }, textColor: "#94a3b8" },
    grid: { vertLines: { color: "#1e293b" }, horzLines: { color: "#1e293b" } },
    timeScale: { timeVisible: true, secondsVisible: false },
  });
  eqASeries = equityChart.addLineSeries({ color: "#f59e0b", lineWidth: 2 });
  eqBSeries = equityChart.addLineSeries({ color: "#38bdf8", lineWidth: 2 });

  window.addEventListener("resize", () => {
    if (priceChart && chartEl.clientWidth > 0) {
      priceChart.applyOptions({ width: chartEl.clientWidth });
    }
    if (equityChart && eqEl.clientWidth > 0) {
      equityChart.applyOptions({ width: eqEl.clientWidth });
    }
  });
}

async function loadCandles() {
  try {
    const res = await fetch(`/api/candles?timeframe=${currentTimeframe}&market=${currentMarket}`);
    const data = await res.json();
    if (!data.candles || data.candles.length === 0) return;

    candleSeries.setData(data.candles);
    ema9Series.setData(data.ema9 || []);
    ema21Series.setData(data.ema21 || []);
    bbUpperSeries.setData(data.bb_upper || []);
    bbLowerSeries.setData(data.bb_lower || []);
    priceChart.timeScale().fitContent();

    document.getElementById("chart-source-note").textContent =
      `แหล่งข้อมูลกราฟ: ${data.source}${data.is_proxy ? " (โหมดวันหยุดเสาร์-อาทิตย์ ใช้ PAXG/USDT แทน)" : ""}`;
  } catch (err) {
    console.error("Failed to load candles", err);
  }
}

function renderSignalCard(prefix, sig) {
  if (!sig) return;
  const badge = document.getElementById(`${prefix}-badge`);
  badge.textContent = sig.action;
  badge.className = "px-2.5 py-0.5 rounded-full text-xs font-bold ";
  if (sig.action === "BUY") badge.className += "bg-emerald-500/20 text-emerald-400 border border-emerald-500/40";
  else if (sig.action === "SELL") badge.className += "bg-rose-500/20 text-rose-400 border border-rose-500/40";
  else badge.className += "bg-slate-800 text-slate-300";

  document.getElementById(`${prefix}-label`).textContent = sig.label || "--";
  document.getElementById(`${prefix}-score`).textContent = `Score: ${sig.score > 0 ? "+" : ""}${sig.score}`;
  const metaEl = document.getElementById(`${prefix}-meta`);
  metaEl.textContent = sig.atr !== null && sig.atr !== undefined
    ? `RSI(14): ${sig.rsi ?? "--"} | ATR(14): ${sig.atr}`
    : `RSI(14): ${sig.rsi ?? "--"}`;

  const ul = document.getElementById(`${prefix}-reasons`);
  ul.innerHTML = (sig.reasons || []).map((r) => `<li>${r}</li>`).join("");
}

function renderLevels(levels) {
  const el = document.getElementById("levels-grid");
  if (!levels) {
    el.innerHTML = "";
    return;
  }
  const rows = [
    ["แนวต้าน R1", levels.r1, "text-rose-400"],
    ["แนวรับ S1", levels.s1, "text-emerald-400"],
    ["Swing High", levels.swing_high, "text-slate-200"],
    ["Swing Low", levels.swing_low, "text-slate-200"],
    ["Fib 38.2%", levels.fib_382, "text-amber-300"],
    ["Fib 50.0%", levels.fib_500, "text-amber-400"],
    ["Fib 61.8%", levels.fib_618, "text-emerald-300"],
    ["Pivot", levels.pivot, "text-sky-300"],
  ];
  el.innerHTML = rows
    .map(
      ([lbl, val, cls]) => `
      <div class="bg-slate-900/70 rounded px-2.5 py-1.5 flex justify-between border border-slate-800">
        <span class="text-slate-400">${lbl}</span>
        <span class="font-mono font-semibold ${cls}">${fmt(val)}</span>
      </div>`
    )
    .join("");
}

function renderPortfolioMetrics(elId, badgeId, p) {
  const badge = document.getElementById(badgeId);
  const sign = p.total_pnl_thb >= 0 ? "+" : "";
  badge.textContent = `${sign}${fmt(p.total_pnl_thb)} บ. (${sign}${fmt(p.total_pnl_pct)}%)`;
  badge.className = "px-3 py-1 rounded-lg text-sm font-bold " + (
    p.total_pnl_thb >= 0
      ? "bg-emerald-500/20 text-emerald-400 border border-emerald-500/30"
      : "bg-rose-500/20 text-rose-400 border border-rose-500/30"
  );

  const items = [
    ["มูลค่าพอร์ต (NAV)", `${fmt(p.nav_thb)} บ.`, "text-white"],
    ["เงินสดคงเหลือ", `${fmt(p.cash_thb)} บ.`, "text-slate-200"],
    ["ทองคำที่ถือ", `${fmt(p.gold_units_baht, 4)} บ.ทอง`, "text-amber-400"],
    ["Win Rate", `${fmt(p.win_rate_pct, 1)}% (${p.wins}/${p.closed_trades})`, "text-emerald-400"],
    ["Profit Factor", `${p.profit_factor}`, "text-sky-400"],
    ["Max Drawdown", `${fmt(p.max_drawdown_pct)}%`, "text-rose-400"],
  ];
  const target = p.sample_target || 30;
  const pct = Math.min(100, Math.round((p.closed_trades / target) * 100));
  const progressHtml = `
    <div class="col-span-3 bg-slate-900/60 rounded-lg p-2.5 border border-slate-800">
      <div class="flex justify-between text-[11px] mb-1">
        <span class="text-slate-400">ความคืบหน้าเกณฑ์วัดผล (${target} ไม้)</span>
        <span class="${p.closed_trades >= target ? "text-emerald-400 font-bold" : "text-amber-300"}">${p.closed_trades} / ${target} ไม้ (${pct}%)</span>
      </div>
      <div class="w-full bg-slate-800 rounded-full h-1.5">
        <div class="bg-amber-400 h-1.5 rounded-full" style="width: ${pct}%"></div>
      </div>
    </div>`;
  document.getElementById(elId).innerHTML = items
    .map(
      ([k, v, cls]) => `
      <div class="bg-slate-900/60 rounded-lg p-2.5 border border-slate-800">
        <div class="text-[11px] text-slate-400">${k}</div>
        <div class="font-bold mt-0.5 ${cls}">${v}</div>
      </div>`
    )
    .join("") + progressHtml;
}

function populateSettings(s) {
  document.getElementById("set-auto-bot").checked = !!s.auto_bot_enabled;
  document.getElementById("set-paxg-proxy").checked = !!s.use_paxg_weekend_proxy;
  document.getElementById("set-spread").value = s.app_spread_thb;
  document.getElementById("set-poll").value = s.poll_interval_seconds;
  document.getElementById("set-pa-cap").value = s.port_a_initial_capital;
  document.getElementById("set-pa-lot").value = s.port_a_lot_size;
  document.getElementById("set-pa-tp").value = s.port_a_tp_pct;
  document.getElementById("set-pa-sl").value = s.port_a_sl_pct;
  document.getElementById("set-pa-spacing").value = s.port_a_min_spacing_pct ?? 0.5;
  document.getElementById("set-pa-cooldown").value = s.port_a_cooldown_hours ?? 4;
  document.getElementById("set-pb-cap").value = s.port_b_initial_capital;
  document.getElementById("set-pb-lot1").value = s.port_b_lot1_size;
  document.getElementById("set-pb-lot2").value = s.port_b_lot2_reserve;
  document.getElementById("set-pb-avg").value = s.port_b_avg_drop_pct;
  document.getElementById("set-pb-cut50").value = s.port_b_cut50_drop_pct;
  document.getElementById("set-pb-tp").value = s.port_b_tp_pct;
  document.getElementById("set-td-key").value = s.twelve_data_api_key || "";
  document.getElementById("set-tg-enabled").checked = !!s.telegram_enabled;
  document.getElementById("set-tg-signals").checked = s.telegram_notify_signals !== false;
  document.getElementById("set-tg-trades").checked = s.telegram_notify_trades !== false;
  document.getElementById("set-tg-token").value = s.telegram_bot_token || "";
  document.getElementById("set-tg-chatid").value = s.telegram_chat_id || "";
  document.getElementById("set-github-repo").value = s.github_repo || "";
}

let settingsLoadedOnce = false;

async function refreshState() {
  try {
    const res = await fetch("/api/state");
    const data = await res.json();
    if (data.version) {
      document.getElementById("app-version-badge").textContent = `v${data.version}`;
    }
    const m = data.market || {};
    const snap = m.snapshot;

    if (snap) {
      document.getElementById("tk-xau").textContent = `$${fmt(snap.xau_usd)}`;
      document.getElementById("tk-xau-src").textContent = snap.xau_source || "--";
      document.getElementById("tk-fx").textContent = `${fmt(snap.usd_thb, 4)} ฿`;
      document.getElementById("tk-fx-src").textContent = snap.fx_source || "--";
      document.getElementById("tk-fair").textContent = `${fmt(m.fair_value_thb, 0)} บ.`;
      document.getElementById("tk-app").textContent = `${fmt(m.bid_thb, 0)} / ${fmt(m.ask_thb, 0)} บ.`;
      document.getElementById("tk-spread").textContent = `Spread: ${fmt(data.settings.app_spread_thb, 0)} บ.`;

      if (snap.gta_bar_buy && snap.gta_bar_sell) {
        document.getElementById("tk-gta").textContent = `${fmt(snap.gta_bar_buy, 0)} / ${fmt(snap.gta_bar_sell, 0)} บ.`;
        document.getElementById("tk-gta-time").textContent = snap.gta_updated_at || snap.gta_source;
      } else {
        document.getElementById("tk-gta").textContent = "ไม่พบข้อมูล";
        document.getElementById("tk-gta-time").textContent = snap.gta_source || "--";
      }

      const premEl = document.getElementById("tk-prem");
      if (m.premium_vs_gta !== null && m.premium_vs_gta !== undefined) {
        const sign = m.premium_vs_gta >= 0 ? "+" : "";
        premEl.textContent = `${sign}${fmt(m.premium_vs_gta, 0)} บ.`;
        premEl.className = "text-base font-bold " + (m.premium_vs_gta >= 0 ? "text-amber-300" : "text-emerald-400");
      }
    }

    renderSignalCard("sig-short", m.short_signal);
    renderSignalCard("sig-long", m.long_signal);
    if (m.short_signal) renderLevels(m.short_signal.levels);

    // Bot badge
    const badge = document.getElementById("bot-badge");
    if (data.settings.auto_bot_enabled) {
      badge.innerHTML = `<span class="w-2 h-2 rounded-full bg-emerald-400 animate-pulse"></span> AUTO-BOT: ON`;
      badge.className = "inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold bg-emerald-500/15 text-emerald-400 border border-emerald-500/30";
    } else {
      badge.innerHTML = `<span class="w-2 h-2 rounded-full bg-slate-400"></span> AUTO-BOT: PAUSED`;
      badge.className = "inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold bg-slate-800 text-slate-400 border border-slate-700";
    }

    // Portfolios
    const ports = data.portfolios;
    renderPortfolioMetrics("pa-metrics", "pa-pnl-badge", ports.port_a);
    renderPortfolioMetrics("pb-metrics", "pb-pnl-badge", ports.port_b);

    document.getElementById("pb-phase").textContent = ports.port_b.mode_phase;
    document.getElementById("pb-avg").textContent = ports.port_b.core_avg_cost > 0 ? `${fmt(ports.port_b.core_avg_cost)} บ.` : "--";
    document.getElementById("pb-swing-cash").textContent = `${fmt(ports.port_b.swing_cash_thb)} บ.`;

    const openLotsEl = document.getElementById("pa-open-lots");
    if (ports.open_lots_a.length === 0) {
      openLotsEl.innerHTML = `<span class="text-slate-500">ยังไม่มีไม้ที่ถืออยู่</span>`;
    } else {
      openLotsEl.innerHTML = ports.open_lots_a
        .map(
          (l) => `<div class="bg-slate-900/60 px-2.5 py-1.5 rounded border border-slate-800 flex justify-between">
            <span>ไม้ #${l.id} (${fmt(l.units_baht, 4)} บ.ทอง) @ ${fmt(l.entry_price_thb)}</span>
            <span class="text-slate-400">TP ${fmt(l.tp_price_thb, 0)} / SL ${fmt(l.sl_price_thb, 0)}</span>
          </div>`
        )
        .join("");
    }

    // Equity Curve
    const snaps = ports.equity_snapshots || [];
    if (snaps.length > 0 && equityChart) {
      const seen = new Set();
      const sA = [];
      const sB = [];
      for (const s of snaps) {
        const t = Math.floor(new Date(s.timestamp_utc).getTime() / 1000);
        if (seen.has(t)) continue;
        seen.add(t);
        sA.push({ time: t, value: s.port_a_nav });
        sB.push({ time: t, value: s.port_b_nav });
      }
      eqASeries.setData(sA);
      eqBSeries.setData(sB);
      equityChart.timeScale().fitContent();
    }

    // Tag accuracy
    const tagsAll = [...(ports.port_a.tag_accuracy || []), ...(ports.port_b.tag_accuracy || [])];
    const tagEl = document.getElementById("tag-accuracy-list");
    if (tagsAll.length === 0) {
      tagEl.innerHTML = `<div class="text-slate-500">ยังไม่มีออเดอร์ที่ปิดแล้ว รอบอทเก็บสถิติจากตลาดจริง</div>`;
    } else {
      tagEl.innerHTML = tagsAll
        .map(
          (t) => `<div class="flex justify-between items-center bg-slate-900/60 px-3 py-2 rounded border border-slate-800">
            <span class="font-mono text-slate-200">${t.tag}</span>
            <span class="font-bold text-emerald-400">${t.win_rate_pct}% (${t.wins}/${t.total})</span>
          </div>`
        )
        .join("");
    }

    // Trade Log
    const tbody = document.getElementById("trade-log-body");
    tbody.innerHTML = (ports.trades || [])
      .map((t) => {
        const sideCls = t.side === "BUY" ? "text-emerald-400" : "text-rose-400";
        const pnlTxt =
          t.realized_pnl_thb === null || t.realized_pnl_thb === undefined
            ? "--"
            : `<span class="${t.realized_pnl_thb >= 0 ? "text-emerald-400" : "text-rose-400"}">${t.realized_pnl_thb >= 0 ? "+" : ""}${fmt(t.realized_pnl_thb)}</span>`;
        return `<tr>
          <td class="py-1.5 pr-2 text-slate-400 whitespace-nowrap">${t.executed_at_utc.slice(5, 16).replace("T", " ")}</td>
          <td class="py-1.5 pr-2 font-semibold">${t.portfolio_id}</td>
          <td class="py-1.5 pr-2 ${sideCls} font-bold">${t.side} (${t.tranche_type})</td>
          <td class="py-1.5 pr-2 font-mono">${fmt(t.exec_price_thb)}</td>
          <td class="py-1.5 pr-2 font-mono">${fmt(t.units_baht, 4)}</td>
          <td class="py-1.5 pr-2 font-mono">${pnlTxt}</td>
          <td class="py-1.5 text-slate-300 max-w-[200px] truncate" title="${t.reason}">${t.reason}</td>
        </tr>`;
      })
      .join("");

    // Signal Audit Log
    const abody = document.getElementById("audit-log-body");
    abody.innerHTML = (ports.signal_audit || [])
      .map((a) => {
        const actCls = a.action === "BUY" ? "text-emerald-400" : a.action === "SELL" ? "text-rose-400" : "text-slate-400";
        return `<tr>
          <td class="py-1.5 pr-2 text-slate-400 whitespace-nowrap">${(a.bar_time || "").slice(5, 16).replace("T", " ")}</td>
          <td class="py-1.5 pr-2 font-bold ${actCls}">${a.action}</td>
          <td class="py-1.5 pr-2 font-mono">${a.score}</td>
          <td class="py-1.5 pr-2 font-mono">${fmt(a.fair_value_thb, 0)}</td>
          <td class="py-1.5 text-slate-300">${a.execution_note}</td>
        </tr>`;
      })
      .join("");

    if (!settingsLoadedOnce) {
      populateSettings(data.settings);
      settingsLoadedOnce = true;
    }
  } catch (err) {
    console.error("refreshState error", err);
  }
}

document.getElementById("btn-refresh").addEventListener("click", async () => {
  const btn = document.getElementById("btn-refresh");
  btn.textContent = "กำลังอัปเดต...";
  await fetch("/api/refresh", { method: "POST" });
  await refreshState();
  await loadCandles();
  btn.textContent = "รีเฟรชข้อมูล";
});

document.getElementById("settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {
    auto_bot_enabled: document.getElementById("set-auto-bot").checked,
    use_paxg_weekend_proxy: document.getElementById("set-paxg-proxy").checked,
    app_spread_thb: Number(document.getElementById("set-spread").value),
    poll_interval_seconds: Number(document.getElementById("set-poll").value),
    port_a_initial_capital: Number(document.getElementById("set-pa-cap").value),
    port_a_lot_size: Number(document.getElementById("set-pa-lot").value),
    port_a_tp_pct: Number(document.getElementById("set-pa-tp").value),
    port_a_sl_pct: Number(document.getElementById("set-pa-sl").value),
    port_a_min_spacing_pct: Number(document.getElementById("set-pa-spacing").value),
    port_a_cooldown_hours: Number(document.getElementById("set-pa-cooldown").value),
    port_b_initial_capital: Number(document.getElementById("set-pb-cap").value),
    port_b_lot1_size: Number(document.getElementById("set-pb-lot1").value),
    port_b_lot2_reserve: Number(document.getElementById("set-pb-lot2").value),
    port_b_avg_drop_pct: Number(document.getElementById("set-pb-avg").value),
    port_b_cut50_drop_pct: Number(document.getElementById("set-pb-cut50").value),
    port_b_tp_pct: Number(document.getElementById("set-pb-tp").value),
    port_b_swing_tp_pct: 1.0,
    twelve_data_api_key: document.getElementById("set-td-key").value.trim(),
    telegram_enabled: document.getElementById("set-tg-enabled").checked,
    telegram_notify_signals: document.getElementById("set-tg-signals").checked,
    telegram_notify_trades: document.getElementById("set-tg-trades").checked,
    telegram_bot_token: document.getElementById("set-tg-token").value.trim(),
    telegram_chat_id: document.getElementById("set-tg-chatid").value.trim(),
    github_repo: document.getElementById("set-github-repo").value.trim(),
  };
  const res = await fetch("/api/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const out = await res.json();
  const msg = document.getElementById("settings-msg");
  msg.textContent = out.ok ? "บันทึกการตั้งค่าเรียบร้อย!" : `ผิดพลาด: ${out.error}`;
  await refreshState();
});

document.getElementById("btn-test-tg").addEventListener("click", async () => {
  const msgEl = document.getElementById("tg-test-msg");
  msgEl.textContent = "กำลังทดสอบส่ง...";
  msgEl.className = "text-xs text-slate-300";
  const res = await fetch("/api/test-telegram", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      telegram_bot_token: document.getElementById("set-tg-token").value.trim(),
      telegram_chat_id: document.getElementById("set-tg-chatid").value.trim(),
    }),
  });
  const out = await res.json();
  msgEl.textContent = out.message;
  msgEl.className = out.ok ? "text-xs text-emerald-400 font-semibold" : "text-xs text-rose-400";
});

async function handleResetAll() {
  if (!confirm("ยืนยันการล้างประวัติการเทรดและรีเซ็ตพอร์ตจำลอง A/B กลับไปที่ทุนตั้งต้นใหม่ทั้งหมด?")) return;
  await fetch("/api/reset", { method: "POST" });
  await refreshState();
}

document.getElementById("btn-reset-ports").addEventListener("click", handleResetAll);
document.getElementById("btn-clear-history").addEventListener("click", handleResetAll);

async function checkUpdate(showStatusInSettings = false) {
  try {
    const res = await fetch("/api/check-update");
    const info = await res.json();
    if (showStatusInSettings) {
      const msgEl = document.getElementById("check-update-msg");
      msgEl.textContent = info.message || "";
      msgEl.className = info.has_update ? "text-xs text-amber-400 font-semibold pb-2" : "text-xs text-emerald-400 pb-2";
    }
    const banner = document.getElementById("update-banner");
    if (info.has_update) {
      document.getElementById("update-banner-text").textContent =
        `v${info.remote_version} (ของเดิม v${info.local_version}) — ${info.notes || ""}`;
      document.getElementById("update-github-link").href = info.download_url || "#";
      banner.classList.remove("hidden");
    } else {
      banner.classList.add("hidden");
    }
  } catch (err) {
    console.error("checkUpdate error", err);
  }
}

document.getElementById("btn-check-update").addEventListener("click", () => checkUpdate(true));

document.getElementById("btn-apply-update").addEventListener("click", async () => {
  const btn = document.getElementById("btn-apply-update");
  btn.textContent = "กำลังดาวน์โหลดอัปเดต...";
  btn.disabled = true;
  const res = await fetch("/api/apply-update", { method: "POST" });
  const out = await res.json();
  alert(out.message);
  btn.textContent = "อัปเดตทันที (ข้อมูลพอร์ตยังอยู่ครบ)";
  btn.disabled = false;
});

// Boot
initCharts();
refreshState();
loadCandles();
checkUpdate(false);
setInterval(() => {
  refreshState();
  loadCandles();
}, 30000);
setInterval(() => checkUpdate(false), 1800000);
