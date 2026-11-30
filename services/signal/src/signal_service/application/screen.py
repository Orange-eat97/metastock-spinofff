def screen_rows(universe, rows, as_of, output_names, sort_output=None, descending=False):
    """Rows keyed by instrument, taken only from persisted exact-session signals."""
    result = []
    counts = dict(requested=len(universe),passed=0,rejected=0,unavailable=0,available=0)
    for instrument in universe:
        row = rows.get(instrument)
        entry, outputs, reason = row if row else (None,{k:None for k in output_names},"not_applicable_session")
        status = "unavailable" if entry is None else "passed" if entry else "rejected"
        counts[status]+=1
        result.append((instrument,as_of,status,outputs,reason))
    counts["available"] = counts["passed"]+counts["rejected"]
    if sort_output is not None:
        def key(row):
            val = row[3].get(sort_output)
            return (val is None, 0 if val is None else -val if descending else val, row[0])
        result.sort(key=key)
    else:
        result.sort(key=lambda row:row[0])
    return result,counts
