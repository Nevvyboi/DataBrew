#Accounts Models -> Users, Tenants (Clients) and Roles

#Key Concept -> Every model in the system that contains client data has a "tenant" foreign key. This is how data is kept seperated

import uuid

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Tenant(models.Model):
    #A tenant is a client/company using DataBrew
    #For example -> "Tashas Group" or "The Coffee Bean"

    #Every client data in the system points to a Tenant object

    #Company hierarchy -> Tenants can form a parent child relationship for multi-brand or regional structures.
    
    #Coca-Cola Company          (parent=None)
    #|-Coca-Cola Africa         (parent=Coca-Cola Company)
    #|   └── Coca-Cola Nigeria  (parent=Coca-Cola Africa)
    #|-Coca-Cola Europe         (parent=Coca-Cola Company)

    #Each tenant in the tree has its own data source(s), user(s), and dashboard(s). Parent tenants can optionally aggregate data from children for group level reporting. 
    #A standalone client (no group) simply has parent=None

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    name = models.CharField(max_length = 200)
    slug = models.SlugField(unique = True, help_text = "URL friendly identifier. Example -> 'databrew-group'")

    #Company hierarchy -> Link to parent company/group
    parent = models.ForeignKey(
        "self",
        on_delete = models.SET_NULL,
        null = True,
        blank = True,
        related_name = "children",
        help_text = "Parent company/group if applicable. None = standalone client."
    )

    #Subscription tier controls what features are available to this tenant
    tier_choices = [
        ("starter", "Starter"),
        ("professional", "Professional"),
        ("enterprise", "Enterprise"),
    ]
    tier = models.CharField(max_length = 20, choices = tier_choices, default = "starter")

    #Feature flags -> JSON object for flexible per client toggles
    #Example -> {"ai_insights": true, "sharing": false} etc.
    feature_flags = models.JSONField(default = dict, blank = True)

    #Client branding -> Displayed on their dashboard and reports
    logo_data = models.BinaryField(null=True, blank=True, editable=False)
    logo_content_type = models.CharField(max_length=50, blank=True, default='')
    primary_color = models.CharField(
        max_length = 7, blank = True, default = '',
        help_text = "Primary brand color for portal header/accents, e.g. '#e8740c'"
    )
    secondary_color = models.CharField(
        max_length = 7, blank = True, default = '',
        help_text = "Secondary brand color for accents, e.g. '#1a1a2a'"
    )
    client_website = models.URLField(blank = True, default = "")
    industry = models.CharField(
        max_length = 50,
        blank = True,
        default = "",
        help_text = "e.g Restaurant, Hotel, E-commerce, etc."
    )

    #Metadata
    is_active = models.BooleanField(default = True)
    created_at = models.DateTimeField(auto_now_add = True)
    updated_at = models.DateTimeField(auto_now = True)

    background_data = models.BinaryField(null=True, blank=True, editable=False)
    background_content_type = models.CharField(max_length=50, blank=True, default='')
    background_opacity = models.IntegerField(
        default = 8,
        validators=[MinValueValidator(1), MaxValueValidator(20)],
        help_text = "Background image opacity (1-20). Lower = more subtle."
    )
    tagline = models.CharField(max_length = 200, blank = True, default = "", help_text = "Welcome message on portal home page.")
    welcome_message = models.TextField(blank = True, default = "", help_text = "Detailed welcome message on portal home page. Supports basic HTML.")

    #Physical address
    address_street = models.CharField(max_length = 300, blank = True, default = "", help_text = "Street address.")
    address_city = models.CharField(max_length = 100, blank = True, default = "", help_text = "City / town.")
    address_province = models.CharField(max_length = 100, blank = True, default = "", help_text = "Province / state.")
    address_postal_code = models.CharField(max_length = 20, blank = True, default = "", help_text = "Postal / ZIP code.")
    address_country = models.CharField(
        max_length = 2, blank = True, default = "ZA",
        choices = [
            ('ZA', 'South Africa'), ('US', 'United States'), ('GB', 'United Kingdom'),
            ('KE', 'Kenya'), ('NG', 'Nigeria'), ('MZ', 'Mozambique'),
            ('BW', 'Botswana'), ('NA', 'Namibia'), ('ZW', 'Zimbabwe'),
            ('TZ', 'Tanzania'), ('UG', 'Uganda'), ('GH', 'Ghana'),
            ('AU', 'Australia'), ('DE', 'Germany'), ('FR', 'France'),
            ('AE', 'UAE'), ('SG', 'Singapore'), ('OT', 'Other'),
        ],
        help_text = "Country code."
    )

    #Business registration
    company_registration = models.CharField(max_length = 50, blank = True, default = "", help_text = "Company registration number.")
    vat_number = models.CharField(max_length = 30, blank = True, default = "", help_text = "VAT registration number.")

    #Contract & billing
    contract_start = models.DateField(null = True, blank = True, help_text = "Contract start date.")
    contract_end = models.DateField(null = True, blank = True, help_text = "Contract end date. Null = open-ended.")
    #Delivery
    expected_frequency = models.CharField(
        max_length = 20, blank = True, default = "monthly",
        choices = [
            ('daily', 'Daily'),
            ('weekly', 'Weekly'),
            ('monthly', 'Monthly'),
            ('quarterly', 'Quarterly'),
            ('ad_hoc', 'Ad Hoc'),
        ],
        help_text = "How often this client is expected to deliver data."
    )

    #Internal notes (staff only)
    notes = models.TextField(blank = True, default = "", help_text = "Internal notes about this client. Not visible to client users.")

    #Portal feature toggles
    show_revenue = models.BooleanField(default = True, help_text = "Show revenue on dashboard. Some clients only want volume.")
    show_cost = models.BooleanField(default = True, help_text = "Show cost/margin data. Only if client provides cost data.")

    #Currency and timezone
    currency_code = models.CharField(
        max_length = 3,
        default = "ZAR",
        choices = [
            ('ZAR', 'R (ZAR)'),
            ('USD', '$ (USD)'),
            ('GBP', '£ (GBP)'),
            ('EUR', '€ (EUR)'),
            ('KES', 'KSh (KES)'),
            ('NGN', '₦ (NGN)'),
            ('MZN', 'MT (MZN)'),
            ('BWP', 'P (BWP)'),
        ],
        help_text = "Currency for all financial data."
    )
    timezone = models.CharField(
        max_length = 50,
        default = "Africa/Johannesburg",
        help_text = "IANA timezone: Africa/Johannesburg, etc. Used for scheduling and displaying dates/times in the client's local timezone."
    )

    LANGUAGE_CHOICES = [
        ('en', 'English'),
        ('fr', 'Français'),
        ('it', 'Italiano'),
    ]
    default_language = models.CharField(
        max_length = 5,
        choices = LANGUAGE_CHOICES,
        default = 'en',
        help_text = "Default UI language for this tenant's users. Users can override in their preferences."
    )

    #Shared data sources
    shared_sources = models.ManyToManyField(
        "ingestion.DataSource",
        through = "dashboards.SharedSourceAccess",
        blank = True,
        related_name = "shared_with_tenants",
        help_text = "Data sources from other tenants this client can view (read-only)."
    )

    #Analytics refresh tracking -> when mapping is done and data is pushed to analytics/fact tables
    analytics_refreshed_at = models.DateTimeField(
        null = True, blank = True,
        help_text = "When analytics were last refreshed (staging → analytics → fact tables)."
    )
    analytics_refreshed_by = models.ForeignKey(
        "User",
        null = True, blank = True,
        on_delete = models.SET_NULL,
        related_name = "refreshed_tenants",
        help_text = "Who last triggered the analytics refresh."
    )

    # Features that are ON by default for all tenants.
    # To disable per-tenant, set {"forecasting": false} in feature_flags.
    _DEFAULT_FEATURES = {'forecasting'}

    def has_feature(self, feature_name) -> bool:
        #Checks if a specific feature flag is enabled for this client/tenant
        default = feature_name in self._DEFAULT_FEATURES
        return self.feature_flags.get(feature_name, default)

    def get_children(self):
        #Returns all the active sub-tenants under a parent
        return Tenant.objects.filter(parent=self, is_active = True)

    def get_all_descendants(self) -> list:
        #Checks each child, then checks if that child has children, and keeps going until there's nothing left and fetches them all
        descendants = []
        seen = {self.pk}
        queue = list(self.get_children())
        while queue:
            current = queue.pop(0)
            if current.pk in seen:
                continue
            seen.add(current.pk)
            descendants.append(current)
            queue.extend(current.get_children())
        return descendants

    def get_ancestors(self) -> list:
        #Returns the parent, grandparent, etc. up the chain until it reaches a tenant with no parent
        ancestors = []
        seen = {self.pk}
        current = self.parent
        while current:
            if current.pk in seen:
                break
            seen.add(current.pk)
            ancestors.append(current)
            current = current.parent
        return ancestors

    def get_root(self):
        #Returns the top level parent in the hierarchy (the one with parent=None)
        seen = {self.pk}
        current = self
        while current.parent:
            if current.parent.pk in seen:
                break
            seen.add(current.parent.pk)
            current = current.parent
        return current

    def get_family_tree(self) -> list:
        #Self + all descendants. Useful for group-level queries
        return [self] + self.get_all_descendants()

    @property
    def is_group(self) -> bool:
        #Does this tenant have any children?
        return self.children.filter(is_active = True).exists()

    @property
    def depth(self) -> int:
        #How many levels down the hierarchy is this tenant? Root level = 0, child of root = 1, etc.
        return len(self.get_ancestors())
    
    @property
    def full_address(self):
        parts = [p for p in [self.address_street, self.address_city, self.address_province, self.address_postal_code] if p]
        if self.address_country:
            parts.append(self.get_address_country_display())
        return ', '.join(parts) if parts else ''

    @property
    def is_contract_active(self):
        if not self.contract_start:
            return True  # No contract dates = always active
        from django.utils import timezone
        today = timezone.now().date()
        if self.contract_end and today > self.contract_end:
            return False
        return today >= self.contract_start

    @property
    def currency_symbol(self):
        symbols = {
            'ZAR': 'R', 'USD': '$', 'GBP': '£', 'EUR': '€',
            'KES': 'KSh', 'NGN': '₦', 'MZN': 'MT', 'BWP': 'P'
        }
        return symbols.get(self.currency_code, 'R')

    @property
    def logo_url(self):
        if self.logo_data:
            return f'/img/tenant/{self.pk}/logo/'
        return None

    @property
    def background_url(self):
        if self.background_data:
            return f'/img/tenant/{self.pk}/background/'
        return None

    def __str__(self) -> str:
        return self.name

    class Meta:
        ordering = ["name"]

