from django import forms
from django.contrib import admin
from . import models


class DocumentForm(forms.ModelForm):
    upload = forms.FileField(required=False, help_text='PDF only, up to 5 MB.')
    class Meta:
        model = models.Document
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


@admin.register(models.Document)
class DocumentAdmin(admin.ModelAdmin):
    form = DocumentForm
    list_display = ['title', 'student']
    search_fields = ['title', 'student__admission_number']


@admin.register(models.Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = ['user', 'classroom', 'admission_number']
    search_fields = ['admission_number', 'user__username', 'user__last_name']
    list_filter = ['classroom']
    filter_horizontal = ['guardians']


for model, columns in [
    (models.Classroom, ['name', 'section']), (models.Subject, ['name']),
    (models.Attendance, ['student','date','status']), (models.Result, ['student','subject','assessment','marks','out_of']),
    (models.Assignment, ['title','classroom','subject','due_date']), (models.Timetable, ['classroom','weekday','starts','ends','subject']),
    (models.Notice, ['title','classroom','published']), (models.Fee, ['student','description','amount','due_date']),
    (models.Payment, ['reference','fee','amount','mode','received']), (models.Grade, ['name','order','show_on_website']),
    (models.StaffMember, ['name','designation','active']), (models.TeachingAssignment, ['teacher','classroom','subject']),
    (models.Exam, ['name','starts_on','published']), (models.ExamPaper, ['exam','classroom','subject','date']),
    (models.FeeStructure, ['name','grade','amount','active']),
    (models.Teacher, ['user','employee_code']), (models.Guardian, ['user','phone'])
]:
    admin.site.register(model, type(model.__name__+'Admin',(admin.ModelAdmin,),{'list_display':columns, 'list_per_page':30,
        'exclude': ['attachment'] if model is models.Assignment else None}))
