import os
import sys
from io import StringIO

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import connections
from django.db.migrations.executor import MigrationExecutor

# ANSI colour codes
ORANGE = '\033[38;5;208m'
GREEN = '\033[38;5;42m'
RED = '\033[38;5;203m'
DIM = '\033[38;5;240m'
WHITE = '\033[97m'
BOLD = '\033[1m'
RESET = '\033[0m'


class Command(BaseCommand):
    help = 'Start DataBrew with smart setup detection and health checks'

    def add_arguments(self, parser):
        parser.add_argument('--port', default = 8000, type = int)
        parser.add_argument('--host', default = '127.0.0.1')
        parser.add_argument('--quick', action = 'store_true',
                            help = 'Skip health checks, just start the server')

    def handle(self, *args, **options):
        #Ensure UTF-8 output on Windows
        if sys.platform == 'win32':
            sys.stdout.reconfigure(encoding = 'utf-8', errors = 'replace')
            sys.stderr.reconfigure(encoding = 'utf-8', errors = 'replace')

        port = options['port']
        host = options['host']
        skip = options['quick']

        self.print_header()

        if skip:
            self.print_footer(host, port)
            call_command('runserver', f'{host}:{port}', verbosity = 0)
            return

        #Detect environment state
        db_ok = self._check_db_connection()

        if not db_ok:
            self.section('Database')
            self.branch(self.fail('PostgreSQL connection failed'))
            self.branch(self.dim('Check config.json database settings'), last = True)
            self._suggest_db_fix()
            self.print_footer(host, port)
            self.stdout.write(f'    {DIM}Starting anyway (some features may not work)...{RESET}\n')
            try:
                call_command('runserver', f'{host}:{port}', verbosity = 0)
            except Exception:
                pass
            return

        first_run = self._is_first_run()

        if first_run:
            self._handle_first_run(host, port)
        else:
            self._handle_normal_run(host, port)

    # ─── First Run ───────────────────────────────────────

    def _handle_first_run(self, host, port):
        self.section('First Run Detected')
        self.branch(self.info('Setting up DataBrew for the first time...'))
        self.stdout.write('')

        #1. Run migrations
        self.section('Database Setup')
        try:
            self.branch(self.info('Running makemigrations...'))
            out = StringIO()
            call_command('makemigrations', stdout = out, verbosity = 0)
            self.branch(self.info('Applying migrations...'))
            out = StringIO()
            call_command('migrate', stdout = out, verbosity = 0)
            self.branch(self.ok('All migrations applied'), last = True)
        except Exception as e:
            self.branch(self.fail('Migration failed', str(e).split('\n')[0]), last = True)

        #2. Prompt to create superuser
        self.section('Admin User')
        try:
            from django.contrib.auth import get_user_model
            User = get_user_model()
            if User.objects.filter(is_superuser = True).count() == 0:
                self.branch(self.info('No superuser found -> creating one now'))
                self.stdout.write('')
                try:
                    call_command('createsuperuser')
                except (KeyboardInterrupt, EOFError):
                    self.stdout.write(f'\n    {DIM}Skipped -> you can create one later with:{RESET}')
                    self.stdout.write(f'    {WHITE}python manage.py createsuperuser{RESET}\n')
            else:
                self.branch(self.ok('Superuser already exists'), last = True)
        except Exception as e:
            self.branch(self.fail('Could not check users', str(e).split('\n')[0]), last = True)

        #3. Collect static
        self.section('Static Files')
        try:
            out = StringIO()
            call_command('collectstatic', '--noinput', stdout = out, verbosity = 0)
            self.branch(self.ok('Static files collected'), last = True)
        except Exception:
            self.branch(self.dim('collectstatic skipped (development mode)'), last = True)

        #4. Full health check
        self._run_health_checks()

        #5. Start
        self.print_footer(host, port)
        call_command('runserver', f'{host}:{port}', verbosity = 0)

    # ─── Normal Run ──────────────────────────────────────

    def _handle_normal_run(self, host, port):
        #1. Check for unapplied migrations
        self.section('Database')
        connection = connections['default']
        db_settings = connection.settings_dict
        db_host = db_settings.get('HOST', 'localhost') or 'localhost'
        db_port = db_settings.get('PORT', '5432') or '5432'
        db_name = db_settings.get('NAME', '?')
        self.branch(self.ok(f'PostgreSQL {db_host}:{db_port} → {db_name}'))

        try:
            executor = MigrationExecutor(connection)
            plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
            if plan:
                count = len(plan)
                self.branch(self.info(f'{count} unapplied migration{"s" if count != 1 else ""} -> applying...'))
                out = StringIO()
                call_command('migrate', stdout = out, verbosity = 0)
                self.branch(self.ok('Migrations applied'), last = True)
            else:
                self.branch(self.ok('Migrations up to date'), last = True)
        except Exception as e:
            self.branch(self.fail('Migration check failed', str(e).split('\n')[0]), last = True)

        #2. Health checks
        self._run_health_checks()

        #3. Start
        self.print_footer(host, port)
        call_command('runserver', f'{host}:{port}', verbosity = 0)

    # ─── Health Check Tree ───────────────────────────────

    def _run_health_checks(self):
        self.check_apps()
        self.check_auth()
        self.check_static()
        self.check_templates()
        self.check_email()
        self.check_security()

    # ─── Detection Helpers ───────────────────────────────

    def _check_db_connection(self):
        try:
            connection = connections['default']
            connection.ensure_connection()
            return True
        except Exception:
            return False

    def _is_first_run(self):
        #First run if no migrations have been applied yet, or no users exist.
        connection = connections['default']
        try:
            executor = MigrationExecutor(connection)
            applied = executor.loader.applied_migrations
            if len(applied) == 0:
                return True
        except Exception:
            return True

        try:
            from django.contrib.auth import get_user_model
            User = get_user_model()
            if User.objects.count() == 0:
                return True
        except Exception:
            pass

        return False

    def _suggest_db_fix(self):
        self.stdout.write(f'\n    {DIM}Possible fixes:{RESET}')
        self.stdout.write(f'    {DIM}  1. Check PostgreSQL is running{RESET}')
        self.stdout.write(f'    {DIM}  2. Verify config.json database settings{RESET}')
        self.stdout.write(f'    {DIM}  3. Check host/port/user/password{RESET}')
        self.stdout.write('')

    # ─── Helpers ─────────────────────────────────────────

    def ok(self, text):
        return f'{WHITE}{text} {GREEN}✓{RESET}'

    def fail(self, text, reason = ''):
        msg = f'{WHITE}{text} {RED}✗{RESET}'
        if reason:
            msg += f' {DIM}{reason}{RESET}'
        return msg

    def dim(self, text):
        return f'{DIM}{text}{RESET}'

    def info(self, text):
        return f'{WHITE}{text}{RESET}'

    def branch(self, text, last = False):
        connector = '└──' if last else '├──'
        self.stdout.write(f'    {DIM}{connector}{RESET} {text}')

    def section(self, title):
        self.stdout.write(f'\n    {WHITE}{BOLD}{title}{RESET}')

    # ─── Header / Footer ────────────────────────────────

    def print_header(self):
        self.stdout.write('')
        self.stdout.write(f'    {ORANGE}{BOLD}☕ DataBrew{RESET}')
        self.stdout.write(f'    {DIM}Turn Raw Data Into Revenue Intelligence{RESET}')
        self.stdout.write(f'    {DIM}──────────────────────────────────────────{RESET}')

    def print_footer(self, host, port):
        self.stdout.write(f'\n    {DIM}──────────────────────────────────────────{RESET}')
        self.stdout.write(f'    {ORANGE}{BOLD}☕{RESET} {WHITE}Brewing on {ORANGE}http://{host}:{port}/{RESET}')
        self.stdout.write(f'    {DIM}Press Ctrl+C to stop{RESET}')
        self.stdout.write('')

    # ─── Apps ────────────────────────────────────────────

    def check_apps(self):
        self.section('Apps')

        apps_to_check = [
            'accounts', 'ingestion', 'mapping', 'delivery',
            'notifications', 'analytics', 'dashboards',
            'operations', 'pipeline', 'sharing', 'core', 'api',
        ]
        installed = [app.split('.')[-1] for app in settings.INSTALLED_APPS]

        for i, app in enumerate(apps_to_check):
            last = (i == len(apps_to_check) - 1)
            if app in installed:
                self.branch(self.ok(app), last = last)
            else:
                self.branch(self.dim(f'{app} ->'), last = last)

    # ─── Authentication ──────────────────────────────────

    def check_auth(self):
        self.section('Authentication')

        try:
            from django.contrib.auth import get_user_model
            User = get_user_model()

            total = User.objects.count()
            label = 'user' if total == 1 else 'users'
            self.branch(self.ok(f'{total} {label}'))

            superadmins = User.objects.filter(is_superuser = True).count()
            label = 'superadmin' if superadmins == 1 else 'superadmins'
            if superadmins > 0:
                self.branch(self.ok(f'{superadmins} {label}'))
            else:
                self.branch(self.fail('0 superadmins', 'run: python manage.py createsuperuser'))

            if User.USERNAME_FIELD == 'email':
                self.branch(self.ok('Email-based login'), last = True)
            else:
                self.branch(self.info(f'Login field: {User.USERNAME_FIELD}'), last = True)
        except Exception as e:
            reason = str(e).split('\n')[0].strip()
            self.branch(self.fail('Auth check failed', reason), last = True)

    # ─── Static Files ────────────────────────────────────

    def check_static(self):
        self.section('Static Files')

        files = [
            ('css/tokens.css', 'tokens.css'),
            ('css/components.css', 'components.css'),
            ('css/portal.css', 'portal.css'),
            ('css/dashboard.css', 'dashboard.css'),
            ('js/theme.js', 'theme.js'),
            ('js/dashboard.js', 'dashboard.js'),
        ]

        static_dir = settings.STATICFILES_DIRS[0] if settings.STATICFILES_DIRS else None

        for i, (path, name) in enumerate(files):
            last = (i == len(files) - 1)
            if static_dir and os.path.exists(os.path.join(str(static_dir), path)):
                self.branch(self.ok(name), last = last)
            else:
                self.branch(self.fail(name, 'not found'), last = last)

    # ─── Templates ───────────────────────────────────────

    def check_templates(self):
        self.section('Templates')

        template_dir = settings.TEMPLATES[0]['DIRS'][0] if settings.TEMPLATES[0]['DIRS'] else None

        checks = [
            ('home.html', 'Homepage'),
            ('base.html', 'Base Layout'),
            ('base_client.html', 'Client Portal Base'),
            ('accounts/login.html', 'Login'),
            ('dashboards/client_dashboard.html', 'Dashboard'),
        ]

        for i, (path, name) in enumerate(checks):
            last = (i == len(checks) - 1)
            if template_dir and os.path.exists(os.path.join(str(template_dir), path)):
                self.branch(self.ok(name), last = last)
            else:
                self.branch(self.fail(name, 'not found'), last = last)

    # ─── Email ───────────────────────────────────────────

    def check_email(self):
        self.section('Email')

        backend = settings.EMAIL_BACKEND
        if 'console' in backend:
            self.branch(self.info('Console mode (prints to terminal)'))
        elif 'smtp' in backend.lower():
            self.branch(self.info(f'SMTP → {settings.EMAIL_HOST}:{settings.EMAIL_PORT}'))
        else:
            short = backend.rsplit('.', 1)[-1]
            self.branch(self.info(short))

        notify = getattr(settings, 'CONTACT_NOTIFY_EMAILS', [])
        if notify:
            self.branch(self.info(f'Notify: {", ".join(notify)}'), last = True)
        else:
            self.branch(self.dim('No notify emails configured'), last = True)

    # ─── Security ────────────────────────────────────────

    def check_security(self):
        self.section('Security')

        axes_installed = 'axes' in settings.INSTALLED_APPS
        if axes_installed:
            self.branch(self.ok('django-axes'))
        else:
            self.branch(self.fail('django-axes', 'not installed'))

        limit = getattr(settings, 'AXES_FAILURE_LIMIT', None)
        if limit is not None:
            self.branch(self.info(f'Lock after {limit} failures'))
        else:
            self.branch(self.dim('No failure limit set'))

        cooloff = getattr(settings, 'AXES_COOLOFF_TIME', None)
        if cooloff is not None:
            label = 'hour' if cooloff == 1 else 'hours'
            self.branch(self.info(f'Cooloff: {cooloff} {label}'), last = True)
        else:
            self.branch(self.dim('No cooloff set'), last = True)
