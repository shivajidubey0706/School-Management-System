from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.hashers import make_password

from intake.forms import check_phone
from .models import AccountEmail, Document, Guardian, Student, Teacher


class RegistrationForm(UserCreationForm):
    """Parent self-registration. The account sees no child until the office links one."""
    full_name = forms.CharField(max_length=150)
    email = forms.EmailField()
    phone = forms.CharField(max_length=30)
    privacy_consent = forms.BooleanField(label='I have read the privacy policy and agree to the school using my details and, once linked, showing me my child\'s records.',
        help_text='Read the <a href="/privacy/" target="_blank">privacy policy</a>. Opens in a new tab.',
        error_messages={'required': 'Please read the privacy policy and tick this box to continue.'})
    field_order = ['full_name', 'username', 'email', 'phone', 'password1', 'password2', 'privacy_consent']

    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ['full_name', 'username', 'email', 'phone']

    def clean_phone(self):
        return check_phone(self.cleaned_data['phone'])

    def details(self):
        """What is kept until the email address is confirmed. The password is hashed first."""
        first, _, last = self.cleaned_data['full_name'].strip().partition(' ')
        return {'username': self.cleaned_data['username'], 'first_name': first[:150], 'last_name': last[:150], 'phone': self.cleaned_data['phone'],
                'password': make_password(self.cleaned_data['password1'])}


class CodeForm(forms.Form):
    code = forms.CharField(label='6-digit code', max_length=12, widget=forms.TextInput(
        attrs={'inputmode': 'numeric', 'autocomplete': 'one-time-code', 'autofocus': True, 'class': 'code'}))

    def clean_code(self):
        code = ''.join(self.cleaned_data['code'].split())
        if not (len(code) == 6 and code.isascii() and code.isdigit()):
            raise forms.ValidationError('Enter the 6 digits from the email.')
        return code


class ActivateForm(forms.Form):
    number = forms.CharField(label='Username, admission number or employee code', max_length=150)
    email = forms.EmailField(label='Email address', help_text='The address that the school office has for you.')


class ProfileForm(forms.Form):
    """The few details that people may change for themselves."""
    email = forms.EmailField(required=False)
    phone = forms.CharField(max_length=30, required=False)
    address = forms.CharField(max_length=500, required=False, widget=forms.Textarea(attrs={'rows': 3}))
    school_updates = forms.BooleanField(required=False, label='Email me about attendance, homework, results and fees',
        help_text='Emails about sign-ins and passwords are always sent, to protect your account.')

    def __init__(self, *args, user, **kwargs):
        self.user = user
        self.record = next((r for r in (model.objects.filter(user=user).first() for model in (Student, Teacher, Guardian)) if r), None)
        choices = AccountEmail.objects.filter(user=user).first()
        initial = {'email': user.email, 'school_updates': choices.school_updates if choices else True}
        if self.record:
            initial.update(phone=self.record.phone, address=self.record.address)
        super().__init__(*args, initial=initial, **kwargs)
        if not self.record:
            del self.fields['phone'], self.fields['address']

    def clean_phone(self):
        return check_phone(self.cleaned_data['phone'])

    def save(self, keep_email=False):
        """With `keep_email` the address stays as it was until the new one is confirmed."""
        AccountEmail.objects.update_or_create(user=self.user, defaults={'school_updates': self.cleaned_data['school_updates']})
        if not keep_email:
            self.user.email = self.cleaned_data['email']
            self.user.save(update_fields=['email'])
        if self.record:
            self.record.phone = self.cleaned_data['phone']
            self.record.address = self.cleaned_data['address']
            self.record.save()


class DocumentForm(forms.ModelForm):
    upload = forms.FileField(required=False, help_text='PDF only, up to 5 MB.')

    class Meta:
        model = Document
        fields = ['student', 'title']

    def clean_upload(self):
        file = self.cleaned_data.get('upload')
        if not file and not self.instance.pk:
            raise forms.ValidationError('Choose a PDF.')
        if file and (file.size > 5*1024*1024 or file.read(5) != b'%PDF-'):
            raise forms.ValidationError('Choose a PDF of up to 5 MB.')
        if file:
            file.seek(0)
        return file

    def save(self, commit=True):
        file = self.cleaned_data.get('upload')
        if file:
            self.instance.pdf = file.read()
        return super().save(commit=commit)
