from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm

from intake.forms import check_phone
from .models import Guardian, Student, Teacher


class RegistrationForm(UserCreationForm):
    """Parent self-registration. The account sees no child until the office links one."""
    full_name = forms.CharField(max_length=150)
    email = forms.EmailField()
    phone = forms.CharField(max_length=30)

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
        Guardian.objects.create(user=user, phone=self.cleaned_data['phone'])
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
