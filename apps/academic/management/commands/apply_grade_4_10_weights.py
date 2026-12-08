"""Explicit versioned policy update; no migrations or raw-score changes."""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.contrib.auth import get_user_model
from types import SimpleNamespace
from apps.academic.models import Gradebook, GradePolicy
from apps.academic.grade_services import scoped_policy, save_results, GRADE_4_10_KEY
from apps.academic.school_admin_views import _log


class Command(BaseCommand):
    help = 'Apply confirmed 20/50/30 to active-year non-finalized Grades 4-10; dry-run unless --apply.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')

    @transaction.atomic
    def handle(self, *args, **options):
        books = Gradebook.objects.filter(is_finalized=False, section__school_year__is_active=True,
            section__grade_level__level_order__gte=4, section__grade_level__level_order__lte=10).exclude(
            section__grade_level__department='KINDER').select_related('policy','section__grade_level')
        if options['apply']:
            books = books.select_for_update()
        books = [b for b in books if not b.policy_id or b.policy.weights.get(GRADE_4_10_KEY) != [20,50,30]]
        self.stdout.write(f'Eligible editable class records to update: {len(books)}')
        if not options['apply']:
            self.stdout.write('Dry run. Finalized/inactive-year records and raw scores will be retained.')
            return
        User = get_user_model()
        actor = User.objects.filter(is_active=True,role='ADMIN').first() or User.objects.filter(is_active=True,is_superuser=True).first()
        if actor is None:
            raise CommandError('An existing active Principal/superuser is required for audit attribution.')
        request = SimpleNamespace(user=actor)
        default = GradePolicy.objects.select_for_update().filter(is_default=True).first()
        version = scoped_policy(default, actor)
        if default is None or version.pk != default.pk:
            GradePolicy.objects.filter(is_default=True).update(is_default=False)
            version.is_default=True;version.save(update_fields=['is_default'])
            _log(request,version,created=True,message='Activated confirmed Grades 4-10 policy WW20/PT50/Examination30; prior policy weights retained.')
        for book in books:
            old = book.policy_id
            book.policy = scoped_policy(book.policy, actor)
            book.version += 1
            book.save(update_fields=['policy','version'])
            save_results(book)
            _log(request,book,message=f'Applied confirmed Grades 4-10 20/50/30. Previous policy {old}; new policy {book.policy_id}. Raw scores and transmutation retained.')
        self.stdout.write(self.style.SUCCESS(f'Updated {len(books)} class records. No raw scores, finalized grades or transmutation tables changed.'))
