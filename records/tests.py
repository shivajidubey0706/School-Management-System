from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Attendance, Classroom, Document, Student, Subject


class RecordsAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.teacher, cls.parent, cls.child, cls.other = [users.create_user(username=n) for n in ('teacher','parent','child','other')]
        cls.room = Classroom.objects.create(name='Class 4',section='A')
        cls.room.teachers.add(cls.teacher)
        cls.second = Classroom.objects.create(name='Class 4',section='B')
        cls.schoolchild = Student.objects.create(user=cls.child,classroom=cls.room,admission_number='A1')
        cls.schoolchild.guardians.add(cls.parent)
        cls.stranger = Student.objects.create(user=cls.other,classroom=cls.second,admission_number='A2')
        cls.subject = Subject.objects.create(name='English')
        cls.doc = Document.objects.create(student=cls.schoolchild,title='Grade card',pdf=b'%PDF-1.7')

    def test_student_and_parent_scope(self):
        for account in [self.child,self.parent]:
            self.client.force_login(account)
            self.assertEqual(self.client.get(reverse('records:student',args=[self.schoolchild.pk])).status_code,200)
            self.assertEqual(self.client.get(reverse('records:student',args=[self.stranger.pk])).status_code,404)
            self.assertEqual(self.client.get(reverse('records:download',args=[self.doc.pk])).content,b'%PDF-1.7')
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse('records:download',args=[self.doc.pk])).status_code,404)

    def test_teacher_can_manage_assigned_roster(self):
        self.client.force_login(self.teacher)
        clsurl = reverse('records:classroom',args=[self.room.pk])
        self.assertContains(self.client.get(clsurl),'Class 4')
        self.assertEqual(self.client.get(reverse('records:classroom',args=[self.second.pk])).status_code,404)
        url = reverse('records:add',args=[self.room.pk,'attendance'])
        self.client.post(url,{'student':self.stranger.pk,'date':'2026-01-22','status':'P'})
        self.assertFalse(Attendance.objects.exists())
        response = self.client.post(url,{'student':self.schoolchild.pk,'date':'2026-01-22','status':'P'})
        self.assertRedirects(response,clsurl)
        row = Attendance.objects.get()
        self.client.post(reverse('records:edit',args=[self.room.pk,'attendance',row.pk]),{'student':self.schoolchild.pk,'date':'2026-01-22','status':'A'})
        row.refresh_from_db()
        self.assertEqual(row.status,'A')
        url = reverse('records:delete',args=[self.room.pk,'attendance',row.pk])
        self.assertEqual(self.client.get(url).status_code,405)
        self.client.post(url,{'confirm':'yes'})
        self.assertFalse(Attendance.objects.exists())

    def test_homework_results_and_login(self):
        self.assertRedirects(self.client.get(reverse('records:home')),'/portal/login/?next=/portal/')
        self.client.force_login(self.teacher)
        for kind,data in [
            ('homework', {'subject':self.subject.pk,'title':'Reading','instructions':'Read chapter two','due_date':'2026-12-18'}),
            ('results',{'student':self.schoolchild.pk,'subject':self.subject.pk,'assessment':'Term 1','marks':8,'out_of':10})
        ]:
            self.assertRedirects(self.client.post(reverse('records:add',args=[self.room.pk,kind]),data),reverse('records:classroom',args=[self.room.pk]))
        self.client.force_login(self.child)
        response=self.client.get(reverse('records:student',args=[self.schoolchild.pk]))
        self.assertContains(response,'Read chapter two')
        self.assertContains(response,'Term 1')
        self.assertEqual(self.client.get(reverse('records:classroom',args=[self.room.pk])).status_code,404)
