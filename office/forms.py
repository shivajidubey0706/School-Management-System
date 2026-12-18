from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.db import transaction
from django.db.models import Q

from intake.forms import check_phone
from intake.models import Application, TeacherApplication
from intake.workflow import create_account, new_username
from publicsite.models import Article, GalleryPhoto
from records.models import (Assignment, Classroom, Fee, Grade, Guardian, Payment, Result, Student, Teacher,
                            TeachingAssignment, Timetable)
from .roles import OVERSIGHT

User = get_user_model()


class UserChoice(forms.ModelChoiceField):
    def label_from_instance(self, user):
        return f"{user.get_full_name() or user.username} ({user.username})"


class UserChoices(forms.ModelMultipleChoiceField):
    def label_from_instance(self, user):
        return f"{user.get_full_name() or user.username} ({user.username})"


def teachers():
    return User.objects.filter(school_teacher__isnull=False, is_active=True).order_by("first_name", "username")


def parents():
    return User.objects.filter(school_guardian__isnull=False, is_active=True).order_by("first_name", "username")


class PersonForm(forms.ModelForm):
    """Edits a school record together with the name and status of its login account."""
    full_name = forms.CharField(max_length=200)
    email = forms.EmailField(required=False)
    username = forms.CharField(max_length=150, required=False, help_text="Leave empty to create one from the name.")
    active = forms.BooleanField(required=False, initial=True, label="Portal access allowed")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.order_fields(["full_name", "email", "username", "active"])
        if self.instance.pk:
            user = self.instance.user
            self.initial.update(full_name=user.get_full_name() or user.username, email=user.email, username=user.username, active=user.is_active)
            self.fields["username"].required = True

    def restrict(self, actor):
        """Office staff must not take over another office account by changing its login details."""
        if self.instance.pk and not actor.is_superuser and (self.instance.user.is_staff or self.instance.user.is_superuser):
            for name in ("full_name", "email", "username", "active"):
                self.fields[name].disabled = True

    def clean_username(self):
        value = self.cleaned_data["username"].strip()
        if value:
            User.username_validator(value)
            taken = User.objects.filter(username__iexact=value)
            if self.instance.pk:
                taken = taken.exclude(pk=self.instance.user_id)
            if taken.exists():
                raise forms.ValidationError("That username is already in use.")
        return value

    def clean_phone(self):
        return check_phone(self.cleaned_data["phone"])

    @transaction.atomic
    def save(self, commit=True):
        data = self.cleaned_data
        if not self.instance.pk:
            self.instance.user = create_account(data["full_name"], data["email"], data["username"] or new_username(data["full_name"]))
        user = self.instance.user
        first, _, last = data["full_name"].strip().partition(" ")
        user.first_name, user.last_name, user.email, user.is_active = first[:150], last[:150], data["email"], data["active"]
        user.username = data["username"] or user.username
        user.save()
        return super().save(commit)


