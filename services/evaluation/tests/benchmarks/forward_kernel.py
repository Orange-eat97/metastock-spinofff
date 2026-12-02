"""CPU-only synthetic kernel benchmark; excludes SQL, API, persistence and network."""
from datetime import date,timedelta
import argparse,json,os,time
from evaluation.domain.forward import events,aggregate


def peak_rss_mib():
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        class Counters(ctypes.Structure):
            _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD),
                        ('PeakWorkingSetSize', ctypes.c_size_t), ('WorkingSetSize', ctypes.c_size_t),
                        ('QuotaPeakPagedPoolUsage', ctypes.c_size_t), ('QuotaPagedPoolUsage', ctypes.c_size_t),
                        ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t), ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                        ('PagefileUsage', ctypes.c_size_t), ('PeakPagefileUsage', ctypes.c_size_t)]
        counters=Counters(); counters.cb=ctypes.sizeof(counters)
        kernel32=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel32.GetCurrentProcess.restype=wintypes.HANDLE
        probe=kernel32.K32GetProcessMemoryInfo
        probe.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD]
        probe.restype=wintypes.BOOL
        if not probe(kernel32.GetCurrentProcess(),ctypes.byref(counters),counters.cb):
            raise OSError('GetProcessMemoryInfo failed')
        return counters.PeakWorkingSetSize/(1024*1024)
    import resource
    value=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return value/(1024*1024 if os.uname().sysname=='Darwin' else 1024)


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--symbols',type=int,required=True); parser.add_argument('--years',type=int,choices=(1,3),default=1); parser.add_argument('--mode',choices=('strict','price_series'),default='strict'); args=parser.parse_args()
    needed=252*args.years+20; dates=[]; cursor=date(2025,1,2)
    while len(dates)<needed:
        if cursor.weekday()<5: dates.append(cursor)
        cursor+=timedelta(days=1)
    decision=dates[:252*args.years]; horizons=[1,5,10,20]
    basis='raw_verified' if args.mode=='strict' else 'vendor_reported_unverified'
    bars={d:dict(open=10,high=12,low=9,close=11,volume=100,price_basis=basis,source='fixture') for d in dates}
    coverage=dict(price_basis=basis,source='fixture',calendar_status='verified',action_coverage='verified' if args.mode=='strict' else 'unknown',action_coverage_start=dates[0],action_coverage_end=dates[-1])
    signals={d:True for d in decision}; count=0; start=time.perf_counter()
    for i in range(args.symbols):
        rows,_=events(i,dates,signals,bars,coverage,[],horizons,decision[0],decision[-1],dates[-1],mode=args.mode); aggregate(rows,horizons,i); count+=len(rows)
    seconds=time.perf_counter()-start
    print(json.dumps(dict(service='S4',mode=args.mode,symbols=args.symbols,years=args.years,decision_sessions=len(decision),horizons=horizons,events=count,seconds=round(seconds,3),events_per_second=round(count/seconds),peak_rss_mib=round(peak_rss_mib(),2))))
if __name__=='__main__': main()