class UserManager(BaseUserManager):
    def create_user(self, email, password = None, **extra_fields):
        if not email:
            raise ValueError('Email is required')
        email = self.normalize_email(email)
        user = self.model(email = email, **extra_fields)
        user.set_password(password)
        user.save(using = self._db)
        return user

    def create_superuser(self, email, password = None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('role', 'superadmin')
        return self.create_user(email, password, **extra_fields)
    
class User(AbstractUser):
    #Custom user model that extends Django's built in user

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    email = models.EmailField(unique = True)
    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['first_name', 'last_name']
    objects = UserManager()

    #Every user belongs to a tenant (except superadmins). This is how we know which client they belong to and what data they can access
    tenant = models.ForeignKey(
        Tenant,
        on_delete = models.CASCADE,
        null = True,
        blank = True,
        related_name = "users",
        help_text = "DataBrew internal staff (superadmin)"
    )

    #Role determines what they can do within their tenant's data
    role_choices = [
        #Internal roles (tenant=None) -> Only for DataBrew staff managing the system
        ("superadmin", "Super Admin"),          #Full access to everything across all tenants
        ("data_engineer", "Data Engineer"),      #Can manage data sources and pipelines for all tenants
        ("mapper", "Data Mapper"),               #Can manage data mapping and transformations for all tenants
        ("delivery", "Delivery Manager"),        #Can manage report delivery and scheduling for all tenants
        #Client roles (tenant!=None) -> Assigned by tenant admins to their users
        ("client_admin", "Client Admin"),
        ("client_viewer", "Client Viewer"),
    ]
    role = models.CharField(max_length = 20, choices = role_choices, default = "client_viewer")

    #Profile Info
    phone_number = models.CharField(max_length = 20, blank = True)
    job_title = models.CharField(max_length = 100, blank = True)
    avatar_data = models.BinaryField(null=True, blank=True, editable=False)
    avatar_content_type = models.CharField(max_length=50, blank=True, default='')
    line_manager = models.ForeignKey(
        'self', on_delete = models.SET_NULL, null = True, blank = True,
        related_name = 'direct_reports',
        help_text = 'Line manager / reports to (set by admin).',
    )

    #Security
    must_change_password = models.BooleanField(
        default = False,
        help_text = "Force user to change password on next login."
    )

    #Preferences -> JSON field for flexible user settings
    preferences = models.JSONField(default = dict, blank = True)

    @property
    def is_internal(self) -> bool:
        #Checks to see if user is a DataBrew staff member
        return self.role in ["superadmin", "data_engineer", "mapper", "delivery"]

    @property
    def is_client_user(self) -> bool:
        #Checks to see if user is a client user
        return self.role in ["client_admin", "client_viewer"]

    def __str__(self) -> str:
        return f"{self.get_full_name()} ({self.role})"

    #Role based permissions
    #Pages use a three tier navigation visibility model:
    #   "show" -> full access, buttons, enabled/disabled per role
    #   "lock" -> visible in sidebar with lock icon, shows Access Restricted page if clicked
    #   "hide" -> removed from sidebar; not visible or accessible at all
    #The matrix below defines the visibility level for each page/feature by role.
    #This is used in the frontend to control what users see and can access.
    #
    #   Action                    superadmin  data_engineer  delivery  mapper
    #   create_tenant             ✅              ❌         ✅        ❌
    #   edit_tenant               ✅              ❌         ✅        ❌
    #   delete_tenant             ✅              ❌         ❌        ❌
    #   manage_users              ✅              ❌         ✅        ❌
    #   add_data_source           ✅              ✅         ✅        ❌
    #   edit_data_source          ✅              ✅         ✅        ❌
    #   delete_data_source        ✅              ✅         ❌        ❌
    #   toggle_data_source        ✅              ✅         ✅        ❌
    #   run_import                ✅              ✅         ✅        ❌
    #   approve_import            ✅              ✅         ✅        ❌
    #   edit_column_mapping       ✅              ✅         ❌        ❌
    #   edit_script               ✅              ✅         ❌        ❌
    #   approve_mapping           ✅              ❌         ❌        ✅
    #   reject_mapping            ✅              ❌         ❌        ✅
    #   create_master_product     ✅              ❌         ❌        ✅
    #   edit_master_product       ✅              ❌         ❌        ✅
    #   bulk_import_mappings      ✅              ❌         ❌        ✅
    #   manage_locations          ✅              ❌         ✅        ✅
    #   edit_location             ✅              ❌         ✅        ✅
    #   view_audit_log            ✅              ✅         ✅        ❌
    #   manage_notifications      ✅              ❌         ✅        ❌
    #   view_analytics            ✅              ✅         ✅        ✅
    #   export_data               ✅              ✅         ✅        ❌
    #   manage_schedules          ✅              ✅         ✅        ❌
    #   system_settings           ✅              ❌         ❌        ❌

    role_permissions = {
        'superadmin': {
            'create_tenant',
            'edit_tenant',
            'delete_tenant',
            'manage_users',
            'add_data_source',
            'edit_data_source',
            'delete_data_source',
            'toggle_data_source',
            'run_import',
            'approve_import',
            'edit_column_mapping',
            'edit_script',
            'approve_mapping',
            'reject_mapping',
            'create_master_product',
            'edit_master_product',
            'bulk_import_mappings',
            'manage_locations',
            'edit_location',
            'view_audit_log',
            'manage_notifications',
            'view_analytics',
            'export_data',
            'manage_schedules',
            'system_settings',
        },
        'data_engineer': {
            'add_data_source',
            'edit_data_source',
            'delete_data_source',
            'toggle_data_source',
            'run_import',
            'approve_import',
            'edit_column_mapping',
            'edit_script',
            'view_audit_log',
            'view_analytics',
            'export_data',
            'manage_schedules',
        },
        'delivery': {
            'create_tenant',
            'edit_tenant',
            'manage_users',
            'add_data_source',
            'edit_data_source',
            'toggle_data_source',
            'run_import',
            'approve_import',
            'manage_locations',
            'edit_location',
            'view_audit_log',
            'manage_notifications',
            'view_analytics',
            'export_data',
            'manage_schedules',
        },
        'mapper': {
            'approve_mapping',
            'reject_mapping',
            'create_master_product',
            'edit_master_product',
            'bulk_import_mappings',
            'manage_locations',
            'edit_location',
            'view_analytics',
        },
        'client_admin': {
            'manage_users',
            'view_analytics',
            'export_data',
            'edit_tenant',  #only their own
        },
        'client_viewer': {
            'view_analytics',
        },
    }

    def can(self, action) -> bool:
        #Check if this user has permission to perform a specific action based on their role
        perms = self.role_permissions.get(self.role, set())
        return action in perms

    def get_permissions(self) -> set:
        #Returns the full set of permissions for this user's role
        return self.role_permissions.get(self.role, set())

    def get_blocked_actions(self) -> set:
        #Returns the set of actions this user is not allowed to perform
        all_actions = set()
        for perms in self.role_permissions.values():
            all_actions |= perms
        return all_actions - self.get_permissions()

    def get_initials(self):
        #Return initials for avatar fallback.
        first = self.first_name[0].upper() if self.first_name else ''
        last = self.last_name[0].upper() if self.last_name else ''
        return f"{first}{last}" or self.email[0].upper()

    @property
    def profile_color(self):
        #Deterministic color from user ID for avatar background.
        colors = [
            '#e8740c', '#3b82f6', '#10b981', '#f59e0b',
            '#8b5cf6', '#ec4899', '#06b6d4', '#84cc16',
        ]
        idx = hash(str(self.id)) % len(colors)
        return colors[idx]

    @property
    def role_color(self):
        #Color associated with the user's role.
        return {
            'superadmin': '#e8740c',
            'data_engineer': '#3b82f6',
            'delivery': '#10b981',
            'mapper': '#f59e0b',
            'client_admin': '#8b5cf6',
            'client_viewer': '#6b7280',
        }.get(self.role, '#6b7280')

    @property
    def avatar_url(self):
        #Return avatar serve URL or None.
        if self.avatar_data:
            return f'/img/user/{self.pk}/avatar/'
        return None

class ContactRequest(models.Model):
    name = models.CharField(max_length = 150)
    email = models.EmailField()
    company = models.CharField(max_length = 200, blank = True)
    message = models.TextField(blank = True)
    created_at = models.DateTimeField(auto_now_add = True)
    followed_up = models.BooleanField(default = False)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.name} -> {self.email} ({self.created_at:%Y-%m-%d})"

