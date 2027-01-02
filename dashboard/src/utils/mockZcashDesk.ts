import type {
  ZcashDeskState,
  ZcashFiredEvent,
  ZcashLegState,
  ZcashStaffStatus,
} from "../types/trading";

const ROSTER = [
  "Analyst",
  "Trader",
  "Risk",
  "Broker",
  "Quant",
  "Research",
  "Assistant",
  "Boss",
] as const;

export interface MockZcashController {
  processTick: (price: number) => {
    status: ZcashDeskState;
    fired: ZcashFiredEvent[];
  };
  reset: (resetEquity?: boolean) => ZcashDeskState;
  status: () => ZcashDeskState;
}

export function createMockZcashDesk(startEquity = 80.0): MockZcashController {
  const leverage = 75;
  const turnPct = 0.155;
  const stepPct = 0.274;
  const singleStopPct = 0.465;
  const multiTrailPct = 0.543;
  const feeRate = 0.0005;
  const slipRate = 0.0002;

  let equity = startEquity;
  let pivotPrice: number | null = 50.0;
  let lastPrice: number | null = 50.0;
  let bestPrice: number | null = null;
  let direction: "LONG" | "SHORT" | null = null;
  let stoppedForDay = false;
  let openLegs: ZcashLegState[] = [];
  let closedCount = 0;
  let totalFees = 0;
  let totalSlip = 0;
  let totalRealized = 0;
  let firedEvents: ZcashFiredEvent[] = [];
  const staffStatus: Record<string, ZcashStaffStatus> = {};
  const staffLastPnl: Record<string, number | null> = {};
  for (const role of ROSTER) {
    staffStatus[role] = "IDLE";
    staffLastPnl[role] = null;
  }

  const r = (v: number, d = 2) => Number(v.toFixed(d));

  const legGross = (leg: ZcashLegState, mark: number) =>
    leg.direction === "LONG"
      ? (mark - leg.entry_fill) * leg.qty
      : (leg.entry_fill - mark) * leg.qty;

  const totalUnrealized = (mark: number) =>
    openLegs.reduce((acc, l) => acc + legGross(l, mark), 0);

  const openLeg = (price: number, dir: "LONG" | "SHORT", margin: number, ts: string) => {
    const idx = openLegs.length;
    const role = ROSTER[idx] ?? `Leg${idx + 1}`;
    const slip = price * slipRate;
    const entryFill = dir === "LONG" ? price + slip : price - slip;
    const notional = margin * leverage;
    const qty = notional / entryFill;
    const entryFee = notional * feeRate;
    const slipUsd = slip * qty;
    totalFees += entryFee;
    totalSlip += slipUsd;
    equity = Math.max(0, equity - entryFee);
    openLegs.push({
      leg_index: idx,
      role,
      direction: dir,
      trigger_price: r(price, 4),
      entry_fill: r(entryFill, 4),
      margin_usd: r(margin, 2),
      notional_usd: r(notional, 2),
      qty,
      entry_fee_usd: r(entryFee, 4),
      opened_at_utc: ts,
    });
    staffStatus[role] = "ACTIVE";
  };

  const buildStatus = (): ZcashDeskState => {
    const mark = lastPrice ?? 50.0;
    const unreal = openLegs.length > 0 ? totalUnrealized(mark) : 0;
    let stopThresholdPct: number | null = null;
    let stopPrice: number | null = null;
    let trailDistancePct: number | null = null;
    let nextPyramidPrice: number | null = null;

    if (openLegs.length > 0 && bestPrice !== null && direction !== null) {
      stopThresholdPct = openLegs.length === 1 ? singleStopPct : multiTrailPct;
      if (direction === "LONG") {
        stopPrice = r(bestPrice * (1 - stopThresholdPct / 100), 4);
        trailDistancePct = r(((mark - stopPrice) / bestPrice) * 100, 3);
        const last = openLegs[openLegs.length - 1];
        if (openLegs.length < ROSTER.length && last) {
          nextPyramidPrice = r(last.trigger_price * (1 + stepPct / 100), 4);
        }
      } else {
        stopPrice = r(bestPrice * (1 + stopThresholdPct / 100), 4);
        trailDistancePct = r(((stopPrice - mark) / bestPrice) * 100, 3);
        const last = openLegs[openLegs.length - 1];
        if (openLegs.length < ROSTER.length && last) {
          nextPyramidPrice = r(last.trigger_price * (1 - stepPct / 100), 4);
        }
      }
    }

    return {
      symbol: "ZEC/USDT",
      paperOnly: true,
      utcDay: new Date().toISOString().slice(0, 10),
      startEquity: r(startEquity),
      paperEquity: r(equity),
      totalEquityWithUnrealized: r(equity + unreal),
      unrealizedPnl: r(unreal),
      realizedPnl: r(totalRealized),
      totalFeesUsd: r(totalFees, 4),
      totalSlippageUsd: r(totalSlip, 4),
      leverage,
      pivotPrice: pivotPrice !== null ? r(pivotPrice, 4) : null,
      lastPrice: lastPrice !== null ? r(lastPrice, 4) : null,
      bestPrice: bestPrice !== null ? r(bestPrice, 4) : null,
      direction,
      activeLegCount: openLegs.length,
      stopThresholdPct,
      stopPrice,
      trailDistancePct,
      nextPyramidPrice,
      stoppedForDay,
      feesEnabled: true,
      takerFeePct: 0.05,
      slippageEnabled: true,
      slippagePct: 0.02,
      staff: ROSTER.map((role, legIndex) => ({
        legIndex,
        role,
        status: staffStatus[role] ?? "IDLE",
        lastPnl: staffLastPnl[role] ?? null,
        activeLeg: openLegs.find((l) => l.role === role) ?? null,
      })),
      openLegs: [...openLegs],
      recentFiredEvents: firedEvents.slice(-10),
      closedTradeCount: closedCount,
    };
  };

  const processTick = (price: number) => {
    const ts = new Date().toISOString();
    lastPrice = price;
    const fired: ZcashFiredEvent[] = [];
    if (stoppedForDay) {
      return { status: buildStatus(), fired };
    }
    if (pivotPrice === null) {
      pivotPrice = price;
      return { status: buildStatus(), fired };
    }

    if (openLegs.length === 0) {
      const movePct = ((price - pivotPrice) / pivotPrice) * 100;
      if (Math.abs(movePct) >= turnPct) {
        direction = movePct > 0 ? "LONG" : "SHORT";
        bestPrice = price;
        openLeg(price, direction, equity, ts);
      }
      return { status: buildStatus(), fired };
    }

    if (!direction || bestPrice === null) return { status: buildStatus(), fired };
    if (direction === "LONG") {
      if (price > bestPrice) bestPrice = price;
    } else {
      if (price < bestPrice) bestPrice = price;
    }
    const ddPct =
      direction === "LONG"
        ? ((bestPrice - price) / bestPrice) * 100
        : ((price - bestPrice) / bestPrice) * 100;
    const threshold = openLegs.length === 1 ? singleStopPct : multiTrailPct;

    if (ddPct >= threshold) {
      let bossClosed = false;
      for (const leg of openLegs) {
        const slip = price * slipRate;
        const exitFill = leg.direction === "LONG" ? price - slip : price + slip;
        const exitFee = exitFill * leg.qty * feeRate;
        const gross = legGross(leg, exitFill);
        const net = gross - leg.entry_fee_usd - exitFee;
        totalFees += exitFee;
        totalSlip += slip * leg.qty;
        totalRealized += net;
        equity = Math.max(0, equity + gross - exitFee);
        closedCount += 1;
        staffLastPnl[leg.role] = r(net, 2);
        if (leg.role === "Boss") bossClosed = true;
        if (net < 0) {
          staffStatus[leg.role] = "FIRED";
          const ev: ZcashFiredEvent = {
            type: "desk_member_fired",
            role: leg.role,
            legIndex: leg.leg_index,
            direction: leg.direction,
            entry: leg.entry_fill,
            exit: r(exitFill, 4),
            realizedPnl: r(net, 2),
            paperEquity: r(equity, 2),
            reason: openLegs.length === 1 ? "SINGLE_LEG_STOP" : "MULTI_LEG_TRAIL_STOP",
            message: `🚨 FIRED: ${leg.role} lost their job on ZEC 75x (${leg.direction}) | Entry: ${leg.entry_fill.toFixed(4)} -> Exit: ${exitFill.toFixed(4)} | PnL: -$${Math.abs(net).toFixed(2)} | Paper Equity: $${equity.toFixed(2)}`,
            timestamp: ts,
          };
          firedEvents.push(ev);
          fired.push(ev);
        } else {
          staffStatus[leg.role] = "DONE FOR DAY";
        }
      }
      if (bossClosed) {
        stoppedForDay = true;
        for (const role of ROSTER) {
          if (staffStatus[role] !== "FIRED") staffStatus[role] = "DONE FOR DAY";
        }
      }
      openLegs = [];
      direction = null;
      bestPrice = null;
      pivotPrice = price;
      return { status: buildStatus(), fired };
    }

    while (openLegs.length < ROSTER.length) {
      const last = openLegs[openLegs.length - 1];
      if (!last) break;
      const favorPct =
        direction === "LONG"
          ? ((price - last.trigger_price) / last.trigger_price) * 100
          : ((last.trigger_price - price) / last.trigger_price) * 100;
      if (favorPct < stepPct) break;
      const unreal = totalUnrealized(price);
      if (unreal <= 0) break;
      openLeg(price, direction, unreal, ts);
    }
    return { status: buildStatus(), fired };
  };

  const reset = (resetEquity = false) => {
    stoppedForDay = false;
    openLegs = [];
    direction = null;
    bestPrice = null;
    pivotPrice = 50.0;
    lastPrice = 50.0;
    for (const role of ROSTER) staffStatus[role] = "IDLE";
    if (resetEquity) {
      equity = startEquity;
      totalFees = 0;
      totalSlip = 0;
      totalRealized = 0;
      closedCount = 0;
      firedEvents = [];
      for (const role of ROSTER) staffLastPnl[role] = null;
    }
    return buildStatus();
  };

  return { processTick, reset, status: buildStatus };
}
