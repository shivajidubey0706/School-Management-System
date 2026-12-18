from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, RegexValidator
from django.db import models
from django.utils import timezone

from config.storage import clean_image, clean_logo
from .catalog import PAGE_CHOICES

IMAGE_TYPES = FileExtensionValidator(["png", "jpg", "jpeg", "webp"])


def limit_upload(file):
    if file.size > 8 * 1024 * 1024:
        raise ValidationError("Choose a file smaller than 8 MB.")


def check_pdf(file):
    if file.read(5) != b'%PDF-':
        raise ValidationError('Choose a PDF document.')
    file.seek(0)


def check_link(value):
    """Allow this website's own paths and https addresses, never javascript: or similar."""
    if not (value.startswith("https://") or (value.startswith("/") and not value.startswith("//"))):
        raise ValidationError("Start with / for a page on this website, or with https:// for another website.")


def compress(field):
    """Shrink a newly uploaded photograph and strip camera metadata."""
    if field and not field._committed:
        compact = clean_image(field.file)
        field.save(compact.name, compact, save=False)


class Article(models.Model):
    page = models.CharField(max_length=30, choices=PAGE_CHOICES)
    title = models.CharField(max_length=140)
    text = models.TextField(blank=True)
    image = models.ImageField(upload_to="school/images/%Y/%m/", blank=True, validators=[limit_upload, IMAGE_TYPES])
    image_description = models.CharField(max_length=200, blank=True)
    document = models.FileField(upload_to="school/documents/%Y/%m/", blank=True, validators=[limit_upload, FileExtensionValidator(["pdf"]), check_pdf])
    category = models.CharField(max_length=60, blank=True, help_text="For example, Event, Notice, Library or Sports.")
    date = models.DateField(blank=True, null=True, help_text="Event date or date of publication.")
    video_url = models.URLField(blank=True, help_text="Optional link to a school-approved video.")
    priority = models.PositiveSmallIntegerField(default=0, help_text="Higher values appear first.")
    published = models.BooleanField(default=False)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-priority", "-date", "-updated", "-pk"]
        indexes = [models.Index(fields=["page", "published"])]
        verbose_name = "website article"

    def save(self, *args, **kwargs):
        compress(self.image)
        super().save(*args, **kwargs)

    def clean(self):
        if self.image and not self.image_description.strip():
            raise ValidationError({"image_description": "Describe this image for readers using assistive technology."})
        if not any((self.text.strip(), self.image, self.document, self.video_url)):
            raise ValidationError("Add body text, an image, a document or a video.")

    # Words in a title that match a bundled photograph, checked in order.
    STOCK = [("librar", "library"), ("read", "library"), ("computer", "computers"), ("lab", "lab"), ("scien", "lab"), ("play", "playground"),
             ("sport", "playground"), ("game", "playground"), ("music", "music"), ("sing", "music"), ("stage", "stage"), ("drama", "stage"),
             ("hall", "stage"), ("cultur", "stage"), ("art", "art"), ("paint", "art"), ("class", "classroom"), ("campus", "campus"), ("garden", "campus")]

    @property
    def stock_photo(self):
        """Name of an illustrative photograph. Templates use it only while the sample notice is on."""
        title = self.title.lower()
        return next((photo for word, photo in self.STOCK if word in title), "")

    def __str__(self):
        return self.title


class GalleryPhotoManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(page="gallery")


class GalleryPhoto(Article):
    objects = GalleryPhotoManager()

    class Meta:
        proxy = True
        verbose_name = "gallery photo"

    def save(self, *args, **kwargs):
        self.page = "gallery"
        super().save(*args, **kwargs)


class Event(models.Model):
    title = models.CharField(max_length=140)
    category = models.CharField(max_length=60, blank=True, help_text="For example, Sports, Cultural or Academic.")
    description = models.TextField(blank=True)
    starts_on = models.DateField(db_index=True)
    ends_on = models.DateField(null=True, blank=True)
    time = models.TimeField(null=True, blank=True)
    venue = models.CharField(max_length=140, blank=True)
    image = models.ImageField(upload_to="school/events/%Y/%m/", blank=True, validators=[limit_upload, IMAGE_TYPES])
    image_description = models.CharField(max_length=200, blank=True)
    published = models.BooleanField(default=False)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-starts_on", "-pk"]

    @property
    def is_past(self):
        return (self.ends_on or self.starts_on) < timezone.localdate()

    def save(self, *args, **kwargs):
        compress(self.image)
        super().save(*args, **kwargs)

    def clean(self):
        if self.ends_on and self.starts_on and self.ends_on < self.starts_on:
            raise ValidationError({"ends_on": "The end date must not be before the start date."})
        if self.image and not self.image_description.strip():
            raise ValidationError({"image_description": "Describe this image for readers using assistive technology."})

    def __str__(self):
        return self.title


class FAQ(models.Model):
    question = models.CharField(max_length=200)
    answer = models.TextField(max_length=3000)
    keywords = models.CharField(max_length=200, blank=True, help_text="Extra words people may use, separated by commas. Helps the chatbot.")
    order = models.PositiveSmallIntegerField(default=0)
    show_on_website = models.BooleanField(default=True, help_text="List on the FAQ page.")
    use_in_chatbot = models.BooleanField(default=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["order", "pk"]
        verbose_name = "FAQ and chatbot answer"

    def __str__(self):
        return self.question


class Testimonial(models.Model):
    quote = models.TextField(max_length=600)
    name = models.CharField(max_length=120)
    relation = models.CharField(max_length=120, blank=True, help_text="For example, Parent of a Class 5 student.")
    is_sample = models.BooleanField("sample, not a real person", default=False)
    published = models.BooleanField(default=False, help_text="Publish only with the person's consent.")
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "pk"]

    def __str__(self):
        return self.name


