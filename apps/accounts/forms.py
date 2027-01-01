#Account forms -> tenant branding, settings, and user management.

from django import forms
from django.contrib.auth.password_validation import validate_password

from apps.accounts.models import Tenant, User
from apps.core.images import image_type


def _save_image_field(instance, file, data_attr, ct_attr):
    """Read an uploaded file and store it as binary on the model instance."""
    if file:
        file.seek(0)
        data = file.read()
        instance.__dict__[data_attr] = data
        instance.__dict__[ct_attr] = image_type(data)     # from the file, never from the sender


class PictureField(forms.ImageField):
    #JPEG, PNG, WebP or GIF, checked before Django hands the file to any other reader.
    def to_python(self, data):
        if data:
            data.seek(0)
            if not image_type(data.read()):
                raise forms.ValidationError('Use a JPEG, PNG, WebP or GIF picture.')
            data.seek(0)
        return super().to_python(data)


class TenantForm(forms.ModelForm):
    logo = PictureField(required=False, label='Logo')
    background_image = PictureField(required=False, label='Background image')

    class Meta:
        model = Tenant
        fields = [
            'name', 'slug', 'parent', 'tier', 'industry',
            'currency_code', 'timezone', 'default_language',
            #Address
            'address_street', 'address_city', 'address_province',
            'address_postal_code', 'address_country',
            #Registration
            'company_registration', 'vat_number',
            #Contract
            'contract_start', 'contract_end',
            #Delivery
            'expected_frequency',
            #Branding
            'background_opacity',
            'tagline', 'welcome_message',
            'client_website',
            #Notes
            'notes',
        ]
        widgets = {
            'welcome_message': forms.Textarea(attrs = {'rows': 3}),
            'notes': forms.Textarea(attrs = {'rows': 4}),
            'background_opacity': forms.NumberInput(attrs = {'min': 1, 'max': 20}),
            'contract_start': forms.DateInput(attrs = {'type': 'date'}),
            'contract_end': forms.DateInput(attrs = {'type': 'date'}),
        }

    def save(self, commit=True):
        tenant = super().save(commit=False)
        _save_image_field(tenant, self.files.get('logo'), 'logo_data', 'logo_content_type')
        _save_image_field(tenant, self.files.get('background_image'), 'background_data', 'background_content_type')
        if commit:
            tenant.save()
        return tenant


class ClientTenantForm(forms.ModelForm):
    #Restricted form for client users -> only safe branding fields.
    logo = PictureField(required=False, label='Logo')
    background_image = PictureField(required=False, label='Background image')

    class Meta:
        model = Tenant
        fields = [
            'name', 'slug', 'primary_color', 'secondary_color',
            'background_opacity', 'tagline',
            'client_website',
        ]
        widgets = {
            'background_opacity': forms.NumberInput(attrs = {'min': 1, 'max': 20}),
        }

    def save(self, commit=True):
        tenant = super().save(commit=False)
        _save_image_field(tenant, self.files.get('logo'), 'logo_data', 'logo_content_type')
        _save_image_field(tenant, self.files.get('background_image'), 'background_data', 'background_content_type')
        if commit:
            tenant.save()
        return tenant


class UserCreateForm(forms.ModelForm):
    password = forms.CharField(widget = forms.PasswordInput)
    confirm_password = forms.CharField(widget = forms.PasswordInput)

    class Meta:
        model = User
        fields = [
            'email', 'first_name', 'last_name', 'role', 'tenant',
            'phone_number', 'job_title', 'is_active',
        ]

    def clean(self):
        cleaned = super().clean()
        pw = cleaned.get('password')
        pw2 = cleaned.get('confirm_password')
        if pw and pw2 and pw != pw2:
            self.add_error('confirm_password', 'Passwords do not match.')
        if pw:
            try:
                temp_user = User(
                    email=cleaned.get('email'),
                    first_name=cleaned.get('first_name'),
                    last_name=cleaned.get('last_name'),
                )
                validate_password(pw, temp_user)
            except forms.ValidationError as e:
                self.add_error('password', e)
        role = cleaned.get('role')
        tenant = cleaned.get('tenant')
        if role in ('client_admin', 'client_viewer') and not tenant:
            self.add_error('tenant', 'Client roles require a tenant.')
        if role in ('superadmin', 'data_engineer', 'mapper', 'delivery') and tenant:
            self.add_error('tenant', 'Internal roles should not have a tenant.')
        return cleaned

    def save(self, commit = True):
        user = super().save(commit = False)
        user.set_password(self.cleaned_data['password'])
        user.username = self.cleaned_data['email']
        user.must_change_password = True
        if user.role in ('superadmin',):
            user.is_staff = True
        if commit:
            user.save()
        return user


class UserEditForm(forms.ModelForm):
    new_password = forms.CharField(
        widget = forms.PasswordInput, required = False,
        help_text = 'Leave blank to keep current password.',
    )

    class Meta:
        model = User
        fields = [
            'email', 'first_name', 'last_name', 'role', 'tenant',
            'phone_number', 'job_title', 'line_manager', 'is_active',
        ]

    def clean(self):
        cleaned = super().clean()
        role = cleaned.get('role')
        tenant = cleaned.get('tenant')
        if role in ('client_admin', 'client_viewer') and not tenant:
            self.add_error('tenant', 'Client roles require a tenant.')
        if role in ('superadmin', 'data_engineer', 'mapper', 'delivery') and tenant:
            self.add_error('tenant', 'Internal roles should not have a tenant.')
        pw = cleaned.get('new_password')
        if pw:
            try:
                validate_password(pw, self.instance)
            except forms.ValidationError as e:
                self.add_error('new_password', e)
        return cleaned

    def save(self, commit = True):
        user = super().save(commit = False)
        pw = self.cleaned_data.get('new_password')
        if pw:
            user.set_password(pw)
        user.username = self.cleaned_data['email']
        user.is_staff = user.role == 'superadmin'
        if commit:
            user.save()
        return user
