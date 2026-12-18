import io
import re
import warnings
from datetime import timedelta

from django import forms
from django.utils import timezone
from PIL import Image, ImageOps

from config.storage import clean_image
from records.models import Grade
from .models import Application, Attachment, Enquiry, TeacherApplication

PDF_LIMIT = 4 * 1024 * 1024


def check_phone(value):
    if value and (not re.fullmatch(r"[+0-9() -]+", value) or not 7 <= len(re.sub(r"\D", "", value)) <= 15):
        raise forms.ValidationError("Enter a phone number with 7 to 15 digits.")
    return value


class ConsentMixin:
    """Requires agreement to the privacy policy on a new record, and saves when it was given."""
    CONSENT = "I have read the privacy policy and agree to the school using these details to handle my request."

    def add_consent(self):
        if not self.instance.pk:
            self.fields["privacy_consent"] = forms.BooleanField(label=self.CONSENT, help_text='Read the <a href="/privacy/" target="_blank">privacy policy</a>. Opens in a new tab.',
                error_messages={"required": "Please read the privacy policy and tick this box to continue."})

    def save(self, commit=True):
        if not self.instance.pk:
            self.instance.consent_at = timezone.now()
        return super().save(commit)


def read_supporting_file(value):
    """Return (bytes, mime). Images are re-encoded, PDFs are checked and kept as they are."""
    if value.size > PDF_LIMIT:
        raise forms.ValidationError("Choose a file smaller than 4 MB.")
    if value.read(5) == b"%PDF-":
        value.seek(0)
        return value.read(), "application/pdf"
    value.seek(0)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(value) as image:
                if image.format not in ("JPEG", "PNG") or image.width * image.height > 25_000_000:
                    raise ValueError
                clean = ImageOps.exif_transpose(image).convert("RGB")
                clean.thumbnail((2400, 2400))
                encoded = io.BytesIO()
                clean.save(encoded, format="JPEG", quality=85)
                return encoded.getvalue(), "image/jpeg"
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise forms.ValidationError("Choose a PDF, or a valid JPG or PNG image under 25 megapixels.")


class DocumentsMixin:
    """Adds one optional upload for each kind of admission document."""
    DOCUMENTS = {"supporting_document": Attachment.Kind.OTHER, "birth_certificate": Attachment.Kind.BIRTH,
                 "student_photo": Attachment.Kind.PHOTO, "report_card": Attachment.Kind.MARKS,
                 "transfer_certificate": Attachment.Kind.TRANSFER, "address_proof": Attachment.Kind.ADDRESS}

    def add_document_fields(self):
        order = [*list(self.DOCUMENTS)[1:], "supporting_document"]
        for name in order:
            label = "Other supporting document" if name == "supporting_document" else self.DOCUMENTS[name].label
            self.fields[name] = forms.FileField(required=False, label=f"{label} (optional)",
                help_text="PDF, JPG or PNG, up to 4 MB.",
                widget=forms.FileInput(attrs={"accept": "application/pdf,image/jpeg,image/png"}))

    def clean(self):
        data = super().clean()
        self.files_to_save = []
        for name, kind in self.DOCUMENTS.items():
            value = data.get(name)
            if value:
                try:
                    content, mime = read_supporting_file(value)
                    self.files_to_save.append((kind, content, mime))
                except forms.ValidationError as error:
                    self.add_error(name, error)
        return data

    def save_documents(self, application):
        for kind, content, mime in self.files_to_save:
            Attachment.objects.create(application=application, kind=kind, data=content, mime=mime)


