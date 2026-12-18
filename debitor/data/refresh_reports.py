"""Shared refresh completion labels. Missing publications are not a full success."""
SUCCESS = {'stored','unchanged','success'}


def refresh_summary(report, label):
    if report.empty:
        return f'{label}: FAILED · no sources reported a result.'
    good = report.status.isin(SUCCESS)
    overall = 'ALL SUCCESSFUL' if good.all() else 'PARTIAL SUCCESS' if good.any() else 'FAILED'
    counts = report.status.value_counts()
    detail = ', '.join(f'{count} {status}' for status,count in counts.items())
    failed = report.loc[~good]
    names = []
    for _,row in failed.iterrows():
        name = str(row.get('provider',row.get('company','source')))
        if row.get('document_type'):
            name += ' / ' + str(row.document_type)
        names.append(f'{name}: {row.status}')
    return f'{label}: {overall} · {int(good.sum())}/{len(report)} successful · {detail}.' + (' Needs attention: '+'; '.join(names) if names else '')
