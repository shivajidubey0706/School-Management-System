from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm

from django.utils import timezone

from intake.forms import check_phone
from .models import Document, Guardian, Student, Teacher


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

    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = self.cleaned_data['email']
        first, _, last = self.cleaned_data['full_name'].strip().partition(' ')
        user.first_name, user.last_name = first[:150], last[:150]
        user.save()
        Guardian.objects.create(user=user, phone=self.cleaned_data['phone'], consent_at=timezone.now())
        return user


class ProfileForm(forms.Form):
    """The few details that people may change for themselves."""
    email = forms.EmailField(required=False)
    phone = forms.CharField(max_length=30, required=False)
    address = forms.CharField(max_length=500, required=False, widget=forms.Textarea(attrs={'rows': 3}))

    def __init__(self, *args, user, **kwargs):
        self.user = user
        self.record = next((r for r in (model.objects.filter(user=user).first() for model in (Student, Teacher, Guardian)) if r), None)
        initial = {'email': user.email}
        if self.record:
            initial.update(phone=self.record.phone, address=self.record.address)
        super().__init__(*args, initial=initial, **kwargs)
        if not self.record:
            del self.fields['phone'], self.fields['address']

    def clean_phone(self):
        return check_phone(self.cleaned_data['phone'])

    def save(self):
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