class OnboardingSession(models.Model):
    #Tracks an in-progress client onboarding.
    #Created at step 1, completed at step 4.

    id = models.UUIDField(primary_key = True, default = uuid.uuid4, editable = False)
    created_by = models.ForeignKey(User, on_delete = models.CASCADE)

    #Step 1 data
    company_name = models.CharField(max_length = 200, blank = True)
    slug = models.SlugField(max_length = 60, blank = True)
    business_type = models.CharField(max_length = 20, blank = True)
    industry = models.CharField(max_length = 50, blank = True)
    vat_rate = models.DecimalField(max_digits = 5, decimal_places = 2, default = 15.00)
    vat_inclusive = models.BooleanField(default = True)
    sales_mode = models.CharField(max_length = 4, default = 'incl')
    currency_code = models.CharField(max_length = 3, default = 'ZAR', blank = True)
    timezone = models.CharField(max_length = 50, default = 'Africa/Johannesburg', blank = True)
    tier = models.CharField(max_length = 20, default = 'starter', blank = True)
    data_frequency = models.CharField(
        max_length = 10, default = 'monthly', blank = True,
        choices = [('daily', 'Daily'), ('weekly', 'Weekly'), ('monthly', 'Monthly')],
        help_text = "How often this client's data source receives new data."
    )

    #Step 2 data
    sample_file = models.FileField(upload_to = 'onboarding/%Y/%m/', null = True, blank = True)
    sample_file_name = models.CharField(max_length = 300, blank = True)
    detected_columns = models.JSONField(default = list, blank = True,
        help_text = "Columns detected from sample file")
    detected_rows_preview = models.JSONField(default = list, blank = True,
        help_text = "First 5 rows of data for preview")
    file_type = models.CharField(max_length = 10, blank = True)

    #Step 3 data
    column_mappings = models.JSONField(default = dict, blank = True,
        help_text = 'Maps standard columns to source columns')
    skip_rows = models.IntegerField(default = 0)
    date_format = models.CharField(max_length = 30, blank = True)

    #Status
    current_step = models.IntegerField(default = 1)
    STATUS_CHOICES = [
        ('in_progress', 'In Progress'),
        ('completed', 'Completed'),
        ('abandoned', 'Abandoned'),
    ]
    status = models.CharField(max_length = 15, choices = STATUS_CHOICES, default = 'in_progress')

    #Result
    tenant = models.ForeignKey('Tenant', null = True, blank = True, on_delete = models.SET_NULL,
        related_name = 'onboarding_sessions')

    created_at = models.DateTimeField(auto_now_add = True)
    updated_at = models.DateTimeField(auto_now = True)

    class Meta:
        ordering = ['-updated_at']

    def __str__(self):
        return f"Onboarding: {self.company_name or 'Untitled'} (step {self.current_step})"


