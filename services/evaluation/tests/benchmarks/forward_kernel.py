"""CPU-only synthetic kernel benchmark; excludes SQL, API, persistence and network."""
from datetime import date,timedelta
import argparse,json,resource,time
from evaluation.domain.forward import events,aggregate


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--symbols',type=int,required=True); args=parser.parse_args()
    dates=[date(2025,1,2)+timedelta(days=i) for i in range(125) if (date(2025,1,2)+timedelta(days=i)).weekday()<5]
    decision=dates[:60]; horizons=[1,5,10,20]
    bars={d:dict(open=10,high=12,low=9,close=11,volume=100,price_basis='raw_verified') for d in dates}
    coverage=dict(price_basis='raw_verified',calendar_status='verified',action_coverage='verified',action_coverage_start=dates[0],action_coverage_end=dates[-1])
    signals={d:True for d in decision}; count=0; start=time.perf_counter()
    for i in range(args.symbols):
        rows,_=events(i,dates,signals,bars,coverage,[],horizons,decision[0],decision[-1],dates[-1]); aggregate(rows,horizons,i); count+=len(rows)
    seconds=time.perf_counter()-start
    print(json.dumps(dict(symbols=args.symbols,decision_sessions=60,horizons=horizons,events=count,seconds=round(seconds,3),events_per_second=round(count/seconds),peak_rss_mib=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,2))))
if __name__=='__main__': main()
