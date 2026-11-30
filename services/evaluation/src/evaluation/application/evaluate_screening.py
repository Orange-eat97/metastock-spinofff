from ..domain.metrics import screening
from .common import compact,warning_codes


def evaluate(job,reader,repo,heartbeat):
    cfg=job['admitted_config']; rows,conditions=reader.screening_rows(cfg)
    metrics=screening(cfg['compatibility']['universe'],rows,conditions)
    heartbeat(); repo.stage(job['run_id'],metrics)
    summary={'pack':'A','metrics':compact(metrics,{'requested_count','passed_count','rejected_count','unavailable_count','available_count','coverage','match_rate','universe_match_rate','condition_diagnostics'}),'diagnostics_available':bool(conditions)}
    return summary,warning_codes(cfg,'FIXED_UNIVERSE_RESEARCH'),len(metrics),0
