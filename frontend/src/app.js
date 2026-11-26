// Signal Engine dashboard runtime: Alpine.js for state, Apache ECharts for charts, Lucide for icons.
import Alpine from "alpinejs";
import * as echarts from "echarts/core";
import { ScatterChart, SankeyChart } from "echarts/charts";
import { GridComponent, TooltipComponent, MarkLineComponent } from "echarts/components";
import { SVGRenderer } from "echarts/renderers";
import { heatmap, heatLegend, delta } from "./charts.js";
import {
  createIcons, Radar, Moon, Sun, TriangleAlert, OctagonAlert, CircleCheck, Mail, Phone, Database, Rss, Download,
} from "lucide";

echarts.use([ScatterChart, SankeyChart, GridComponent, TooltipComponent, MarkLineComponent, SVGRenderer]);

const ICONS = { Radar, Moon, Sun, TriangleAlert, OctagonAlert, CircleCheck, Mail, Phone, Database, Rss, Download };
const FONT = "Geist Variable";
const tip = () => ({
  backgroundColor: css("--panel"), borderColor: "transparent", borderRadius: 12, padding: [10, 12],
  extraCssText: "box-shadow: 0 0 0 1px var(--hair), 0 12px 32px -12px rgba(0,0,0,.25);",
  textStyle: { color: css("--ink"), fontFamily: FONT, fontSize: 12 },
});
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const DAY = 86400000;

function storedTheme() {
  try { return localStorage.getItem("se-theme"); } catch (_) { return null; }
}

