"""One-time, backed-up conversion of the legacy app label to academic.

The historical label is retained only here so existing installations can be
converted without replaying migrations, changing IDs or losing permissions.
"""
import hashlib
import json
import os
from contextlib import closing
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections, transaction
from django.utils import timezone

LEGACY_LABEL = 'prototype'
CURRENT_LABEL = 'academic'


def snapshot(connection, source=LEGACY_LABEL, target=CURRENT_LABEL):
    """Compare all rows, normalizing only the approved metadata/table rename."""
    result = {}
    with connection.cursor() as cursor:
        for table in connection.introspection.table_names():
            cursor.execute('SELECT * FROM ' + connection.ops.quote_name(table))
            columns = [column[0] for column in cursor.description]
            rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
            if table in ('django_content_type', 'django_migrations'):
                key = 'app_label' if table == 'django_content_type' else 'app'
                for row in rows:
                    if row[key] == source: row[key] = target
            rows.sort(key=lambda row: json.dumps(row, sort_keys=True, default=str))
            name = target + table[len(source):] if table.startswith(source + '_') else table
            result[name] = {'count': len(rows), 'sha256': hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()}
    return result


def backup_database(connection):
    directory = (Path(settings.MEDIA_ROOT) / '.maintenance').resolve()
    if not directory.is_relative_to(Path(settings.MEDIA_ROOT).resolve()):
        raise CommandError('Backup directory must remain inside protected private storage.')
    directory.mkdir(parents=True, exist_ok=True)
    (directory / '.htaccess').write_text('Require all denied\n', encoding='utf-8')
    stamp = timezone.localtime().strftime('%Y%m%d_%H%M%S_%f')
    if connection.vendor == 'sqlite':
        destination = directory / ('before_app_rename_' + stamp + '.sqlite3')
        with closing(sqlite3.connect(destination)) as output:
            connection.connection.backup(output)
    elif connection.vendor == 'mysql':
        executable = shutil.which('mysqldump')
        if not executable:
            mysql_root = Path(settings.BASE_DIR).parent.parent / 'bin' / 'mysql'
            candidates = sorted(mysql_root.glob('mysql*/bin/mysqldump.exe'), reverse=True)
            executable = str(candidates[0]) if candidates else None
        if not executable: raise CommandError('mysqldump is required before renaming the live database tables.')
        destination = directory / ('before_app_rename_' + stamp + '.sql')
        database = connection.settings_dict
        arguments = [executable, '--single-transaction', '--routines', '--events', '--triggers', '--hex-blob', '--no-tablespaces',
                     '--set-gtid-purged=OFF', '--column-statistics=0', '--default-character-set=utf8mb4',
                     '--host=' + str(database.get('HOST') or 'localhost'), '--port=' + str(database.get('PORT') or '3306'),
                     '--user=' + str(database['USER']), '--result-file=' + str(destination), database['NAME']]
        process = subprocess.run(arguments, env={**os.environ, 'MYSQL_PWD': str(database.get('PASSWORD') or '')}, capture_output=True, text=True)
        if process.returncode: raise CommandError('Database backup failed; no tables were renamed. ' + process.stderr[:300])
    else:
        raise CommandError('This conversion supports the configured MySQL database and isolated SQLite tests only.')
    if not destination.is_file() or destination.stat().st_size == 0:
        raise CommandError('Database backup is empty; no tables were renamed.')
    return destination


def rename_tables(connection, pairs):
    quote = connection.ops.quote_name
    if connection.vendor == 'mysql':
        with connection.cursor() as cursor:
            cursor.execute('RENAME TABLE ' + ', '.join(quote(old) + ' TO ' + quote(new) for old, new in pairs))
    else:
        with transaction.atomic(using=connection.alias):
            with connection.cursor() as cursor:
                for old, new in pairs:
                    cursor.execute('ALTER TABLE ' + quote(old) + ' RENAME TO ' + quote(new))


def relabel_identifier(name, source, target):
    # Django may truncate a referenced table to a final "_fk_<app label>".
    # Rename both prefix and suffix tokens, without changing unrelated words.
    return re.sub(r'(?<![A-Za-z0-9])' + re.escape(source) + r'(?=_|$)', target, name)


