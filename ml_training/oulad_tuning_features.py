"""Version 2 research features; preserves the version 1 feature builder."""
import pandas as pd
from oulad_features import KEY, PRIMARY_FEATURES, build_features

EXTENDED_PRIMARY = PRIMARY_FEATURES + [
    'early_on_time_completion_rate', 'early_mean_submission_delay',
    'early_submission_day_span',
]
EXTENDED_SCORE = EXTENDED_PRIMARY + ['early_mean_score']


def build_extended_features(info, registration, assessments, submissions, cutoff=56):
    table, audit = build_features(info, registration, assessments, submissions, cutoff)
    due = assessments.loc[assessments.assessment_type.isin(['TMA', 'CMA'])
                          & assessments.date.notna() & assessments.date.le(cutoff),
                          ['id_assessment', 'code_module', 'code_presentation', 'date']]
    observed = submissions.merge(due, on='id_assessment', how='inner', validate='many_to_one')
    observed = observed.loc[observed.is_banked.eq(0) & observed.date_submitted.notna()
                            & observed.date_submitted.le(cutoff)].copy()
    observed['delay'] = observed.date_submitted - observed.date
    observed['on_time'] = observed.date_submitted.le(observed.date).astype(int)
    aggregate = observed.groupby(KEY).agg(
        early_on_time_count=('on_time', 'sum'),
        early_mean_submission_delay=('delay', 'mean'),
        first_day=('date_submitted', 'min'), last_day=('date_submitted', 'max'),
        observed_count=('id_assessment', 'nunique'))
    aggregate['early_submission_day_span'] = (aggregate.last_day - aggregate.first_day).where(
        aggregate.observed_count.ge(2))
    table = table.join(aggregate[['early_on_time_count', 'early_mean_submission_delay',
                                   'early_submission_day_span']], on=KEY)
    table['early_on_time_completion_rate'] = table.early_on_time_count.fillna(0) / table.early_assessments_due
    if not table.early_on_time_completion_rate.between(0, 1).all():
        raise ValueError('Invalid on-time completion rate')
    if table.early_submission_day_span.dropna().lt(0).any():
        raise ValueError('Negative submission span')
    return table, audit
