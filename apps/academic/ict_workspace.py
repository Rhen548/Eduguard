"""Read-only presentation of ICT setup, audit history and lockout entries."""
import json
from collections import defaultdict

from axes.helpers import get_failure_limit
from axes.models import AccessAttempt
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone

from .models import ClassSection, GradeLevel, SchoolYear, Subject
from .principal_activity import activity_rows


SETUP_FIELDS = {
    'school-years': {'name': 'School year', 'start_date': 'Start date', 'end_date': 'End date', 'is_active': 'Active', 'grading_scheme': 'Calendar'},
    'grade-levels': {'name': 'Grade level', 'level_order': 'Order', 'department': 'Department'},
    'sections': {'name': 'Section', 'grade_level_id': 'Grade level', 'school_year_id': 'School year', 'adviser_id': 'Adviser'},
    'students': {'lrn': 'LRN', 'first_name': 'First name', 'middle_name': 'Middle name', 'last_name': 'Last name', 'birth_date': 'Birth date', 'status': 'Status', 'section_id': 'Section'},
    'subjects': {'code': 'Code', 'name': 'Subject', 'is_active': 'Active'},
    'teaching-assignments': {'teacher_id': 'Teacher', 'subject_id': 'Subject', 'section_id': 'Section', 'is_active': 'Active'},
    'grading-periods': {'name': 'Period', 'school_year_id': 'School year', 'grading_scheme': 'Calendar', 'order': 'Order', 'start_date': 'Start date', 'end_date': 'End date'},
}
REFERENCES = {
    'school_year_id': SchoolYear, 'grade_level_id': GradeLevel, 'section_id': ClassSection,
    'subject_id': Subject, 'teacher_id': get_user_model(), 'adviser_id': get_user_model(),
}
VALUES = {'True': 'Yes', 'False': 'No', 'ACTIVE': 'Active', 'INACTIVE': 'Inactive',
          'TRANSFERRED': 'Transferred', 'GRADUATED': 'Graduated', 'TERM': 'Three terms',
          'QUARTER': 'Four quarters', 'KINDER': 'Kindergarten', 'ELEMENTARY': 'Elementary', 'JHS': 'Junior High School'}


def _pk(value):
    try:
        number = int(str(value))
        return number if 0 < number <= 9223372036854775807 else None
    except (ValueError, TypeError):
        return None


def technical_activity_rows(entries):
    """Decode known setup entries; unknown/legacy messages retain their original text."""
    rows = activity_rows(entries)
    identifiers = defaultdict(set)
    for row in rows:
        row['changes'] = []
        try:
            payload = json.loads(row['message'])
        except (ValueError, TypeError):
            continue
        if not isinstance(payload, dict) or payload.get('action') != 'school_setup_changed':
            continue
        resource = payload.get('resource')
        if not isinstance(resource, str) or resource not in SETUP_FIELDS:
            continue
        current, previous = payload.get('current'), payload.get('previous')
        if not isinstance(current, dict) or (previous is not None and not isinstance(previous, dict)):
            continue
        row['setup_payload'] = payload
        for field in SETUP_FIELDS[resource]:
            if field in REFERENCES:
                for value in (current.get(field), (previous or {}).get(field)):
                    identifier = _pk(value)
                    if identifier is not None:
                        identifiers[field].add(identifier)

    references = {}
    for field, keys in identifiers.items():
        queryset = REFERENCES[field].objects.all()
        if field == 'section_id':
            queryset = queryset.select_related('grade_level', 'school_year')
        references[field] = queryset.in_bulk(keys)

    def display(field, value):
        if value in (None, 'None', ''):
            return 'Not recorded'
        if field in REFERENCES:
            obj = references.get(field, {}).get(_pk(value))
            if obj is not None:
                label = (obj.get_full_name().strip() or obj.username) if field in ('teacher_id', 'adviser_id') else str(obj)
                return f'{label} (ID {obj.pk})'
            return f'ID {value}'
        return VALUES.get(str(value), str(value))

    from .school_admin_views import RESOURCE_LABELS
    for row in rows:
        payload = row.pop('setup_payload', None)
        if payload is None:
            continue
        resource = payload['resource']
        previous, current = payload.get('previous'), payload['current']
        row['structured'] = True
        row['summary'] = f"{'Created' if previous is None else 'Updated'} {RESOURCE_LABELS[resource]}."
        row['detail'] = ''
        row['sources'] = []
        for field, label in SETUP_FIELDS[resource].items():
            old, new = (previous or {}).get(field), current.get(field)
            if str(old) != str(new) and not (previous is None and new in (None, 'None', '')):
                row['changes'].append({'label': label, 'before': display(field, old), 'after': display(field, new), 'created': previous is None})
    return rows


def dashboard_context(resources, entries):
    icons = {'school-years': 'calendar', 'grade-levels': 'book', 'sections': 'users',
             'students': 'users', 'subjects': 'book', 'teaching-assignments': 'clipboard', 'grading-periods': 'calendar'}
    from .school_admin_views import RESOURCE_DESCRIPTIONS
    return {
        'ict_setup_rows': [dict(key=key, title=config[2], description=RESOURCE_DESCRIPTIONS[key],
                                count=config[0].objects.count(), icon=icons[key]) for key, config in resources.items()],
        'ict_activity_rows': technical_activity_rows(entries),
    }


def annotate_lockout_entries(entries, request):
    """Display current entry state without expiring, resetting or modifying Axes rows."""
    entries = list(entries)
    now = timezone.now()
    pairs = Q(pk__in=[])
    for entry in entries:
        if entry.username and entry.ip_address:
            pairs |= Q(username__iexact=entry.username, ip_address=entry.ip_address)
    totals = defaultdict(int)
    for row in AccessAttempt.objects.filter(pairs, expiration__expires_at__gt=now).values('username', 'ip_address', 'failures_since_start'):
        totals[(row['username'].casefold(), row['ip_address'])] += row['failures_since_start']
    for entry in entries:
        expiration = getattr(entry, 'expiration', None)
        entry.console_locked = False
        if not entry.username or not entry.ip_address:
            entry.console_status = 'Incomplete entry'
        elif expiration is None:
            entry.console_status = 'Expiry not recorded'
        elif expiration.expires_at <= now:
            entry.console_status = 'Expired'
        elif totals[(entry.username.casefold(), entry.ip_address)] >= get_failure_limit(request, {'username': entry.username}):
            entry.console_status = 'Locked'
            entry.console_locked = True
        else:
            entry.console_status = 'Below lockout limit'
    return entries