def legacy_mysql_objects(connection, source, target):
    if connection.vendor != 'mysql': return False
    with connection.cursor() as cursor:
        cursor.execute('SELECT INDEX_NAME FROM information_schema.STATISTICS WHERE TABLE_SCHEMA=DATABASE()')
        names=[row[0] for row in cursor.fetchall()]
        cursor.execute('SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS WHERE CONSTRAINT_SCHEMA=DATABASE()')
        names.extend(row[0] for row in cursor.fetchall())
    return any(relabel_identifier(name,source,target)!=name for name in names)


def rename_mysql_objects(connection, source, target):
    if connection.vendor != 'mysql': return
    quote = connection.ops.quote_name
    with connection.cursor() as cursor:
        cursor.execute("SELECT DISTINCT TABLE_NAME, INDEX_NAME FROM information_schema.STATISTICS WHERE TABLE_SCHEMA=DATABASE()")
        indexes = list(cursor.fetchall())
        cursor.execute("""SELECT k.TABLE_NAME,k.CONSTRAINT_NAME,k.COLUMN_NAME,k.REFERENCED_TABLE_NAME,k.REFERENCED_COLUMN_NAME,
                          r.UPDATE_RULE,r.DELETE_RULE FROM information_schema.KEY_COLUMN_USAGE k
                          JOIN information_schema.REFERENTIAL_CONSTRAINTS r ON r.CONSTRAINT_SCHEMA=k.CONSTRAINT_SCHEMA
                          AND r.TABLE_NAME=k.TABLE_NAME AND r.CONSTRAINT_NAME=k.CONSTRAINT_NAME
                          WHERE k.CONSTRAINT_SCHEMA=DATABASE() AND k.REFERENCED_TABLE_NAME IS NOT NULL
                          ORDER BY k.TABLE_NAME,k.CONSTRAINT_NAME,k.ORDINAL_POSITION""")
        foreign_keys = {}
        for row in cursor.fetchall(): foreign_keys.setdefault((row[0],row[1]), []).append(row)
        for table, name in indexes:
            updated = relabel_identifier(name,source,target)
            if updated != name:
                if len(updated) > 64: raise CommandError('Renamed index exceeds the MySQL identifier limit.')
                cursor.execute('ALTER TABLE ' + quote(table) + ' RENAME INDEX ' + quote(name) + ' TO ' + quote(updated))
        for (table, name), rows in foreign_keys.items():
            updated = relabel_identifier(name,source,target)
            if updated == name: continue
            if len(updated) > 64: raise CommandError('Renamed constraint exceeds the MySQL identifier limit.')
            parent, update, delete = rows[0][3], rows[0][5], rows[0][6]
            allowed = {'CASCADE','SET NULL','RESTRICT','NO ACTION'}
            if update not in allowed or delete not in allowed: raise CommandError('Unexpected foreign-key rule; review manually.')
            columns = ','.join(quote(row[2]) for row in rows)
            references = ','.join(quote(row[4]) for row in rows)
            cursor.execute('ALTER TABLE ' + quote(table) + ' DROP FOREIGN KEY ' + quote(name) + ', ADD CONSTRAINT ' + quote(updated)
                           + ' FOREIGN KEY (' + columns + ') REFERENCES ' + quote(parent) + ' (' + references + ') ON UPDATE ' + update + ' ON DELETE ' + delete)


def relabel_metadata(connection, source, target):
    with transaction.atomic(using=connection.alias):
        with connection.cursor() as cursor:
            cursor.execute('UPDATE django_content_type SET app_label=%s WHERE app_label=%s', [target, source])
            cursor.execute('UPDATE django_migrations SET app=%s WHERE app=%s', [target, source])


