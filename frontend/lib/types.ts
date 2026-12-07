export type Side = "LONG" | "SHORT";

/** Dashboard section: "scalping" = 1-5 minute, "intraday" = 15-30 minute, "swing" = 1 hour and above. */
export type Group = "scalping" | "intraday" | "swing";

export type Signal = {
  at: number;
  source: "mt5_engine" | "tradingview";
  instance: string | null;
  symbol: string | null;
  broker_symbol: string | null;
  timeframe: string | null;
  event: string | null;
  side: Side | null;
  price: number | null;
  status: string;
  reason: string | null;
  group?: Group;
  /** Entry signals that opened a trade: that trade's result (MT5 deal profit if closed, floating if open). */
  trade_state?: "open" | "closed";
  profit?: number | null;
};

export type OpenPosition = {
  instance: string;
  trade_id: string;
  symbol: string;
  tv_symbol: string;
  side: Side;
  volume: number;
  entry_price: number;
  sl: number;
  tp: number;
  profit: number | null;
  opened_at: number | null;
  ticket: number | null;
  risk_budget: number;
  group?: Group;
};

export type ClosedPosition = {
  instance: string;
  trade_id: string;
  symbol: string;
  side: Side;
  volume: number;
  entry_price: number;
  exit_price: number | null;
  sl: number;
  tp: number;
  opened_at: number | null;
  closed_at: number | null;
  profit: number | null;
  risk_budget: number;
  group?: Group;
};

export type Summary = {
  trades: number;
  wins: number;
  losses: number;
  win_rate: number | null;
  gross_profit: number;
  gross_loss: number;
  net: number;
};

export type Overview = {
  now: number;
  health: {
    api: boolean;
    worker: boolean;
    mt5: boolean;
    ready: boolean;
    reason: string | null;
    trading_mode: string;
    engine_mode: string;
  };
  entries: {
    bot_running: boolean;
    paused: boolean;
    safety_hold: { reason: string; at: number } | null;
    trading_enabled: boolean;
    uncertain_operations: number;
  };
  account: {
    login: string;
    server: string;
    currency: string;
    balance: number | null;
    equity: number | null;
    margin_free: number | null;
    floating: number | null;
    snapshot_at: number | null;
    capital?: number | null;
    capital_start?: number | null;
  };
  daily: {
    starting_equity: number | null;
    today_pl: number | null;
    loss_limit_percent: number;
    loss_used_percent: number;
    entries: number;
    max_entries: number;
    paused_by_loss: boolean;
  };
  limits: { max_open_positions: number; max_risk_percent: number; max_total_risk_percent: number; strict_risk: boolean; portfolio_risk: boolean };
  positions: OpenPosition[];
  signals: Signal[];
  summary: Summary;
};

export type Backtest = {
  period: string;
  trades: number;
  wins: number;
  losses: number;
  win_rate: number;
  net: number;
  gross_profit: number | null;
  gross_loss: number | null;
  max_drawdown: number | null;
  note: string;
};

export type StrategyMode = "off" | "watch" | "trade";

export type Strategy = {
  instance: string;
  tv_symbol: string;
  broker_symbol: string | null;
  symbol_enabled: boolean;
  timeframe: string;
  group?: Group;
  settings: {
    description?: string;
    sensitivity: number;
    atr_length: number;
    stop_mode: string;
    stop_atr: number;
    target_mode: string;
    reward_ratio: number;
    opposite_mode: string;
    direction: string;
    htf_filter: string;
    risk_percent: number;
  };
  mode: StrategyMode;
  live: Summary & { signals: number };
  backtest: Backtest | null;
};

export type AuditRow = { id: number; at: number; action: string; details: Record<string, unknown> };

export type CloseRequest = {
  id: number;
  instance: string;
  trade_id: string;
  note: string;
  requested_by: string;
  requested_at: number;
  status: string;
  finished_at: number | null;
  error: string | null;
};

export type RiskConfig = {
  risk: Record<string, number>;
  symbols: {
    tv_symbol: string;
    broker_symbol: string;
    enabled: boolean;
    max_spread_points: number;
    max_lot: number;
  }[];
  trading_mode: string;
  engine_mode: string;
};

export type Impact = "High" | "Medium" | "Low";

export type NewsEvent = {
  title: string;
  country: string;
  impact: Impact | string;
  /** Release time, epoch seconds. */
  time: number;
  forecast: string;
  previous: string;
};

export type Headline = {
  title: string;
  source: string;
  link: string;
  published: number | null;
  tags: ("gold" | "silver")[];
};

export type NewsSettings = {
  enabled: boolean;
  impacts: Impact[];
  block_before_min: number;
  block_after_min: number;
  protect_mode: "off" | "profit" | "all";
  protect_min: number;
};

export type NewsAction = {
  id: number;
  at: number;
  action: "news_entry_blocked" | "news_protect_close" | "news_protect_kept" | "news_settings_changed";
  details: Record<string, unknown>;
};

export type NewsData = {
  settings: NewsSettings;
  currencies: string[];
  symbols_by_currency: Record<string, string[]>;
  calendar: { fetched_at: number | null; error: string | null; events: NewsEvent[] };
  headlines: { fetched_at: number | null; error: string | null; items: Headline[] };
  actions: NewsAction[];
  now: number;
};
