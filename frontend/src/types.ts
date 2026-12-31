export type PageId =
  | 'overview'
  | 'live_market'
  | 'options_chain'
  | 'ai_research'
  | 'strategies'
  | 'replay'
  | 'backtesting'
  | 'paper_trading'
  | 'live_trading'
  | 'positions'
  | 'orders'
  | 'performance'
  | 'risk'
  | 'health'
  | 'audit';

export interface ApiError {
  detail?: string;
}