class Command(BaseCommand):
    help = __doc__
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Back up, rename tables/metadata, and verify unchanged rows; default is read-only.')
        parser.add_argument('--database', default='default')

    def handle(self, *args, **options):
        connection = connections[options['database']]
        connection.ensure_connection()
        if connection.vendor not in ('mysql', 'sqlite'): raise CommandError('Unsupported database backend.')
        source, target = LEGACY_LABEL, CURRENT_LABEL
        tables = set(connection.introspection.table_names())
        old = sorted(table for table in tables if table.startswith(source + '_'))
        new = sorted(table for table in tables if table.startswith(target + '_'))
        with connection.cursor() as cursor:
            cursor.execute('SELECT COUNT(*) FROM django_content_type WHERE app_label=%s', [source]); old_content_types=cursor.fetchone()[0]
            cursor.execute('SELECT COUNT(*) FROM django_migrations WHERE app=%s', [source]); old_migrations=cursor.fetchone()[0]
            cursor.execute('SELECT COUNT(*) FROM django_content_type WHERE app_label=%s', [target]); new_content_types=cursor.fetchone()[0]
            cursor.execute('SELECT COUNT(*) FROM django_migrations WHERE app=%s', [target]); new_migrations=cursor.fetchone()[0]
        if not old and not old_content_types and not old_migrations:
            if legacy_mysql_objects(connection,source,target):
                self.stdout.write('Tables already use academic; legacy index/foreign-key suffixes remain.')
                if not options['apply']:
                    self.stdout.write('Preview only. Use --apply to back up and finish the identifier cleanup.');return
                backup=backup_database(connection);before=snapshot(connection)
                rename_mysql_objects(connection,source,target)
                if snapshot(connection)!=before:raise CommandError('Row verification failed; review backup '+str(backup))
                self.stdout.write(self.style.SUCCESS('Legacy index/foreign-key names cleaned. All row fingerprints match. Backup: '+str(backup)))
                return
            self.stdout.write('Already uses academic names. No database changes.'); return
        if new or new_content_types or new_migrations:
            raise CommandError('Mixed legacy/current database state found. Nothing was changed; review or restore the protected backup first.')
        try: config=apps.get_app_config(target)
        except LookupError: config=apps.get_app_config(source)
        # An old backup can predate models added after the app rename. Derive
        # its tables from the applied historical state, not today's model list.
        from django.db.migrations.loader import MigrationLoader
        loader=MigrationLoader(connection)
        with connection.cursor() as cursor:
            cursor.execute('SELECT name FROM django_migrations WHERE app=%s',[source])
            names={row[0] for row in cursor.fetchall()}
        nodes={(config.label,name) for name in names}
        if not nodes.issubset(loader.graph.nodes):raise CommandError('Unknown legacy migrations; review before converting.')
        terminals=[node for node in nodes if not any(child.key in nodes for child in loader.graph.node_map[node].children)]
        historical=loader.project_state(terminals).apps.get_app_config(config.label)
        expected={source + '_' + model._meta.model_name for model in historical.get_models(include_auto_created=True)}
        if set(old) != expected or not old_content_types or not old_migrations:
            raise CommandError('Legacy table/migration inventory does not match the application. Nothing was changed.')
        if any(not re.fullmatch(r'[A-Za-z0-9_]+', table) for table in old): raise CommandError('Unexpected table identifier.')
        pairs=[(table,target + table[len(source):]) for table in old]
        self.stdout.write(f'{len(pairs)} tables, {old_content_types} content types and {old_migrations} migration records will use academic names. IDs and rows are retained.')
        if not options['apply']:
            self.stdout.write('Preview only. Stop the development server before using --apply.'); return
        if connection.in_atomic_block: raise CommandError('Run conversion outside a surrounding transaction.')
        backup=backup_database(connection)
        self.stdout.write('Protected backup: ' + str(backup))
        before=snapshot(connection)
        renamed=False
        try:
            rename_tables(connection,pairs);renamed=True
            rename_mysql_objects(connection,source,target)
            relabel_metadata(connection,source,target)
            if snapshot(connection)!=before: raise CommandError('Row fingerprints changed unexpectedly.')
        except Exception as error:
            try:
                if renamed:
                    relabel_metadata(connection,target,source)
                    rename_tables(connection,[(new,old) for old,new in pairs])
                    rename_mysql_objects(connection,target,source)
                if snapshot(connection)!=before: raise CommandError('Recovery verification failed.')
            except Exception as recovery:
                raise CommandError(f'Conversion/recovery requires review. Protected backup: {backup}. {recovery}') from error
            raise CommandError('Conversion failed; original names and rows were restored. ' + str(error)) from error
        record={'backup':str(backup),'backup_sha256':hashlib.sha256(backup.read_bytes()).hexdigest(),'tables':before,'verified':True}
        backup.with_suffix('.verification.json').write_text(json.dumps(record,indent=2),encoding='utf-8')
        self.stdout.write(self.style.SUCCESS('Academic rename completed. All table row fingerprints match; migration timestamps, permission links and primary keys are preserved.'))