window.dashboard = function () {
  const data = JSON.parse(document.getElementById("dashboard-data").textContent);
  return {
    data,
    active: (location.hash || "").slice(1) || data.clients[0]?.slug,
    theme: storedTheme() || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"),
    charts: [],
    signalFilter: null,
    heroView: "timeline",
    heatmap, heatLegend, delta,
    setHero(v) { this.heroView = v; this.$nextTick(() => this.draw()); },

    get c() { return this.data.clients.find((x) => x.slug === this.active) || this.data.clients[0]; },

    init() {
      if (!this.data.clients.some((x) => x.slug === this.active)) this.active = this.data.clients[0].slug;
      document.documentElement.dataset.theme = this.theme;
      this.$nextTick(() => this.draw());
      let t;
      window.addEventListener("resize", () => { clearTimeout(t); t = setTimeout(() => this.charts.forEach((ch) => ch.resize()), 120); });
    },

    select(slug) {
      this.active = slug;
      this.signalFilter = null;
      try { history.replaceState(null, "", "#" + slug); } catch (_) {}
      this.$nextTick(() => this.draw());
    },

    toggleTheme() {
      this.theme = this.theme === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = this.theme;
      try { localStorage.setItem("se-theme", this.theme); } catch (_) {}
      this.$nextTick(() => this.draw());
    },

    draw() {
      this.charts.forEach((ch) => ch.dispose());
      this.charts = [];
      this.drawTimeline();
      this.drawSankey();
      createIcons({ icons: ICONS, attrs: { "stroke-width": 1.4 } });
    },

    // Hero: every signal at the client's tier A/B accounts, last 120 days.
    // Dot size = current points after decay; fading = how much of the signal's weight is left.
    drawTimeline() {
      const el = this.$refs.timeline;
      if (!el || this.heroView !== "timeline") return;
      const c = this.c;
      const types = c.signal_types.slice().reverse();
      const today = Date.parse(this.data.today);
      const ch = echarts.init(el, null, { renderer: "svg" });
      ch.setOption({
        animationDuration: 600,
        grid: { left: el.clientWidth < 560 ? 122 : 160, right: 16, top: 8, bottom: 30 },
        tooltip: {
          trigger: "item", ...tip(),
          formatter: (p) => {
            const [, , pts, acct, detail, tier, weight] = p.value;
            return `<b>${acct}</b> <span style="color:${css("--ink-3")}">tier ${tier}</span><br>${detail}<br>` +
              `<span style="color:${css("--ink-3")}">${p.value[0]}, ${pts} of ${weight} points left</span>`;
          },
        },
        xAxis: {
          type: "time", min: today - 120 * DAY, max: today + 2 * DAY,
          axisLine: { show: false }, axisTick: { show: false },
          minInterval: 14 * DAY, splitNumber: 6,
          axisLabel: { color: css("--ink-3"), fontSize: 11, hideOverlap: true, fontFamily: FONT, margin: 12,
            formatter: (v) => new Date(v).toLocaleDateString("en-US", { month: "short", day: "numeric" }) },
          splitLine: { show: true, lineStyle: { color: css("--hair"), type: [2, 4] } },
        },
        yAxis: {
          type: "category", data: types.map((t) => c.signal_labels[t] || t),
          axisLine: { show: false }, axisTick: { show: false },
          axisLabel: { color: css("--ink-2"), fontSize: el.clientWidth < 560 ? 11 : 12, fontFamily: FONT, margin: 14,
            width: el.clientWidth < 560 ? 104 : 150, overflow: "truncate" },
          splitLine: { show: true, lineStyle: { color: css("--hair") } },
        },
        series: [{
          type: "scatter",
          data: c.timeline.map((s) => ({
            value: [s.date, c.signal_labels[s.type] || s.type, s.points, s.account, s.detail, s.tier, s.weight],
            symbolSize: 5 + Math.sqrt(s.points) * 3.2,
            itemStyle: {
              color: css("--accent"),
              opacity: 0.16 + 0.76 * (s.weight ? s.points / s.weight : 0),
              borderColor: css("--panel"), borderWidth: 1.5,
            },
          })),
          emphasis: { scale: 1.25, itemStyle: { opacity: 1 } },
          markLine: {
            silent: true, symbol: "none", label: { show: false },
            lineStyle: { color: css("--ink-3"), type: [3, 4], width: 1, opacity: 0.7 }, data: [{ xAxis: today }],
          },
        }],
      });
      this.charts.push(ch);
    },

    // Where each contact's email came from, and whether it can be sent to.
    drawSankey() {
      const el = this.$refs.sankey;
      if (!el) return;
      const s = this.c.sankey;
      const color = { "Verified: email list": css("--good"), "Catch-all or role: call list": css("--warn"),
        "No usable email": css("--crit") };
      const narrow = el.clientWidth < 440;
      const ch = echarts.init(el, null, { renderer: "svg" });
      ch.setOption({
        animationDuration: 600,
        tooltip: { trigger: "item", ...tip() },
        series: [{
          type: "sankey", left: narrow ? 80 : 92, right: narrow ? 128 : 205, top: 8, bottom: 8, nodeWidth: 6, nodeGap: 18,
          itemStyle: { borderRadius: 3 },
          draggable: false, layoutIterations: 0,
          label: { color: css("--ink"), fontSize: narrow ? 10 : 12, fontFamily: FONT, distance: 10,
            width: narrow ? 120 : 180, overflow: "break", textBorderColor: css("--panel"), textBorderWidth: 3,
            formatter: (p) => `${p.name}   ${p.value}` },
          // On a phone the provider names move to the table below, so the flow stays readable.
          levels: [{ depth: 0, label: { position: "left" } }, ...(narrow ? [{ depth: 1, label: { show: false } }] : [])],
          lineStyle: { color: "target", opacity: 0.18, curveness: 0.55 },
          emphasis: { focus: "adjacency" },
          data: s.nodes.map((n) => ({ name: n, itemStyle: { color: color[n] || css("--accent"), borderWidth: 0 } })),
          links: s.links,
        }],
      });
      this.charts.push(ch);
    },

    // formatting helpers used in the template
    pct(v, d = 1) { return v == null ? "–" : (v * 100).toFixed(d) + "%"; },
    n(v) { return v == null ? "–" : Number(v).toLocaleString("en-US"); },
    usd(v, d = 2) { return v == null ? "–" : "$" + Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }); },
    rel(v, m) { const max = Math.max(m.baseline, m.signal); return max ? Math.max(1, (100 * v) / max) : 0; },
    w(v, max) { return max ? Math.max(1, (100 * v) / max) : 0; },
    maxOf(rows, key) { return Math.max(0, ...rows.map((r) => r[key] || 0)); },
    spark(values) {
      if (!values?.length) return "";
      const w = 112, h = 26, top = Math.max(...values, 0.05);
      const pts = values.map((v, i) => `${((i * w) / (values.length - 1)).toFixed(1)},${(h - (h * v) / top).toFixed(1)}`).join(" ");
      const y4 = (h - (h * 0.04) / top).toFixed(1);
      return `<svg viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" aria-hidden="true">` +
        `<line x1="0" x2="${w}" y1="${y4}" y2="${y4}" stroke="var(--crit)" stroke-dasharray="2 3" opacity=".6"/>` +
        `<polyline points="${pts}" fill="none" stroke="var(--accent)" stroke-width="1.5" stroke-linejoin="round"/></svg>`;
    },
    statusColor(s) {
      return { healthy: "var(--good)", warming: "var(--accent)", warning: "var(--warn)", critical: "var(--crit)",
        confident: "var(--good)", directional: "var(--accent)" }[s] || "var(--ink-3)";
    },
    clientHealth(cl) {
      if (cl.deliverability.alerts.some((a) => a.level === "critical")) return "critical";
      if (cl.deliverability.alerts.length) return "warning";
      return "healthy";
    },
  };
};

window.Alpine = Alpine;
Alpine.start();
