from django.contrib.auth import views as auth
from django.urls import path, reverse_lazy
from . import views

app_name = 'records'
urlpatterns = [
    path('', views.home, name='home'),
    path('login/', auth.LoginView.as_view(template_name='records/login.html', next_page=reverse_lazy('records:home')), name='login'),
    path('logout/', auth.LogoutView.as_view(next_page=reverse_lazy('records:login')), name='logout'),
    path('register/', views.register, name='register'),
    path('password/', auth.PasswordChangeView.as_view(template_name='records/password.html', success_url=reverse_lazy('records:password_done')), name='password'),
    path('password/done/', auth.PasswordChangeDoneView.as_view(template_name='records/password_message.html',
        extra_context={'heading': 'Password changed', 'text': 'Use your new password the next time you sign in.'}), name='password_done'),
    path('set-password/<uidb64>/<token>/', auth.PasswordResetConfirmView.as_view(template_name='records/password.html',
        success_url=reverse_lazy('records:password_ready')), name='set_password'),
    path('set-password/ready/', auth.PasswordResetCompleteView.as_view(template_name='records/password_message.html',
        extra_context={'heading': 'Password saved', 'text': 'You can now sign in with your username and new password.'}), name='password_ready'),
    path('forgot-password/', views.forgot_password, name='forgot'),
    path('profile/', views.profile, name='profile'),
    path('announcements/', views.notice_list, name='notices'),
    path('notifications/', views.notifications, name='notifications'),
    path('files/<int:pk>/', views.shared_document, name='shared_document'),
    path('homework/<int:pk>/file/', views.homework_file, name='homework_file'),
    path('student/<int:pk>/', views.student, name='student'),
    path('student/<int:pk>/report/<int:result>/', views.report_card, name='report_card'),
    path('student/<int:pk>/<str:section>/', views.student, name='student_section'),
    path('document/<int:pk>/', views.download, name='download'),
    path('receipt/<int:pk>/', views.receipt, name='receipt'),
    path('fee/<int:pk>/pay/', views.pay, name='pay'),
    path('payments/return/', views.payment_return, name='payment_return'),
    path('payments/webhook/', views.payment_webhook, name='payment_webhook'),
    path('timetable/', views.timetable, name='timetable'),
    path('class/<int:pk>/', views.classroom, name='classroom'),
    path('class/<int:pk>/register/', views.register_sheet, name='register_sheet'),
    path('class/<int:pk>/marks/<int:paper>/', views.marks_sheet, name='marks_sheet'),
    path('class/<int:pk>/<str:kind>/add/', views.edit, name='add'),
    path('class/<int:pk>/<str:kind>/<int:item>/', views.edit, name='edit'),
    path('class/<int:pk>/<str:kind>/<int:item>/delete/', views.remove, name='delete'),
]