class ContactDetails(models.Model):
    address = models.TextField(blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    whatsapp = models.CharField(max_length=20, blank=True, help_text="Number with country code, digits only.")
    office_hours = models.CharField(max_length=200, blank=True, help_text="For example, Monday to Saturday, 9:00 am to 2:00 pm.")
    map_url = models.URLField(blank=True, help_text="Verified Google Maps location.")
    social_url = models.URLField("other social media page", blank=True)
    facebook_url = models.URLField("Facebook page", blank=True)
    instagram_url = models.URLField("Instagram page", blank=True)
    youtube_url = models.URLField("YouTube channel", blank=True)

    class Meta:
        verbose_name = verbose_name_plural = "contact details"

    def clean(self):
        if self.whatsapp and not self.whatsapp.isdecimal():
            raise ValidationError({"whatsapp": "Use digits only, including the country code."})

    def __str__(self):
        return "School contact information"


class SchoolProfile(models.Model):
    """One editable record that supplies the branding and wording on the main website pages."""
    school_name = models.CharField(max_length=100, default="Spantanz Public School")
    short_name = models.CharField(max_length=40, default="Spantanz", help_text="Shown large beside the logo. Usually the first word of the school name.")
    town = models.CharField(max_length=60, default="Orai", help_text="Shown after the school name.")
    logo = models.ImageField(upload_to="school/branding/", blank=True, validators=[limit_upload, IMAGE_TYPES],
                             help_text="Square PNG with a transparent background works best. The built-in crest is used when empty.")
    announcement = models.CharField(max_length=160, blank=True, help_text="One line for the bar at the top of the website. Leave empty to hide the bar.")
    announcement_link = models.CharField(max_length=200, blank=True, validators=[check_link],
                                         help_text="Optional page for the announcement, such as /admissions/ or a full https:// address.")
    tagline = models.CharField(max_length=160, default="Learning with purpose, growing with character.")
    introduction = models.TextField(max_length=400, default="A school community in Orai where curiosity is encouraged, effort is noticed and every child is known by name.")
    about = models.TextField(blank=True)
    vision = models.TextField(blank=True)
    mission = models.TextField(blank=True)
    values = models.TextField(blank=True, help_text="One value per line, as Title: explanation.")
    strengths = models.TextField("why choose our school", blank=True, help_text="One point per line, as Title: explanation.")
    achievements = models.TextField(blank=True, help_text="One achievement per line, as Title: explanation. List only results the school can prove.")
    principal_name = models.CharField(max_length=120, blank=True)
    principal_message = models.TextField(blank=True)
    principal_photo = models.ImageField(upload_to="school/principal/", blank=True, validators=[limit_upload, IMAGE_TYPES])
    number_prefix = models.CharField("prefix for admission and receipt numbers", max_length=8, default="SPS", validators=[
        RegexValidator(r"^[A-Z0-9]{2,8}\Z", "Use 2 to 8 capital letters or digits.")], help_text="Used for new numbers only. Existing numbers never change.")
    school_timings = models.CharField(max_length=200, blank=True)
    admissions_open = models.BooleanField(default=True, help_text="Untick to close the online application form.")
    admissions_notice = models.CharField(max_length=200, default="Online applications are open. Contact the office for seat availability.")
    admission_process = models.TextField(blank=True, help_text="One step per line, as Title: explanation.")
    admission_documents = models.TextField(blank=True, help_text="One document per line.")
    privacy_officer = models.CharField("privacy contact", max_length=120, blank=True, help_text="Name and position of the person who answers privacy questions and complaints.")
    privacy_email = models.EmailField("privacy email", blank=True)
    retention_policy = models.TextField("how long records are kept", blank=True, max_length=2000, help_text="One rule per line, as Record: period. Shown in the privacy policy.")
    privacy_approved_on = models.DateField("privacy policy approved on", null=True, blank=True, help_text="Fill in after the school has read and approved the policy. Until then the policy page says it is awaiting approval.")
    show_sample_notice = models.BooleanField(default=True, help_text="Shows a banner saying the site contains sample content. Untick after the school has approved all text and photographs.")
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = verbose_name_plural = "school profile"

    @classmethod
    def load(cls):
        return cls.objects.first() or cls()

    @staticmethod
    def pairs(text):
        rows = []
        for line in text.splitlines():
            if line.strip():
                title, _, body = line.partition(":")
                rows.append({"title": title.strip(), "body": body.strip()})
        return rows

    @property
    def full_name(self):
        return ", ".join(filter(None, [self.school_name, self.town]))

    @property
    def name_detail(self):
        """The line under the short name, for example "Public School, Orai"."""
        rest = self.school_name.removeprefix(self.short_name).strip() if self.school_name != self.short_name else ""
        return ", ".join(filter(None, [rest, self.town]))

    def save(self, *args, **kwargs):
        compress(self.principal_photo)
        if self.logo and not self.logo._committed:
            compact = clean_logo(self.logo.file)
            self.logo.save(compact.name, compact, save=False)
        super().save(*args, **kwargs)

    def __str__(self):
        return "School profile"