class StudentForm(PersonForm):
    guardians = UserChoices(queryset=User.objects.none(), required=False, label="Linked parents",
                            help_text="These parents can see this student's marks, attendance and fees. Check their identity first.")

    class Meta:
        model = Student
        fields = ["admission_number", "classroom", "roll_number", "birth_date", "gender", "guardians", "phone", "address", "blood_group", "admitted_on", "status"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["guardians"].queryset = parents()


class TeacherForm(PersonForm):
    class Meta:
        model = Teacher
        fields = ["employee_code", "phone", "qualification", "specialization", "experience_years", "address", "joined_on"]


class GuardianForm(PersonForm):
    children = forms.ModelMultipleChoiceField(queryset=Student.objects.none(), required=False, label="Linked children",
                                              help_text="Check the parent's identity before linking a child.")

    class Meta:
        model = Guardian
        fields = ["phone", "occupation", "address"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["children"].queryset = Student.objects.select_related("user").order_by("user__first_name")
        self.fields["children"].label_from_instance = lambda s: f"{s} ({s.admission_number})"
        if self.instance.pk:
            self.initial["children"] = self.instance.user.school_children.all()

    def save(self, commit=True):
        guardian = super().save(commit)
        guardian.user.school_children.set(self.cleaned_data["children"])
        return guardian


class ClassroomForm(forms.ModelForm):
    grade = forms.ModelChoiceField(queryset=Grade.objects.all(), label="Class")
    teachers = UserChoices(queryset=User.objects.none(), required=False, label="Class teachers",
                           help_text="Class teachers take attendance and manage every subject in this section.")

    class Meta:
        model = Classroom
        fields = ["grade", "section", "capacity", "teachers"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["teachers"].queryset = teachers()


class AllocationForm(forms.ModelForm):
    teacher = UserChoice(queryset=User.objects.none())

    class Meta:
        model = TeachingAssignment
        fields = ["teacher", "classroom", "subject"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["teacher"].queryset = teachers()


class TimetableForm(forms.ModelForm):
    teacher = UserChoice(queryset=User.objects.none(), required=False)

    class Meta:
        model = Timetable
        fields = ["classroom", "weekday", "starts", "ends", "subject", "teacher", "room"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["teacher"].queryset = teachers()


class HomeworkForm(forms.ModelForm):
    KIND = Assignment.Kind.HOMEWORK

    class Meta:
        model = Assignment
        fields = ["classroom", "subject", "title", "instructions", "due_date", "attachment"]

    def save(self, commit=True):
        self.instance.kind = self.KIND
        return super().save(commit)


class AssignmentForm(HomeworkForm):
    KIND = Assignment.Kind.ASSIGNMENT


class ResultForm(forms.ModelForm):
    class Meta:
        model = Result
        fields = ["student", "paper", "subject", "assessment", "marks", "out_of", "remarks"]
        help_texts = {"paper": "With a paper selected, the subject, assessment and total are copied from it."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("subject", "assessment", "out_of"):
            self.fields[name].required = False

    def clean(self):
        data = super().clean()
        if data.get("paper"):
            paper = data["paper"]
            data.update(subject=paper.subject, assessment=paper.exam.name, out_of=paper.max_marks)
        else:
            for name in ("subject", "assessment", "out_of"):
                if not data.get(name) and name not in self.errors:
                    self.add_error(name, "Required when no examination paper is selected.")
        return data


class PaymentForm(forms.ModelForm):
    class Meta:
        model = Payment
        fields = ["fee", "amount", "received", "mode", "transaction_id"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        owing = Q(balance_total__gt=0) | Q(pk=self.instance.fee_id)
        self.fields["fee"].queryset = Fee.objects.with_totals().filter(owing).select_related("student__user")
        self.fields["fee"].label_from_instance = lambda fee: f"{fee.student} ({fee.student.admission_number}) · {fee.description} · Rs. {fee.balance} due"
        # Gateway and demo entries are created by the payment flow, never by hand.
        automatic = (Payment.Mode.GATEWAY, Payment.Mode.DEMO)
        if self.instance.mode not in automatic or not self.instance.pk:
            self.fields["mode"].choices = [c for c in Payment.Mode.choices if c[0] not in automatic]
        else:
            self.fields["mode"].disabled = True


class AdmissionForm(forms.ModelForm):
    class Meta:
        model = Application
        fields = ["student_name", "date_of_birth", "gender", "grade", "previous_school", "guardian", "father_name", "mother_name",
                  "phone", "email", "occupation", "address"]

    def clean_phone(self):
        return check_phone(self.cleaned_data["phone"])


class GalleryForm(forms.ModelForm):
    class Meta:
        model = GalleryPhoto
        fields = ["title", "category", "image", "image_description", "date", "video_url", "priority", "published"]
        labels = {"category": "Album"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["image"].required = True


class SlideForm(forms.ModelForm):
    class Meta:
        model = Article
        fields = ["title", "text", "image", "image_description", "priority", "published"]
        labels = {"title": "Headline", "text": "Supporting sentence", "priority": "Order"}
        help_texts = {"image": "A wide photograph, at least 1600 pixels across. Keep the main subject to the right, because text sits on the left."}
        widgets = {"text": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["image"].required = True
        self.instance.page, self.instance.category = "home", "Banner"


class PageEntryForm(forms.ModelForm):
    """A website article whose page is already decided by the module."""
    PAGE = ""

    class Meta:
        model = Article
        fields = ["title", "category", "text", "date", "image", "image_description", "document", "priority", "published"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.page = self.PAGE


class NewsForm(PageEntryForm):
    PAGE = "news"


class FacilityForm(PageEntryForm):
    PAGE = "facilities"

    class Meta(PageEntryForm.Meta):
        fields = ["title", "category", "text", "image", "image_description", "priority", "published"]


class ActivityForm(FacilityForm):
    PAGE = "student-life"


class FacultyForm(FacilityForm):
    PAGE = "faculty"

    class Meta(FacilityForm.Meta):
        labels = {"title": "Name", "category": "Position", "text": "Short profile", "image": "Photograph", "image_description": "Photo description"}
        help_texts = {"category": "For example, Mathematics teacher.", "text": "Publish only details the person has agreed to share."}


class UserForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email", "is_active", "is_staff", "is_superuser", "groups"]
        labels = {"is_staff": "School office access", "is_superuser": "Full administrator", "groups": "Roles"}
        help_texts = {"is_staff": "Allows sign-in to this dashboard. Roles decide which modules are visible.",
                      "is_superuser": "Every permission, including users and roles. Give this to as few people as possible.",
                      "groups": "Office roles. They take effect only with school office access."}

    def restrict(self, actor):
        self.actor = actor

    def clean(self):
        data = super().clean()
        if self.instance.pk and self.instance.pk == self.actor.pk and not (data.get("is_active") and data.get("is_staff") and data.get("is_superuser")):
            raise forms.ValidationError("You cannot remove your own administrator access. Ask another administrator.")
        return data

    def save(self, commit=True):
        if not self.instance.pk:
            self.instance.set_unusable_password()
        return super().save(commit)


ASSIGNABLE_APPS = ("records", "intake", "publicsite", "assistant")


class PermissionChoices(forms.ModelMultipleChoiceField):
    def label_from_instance(self, permission):
        return permission.name


class RoleForm(forms.ModelForm):
    """Account and role permissions are left out, so a role can never grant itself more access."""
    permissions = PermissionChoices(required=False, widget=forms.CheckboxSelectMultiple, queryset=Permission.objects.none())

    class Meta:
        model = Group
        fields = ["name", "permissions"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["permissions"].queryset = Permission.objects.filter(
            Q(content_type__app_label__in=ASSIGNABLE_APPS) | Q(content_type__app_label="office", codename__in=OVERSIGHT)).order_by(
            "content_type__app_label", "content_type__model", "codename")


class DecisionForm(forms.Form):
    """Used for both admission and teaching applications."""
    status = forms.ChoiceField()
    message = forms.CharField(required=False, max_length=1000, label="Message to the applicant", widget=forms.Textarea(attrs={"rows": 3}),
                              help_text="Shown on the tracking page and included in the status email.")

    def __init__(self, *args, item, **kwargs):
        self.item = item
        super().__init__(*args, initial={"status": item.status, "message": item.applicant_message}, **kwargs)
        # "Admitted" is set only by creating the student record.
        self.fields["status"].choices = [c for c in item.Status.choices if c[0] != "admitted"]
        if isinstance(item, TeacherApplication):
            self.fields["interview_at"] = forms.DateTimeField(required=False, label="Interview date and time",
                initial=item.interview_at, widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"))
            self.fields["interview_place"] = forms.CharField(required=False, max_length=200, label="Interview place or link", initial=item.interview_place)

    def clean(self):
        data = super().clean()
        if isinstance(self.item, TeacherApplication) and data.get("status") == "interview" and not data.get("interview_at"):
            self.add_error("interview_at", "Choose the interview date and time.")
        if data.get("status") == "correction" and not data.get("message"):
            self.add_error("message", "Tell the applicant what to correct.")
        return data


class RemarksForm(forms.Form):
    remarks = forms.CharField(required=False, max_length=2000, label="Internal remarks", widget=forms.Textarea(attrs={"rows": 3}),
                              help_text="Only the school office sees this.")


class AdmitForm(forms.Form):
    admission_number = forms.CharField(max_length=40)
    classroom = forms.ModelChoiceField(queryset=Classroom.objects.all(), label="Section")
    guardian = UserChoice(queryset=User.objects.none(), required=False, label="Existing parent account",
                          help_text="Leave empty to create a new parent account. Choose an existing one only after checking the parent's identity.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["guardian"].queryset = parents()


class TestEmailForm(forms.Form):
    address = forms.EmailField(label="Send a test email to")


class ChargeForm(forms.Form):
    label = forms.CharField(max_length=180, label="Description on the fee bill")
    due_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
