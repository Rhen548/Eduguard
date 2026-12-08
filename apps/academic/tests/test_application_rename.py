import io
from pathlib import Path
import tempfile
from unittest.mock import patch
from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TransactionTestCase, SimpleTestCase, override_settings
from ..models import Student
from ..management.commands.rename_academic_app import LEGACY_LABEL, CURRENT_LABEL, rename_tables, relabel_metadata, snapshot, relabel_identifier


@override_settings(AXES_ENABLED=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ApplicationRenameTests(TransactionTestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='eduguard-rename-test-')
        assert Path(self.temp.name).resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
        self.addCleanup(self.temp.cleanup)
        self.media=override_settings(MEDIA_ROOT=self.temp.name)
        self.media.enable();self.addCleanup(self.media.disable)
        self.user=get_user_model().objects.create_user(username='rename_check_user',role='ADMIN')
        self.student=Student.objects.create(lrn='887777777001',first_name='Rename',last_name='Fixture')
        self.content_type=ContentType.objects.get_for_model(Student)
        self.permission=Permission.objects.get(content_type=self.content_type,codename='view_student')
        self.user.user_permissions.add(self.permission)
        self.pairs=[(model._meta.db_table,LEGACY_LABEL+'_'+model._meta.model_name) for model in apps.get_app_config(CURRENT_LABEL).get_models(include_auto_created=True)]
        self.original=snapshot(connection)

    def emulate_legacy(self):
        rename_tables(connection,self.pairs)
        relabel_metadata(connection,CURRENT_LABEL,LEGACY_LABEL)

    def tearDown(self):
        # Always restore the expected tables before Django flushes its test DB.
        present=set(connection.introspection.table_names())
        restore=[(legacy,current) for current,legacy in self.pairs if legacy in present and current not in present]
        if restore:rename_tables(connection,restore)
        relabel_metadata(connection,LEGACY_LABEL,CURRENT_LABEL)
        ContentType.objects.clear_cache()
        super().tearDown()

    def test_preview_preserves_every_row_and_makes_no_backup(self):
        self.emulate_legacy()
        output=io.StringIO();call_command('rename_academic_app',stdout=output)
        self.assertIn('Preview only',output.getvalue())
        self.assertEqual(snapshot(connection),self.original)
        self.assertFalse(list(Path(self.temp.name).rglob('*.sqlite3')))
        self.assertTrue(any(t.startswith(LEGACY_LABEL+'_') for t in connection.introspection.table_names()))

    def test_conversion_preserves_ids_permissions_migration_history_and_is_idempotent(self):
        self.emulate_legacy()
        call_command('rename_academic_app',apply=True,stdout=io.StringIO())
        self.assertEqual(snapshot(connection),self.original)
        self.assertEqual(Student.objects.get(pk=self.student.pk).lrn,self.student.lrn)
        self.assertEqual(ContentType.objects.get(pk=self.content_type.pk).app_label,CURRENT_LABEL)
        self.assertEqual(Permission.objects.get(pk=self.permission.pk).content_type_id,self.content_type.pk)
        self.assertIn('academic.view_student',get_user_model().objects.get(pk=self.user.pk).get_all_permissions())
        backups=list(Path(self.temp.name).rglob('*.sqlite3'));self.assertEqual(len(backups),1)
        call_command('rename_academic_app',apply=True,stdout=io.StringIO())
        self.assertEqual(list(Path(self.temp.name).rglob('*.sqlite3')),backups)
        self.assertEqual(snapshot(connection),self.original)

    def test_rename_failure_compensates_without_losing_rows(self):
        self.emulate_legacy()
        with patch('apps.academic.management.commands.rename_academic_app.rename_mysql_objects',side_effect=[RuntimeError('simulated DDL failure'),None]):
            with self.assertRaisesMessage(CommandError,'original names and rows were restored'):
                call_command('rename_academic_app',apply=True,stdout=io.StringIO())
        self.assertEqual(snapshot(connection),self.original)
        self.assertTrue(any(t.startswith(LEGACY_LABEL+'_') for t in connection.introspection.table_names()))

    def test_older_backup_can_be_converted_before_new_model_migrations(self):
        from django.db.migrations.executor import MigrationExecutor
        MigrationExecutor(connection).migrate([('academic','0016_period_calendar')])
        present=set(connection.introspection.table_names())
        prior_pairs=self.pairs
        self.pairs=[pair for pair in self.pairs if pair[0] in present]
        try:
            original=snapshot(connection)
            self.emulate_legacy()
            call_command('rename_academic_app',apply=True,stdout=io.StringIO())
            self.assertEqual(snapshot(connection),original)
            executor=MigrationExecutor(connection)
            pending=[migration.name for migration,backwards in executor.migration_plan([('academic','0017_early_warning_preparation')])]
            self.assertEqual(pending,['0017_early_warning_preparation'])
        finally:
            present=set(connection.introspection.table_names())
            restore=[(legacy,current) for current,legacy in self.pairs if legacy in present and current not in present]
            if restore:rename_tables(connection,restore)
            relabel_metadata(connection,LEGACY_LABEL,CURRENT_LABEL)
            executor=MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes('academic'))
            self.pairs=prior_pairs

    def test_mixed_state_is_refused_before_backup_or_changes(self):
        # A single renamed table is an incomplete conversion and must not be guessed.
        rename_tables(connection,[self.pairs[0]])
        before=snapshot(connection)
        with self.assertRaisesMessage(CommandError,'Mixed legacy/current'):
            call_command('rename_academic_app',apply=True,stdout=io.StringIO())
        self.assertEqual(snapshot(connection),before)
        self.assertFalse(list(Path(self.temp.name).rglob('*.sqlite3')))


class IdentifierRenameTests(SimpleTestCase):
    def test_django_truncated_foreign_key_suffixes_and_prefixes_are_relabelled(self):
        self.assertEqual(relabel_identifier('prototype_child_id_hash_fk_prototype','prototype','academic'),'academic_child_id_hash_fk_academic')
        self.assertEqual(relabel_identifier('academic_child_id_hash_fk_prototype','prototype','academic'),'academic_child_id_hash_fk_academic')
        self.assertEqual(relabel_identifier('unrelatedprototype_index','prototype','academic'),'unrelatedprototype_index')