class ApplicationForm(ConsentMixin, DocumentsMixin, forms.ModelForm):
    CONSENT = ("I am this child's parent or legal guardian. I have read the privacy policy and agree to the school using these details and documents to handle the application.")

    class Meta:
        model = Application
        fields = ["grade", "student_name", "date_of_birth", "gender", "previous_school", "guardian", "father_name",
                  "mother_name", "phone", "email", "occupation", "address"]
        labels = {"grade": "Class applying for", "guardian": "Parent or guardian's name",
                  "email": "Guardian email", "phone": "Guardian contact number", "gender": "Gender (optional)",
                  "previous_school": "Previous school (optional)", "father_name": "Father's name (optional)",
                  "mother_name": "Mother's name (optional)", "occupation": "Guardian's occupation (optional)"}
        widgets = {"date_of_birth": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "address": forms.Textarea(attrs={"rows": 2}),
                   "gender": forms.Select(choices=[("", "Prefer not to say"), ("Female", "Female"), ("Male", "Male"), ("Other", "Other")])}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        grades = list(Grade.objects.filter(show_on_website=True).values_list("name", flat=True))
        if grades:
            current = self.instance.grade
            if current and current not in grades:
                grades.append(current)
            self.fields["grade"] = forms.ChoiceField(label="Class applying for",
                choices=[("", "Choose a class")] + [(name, name) for name in grades])
        self.add_document_fields()
        self.add_consent()

    def clean_date_of_birth(self):
        value = self.cleaned_data["date_of_birth"]
        if value > timezone.localdate():
            raise forms.ValidationError("Enter a date of birth in the past or today.")
        return value

    def clean_phone(self):
        return check_phone(self.cleaned_data["phone"])

    def clean(self):
        data = super().clean()
        if data.get("student_name") and data.get("email") and data.get("date_of_birth"):
            same = Application.objects.filter(student_name__iexact=data["student_name"].strip(), email__iexact=data["email"],
                date_of_birth=data["date_of_birth"], status__in=Application.PENDING).exclude(pk=self.instance.pk)
            if same.exists():
                raise forms.ValidationError("An application with these student details is already being reviewed. Use the "
                                            "tracking page, or contact the school office if you have lost your reference.")
        return data


class EnquiryForm(ConsentMixin, forms.ModelForm):
    CONSENT = "I agree to the school using these details to reply to me."

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.add_consent()

    class Meta:
        model = Enquiry
        fields = ["name", "email", "phone", "message"]
        labels = {"phone": "Phone (optional)"}
        widgets = {"message": forms.Textarea(attrs={"rows": 4, "maxlength": 2500})}

    def clean_phone(self):
        return check_phone(self.cleaned_data["phone"])


class TrackForm(forms.Form):
    reference = forms.RegexField(regex=r"^\s*[A-Fa-f0-9]{24}\s*$", max_length=30, label="Application reference",
                                 error_messages={"invalid": "Enter the 24-character reference on your receipt."})
    email = forms.EmailField(label="Guardian email used on the application")

    def clean_reference(self):
        return self.cleaned_data["reference"].strip().upper()


class TeacherApplicationForm(ConsentMixin, forms.ModelForm):
    CONSENT = "I have read the privacy policy and agree to the school using these details and files to consider my application."

    class Meta:
        model = TeacherApplication
        fields = ["name", "email", "phone", "address", "date_of_birth", "gender", "qualification", "specialization",
                  "experience_years", "previous_school", "subject", "classes", "expected_salary", "statement", "resume", "photo"]
        labels = {"gender": "Gender (optional)", "previous_school": "Previous school (optional)",
                  "expected_salary": "Expected monthly salary in rupees (optional)", "photo": "Photograph (optional)"}
        help_texts = {"subject": "Separate several subjects with commas.", "classes": "For example, Classes 6 to 8.",
                      "resume": "PDF, DOC or DOCX, up to 5 MB.", "photo": "JPG, PNG or WebP, up to 8 MB."}
        widgets = {"date_of_birth": forms.DateInput(attrs={"type": "date"}), "address": forms.Textarea(attrs={"rows": 2}),
                   "statement": forms.Textarea(attrs={"rows": 6, "maxlength": 2000}),
                   "gender": forms.Select(choices=[("", "Prefer not to say"), ("Female", "Female"), ("Male", "Male"), ("Other", "Other")]),
                   "resume": forms.FileInput(attrs={"accept": ".pdf,.doc,.docx"}),
                   "photo": forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("phone", "address", "date_of_birth", "specialization", "classes", "statement", "resume"):
            self.fields[name].required = True
        self.add_consent()

    def clean_phone(self):
        return check_phone(self.cleaned_data["phone"])

    def clean_experience_years(self):
        value = self.cleaned_data["experience_years"]
        if value > 60:
            raise forms.ValidationError("Enter your teaching experience in years.")
        return value

    def clean_date_of_birth(self):
        value = self.cleaned_data["date_of_birth"]
        if value > timezone.localdate() - timedelta(days=18 * 365):
            raise forms.ValidationError("Applicants must be at least 18 years old.")
        return value

    def clean_photo(self):
        value = self.cleaned_data.get("photo")
        return clean_image(value, side=900) if value else value

    def clean(self):
        data = super().clean()
        if data.get("email") and data.get("subject") and TeacherApplication.objects.filter(
                email__iexact=data["email"], subject__iexact=data["subject"].strip(), status__in=TeacherApplication.PENDING).exists():
            raise forms.ValidationError("You already have an open application for this subject. Use the tracking page to follow it.")
        return data
