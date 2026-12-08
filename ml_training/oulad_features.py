"""Pure, auditable assessment-cutoff features; no Django or database imports."""
import pandas as pd

KEY = ['code_module', 'code_presentation', 'id_student']
PRIMARY_FEATURES = ['early_assessments_due', 'early_submissions_completed',
                    'early_completion_rate', 'days_since_last_submission']
SCORE_FEATURES = PRIMARY_FEATURES + ['early_mean_score']


def build_features(info, registration, assessments, submissions, cutoff=56):
    """Build one row per eligible registration using only due/observed early work.

    `final_result` is retained as a target/audit field only. Future withdrawal
    dates establish eligibility at cutoff; their values never become features.
    Primary features do not consult `score`, including its missingness.
    """
    for name, frame in [('studentInfo', info), ('studentRegistration', registration)]:
        if frame.duplicated(KEY).any():
            raise ValueError(f'{name}: duplicate registration keys')
    if assessments.id_assessment.duplicated().any():
        raise ValueError('Duplicate assessment definitions')
    if submissions.duplicated(['id_assessment', 'id_student']).any():
        raise ValueError('Duplicate student-assessment records')
    if not set(info.final_result.unique()).issubset({'Pass', 'Distinction', 'Fail', 'Withdrawn'}):
        raise ValueError('Unknown final outcome')
    if not submissions.is_banked.isin([0, 1]).all():
        raise ValueError('Unexpected banked-credit flag')
    table = info[KEY + ['final_result']].merge(
        registration[KEY + ['date_registration', 'date_unregistration']],
        on=KEY, how='inner', validate='one_to_one')
    total = len(table)
    active = (table.date_registration.notna() & table.date_registration.le(cutoff)
              & (table.date_unregistration.isna() | table.date_unregistration.gt(cutoff)))
    table = table.loc[active].copy()
    active_count = len(table)
    due = assessments.loc[assessments.assessment_type.isin(['TMA', 'CMA'])
                          & assessments.date.notna() & assessments.date.le(cutoff)].copy()
    totals = due.groupby(['code_module', 'code_presentation']).id_assessment.nunique()
    table = table.join(totals.rename('scheduled_due'), on=['code_module', 'code_presentation'])
    table['scheduled_due'] = table.scheduled_due.fillna(0).astype(int)
    observed = submissions.merge(due[['id_assessment', 'code_module', 'code_presentation']],
                                 on='id_assessment', how='inner', validate='many_to_one')
    observed = observed.loc[observed.date_submitted.notna() & observed.date_submitted.le(cutoff)].copy()
    banked = observed.loc[observed.is_banked.eq(1)].groupby(KEY).id_assessment.nunique()
    table = table.join(banked.rename('banked_due'), on=KEY)
    table['banked_due'] = table.banked_due.fillna(0).astype(int)
    table['early_assessments_due'] = table.scheduled_due - table.banked_due
    if table.early_assessments_due.lt(0).any():
        raise ValueError('Banked credits exceed scheduled assessments')
    current = observed.loc[observed.is_banked.eq(0)].copy()
    completion = current.groupby(KEY).agg(
        early_submissions_completed=('id_assessment', 'nunique'),
        latest_submission_day=('date_submitted', 'max'))
    table = table.merge(completion, on=KEY, how='left', validate='one_to_one')
    table['early_submissions_completed'] = table.early_submissions_completed.fillna(0).astype(int)
    table = table.loc[table.early_assessments_due.gt(0)].copy()
    table['early_completion_rate'] = table.early_submissions_completed / table.early_assessments_due
    table['days_since_last_submission'] = cutoff - table.latest_submission_day
    if not table.early_completion_rate.between(0, 1).all():
        raise ValueError('Invalid completion ratio; inspect joins')
    if table.days_since_last_submission.dropna().lt(0).any():
        raise ValueError('Future submission leaked into cutoff features')
    # Secondary analysis only: score publication at cutoff cannot be verified.
    current['score'] = pd.to_numeric(current.score, errors='raise')
    if not current.score.dropna().between(0, 100).all():
        raise ValueError('Assessment scores outside OULAD 0-100 scale')
    means = current.groupby(KEY).score.mean().rename('early_mean_score')
    table = table.join(means, on=KEY)
    table['academic_non_success'] = table.final_result.isin(['Fail', 'Withdrawn']).astype(int)
    table = table.sort_values(KEY).reset_index(drop=True)
    audit = {
        'source_registrations': int(total), 'active_at_cutoff': int(active_count),
        'excluded_not_active_at_cutoff': int(total - active_count),
        'excluded_no_nonbanked_assessments_due': int(active_count - len(table)),
        'eligible_registrations': int(len(table)),
        'eligible_distinct_students': int(table.id_student.nunique()),
        'eligible_no_observed_submissions': int(table.early_submissions_completed.eq(0).sum()),
        'eligible_missing_mean_score': int(table.early_mean_score.isna().sum()),
        'cutoff_day': int(cutoff),
    }
    return table, audit
