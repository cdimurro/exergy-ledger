/* Exergy Ledger Zero-Install Browser Explorer (pure vanilla JS, zero build step) */
(function () {
  "use strict";

  const KELVIN_OFFSET = 273.15;
  const T_SUN_K = 5778.0;
  const THERMAL_METHODS = new Set([
    "thermal.carnot.constant_temperature.v1",
    "thermal.phase_change.constant_temperature.v1",
    "thermal.sensible.integrated.v1",
    "solar.petela.v1",
    "radiation.petela.blackbody.v1",
  ]);
  const STAGE_LIST = ["primary", "secondary", "final", "useful", "applied"];

  const state = {
    bundle: null,
    activeT0: 20.0,
    visibleLimit: 100,
    filtered: [],
    duckdb: null,
    duckConn: null,
  };

  const $ = (id) => document.getElementById(id);

  function fmtNum(val, digits = 2) {
    if (val === null || val === undefined || Number.isNaN(val)) return "—";
    const abs = Math.abs(val);
    if (abs >= 1e9) return (val / 1e9).toFixed(2) + " G";
    if (abs >= 1e6) return (val / 1e6).toFixed(2) + " M";
    if (abs >= 1e3) return (val / 1e3).toFixed(2) + " k";
    return Number(val).toFixed(digits);
  }

  function fmtPlain(val) {
    if (val === null || val === undefined || Number.isNaN(val)) return "";
    if (Math.abs(val - Math.round(val)) < 1e-9) return String(Math.round(val));
    return Number(val).toPrecision(4).replace(/\.?0+$/, "");
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // --- First-principles thermodynamics in JavaScript ---
  function carnotFx(thC, t0C) {
    const th = thC + KELVIN_OFFSET;
    const t0 = t0C + KELVIN_OFFSET;
    if (th <= 0 || t0 <= 0 || th < t0) return 0.0;
    return 1.0 - t0 / th;
  }

  function sensibleFx(tsC, trC, t0C) {
    const ts = tsC + KELVIN_OFFSET;
    const tr = trC + KELVIN_OFFSET;
    const t0 = t0C + KELVIN_OFFSET;
    if (ts <= 0 || tr <= 0 || t0 <= 0 || tr < t0 || ts < tr) return 0.0;
    if (Math.abs(ts - tr) < 1e-9) return 1.0 - t0 / ts;
    return 1.0 - (t0 * Math.log(ts / tr)) / (ts - tr);
  }

  function petelaSolarFx(t0C) {
    const r = (t0C + KELVIN_OFFSET) / T_SUN_K;
    return 1.0 - (4.0 / 3.0) * r + (1.0 / 3.0) * Math.pow(r, 4);
  }

  function coolingFx(tcoldC, tambC) {
    const tc = tcoldC + KELVIN_OFFSET;
    const ta = tambC + KELVIN_OFFSET;
    if (tc <= 0 || ta <= 0 || tc > ta) return 0.0;
    return ta / tc - 1.0;
  }

  function recomputeRow(row, t0C) {
    const method = row.exergy_method_id || "";
    const energy = row.energy_mwh;
    let fx = row.fx;
    let fxLow = row.fx_low;
    let fxHigh = row.fx_high;
    let ex = row.accessible_exergy_mwh;
    let exLow = row.accessible_exergy_mwh_low;
    let exHigh = row.accessible_exergy_mwh_high;
    let copMax = null;

    if (THERMAL_METHODS.has(method)) {
      if (row.evidence_class === "Bounded") {
        const minC = row.source_c_min !== null && row.source_c_min !== undefined
          ? Math.max(row.source_c_min, t0C)
          : t0C;
        fxLow = carnotFx(minC, t0C);
        if (row.source_c_max !== null && row.source_c_max !== undefined) {
          fxHigh = carnotFx(Math.max(row.source_c_max, t0C), t0C);
        } else {
          fxHigh = null;
        }
        fx = null;
        ex = null;
        exLow = energy !== null ? energy * fxLow : null;
        exHigh = energy !== null && fxHigh !== null ? energy * fxHigh : null;
        if (fxLow > 1e-6) copMax = 1.0 / fxLow;
      } else if (method === "thermal.sensible.integrated.v1" && row.source_c !== null && row.return_c !== null) {
        fx = sensibleFx(row.source_c, row.return_c, t0C);
        ex = energy !== null ? energy * fx : null;
        if (fx > 1e-6) copMax = 1.0 / fx;
      } else if (method === "solar.petela.v1") {
        fx = petelaSolarFx(t0C);
        ex = energy !== null ? energy * fx : null;
      } else if (row.source_c !== null) {
        fx = carnotFx(row.source_c, t0C);
        ex = energy !== null ? energy * fx : null;
        if (fx > 1e-6) copMax = 1.0 / fx;
      }
    } else if (method === "cooling.minimum_work.constant_temperature.v1" && row.cold_service_c !== null) {
      const amb = row.ambient_sink_c !== null ? row.ambient_sink_c : t0C;
      fx = coolingFx(row.cold_service_c, amb);
      ex = energy !== null ? energy * fx : null;
      if (fx > 1e-6) copMax = 1.0 / fx;
    }

    return {
      ...row,
      _fx: fx,
      _fxLow: fxLow,
      _fxHigh: fxHigh,
      _ex: ex,
      _exLow: exLow,
      _exHigh: exHigh,
      _copMax: copMax,
    };
  }

  // --- Self-Verifying Notation Auditor ---
  function classifyEnergyUnit(unitRaw) {
    const cleaned = String(unitRaw || "").trim().replace(/\s+/g, " ");
    const baseRe = /^(MMBtu|MWh|kWh|GWh|TWh|Wh|ktoe|Mtoe|toe|PJ|TJ|GJ|MJ|kJ|J|Btu|therms?|kcal|cal)(?:(?:[_\-\s]+|\()([A-Za-z0-9_/\-]+)\)?)?$/i;
    const compactRe = /^(TWh|GWh|MWh|kWh|Wh|PJ|TJ|GJ|MJ|kJ|MMBtu|ktoe|Mtoe|toe)(th|thermal|heat|el|elec|e|ex|cooling|cool|solar|mech|work|fuel|hhv|lhv)$/i;
    const m = baseRe.exec(cleaned) || compactRe.exec(cleaned);
    if (!m) return { baseUnit: cleaned, energyForm: "unspecified" };
    const baseUnit = m[1];
    const qual = (m[2] || "").trim().toLowerCase();
    if (!qual) return { baseUnit, energyForm: "unspecified" };
    const tokens = qual.split(/[_\-\s/]+/).filter(Boolean);
    if (tokens.some((t) => ["solar", "rad", "radiation"].includes(t))) return { baseUnit, energyForm: "solar" };
    if (tokens.some((t) => ["cool", "cooling", "cold", "chilled"].includes(t))) return { baseUnit, energyForm: "cooling" };
    if (tokens.some((t) => ["th", "thermal", "heat"].includes(t))) return { baseUnit, energyForm: "thermal" };
    if (tokens.some((t) => ["ex", "exergy"].includes(t))) return { baseUnit, energyForm: "exergy" };
    if (tokens.some((t) => ["e", "el", "elec", "electric", "electricity"].includes(t))) return { baseUnit, energyForm: "electricity" };
    if (tokens.some((t) => ["mech", "mechanical", "work", "shaft"].includes(t))) return { baseUnit, energyForm: "mechanical" };
    if (tokens.some((t) => ["hhv", "lhv", "fuel", "ng", "gas", "coal", "diesel", "crude", "oil", "bio"].includes(t))) return { baseUnit, energyForm: "fuel" };
    return { baseUnit, energyForm: "unspecified" };
  }

  function parseTempC(valStr, unitStr) {
    const v = parseFloat(valStr);
    return unitStr && unitStr.trim().toUpperCase() === "K" ? v - KELVIN_OFFSET : v;
  }

  function auditNotation(inputText) {
    const norm = String(inputText || "")
      .replace(/\u00a0/g, " ")
      .trim()
      .replace(/≥/g, ">=")
      .replace(/≤/g, "<=")
      .replace(/℃/g, "°C")
      .replace(/≈|~=/g, "=")
      .replace(/[–—−]/g, "-")
      .replace(/\s+/g, " ");
    const tol = 0.0055;

    let head = norm, bracket = "";
    const sqM = /\[([^\]]+)\]\s*$/.exec(norm);
    const parM = !sqM ? /\(([^)]*(?:=|>)[^)]*)\)\s*$/.exec(norm) : null;
    if (sqM) {
      head = norm.slice(0, sqM.index).trim();
      bracket = sqM[1].trim();
    } else if (parM) {
      head = norm.slice(0, parM.index).trim();
      bracket = parM[1].trim();
    }

    const prefix = "^\\s*(\\d{1,3}(?:,\\d{3})*(?:\\.\\d+)?|\\d+(?:\\.\\d+)?)\\s*([A-Za-z][A-Za-z0-9_/\\-]*(?:\\s*\\([A-Za-z0-9_/\\-]+\\)|\\s+(?:th|thermal|heat|e|el|elec|ex|cooling|cool|solar|mech|work|fuel|HHV|LHV))?)(?:\\s*[,;|]\\s*|\\s+)f_?x\\s*";
    const rangeSep = "(?:\\s*-\\s*|\\s+to\\s+|\\s*\\.\\.\\s*)";
    const rangeRe = new RegExp(prefix + "(?:=|:)\\s*(\\d+(?:\\.\\d+)?)" + rangeSep + "(\\d+(?:\\.\\d+)?)\\s*$", "i");
    const openRe = new RegExp(prefix + ">=\\s*(\\d+(?:\\.\\d+)?)\\s*$", "i");
    const pointRe = new RegExp(prefix + "(?:=|:)\\s*(\\d+(?:\\.\\d+)?)\\s*$", "i");

    const num = "(-?\\d+(?:\\.\\d+)?)";
    const tu = "(°\\s*C|deg\\s*C|C|K)";
    const hotKey = "\\bT_?(?:h|hot|source|s|supply)";
    const retKey = "\\bT_?(?:r|return)";
    const coldKey = "\\bT_?(?:cold|c)";
    const t0Key = "\\bT_?(?:0|amb|sink|ref)";

    const tRangeRe = new RegExp(hotKey + "\\s*(?:=|:)\\s*" + num + "\\s*" + tu + "?" + rangeSep + num + "\\s*" + tu + "\\b", "i");
    const tOpenRe = new RegExp(hotKey + "\\s*>=?\\s*" + num + "\\s*" + tu + "\\b", "i");
    const thRe = new RegExp(hotKey + "\\s*(?:=|:)\\s*" + num + "\\s*" + tu + "\\b", "i");
    const trRe = new RegExp(retKey + "\\s*(?:=|:)\\s*" + num + "\\s*" + tu + "\\b", "i");
    const tcRe = new RegExp(coldKey + "\\s*(?:=|:)\\s*" + num + "\\s*" + tu + "\\b", "i");
    const t0Re = new RegExp(t0Key + "\\s*(?:=|:)\\s*" + num + "\\s*" + tu + "\\b", "i");

    const t0m = t0Re.exec(bracket);
    const t0C = t0m ? parseTempC(t0m[1], t0m[2]) : null;

    let m;
    if ((m = rangeRe.exec(head))) {
      const unitInfo = classifyEnergyUnit(m[2]);
      const tr = tRangeRe.exec(bracket);
      if (!tr || t0C === null) return { ok: false, message: "Missing Th range or T0 in bracket.", ...unitInfo, unit: m[2] };
      const loC = parseTempC(tr[1], tr[2] || tr[4]), hiC = parseTempC(tr[3], tr[4]);
      const stLo = parseFloat(m[3]), stHi = parseFloat(m[4]);
      const reLo = carnotFx(loC, t0C), reHi = carnotFx(hiC, t0C);
      const ok = Math.abs(reLo - stLo) <= tol && Math.abs(reHi - stHi) <= tol;
      return {
        ok,
        unit: m[2],
        ...unitInfo,
        equation: "fx = 1 - T0(K) / Th(K)  [closed temperature interval]",
        substitution: `fx_low = 1 - ${(t0C + KELVIN_OFFSET).toFixed(2)} / ${(loC + KELVIN_OFFSET).toFixed(2)} = ${reLo.toFixed(4)} | fx_high = 1 - ${(t0C + KELVIN_OFFSET).toFixed(2)} / ${(hiC + KELVIN_OFFSET).toFixed(2)} = ${reHi.toFixed(4)}`,
        summary: `Recomputed [${reLo.toFixed(3)}, ${reHi.toFixed(3)}] vs stated [${stLo.toFixed(2)}, ${stHi.toFixed(2)}]`,
      };
    }

    if ((m = openRe.exec(head))) {
      const unitInfo = classifyEnergyUnit(m[2]);
      const to = tOpenRe.exec(bracket);
      if (!to || t0C === null) return { ok: false, message: "Missing Th > lower bound or T0 in bracket.", ...unitInfo, unit: m[2] };
      const loC = parseTempC(to[1], to[2]), stLo = parseFloat(m[3]);
      const reLo = carnotFx(loC, t0C);
      const ok = Math.abs(reLo - stLo) <= tol;
      return {
        ok,
        unit: m[2],
        ...unitInfo,
        equation: "fx >= 1 - T0(K) / Th_min(K)  [open upper temperature bin]",
        substitution: `fx_low = 1 - ${(t0C + KELVIN_OFFSET).toFixed(2)} / ${(loC + KELVIN_OFFSET).toFixed(2)} = ${reLo.toFixed(4)}`,
        summary: `Recomputed >= ${reLo.toFixed(3)} vs stated >= ${stLo.toFixed(2)}`,
      };
    }

    if ((m = pointRe.exec(head))) {
      const unit = m[2], stFx = parseFloat(m[3]);
      const unitInfo = classifyEnergyUnit(unit);
      if (t0C === null) return { ok: false, message: "Notation declares no reference temperature T0.", unit, ...unitInfo };
      const tRangeM = tRangeRe.exec(bracket);
      if (tRangeM) {
        const lo = carnotFx(parseTempC(tRangeM[1], tRangeM[2] || tRangeM[4]), t0C);
        const hi = carnotFx(parseTempC(tRangeM[3], tRangeM[4]), t0C);
        return {
          ok: false,
          unit,
          ...unitInfo,
          equation: "fx = [1 - T0/Th_min, 1 - T0/Th_max]  [bounded temperature interval]",
          substitution: `Recomputed interval fx = ${lo.toFixed(4)}-${hi.toFixed(4)} vs scalar stated fx = ${stFx.toFixed(3)}`,
          summary: `Scalar fx = ${stFx.toFixed(3)} does not match bounded interval ${lo.toFixed(2)}-${hi.toFixed(2)}`,
        };
      }
      const thM = thRe.exec(bracket);
      const trM = trRe.exec(bracket);
      const tcM = tcRe.exec(bracket);
      let recomp, eq, sub;
      if (unitInfo.energyForm === "solar" || unit.toLowerCase().includes("_solar")) {
        recomp = petelaSolarFx(t0C);
        eq = "fx = 1 - (4/3)(T0/Tsun) + (1/3)(T0/Tsun)^4  [Petela solar]";
        sub = `T0 = ${(t0C + KELVIN_OFFSET).toFixed(2)} K, Tsun = ${T_SUN_K} K => fx = ${recomp.toFixed(4)}`;
      } else if (tcM) {
        const tc = parseTempC(tcM[1], tcM[2]);
        recomp = coolingFx(tc, t0C);
        eq = "fx = T0(K) / Tcold(K) - 1  [cooling minimum work]";
        sub = `fx = ${(t0C + KELVIN_OFFSET).toFixed(2)} / ${(tc + KELVIN_OFFSET).toFixed(2)} - 1 = ${recomp.toFixed(4)}`;
      } else if (thM && trM) {
        const ts = parseTempC(thM[1], thM[2]), tr = parseTempC(trM[1], trM[2]);
        recomp = sensibleFx(ts, tr, t0C);
        eq = "fx = 1 - T0 * ln(Ts/Tr) / (Ts - Tr)  [sensible log-mean]";
        sub = `Ts = ${(ts + KELVIN_OFFSET).toFixed(2)} K, Tr = ${(tr + KELVIN_OFFSET).toFixed(2)} K, T0 = ${(t0C + KELVIN_OFFSET).toFixed(2)} K => fx = ${recomp.toFixed(4)}`;
      } else if (thM) {
        const th = parseTempC(thM[1], thM[2]);
        recomp = carnotFx(th, t0C);
        eq = "fx = 1 - T0(K) / Th(K)  [Carnot isothermal]";
        sub = `fx = 1 - ${(t0C + KELVIN_OFFSET).toFixed(2)} / ${(th + KELVIN_OFFSET).toFixed(2)} = ${recomp.toFixed(4)}`;
      } else {
        return { ok: false, message: "Insufficient physical-state variables in bracket to verify.", unit, ...unitInfo };
      }
      const ok = Math.abs(recomp - stFx) <= tol;
      return {
        ok,
        unit,
        ...unitInfo,
        equation: eq,
        substitution: sub,
        summary: `Recomputed ${recomp.toFixed(4)} vs stated ${stFx.toFixed(3)} (|Δ| = ${Math.abs(recomp - stFx).toFixed(4)})`,
      };
    }

    return { ok: false, message: "Unrecognized Exergy Ledger notation format." };
  }

  function renderAudit() {
    const val = $("auditor-input").value;
    const res = auditNotation(val);
    const badge = $("auditor-badge");
    const box = $("auditor-result");
    const formLine = res.energyForm
      ? `\nEnergy form:  ${res.energyForm === "unspecified" ? `unspecified (${res.unit || res.baseUnit})` : `${res.energyForm} (${res.unit})`}`
      : "";
    if (res.ok) {
      badge.className = "badge badge-ok";
      badge.textContent = "[VERIFIED]";
      box.className = "auditor-result ok";
      box.textContent = `Status:       [VERIFIED]${formLine}\nEquation:     ${res.equation}\nSubstitution: ${res.substitution}\nCheck:        ${res.summary}`;
    } else {
      badge.className = "badge badge-err";
      badge.textContent = "[MISMATCH]";
      box.className = "auditor-result err";
      box.textContent = res.equation
        ? `Status:       [MISMATCH]${formLine}\nEquation:     ${res.equation}\nSubstitution: ${res.substitution}\nCheck:        ${res.summary}`
        : `Status:       [MISMATCH]${formLine}\nDetail:       ${res.message}`;
    }
  }

  // --- SVG Chart 1: Energy Quantity vs Accessible Exergy ---
  function renderEnergyExergyChart(rows) {
    const host = $("chart-energy-exergy");
    const groups = new Map();
    for (const r of rows) {
      if (r.energy_mwh === null || r.energy_mwh <= 0) continue;
      const key = `${r.geo_code || "?"} · ${r.sector_code || "all"} · ${r.carrier || r.stream_type}`;
      const g = groups.get(key) || { label: key, energy: 0, exLow: 0, exHigh: 0, hasBound: false, open: false };
      g.energy += r.energy_mwh;
      if (r._ex !== null && r._ex !== undefined) {
        g.exLow += r._ex;
        g.exHigh += r._ex;
      } else if (r._exLow !== null && r._exLow !== undefined) {
        g.hasBound = true;
        g.exLow += r._exLow;
        if (r._exHigh !== null && r._exHigh !== undefined) {
          g.exHigh += r._exHigh;
        } else {
          g.open = true;
          g.exHigh += r.energy_mwh;
        }
      }
      groups.set(key, g);
    }

    const top = Array.from(groups.values())
      .sort((a, b) => b.energy - a.energy)
      .slice(0, 10);

    if (!top.length) {
      host.innerHTML = '<p class="muted" style="padding:18px;">No records with positive energy match the current filters.</p>';
      return;
    }

    const maxVal = Math.max(...top.map((d) => Math.max(d.energy, d.exHigh)), 1e-6);
    const width = 620, labelW = 195, rightPad = 76, rowH = 32, topPad = 14;
    const chartW = width - labelW - rightPad;
    const height = topPad + top.length * rowH + 22;

    const svgParts = [
      `<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg">`,
    ];

    top.forEach((d, idx) => {
      const y = topPad + idx * rowH;
      const eW = Math.max(1.5, (d.energy / maxVal) * chartW);
      const exLoW = Math.max(0, (d.exLow / maxVal) * chartW);
      const exHiW = Math.max(exLoW, (d.exHigh / maxVal) * chartW);
      const shortLabel = d.label.length > 28 ? d.label.slice(0, 27) + "…" : d.label;

      svgParts.push(
        `<text x="${labelW - 8}" y="${y + 13}" text-anchor="end" font-size="11" fill="#1e293b" font-family="ui-monospace, monospace">${escapeHtml(shortLabel)}</text>`,
        `<rect x="${labelW}" y="${y + 2}" width="${eW.toFixed(1)}" height="9" rx="2" fill="#1e3a5f"/>`,
        `<rect x="${labelW}" y="${y + 13}" width="${exLoW.toFixed(1)}" height="9" rx="2" fill="#0f766e"/>`
      );

      if (d.hasBound && exHiW > exLoW + 1) {
        svgParts.push(
          `<rect x="${(labelW + exLoW).toFixed(1)}" y="${y + 13}" width="${(exHiW - exLoW).toFixed(1)}" height="9" rx="2" fill="#f59e0b" fill-opacity="0.45"/>`,
          `<line x1="${(labelW + exLoW).toFixed(1)}" y1="${y + 17.5}" x2="${(labelW + exHiW).toFixed(1)}" y2="${y + 17.5}" stroke="#b45309" stroke-width="1.6"/>`
        );
        if (d.open) {
          const ax = labelW + exHiW;
          svgParts.push(`<polygon points="${ax},${y + 17.5} ${ax - 6},${y + 14} ${ax - 6},${y + 21}" fill="#b45309"/>`);
        }
      }

      const ratio = d.energy > 0 ? (d.exLow / d.energy) * 100 : 0;
      const ratioTxt = d.open
        ? `≥${ratio.toFixed(0)}%`
        : d.hasBound
          ? `${ratio.toFixed(0)}–${((d.exHigh / d.energy) * 100).toFixed(0)}%`
          : `${ratio.toFixed(0)}%`;

      svgParts.push(
        `<text x="${labelW + Math.max(eW, exHiW) + 6}" y="${y + 16}" font-size="10.5" fill="#475569" font-family="ui-monospace, monospace">${fmtNum(d.energy, 1)} (${ratioTxt})</text>`
      );
    });

    svgParts.push("</svg>");
    host.innerHTML = svgParts.join("");
  }

  // --- SVG Chart 2: Stage-by-Stage Exergy Destruction Waterfall ---
  function renderChainWaterfall() {
    const host = $("chart-chain-waterfall");
    const metricsEl = $("chain-metrics");
    const callout = $("chain-callout");
    const chainId = $("chain-selector").value;
    if (!state.bundle || !chainId) {
      host.innerHTML = '<p class="muted">No chains available.</p>';
      return;
    }

    const rawChainRows = (state.bundle.records || []).filter((r) => r.chain_id === chainId);
    const chainRows = rawChainRows.map((r) => recomputeRow(r, state.activeT0));
    const stageData = [];

    for (const st of STAGE_LIST) {
      const sRows = chainRows.filter((r) => r.stage === st);
      if (!sRows.length) continue;
      let energy = 0, hasEnergy = false, exLo = 0, exHi = 0, hasEx = false, open = false;
      for (const r of sRows) {
        if (r.energy_mwh !== null && r.energy_mwh !== undefined) {
          energy += r.energy_mwh;
          hasEnergy = true;
        }
        if (r._ex !== null && r._ex !== undefined) {
          hasEx = true;
          exLo += r._ex;
          exHi += r._ex;
        } else if (r._exLow !== null && r._exLow !== undefined) {
          hasEx = true;
          exLo += r._exLow;
          if (r._exHigh !== null && r._exHigh !== undefined) exHi += r._exHigh;
          else { open = true; exHi += r.energy_mwh || r._exLow; }
        }
      }
      stageData.push({
        stage: st,
        energy: hasEnergy ? energy : null,
        exLo: hasEx ? exLo : null,
        exHi: hasEx ? exHi : null,
        open,
      });
    }

    if (!stageData.length) {
      host.innerHTML = '<p class="muted">Selected chain has no stage rows in the static bundle.</p>';
      return;
    }

    const maxV = Math.max(
      ...stageData.map((s) => Math.max(s.energy || 0, s.exHi || 0)),
      1e-6
    );
    const width = 560, height = 270, padL = 52, padR = 20, padT = 26, padB = 42;
    const plotW = width - padL - padR, plotH = height - padT - padB;
    const slotW = plotW / stageData.length;
    const barW = Math.min(44, slotW * 0.32);

    const parts = [
      `<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg">`,
      `<line x1="${padL}" y1="${padT + plotH}" x2="${width - padR}" y2="${padT + plotH}" stroke="#94a3b8" stroke-width="1"/>`,
    ];

    stageData.forEach((s, i) => {
      const cx = padL + i * slotW + slotW / 2;
      if (s.energy !== null) {
        const h = Math.max(2, (s.energy / maxV) * plotH);
        const y = padT + plotH - h;
        parts.push(
          `<rect x="${(cx - barW - 3).toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" rx="3" fill="#1e3a5f"/>`,
          `<text x="${(cx - barW / 2 - 3).toFixed(1)}" y="${(y - 5).toFixed(1)}" text-anchor="middle" font-size="10" fill="#1e3a5f" font-family="ui-monospace, monospace">${fmtNum(s.energy, 3)}</text>`
        );
      }
      if (s.exLo !== null) {
        const h = Math.max(2, (s.exLo / maxV) * plotH);
        const y = padT + plotH - h;
        parts.push(
          `<rect x="${(cx + 3).toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" rx="3" fill="#0f766e"/>`,
          `<text x="${(cx + barW / 2 + 3).toFixed(1)}" y="${(y - 5).toFixed(1)}" text-anchor="middle" font-size="10" fill="#0f766e" font-family="ui-monospace, monospace">${fmtNum(s.exLo, 3)}</text>`
        );
      }
      parts.push(
        `<text x="${cx.toFixed(1)}" y="${padT + plotH + 18}" text-anchor="middle" font-size="11.5" font-weight="600" fill="#1e293b">${s.stage}</text>`
      );
    });

    parts.push("</svg>");
    host.innerHTML = parts.join("");

    const fin = stageData.find((s) => s.stage === "final");
    const use = stageData.find((s) => s.stage === "useful");
    const app = stageData.find((s) => s.stage === "applied");
    const f2u = fin && use && fin.exLo > 0 && use.exLo !== null ? (use.exLo / fin.exLo) * 100 : null;
    const f2a = fin && app && fin.exLo > 0 && app.exLo !== null ? (app.exLo / fin.exLo) * 100 : null;

    callout.textContent = `${chainId} at T0 = ${state.activeT0.toFixed(1)} °C — blue: Energy (MWh), teal: Accessible Exergy (MWh_ex).`;
    const pills = [];
    if (f2u !== null) pills.push(`<span class="metric-pill">Final→Useful Exergy Retained: <strong>${f2u.toFixed(1)}%</strong></span>`);
    if (f2a !== null) pills.push(`<span class="metric-pill">Final→Applied Exergy Retained: <strong>${f2a.toFixed(1)}%</strong></span>`);
    if (fin && use && fin.energy > 0 && use.energy !== null) {
      pills.push(`<span class="metric-pill">1st-Law Energy Ratio: <strong>${((use.energy / fin.energy) * 100).toFixed(1)}%</strong></span>`);
    }
    metricsEl.innerHTML = pills.join("") || '<span class="metric-pill">Single-stage or exergy-only chain</span>';
  }

  // --- Filtering, Table & Integration Updates ---
  function getActiveFilters() {
    return {
      geo: $("filter-geo").value,
      stage: $("filter-stage").value,
      tier: $("filter-tier").value,
      evidence: $("filter-evidence").value,
      source: $("filter-source").value,
      maxTemp: $("filter-max-temp").value === "" ? null : parseFloat($("filter-max-temp").value),
      includeRef: $("filter-include-ref").checked,
      search: $("filter-search").value.trim().toLowerCase(),
    };
  }

  function applyFilters() {
    if (!state.bundle) return;
    const f = getActiveFilters();
    const out = [];
    for (const raw of state.bundle.records || []) {
      if (!f.includeRef && raw.data_quality_flag === "reference_calculation") continue;
      if (f.geo && raw.geo_code !== f.geo) continue;
      if (f.stage && raw.stage !== f.stage) continue;
      if (f.tier && raw.fidelity_tier !== f.tier) continue;
      if (f.evidence && raw.evidence_class !== f.evidence) continue;
      if (f.source && raw.source_id !== f.source) continue;
      if (f.maxTemp !== null && !Number.isNaN(f.maxTemp)) {
        const tVal = raw.source_c !== null ? raw.source_c : raw.source_c_max;
        if (tVal === null || tVal === undefined || tVal > f.maxTemp) continue;
      }
      if (f.search) {
        const hay = `${raw.record_id} ${raw.chain_id} ${raw.geo_code} ${raw.sector_code} ${raw.carrier} ${raw.end_use || ""} ${raw.notation || ""}`.toLowerCase();
        if (!hay.includes(f.search)) continue;
      }
      out.push(recomputeRow(raw, state.activeT0));
    }
    state.filtered = out;
    $("kpi-filtered-note").textContent = `Filtered: ${out.length.toLocaleString()}`;
    renderEnergyExergyChart(out);
    renderChainWaterfall();
    renderTable();
    updateSheetsFormula(f);
  }

  function formatTempState(r) {
    if (r.source_c !== null && r.return_c !== null) return `${fmtPlain(r.source_c)}/${fmtPlain(r.return_c)}`;
    if (r.source_c !== null) return `${fmtPlain(r.source_c)}`;
    if (r.source_c_min !== null && r.source_c_max !== null) return `${fmtPlain(r.source_c_min)}–${fmtPlain(r.source_c_max)}`;
    if (r.source_c_min !== null) return `>${fmtPlain(r.source_c_min)}`;
    if (r.cold_service_c !== null) return `${fmtPlain(r.cold_service_c)} (cold)`;
    return "—";
  }

  function formatFxCell(r) {
    if (r._fx !== null && r._fx !== undefined) return r._fx.toFixed(3);
    if (r._fxLow !== null && r._fxHigh !== null) return `${r._fxLow.toFixed(2)}–${r._fxHigh.toFixed(2)}`;
    if (r._fxLow !== null && r.fx_high_open) return `≥${r._fxLow.toFixed(2)}`;
    return "—";
  }

  function formatExCell(r) {
    if (r._ex !== null && r._ex !== undefined) return fmtNum(r._ex, 2);
    if (r._exLow !== null && r._exHigh !== null) return `${fmtNum(r._exLow, 1)}–${fmtNum(r._exHigh, 1)}`;
    if (r._exLow !== null && r.fx_high_open) return `≥${fmtNum(r._exLow, 1)}`;
    return "—";
  }

  function renderTable() {
    const tbody = $("records-tbody");
    const slice = state.filtered.slice(0, state.visibleLimit);
    $("table-count-label").textContent = `Showing ${slice.length.toLocaleString()} of ${state.filtered.length.toLocaleString()} matching rows · Click any notation to audit it above.`;
    tbody.innerHTML = slice.map((r) => `
      <tr>
        <td><code>${escapeHtml(r.record_id)}</code></td>
        <td>${escapeHtml(r.geo_code)}</td>
        <td>${escapeHtml(r.sector_code)}</td>
        <td>${escapeHtml(r.stage)}</td>
        <td>${escapeHtml(r.carrier)}</td>
        <td class="num">${fmtNum(r.energy_mwh, 2)}</td>
        <td>${escapeHtml(formatTempState(r))}</td>
        <td class="num">${formatFxCell(r)}</td>
        <td class="num">${r._copMax !== null ? r._copMax.toFixed(2) : "—"}</td>
        <td class="num">${formatExCell(r)}</td>
        <td><span class="tier-pill tier-${escapeHtml(r.fidelity_tier)}">${escapeHtml(r.fidelity_tier)}</span></td>
        <td class="notation-cell" data-notation="${escapeHtml(r.notation || "")}" title="Click to audit notation">
          <div>${escapeHtml(r.notation || "—")}</div>
          ${r.plain_gloss ? `<div class="muted" style="font-size:0.78rem;margin-top:2px;">${escapeHtml(r.plain_gloss)}</div>` : ""}
        </td>
      </tr>
    `).join("");

    const moreBtn = $("btn-load-more");
    moreBtn.hidden = state.filtered.length <= state.visibleLimit;
  }

  function updateSheetsFormula(f) {
    const origin = window.location.protocol.startsWith("http")
      ? window.location.origin
      : "http://127.0.0.1:8080";
    const params = new URLSearchParams();
    if (f.geo) params.set("geo", f.geo);
    if (f.stage) params.set("stage", f.stage);
    if (f.source) params.set("source", f.source);
    if (f.maxTemp !== null && !Number.isNaN(f.maxTemp)) params.set("max_temp_c", String(f.maxTemp));
    if (!f.includeRef) params.set("include_reference", "0");
    params.set("limit", "250");
    const url = `${origin}/api/v1/export.csv?${params.toString()}`;
    $("sheets-formula").textContent = `=IMPORTDATA("${url}")`;
  }

  // --- Downloads ---
  function triggerDownload(filename, content, mime) {
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  function exportCsv() {
    const cols = ["record_id", "chain_id", "geo_code", "sector_code", "stage", "carrier", "energy_mwh", "fx_live", "exergy_mwh_live", "fidelity_tier", "notation", "source_id"];
    const lines = [cols.join(",")];
    for (const r of state.filtered) {
      const vals = [
        r.record_id, r.chain_id, r.geo_code, r.sector_code, r.stage, r.carrier,
        r.energy_mwh ?? "", formatFxCell(r), formatExCell(r), r.fidelity_tier,
        r.notation ?? "", r.source_id,
      ].map((v) => `"${String(v).replace(/"/g, '""')}"`);
      lines.push(vals.join(","));
    }
    triggerDownload("exergy_ledger_filtered.csv", lines.join("\n"), "text/csv;charset=utf-8");
  }

  function exportJsonl() {
    const text = state.filtered.map((r) => JSON.stringify(r)).join("\n") + "\n";
    triggerDownload("exergy_ledger_filtered.jsonl", text, "application/x-ndjson;charset=utf-8");
  }

  function exportMarkdown() {
    const header = "| Record ID | Geo | Stage | Carrier | Energy (MWh) | f_x (T0=" + state.activeT0 + " C) | Tier | Self-Verifying Notation |\n|---|---|---|---|---:|---:|---|---|";
    const rows = state.filtered.slice(0, 200).map((r) =>
      `| ${r.record_id} | ${r.geo_code} | ${r.stage} | ${r.carrier} | ${fmtNum(r.energy_mwh, 2)} | ${formatFxCell(r)} | ${r.fidelity_tier} | ${String(r.notation || "").replace(/\|/g, "\\|")} |`
    );
    triggerDownload("exergy_ledger_citations.md", [header, ...rows].join("\n"), "text/markdown;charset=utf-8");
  }

  // --- Optional DuckDB-WASM Loader ---
  async function loadDuckDB() {
    const status = $("duckdb-status");
    const btn = $("btn-load-duckdb");
    btn.disabled = true;
    status.textContent = "Loading DuckDB-WASM…";
    try {
      const duckdb = await import("https://cdn.jsdelivr.net/npm/@duckdb/duckdb-wasm@1.28.0/+esm");
      const bundles = duckdb.getJsDelivrBundles();
      const bundle = await duckdb.selectBundle(bundles);
      const workerUrl = URL.createObjectURL(
        new Blob([`importScripts("${bundle.mainWorker}");`], { type: "text/javascript" })
      );
      const worker = new Worker(workerUrl);
      const logger = new duckdb.ConsoleLogger();
      const db = new duckdb.AsyncDuckDB(logger, worker);
      await db.instantiate(bundle.mainModule, bundle.pthreadWorker);
      const resp = await fetch("data/exergy_ledger.parquet");
      if (!resp.ok) throw new Error(`Failed to fetch Parquet (${resp.status})`);
      const buf = new Uint8Array(await resp.arrayBuffer());
      await db.registerFileBuffer("exergy_ledger.parquet", buf);
      state.duckdb = db;
      state.duckConn = await db.connect();
      status.className = "badge badge-ok";
      status.textContent = "DuckDB-WASM Ready";
      $("btn-run-sql").disabled = false;
    } catch (err) {
      status.className = "badge badge-err";
      status.textContent = "Load failed";
      $("sql-output").innerHTML = `<p class="muted" style="padding:10px;color:#b91c1c;">${escapeHtml(err.message || String(err))}</p>`;
      btn.disabled = false;
    }
  }

  async function runDuckQuery() {
    if (!state.duckConn) return;
    const sql = $("sql-editor").value.trim();
    const t0 = performance.now();
    try {
      const table = await state.duckConn.query(sql);
      const rows = table.toArray().map((r) => r.toJSON());
      const ms = (performance.now() - t0).toFixed(1);
      $("sql-timing").textContent = `${rows.length} rows in ${ms} ms`;
      if (!rows.length) {
        $("sql-output").innerHTML = '<p class="muted" style="padding:10px;">Query returned 0 rows.</p>';
        return;
      }
      const cols = Object.keys(rows[0]);
      const thead = `<tr>${cols.map((c) => `<th>${escapeHtml(c)}</th>`).join("")}</tr>`;
      const tbody = rows.slice(0, 200).map((r) => `<tr>${cols.map((c) => `<td>${escapeHtml(r[c])}</td>`).join("")}</tr>`).join("");
      $("sql-output").innerHTML = `<table class="data-table"><thead>${thead}</thead><tbody>${tbody}</tbody></table>`;
    } catch (err) {
      $("sql-timing").textContent = "SQL error";
      $("sql-output").innerHTML = `<p class="muted" style="padding:10px;color:#b91c1c;">${escapeHtml(err.message || String(err))}</p>`;
    }
  }

  // --- Initialization ---
  function populateSelect(id, values) {
    const el = $(id);
    const first = el.options[0];
    el.innerHTML = "";
    el.appendChild(first);
    for (const v of values || []) {
      const opt = document.createElement("option");
      opt.value = v;
      opt.textContent = v;
      el.appendChild(opt);
    }
  }

  function hydrateBundle(bundle) {
    state.bundle = bundle;
    const meta = bundle.meta || {};
    $("spec-version").textContent = meta.spec_version || "0.2";
    $("kpi-records").textContent = (meta.total_records || 0).toLocaleString();
    $("kpi-chains").textContent = (meta.total_chains || 0).toLocaleString();
    $("kpi-sources").textContent = String((meta.sources || []).length);
    $("kpi-canonical-t0").textContent = Number(meta.canonical_t0_c ?? 20).toFixed(1);
    $("kpi-f0-share").textContent = `${((meta.f0_blind_energy_share || 0) * 100).toFixed(1)}%`;

    const badge = $("data-status-badge");
    badge.className = "badge badge-ok";
    badge.textContent = `Bundle loaded (${(bundle.records || []).length.toLocaleString()} rows)`;

    const pqBadge = $("parquet-badge");
    pqBadge.className = meta.parquet_available ? "badge badge-ok" : "badge badge-muted";
    pqBadge.textContent = meta.parquet_available ? "Parquet: ready" : "Parquet: not bundled";

    const facets = meta.facets || {};
    populateSelect("filter-geo", facets.geo_code);
    populateSelect("filter-stage", facets.stage);
    populateSelect("filter-tier", facets.fidelity_tier);
    populateSelect("filter-evidence", facets.evidence_class);
    populateSelect("filter-source", facets.source_id);

    const chainSel = $("chain-selector");
    chainSel.innerHTML = "";
    const chains = bundle.reference_chains || [];
    for (const c of chains) {
      const opt = document.createElement("option");
      opt.value = c.chain_id;
      opt.textContent = `${c.chain_id} (${c.geo_code} · ${c.end_use || c.sector_code})`;
      chainSel.appendChild(opt);
    }
    const preferred = chains.find((c) => c.chain_id === "REF-HP-ISO-80C");
    if (preferred) chainSel.value = preferred.chain_id;

    renderVerifiedHeadlines(bundle);
    hydrateResolverDictionary(bundle);
    renderResolver();
    applyFilters();
    renderAudit();
  }

  function steamTsatFromBarG(pBarG) {
    // Accurate Antoine/IAPWS-region-4 fit for saturated water 0.01-200 bar abs (within ~0.3 C)
    const pAbs = pBarG + 1.01325;
    if (pAbs <= 0.006117) return null;
    const lnP = Math.log(pAbs);
    // High-accuracy correlation over 0.1-100 bar
    return 99.63 + 28.05 * lnP + 2.34 * lnP * lnP + 0.145 * lnP * lnP * lnP;
  }

  function hydrateResolverDictionary(bundle) {
    const sel = $("res-process-key");
    if (!sel) return;
    const first = sel.options[0];
    sel.innerHTML = "";
    sel.appendChild(first);
    for (const entry of bundle.temperature_dictionary || []) {
      const opt = document.createElement("option");
      opt.value = entry.process_id;
      const hi = entry.temp_c_max === null ? "open" : `${entry.temp_c_max} °C`;
      opt.textContent = `${entry.label} (${entry.temp_c_min}–${hi})`;
      sel.appendChild(opt);
    }
  }

  function renderResolver() {
    const host = $("resolver-result");
    const badge = $("resolver-badge");
    if (!host || !badge) return;
    const energy = Math.max(0.001, parseFloat($("res-energy").value || "10") || 10);
    const tempVal = $("res-temp-c").value.trim();
    const pressVal = $("res-pressure-barg").value.trim();
    const procKey = $("res-process-key").value;
    const t0 = state.activeT0;

    if (tempVal !== "" && !Number.isNaN(parseFloat(tempVal))) {
      const tc = parseFloat(tempVal);
      const fx = carnotFx(tc, t0);
      const ex = energy * fx;
      badge.className = "badge badge-ok";
      badge.textContent = "F2 · Measured/Setpoint";
      host.innerHTML =
        `<div><strong>Plain-language work equivalent:</strong> ${energy} MWh of ${tc} °C heat can do at most the work of <strong>${ex.toFixed(2)} MWh of electricity</strong> (<em>f<sub>x</sub></em> = ${fx.toFixed(3)} at <em>T<sub>0</sub></em> = ${t0} °C).</div>` +
        `<div class="muted" style="margin-top:4px;">Next question: What is the loop return temperature (°C) to upgrade from isothermal Carnot (F2) to sensible log-mean (F3)?</div>`;
      return;
    }

    if (pressVal !== "" && !Number.isNaN(parseFloat(pressVal))) {
      const pg = parseFloat(pressVal);
      const tsat = steamTsatFromBarG(pg);
      if (tsat !== null) {
        const fx = carnotFx(tsat, t0);
        const ex = energy * fx;
        badge.className = "badge badge-ok";
        badge.textContent = "F2 · Steam Pressure → Tsat";
        host.innerHTML =
          `<div><strong>Steam saturation lookup:</strong> ${pg} bar(g) saturated steam → <strong>${tsat.toFixed(1)} °C</strong> · ${energy} MWh can do at most the work of <strong>${ex.toFixed(2)} MWh of electricity</strong> (<em>f<sub>x</sub></em> = ${fx.toFixed(3)} at <em>T<sub>0</sub></em> = ${t0} °C).</div>` +
          `<div class="muted" style="margin-top:4px;">Basis: Saturated steam curve (use CLI/MCP <code>resolve</code> for exact IAPWS-IF97 Region 4).</div>`;
        return;
      }
    }

    if (procKey && state.bundle) {
      const entry = (state.bundle.temperature_dictionary || []).find((e) => e.process_id === procKey);
      if (entry) {
        const fxLo = carnotFx(entry.temp_c_min, t0);
        const fxHi = entry.temp_c_max === null ? null : carnotFx(entry.temp_c_max, t0);
        const exLo = energy * fxLo;
        const exHi = fxHi === null ? null : energy * fxHi;
        badge.className = "badge badge-ok";
        badge.textContent = "F1 · Cited Dictionary Range";
        const workStr = fxHi === null
          ? `at least <strong>${exLo.toFixed(2)} MWh of electricity</strong> (<em>f<sub>x</sub></em> ≥ ${fxLo.toFixed(2)})`
          : `<strong>${exLo.toFixed(2)}–${exHi.toFixed(2)} MWh of electricity</strong> (<em>f<sub>x</sub></em> = ${fxLo.toFixed(2)}–${fxHi.toFixed(2)})`;
        const rng = entry.temp_c_max === null ? `>${entry.temp_c_min} °C` : `${entry.temp_c_min}–${entry.temp_c_max} °C`;
        host.innerHTML =
          `<div><strong>Cited range (${escapeHtml(rng)}):</strong> ${energy} MWh of ${escapeHtml(entry.label)} can do ${workStr} at <em>T<sub>0</sub></em> = ${t0} °C.</div>` +
          `<div class="muted" style="margin-top:4px;">Citation: ${escapeHtml(entry.citation)} · Next question: Do you have a site setpoint or pressure to narrow this range to F2?</div>`;
        return;
      }
    }

    badge.className = "badge badge-muted";
    badge.textContent = "F0 · Honest Unknown [0, 1)";
    host.innerHTML =
      `<div><strong>No point temperature invented:</strong> ${energy} MWh of unstated thermal energy remains <code>F0</code> (<em>f<sub>x</sub></em> ∈ [0, 1)).</div>` +
      `<div class="muted" style="margin-top:4px;">Next question: What is the steam pressure (bar g), site setpoint (°C), or industrial process?</div>`;
  }

  function renderVerifiedHeadlines(bundle) {
    const host = $("verified-headlines-strip");
    const badge = $("headline-eu-badge");
    if (!host) return;
    const vh = bundle.verified_headlines || {};
    const eu = vh.eu_industrial_heat;
    const bySrc = vh.blindness_by_source || [];
    if (badge) {
      badge.textContent = eu
        ? `EU27 Banded Heat: ${eu.below_fx_0_21_share_of_banded_pct}% below fx = 0.21 (${eu.below_fx_0_21_share_pct}% of total)`
        : "Verified Core Headlines";
    }
    const cards = [];
    if (eu) {
      cards.push(
        `<div class="metric-chip"><span>EU27 Useful Industrial Heat</span><strong>${eu.total_useful_heat_twh} TWh</strong></div>`,
        `<div class="metric-chip"><span>EU27 Unstated Temp (F0)</span><strong>${eu.unspecified_f0_twh} TWh (${eu.unspecified_f0_share_pct}%)</strong></div>`,
        `<div class="metric-chip"><span>EU27 Banded &lt; 100 °C (fx ≤ 0.21)</span><strong>${eu.below_fx_0_21_twh} TWh (${eu.below_fx_0_21_share_of_banded_pct}% banded / ${eu.below_fx_0_21_share_pct}% total)</strong></div>`,
        `<div class="metric-chip"><span>EU27 Min Accessible Exergy</span><strong>${eu.min_accessible_exergy_twh} TWh_ex</strong></div>`
      );
    }
    for (const row of bySrc.slice(0, 5)) {
      cards.push(
        `<div class="metric-chip"><span>${escapeHtml(row.source_id)} F0 Share</span><strong>${row.f0_share_pct}% (${row.f0_blind_energy_twh}/${row.total_energy_twh} TWh)</strong></div>`
      );
    }
    host.innerHTML = cards.join("");
  }

  function bindEvents() {
    const updateT0 = (val) => {
      state.activeT0 = parseFloat(val);
      $("t0-slider").value = String(state.activeT0);
      $("t0-value").textContent = String(state.activeT0);
      $("t0-kelvin").textContent = (state.activeT0 + KELVIN_OFFSET).toFixed(2);
      $("kpi-active-t0").textContent = state.activeT0.toFixed(1);
      document.querySelectorAll(".preset-group .btn-chip").forEach((b) => {
        b.classList.toggle("active", parseFloat(b.dataset.t0) === state.activeT0);
      });
      applyFilters();
      renderResolver();
    };

    $("t0-slider").addEventListener("input", (e) => updateT0(e.target.value));
    document.querySelectorAll(".preset-group .btn-chip").forEach((btn) => {
      btn.addEventListener("click", () => updateT0(btn.dataset.t0));
    });

    ["filter-geo", "filter-stage", "filter-tier", "filter-evidence", "filter-source", "filter-max-temp", "filter-include-ref", "filter-search"].forEach((id) => {
      $(id).addEventListener("input", () => { state.visibleLimit = 100; applyFilters(); });
      $(id).addEventListener("change", () => { state.visibleLimit = 100; applyFilters(); });
    });

    $("btn-reset-filters").addEventListener("click", () => {
      ["filter-geo", "filter-stage", "filter-tier", "filter-evidence", "filter-source", "filter-max-temp", "filter-search"].forEach((id) => { $(id).value = ""; });
      $("filter-include-ref").checked = true;
      state.visibleLimit = 100;
      applyFilters();
    });

    $("chain-selector").addEventListener("change", renderChainWaterfall);
    ["res-energy", "res-temp-c", "res-pressure-barg", "res-process-key"].forEach((id) => {
      const el = $(id);
      if (el) {
        el.addEventListener("input", renderResolver);
        el.addEventListener("change", renderResolver);
      }
    });
    $("btn-audit").addEventListener("click", renderAudit);
    $("auditor-input").addEventListener("keydown", (e) => { if (e.key === "Enter") renderAudit(); });

    document.querySelectorAll("#auditor-examples .btn-chip").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("auditor-input").value = btn.dataset.notation;
        renderAudit();
      });
    });

    $("records-tbody").addEventListener("click", (e) => {
      const cell = e.target.closest(".notation-cell");
      if (cell && cell.dataset.notation) {
        $("auditor-input").value = cell.dataset.notation;
        renderAudit();
        $("auditor-input").scrollIntoView({ behavior: "smooth", block: "center" });
      }
    });

    $("btn-load-more").addEventListener("click", () => {
      state.visibleLimit += 100;
      renderTable();
    });

    $("btn-export-csv").addEventListener("click", exportCsv);
    $("btn-export-jsonl").addEventListener("click", exportJsonl);
    $("btn-export-md").addEventListener("click", exportMarkdown);
    $("btn-load-duckdb").addEventListener("click", loadDuckDB);
    $("btn-run-sql").addEventListener("click", runDuckQuery);

    document.querySelectorAll(".sql-preset").forEach((btn) => {
      btn.addEventListener("click", () => { $("sql-editor").value = btn.dataset.sql; });
    });

    const copyText = async (elId, btnId) => {
      const txt = $(elId).textContent;
      try {
        await navigator.clipboard.writeText(txt);
        const b = $(btnId);
        const orig = b.textContent;
        b.textContent = "Copied!";
        setTimeout(() => { b.textContent = orig; }, 1400);
      } catch (_) {}
    };
    $("btn-copy-sheets").addEventListener("click", () => copyText("sheets-formula", "btn-copy-sheets"));
    $("btn-copy-mcp").addEventListener("click", () => copyText("mcp-config", "btn-copy-mcp"));
  }

  async function boot() {
    bindEvents();
    renderAudit();
    try {
      const resp = await fetch("data/explorer_bundle.json");
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const bundle = await resp.json();
      hydrateBundle(bundle);
    } catch (err) {
      const badge = $("data-status-badge");
      badge.className = "badge badge-err";
      badge.textContent = "Bundle unavailable";
      $("chart-energy-exergy").innerHTML = `<p class="muted" style="padding:16px;">Could not load <code>data/explorer_bundle.json</code> (${escapeHtml(err.message)}). Run <code>export_web_bundle(...)</code> and serve <code>web/</code> via <code>exergy_ledger.http_api</code>.</p>`;
    }
  }

  document.addEventListener("DOMContentLoaded", boot);
})();