class AuditLog(models.Model):
    #Tracking every important action in the system.
    #Use log_action() from apps.accounts.audit for easy creation.

    ACTION_CHOICES = [
        #Import
        ('import_started', 'Import Started'),
        ('import_completed', 'Import Completed'),
        ('import_failed', 'Import Failed'),
        ('import_duplicate', 'Duplicate File Rejected'),
        ('import_approved', 'Import Approved'),
        ('import_rejected', 'Import Rejected'),
        ('import_reprocessed', 'Import Reprocessed'),
        ('import_deleted', 'Import Deleted'),
        ('column_map_saved', 'Column Map Saved'),
        #Mapping
        ('mapping_approved', 'Mapping Approved'),
        ('mapping_rejected', 'Mapping Rejected'),
        ('mapping_manual', 'Manual Mapping Created'),
        ('mapping_skip', 'Mapping Skipped'),
        ('product_created', 'Master Product Created'),
        ('product_updated', 'Master Product Updated'),
        ('company_created', 'Company Created'),
        ('company_updated', 'Company Updated'),
        #Locations
        ('location_created', 'Location Created'),
        ('location_mapped', 'Location Mapped'),
        #Publishing
        ('data_published', 'Data Published'),
        ('data_unpublished', 'Data Unpublished'),
        ('analytics_refreshed', 'Analytics Refreshed'),
        #Clients
        ('client_onboarded', 'Client Onboarded'),
        ('client_deactivated', 'Client Deactivated'),
        ('source_configured', 'Data Source Configured'),
        ('column_map_updated', 'Column Map Updated'),
        #Auth
        ('user_login', 'User Login'),
        ('user_login_failed', 'Login Failed'),
        ('user_created', 'User Created'),
        ('user_updated', 'User Updated'),
        ('user_deactivated', 'User Deactivated'),
        ('password_changed', 'Password Changed'),
        #Export
        ('data_exported', 'Data Exported'),
        #System errors (logged by ErrorMonitoringMiddleware)
        ('system_error', 'System Error'),
        ('import_error', 'Import Processing Error'),
        ('api_error', 'API Error'),
    ]

    user = models.ForeignKey(User, on_delete = models.SET_NULL, null = True, blank = True)
    tenant = models.ForeignKey(Tenant, on_delete = models.CASCADE, null = True, blank = True)
    action = models.CharField(max_length = 50, choices = ACTION_CHOICES)
    resource = models.CharField(max_length = 100, blank = True)

    #Target tracking
    target_type = models.CharField(max_length = 50, blank = True,
        help_text = "Model name: ImportJob, MasterProduct, Tenant, etc.")
    target_id = models.CharField(max_length = 100, blank = True,
        help_text = "ID of the affected object")
    target_label = models.CharField(max_length = 300, blank = True,
        help_text = "Human-readable label for the target")

    details = models.JSONField(default = dict, blank = True)
    ip_address = models.GenericIPAddressField(null = True, blank = True)
    created_at = models.DateTimeField(auto_now_add = True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields = ["tenant", "-created_at"]),
            models.Index(fields = ["user", "-created_at"]),
            models.Index(fields = ["action"]),
            models.Index(fields = ["target_type", "target_id"]),
        ]

    def __str__(self) -> str:
        return f"{self.user or 'System'} -> {self.get_action_display()} -> {self.target_label or self.resource}"