"""Library executes actual orders. Decimal ledger reconciles, not a substitute engine."""
from datetime import timedelta
from decimal import Decimal, localcontext
from importlib.metadata import version
from .. import BACKEND_VERSION
from ..domain.events import Result,event_id,reconcile
from ..domain.execution import Fault,check_costs

class BacktestingPy:
    def run(self,bars,entry_mask,exit_mask,config,run_id,instrument_id):
        import pandas as pd
        from backtesting import Backtest, Strategy
        cfg=config
        check_costs(cfg)
        if version("backtesting")!=BACKEND_VERSION:
            raise Fault("BACKEND_VERSION_MISMATCH","Pinned backend required")
        if not bars or len(bars)!=len(entry_mask) or len(bars)!=len(exit_mask):
            raise ValueError("Unaligned input")
        if any(b.volume<=0 for b in bars):
            raise Fault("ZERO_VOLUME_UNSUPPORTED","Zero-volume instrument excluded")
        out=Result()
        first=bars[0]
        # Library starts next() at index 1. Sentinel uses first open only;
        # no orders, no indicators, and no published equity on sentinel.
        frame=pd.DataFrame([[float(first.open)]*4+[0]]+
            [[float(b.open),float(b.high),float(b.low),float(b.close),b.volume] for b in bars],
            columns=["Open","High","Low","Close","Volume"],
            index=pd.to_datetime([first.session-timedelta(days=1)]+[b.session for b in bars]))
        cash=cfg.initial_cash
        position=None
        pending=None
        realised=Decimal(0)
        unknown=0
        callbacks=[]
        closed_seen=0
        def ident(kind,seq):
            return event_id(run_id,instrument_id,kind,seq)

        class Hypothetical(Strategy):
            def init(self):
                pass
            def next(self):
                nonlocal cash,position,pending,realised,unknown,closed_seen
                i=len(self.data)-2
                b=bars[i]
                callbacks.append(i)
                if pending is not None:
                    order=pending
                    pending=None
                    if order["target_session"]!=b.session:
                        raise ValueError("Unexpected fill date")
                    if order["side"]=="buy":
                        if self.trades:
                            if len(self.trades)!=1:
                                raise ValueError("Multiple positions")
                            t=self.trades[0]
                            if t.entry_bar!=i+1 or t.size!=cfg.quantity:
                                raise ValueError("Unexpected backend entry")
                            reconcile(t.entry_price,b.open)
                            if cash<b.open*cfg.quantity:
                                raise ValueError("Unaffordable backend fill")
                            cash-=b.open*cfg.quantity
                            position=(i,b.open,ident("fill",len(out.fills)))
                        else:
                            if cash>=b.open*cfg.quantity:
                                raise ValueError("Backend rejected affordable order")
                            order.update(status="rejected",reason="insufficient_cash")
                    else:
                        if self.trades or len(self.closed_trades)!=closed_seen+1 or position is None:
                            raise ValueError("Unexpected backend exit")
                        t=self.closed_trades[-1]
                        closed_seen+=1
                        start,price,entry_id=position
                        if t.exit_bar!=i+1 or t.entry_bar!=start+1 or t.size!=cfg.quantity:
                            raise ValueError("Backend trade mismatch")
                        reconcile(t.exit_price,b.open)
                        pnl=(b.open-price)*cfg.quantity
                        reconcile(t.pl,pnl)
                        cash+=b.open*cfg.quantity
                        realised+=pnl
                        out.trades.append(dict(trade_id=ident("trade",len(out.trades)),
                            entry_fill_id=entry_id,exit_fill_id=ident("fill",len(out.fills)),
                            entry_session=bars[start].session,exit_session=b.session,net_pnl=pnl,
                            holding_sessions=i-start,exit_reason=order["reason"]))
                        position=None
                    if order["status"]!="rejected":
                        order["status"]="filled"
                        out.fills.append(dict(fill_id=ident("fill",len(out.fills)),order_id=order["order_id"],
                            fill_session=b.session,side=order["side"],quantity=cfg.quantity,price=b.open,fee=Decimal(0)))
                if self.orders or bool(self.trades)!=(position is not None):
                    raise ValueError("Unexpected open order or position")
                qty=cfg.quantity if position else 0
                equity=cash+qty*b.close
                reconcile(self.equity,equity)
                out.equity.append(dict(session_date=b.session,cash=cash,quantity=qty,
                    mark_price=b.close,market_value=qty*b.close,equity=equity))
                entry,exit_signal=entry_mask[i],exit_mask[i]
                if entry is None or (cfg.use_exit_signal and exit_signal is None):
                    unknown+=1
                reasons=[]
                side=None
                if position:
                    start,price,_=position
                    if b.close>=price*(1+cfg.target_return):
                        reasons.append("target")
                    if cfg.max_holding_sessions is not None and i-start+1>=cfg.max_holding_sessions:
                        reasons.append("holding_limit")
                    if cfg.use_exit_signal and exit_signal is True:
                        reasons.append("signal")
                    if reasons:
                        side="sell"
                elif entry is True and not (cfg.use_exit_signal and exit_signal is True):
                    side,reasons="buy",["entry_signal"]
                if side:
                    order=dict(order_id=ident("order",len(out.orders)),decision_session=b.session,
                        side=side,quantity=cfg.quantity,status="unfilled_end" if i+1==len(bars) else "pending",
                        reason=reasons[0],target_session=bars[i+1].session if i+1<len(bars) else None,triggers=reasons)
                    out.orders.append(order)
                    if i+1<len(bars):
                        pending=order
                        if side=="buy":
                            self.buy(size=cfg.quantity)
                        else:
                            self.position.close()
        with localcontext() as ctx:
            ctx.prec=60
            stats=Backtest(frame,Hypothetical,cash=float(cfg.initial_cash),commission=0,spread=0,
                margin=1,trade_on_close=False,hedging=False,exclusive_orders=False,finalize_trades=False).run()
            if callbacks!=list(range(len(bars))) or pending is not None:
                raise ValueError("Missing callback or unresolved order")
            curve=stats["_equity_curve"]["Equity"].iloc[1:]
            if len(curve)!=len(out.equity):
                raise ValueError("Equity length mismatch")
            for actual,row in zip(curve,out.equity):
                reconcile(actual,row["equity"])
            if len(stats["_trades"])!=len(out.trades):
                raise ValueError("Closed trade count mismatch")
            final=out.equity[-1]
            unrealised=(bars[-1].close-position[1])*cfg.quantity if position else Decimal(0)
            if final["equity"]!=cfg.initial_cash+realised+unrealised:
                raise ValueError("Final P&L mismatch")
            out.final=dict(status="succeeded",reason=None,initial_cash=cfg.initial_cash,
                final_equity=final["equity"],open_quantity=final["quantity"],realised_pnl=realised,
                unrealised_pnl=unrealised,trade_count=len(out.trades))
            if unknown:
                out.warnings.append(dict(code="UNKNOWN_SIGNALS",sessions=unknown))
        return out
