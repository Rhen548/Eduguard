"""Read-only workspace presentation; grade_services remains the computation authority."""
from urllib.parse import urlencode

from .grade_services import assessment_categories, book_weights
from .kindergarten import has_rating


def prepare_rows(book, assessments, rows):
    categories = [('KD', 'Observations')] if book.profile == 'KINDER' else assessment_categories(book)
    weights = dict(zip([code for code, _ in categories], book_weights(book)))
    groups = []
    for code, label in categories:
        tasks = [item for item in assessments if item.category == code]
        groups.append({'code': code, 'label': 'Written Works' if code == 'WW' else label,
                       'weight': weights.get(code), 'tasks': tasks, 'count': len(tasks)})
    for row in rows:
        row['display_components'] = []
        for group in groups:
            code = group['code']
            cells = [cell for cell in row['cells'] if cell['assessment'].category == code]
            missing = sum(not cell['score'] or (not has_rating(cell['score'])
                          if code == 'KD' else cell['score'].raw_score is None) for cell in cells)
            component = next((value for value in row['components'] if value['code'] == code), {})
            row['display_components'].append({**component, 'code': code, 'missing': missing,
                'count': len(cells), 'complete': bool(cells) and not missing if code == 'KD' else component.get('complete', False)})
    return groups


def navigation_params(initial, tab, component, student, *, page=None, search=''):
    values = {key: initial.get(key, '') for key in ('school_year', 'grade', 'section', 'subject', 'period')}
    values.update(tab=tab, component=component, q=search)
    if student is not None:
        values['student'] = student
    if page is not None:
        values['page'] = page
    return '?' + urlencode(values)
