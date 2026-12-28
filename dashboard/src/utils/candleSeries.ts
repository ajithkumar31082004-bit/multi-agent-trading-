import type { MarketTick } from "../types/trading";

export interface CandlePoint {
  id: number;
  timeLabel: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  ema: number;
  polarity: number; // -1.0 to +1.0 for Sentiment sub-strip
}

const DEFAULT_MAX_CANDLES = 34;

/** Recompute smooth exponential moving average across candle closes. */
export function recomputeEma(candles: CandlePoint[], period = 9): CandlePoint[] {
  const k = 2 / (period + 1);
  let ema = candles[0]?.close ?? 2684.4;
  return candles.map((c, idx) => {
    ema = idx === 0 ? c.close : c.close * k + ema * (1 - k);
    return { ...c, ema: Number(ema.toFixed(2)) };
  });
}

/** Deterministic-looking institutional XAU/USD M15 seed candles ending near anchorPrice. */
export function buildInitialCandles(anchorPrice = 2684.4, count = DEFAULT_MAX_CANDLES): CandlePoint[] {
  const deltas = [
    -1.2, 0.9, 1.4, -0.8, 0.6, 1.8, -1.1, 0.4, -1.5, -0.9,
    0.7, 1.6, 1.2, -0.5, 0.9, 1.7, -0.7, -1.3, 0.8, 1.5,
    0.9, -0.4, 1.2, -0.9, -0.6, 1.3, 1.1, 0.6, -0.8, 1.0,
    0.7, -0.5, 0.8, 0.6,
  ];
  const raw: CandlePoint[] = [];
  const startOffset = deltas.slice(-count).reduce((acc, d) => acc + d, 0);
  let price = anchorPrice - startOffset;
  const nowMs = Date.now();

  for (let i = 0; i < count; i += 1) {
    const delta = deltas[i % deltas.length] ?? 0.3;
    const open = Number(price.toFixed(2));
    const close = Number((price + delta).toFixed(2));
    const wickUp = 0.5 + ((i * 37) % 10) * 0.14;
    const wickDown = 0.5 + ((i * 53) % 10) * 0.13;
    const high = Number((Math.max(open, close) + wickUp).toFixed(2));
    const low = Number((Math.min(open, close) - wickDown).toFixed(2));
    const volume = Math.round(900 + ((i * 197) % 1100) + Math.abs(delta) * 420);
    const polarity = Number(
      Math.max(-0.9, Math.min(0.9, Math.sin((i - 4) * 0.32) * 0.45 + (delta > 0 ? 0.32 : -0.24))).toFixed(2)
    );
    const dt = new Date(nowMs - (count - i) * 60_000);
    const timeLabel = dt.toISOString().slice(11, 16);

    raw.push({
      id: i + 1,
      timeLabel,
      open,
      high,
      low,
      close,
      volume,
      ema: close,
      polarity,
    });
    price = close;
  }
  return recomputeEma(raw);
}

/**
 * Fold an incoming live MarketTick into the rolling candle buffer.
 * When rollNewCandle is true (or enough time passed), shifts in a fresh candle
 * so the chart & avatars visibly glide across the stage.
 */
export function applyTickToCandles(
  prev: CandlePoint[],
  tick: MarketTick,
  polarityBias: number,
  rollNewCandle: boolean,
  maxCandles = DEFAULT_MAX_CANDLES
): CandlePoint[] {
  if (prev.length === 0) {
    return buildInitialCandles((tick.bid + tick.ask) / 2, maxCandles);
  }
  const mid = Number(((tick.bid + tick.ask) / 2).toFixed(2));
  const last = prev[prev.length - 1]!;
  const timeLabel = tick.timestamp.includes("T") ? tick.timestamp.slice(11, 19) : last.timeLabel;

  let next: CandlePoint[];
  if (rollNewCandle) {
    const spreadVolBoost = tick.spread > 3.5 ? 1100 : 280;
    const wickJitter = Math.max(0.25, tick.spread * 0.14);
    const newCandle: CandlePoint = {
      id: last.id + 1,
      timeLabel: timeLabel.slice(0, 5),
      open: last.close,
      high: Number((Math.max(last.close, mid) + wickJitter).toFixed(2)),
      low: Number((Math.min(last.close, mid) - wickJitter).toFixed(2)),
      close: mid,
      volume: Math.round(750 + Math.abs(mid - last.close) * 650 + spreadVolBoost),
      ema: mid,
      polarity: Number(Math.max(-1, Math.min(1, last.polarity * 0.55 + polarityBias * 0.45)).toFixed(2)),
    };
    next = [...prev, newCandle].slice(-maxCandles);
  } else {
    const updatedLast: CandlePoint = {
      ...last,
      high: Number(Math.max(last.high, mid).toFixed(2)),
      low: Number(Math.min(last.low, mid).toFixed(2)),
      close: mid,
      volume: last.volume + 60,
      polarity: Number(Math.max(-1, Math.min(1, last.polarity * 0.7 + polarityBias * 0.3)).toFixed(2)),
    };
    next = [...prev.slice(0, -1), updatedLast];
  }
  return recomputeEma(next);
}
