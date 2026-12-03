"""Generated Clinic patient-binding and read-scope checks."""
from django.contrib.auth.models import Group, User
from django.test import Client, TestCase
from django.urls import reverse
from core.models import Patient, Doctor, Appointment, Prescription, Invoice

class ClinicAccountScopeTests(TestCase):
    def setUp(self):
        self.admin=User.objects.create_superuser('root',password='test',email='root@example.test')
        self.staff=User.objects.create_user('reception',password='test',is_staff=True)
        self.a=User.objects.create_user('a',password='test',is_staff=True)
        self.b=User.objects.create_user('b',password='test',is_staff=True)
        self.unlinked=User.objects.create_user('unlinked',password='test')
        Group.objects.get_or_create(name='receptionist')[0].user_set.add(self.staff)
        Group.objects.get_or_create(name='patient')[0].user_set.add(self.a,self.b,self.unlinked)
        self.doctor=Doctor.objects.create(full_name='Doctor',specialty='General Practice',license_no='LIC-1')
        self.client.force_login(self.staff)
        for name in ['Alice Private','Bob Private']:
            self.assertEqual(self.client.post(reverse('patient_create'),{'full_name':name,'date_of_birth':'1990-01-01','gender':'Other','appforge_account':self.a.pk}).status_code,302)
        self.pa=Patient.objects.get(full_name='Alice Private'); self.pb=Patient.objects.get(full_name='Bob Private')
        self.assertIsNone(self.pa.appforge_account_id)
        for patient in (self.pa,self.pb):
            self.assertEqual(self.client.post(reverse('appointment_create'),{'patient':patient.pk,'doctor':self.doctor.pk,'scheduled_at':'2026-12-01T10:00','appointment_type':'Consultation','status':'Scheduled','notes':patient.full_name+' note'}).status_code,302)
            self.assertEqual(self.client.post(reverse('invoice_create'),{'patient':patient.pk,'amount':'50.00','payment_status':'Unpaid','issued_on':'2026-12-01'}).status_code,302)
        for appointment in Appointment.objects.all():
            Prescription.objects.create(appointment=appointment,medication=appointment.patient.full_name+' medicine',dosage='1',frequency='Once daily',issued_on='2026-12-01')
        self.client.force_login(self.admin)
        for patient,user in [(self.pa,self.a),(self.pb,self.b)]:
            response=self.client.post(reverse('admin:core_patient_change',args=[patient.pk]),{'full_name':patient.full_name,'date_of_birth':'1990-01-01','gender':'Other','appforge_account':user.pk,'_save':'Save'})
            self.assertEqual(response.status_code,302, getattr(response,'context',None) and str(response.context.get('adminform')))
            patient.refresh_from_db(); self.assertEqual(patient.appforge_account_id,user.pk)
        # Each account uses its own browser; admin flash messages are not patient data.
        self.client=Client()

    def test_patient_reads_only_bound_records_on_lists_search_and_urls(self):
        for user,own,other in [(self.a,self.pa,self.pb),(self.b,self.pb,self.pa)]:
            self.client=Client()
            self.client.force_login(user)
            records=[('patient',own,other),('appointment',Appointment.objects.get(patient=own),Appointment.objects.get(patient=other)),
                     ('invoice',Invoice.objects.get(patient=own),Invoice.objects.get(patient=other)),
                     ('prescription',Prescription.objects.get(appointment__patient=own),Prescription.objects.get(appointment__patient=other))]
            for name,good,bad in records:
                response=self.client.get(reverse(name+'_list'))
                self.assertEqual(response.status_code,200)
                self.assertIn(good,list(response.context['object_list']))
                self.assertNotIn(bad,list(response.context['object_list']))
                self.assertNotContains(response,other.full_name)
                detail=self.client.get(reverse(name+'_detail',args=[good.pk]))
                self.assertEqual(detail.status_code,200)
                self.assertNotContains(detail,other.full_name)
                self.assertEqual(self.client.get(reverse(name+'_detail',args=[bad.pk])).status_code,404)
                self.assertNotIn(bad,list(self.client.get(reverse(name+'_list')+'?q='+other.full_name.split()[0]).context['object_list']))
                self.assertRedirects(self.client.post(reverse(name+'_update',args=[good.pk]),{}),reverse('dashboard'))
                self.assertRedirects(self.client.post(reverse(name+'_delete',args=[good.pk]),{}),reverse('dashboard'))
            response=self.client.get(reverse('admin:core_patient_change',args=[other.pk]))
            self.assertIn(response.status_code,(302,403,404))
            self.assertNotContains(response,other.full_name,status_code=response.status_code)

    def test_unlinked_account_sees_no_records(self):
        self.client.force_login(self.unlinked)
        for name in ('patient','appointment','invoice','prescription'):
            response=self.client.get(reverse(name+'_list'))
            self.assertEqual(response.status_code,200)
            self.assertEqual(list(response.context['object_list']),[])
        self.assertEqual(self.client.get(reverse('patient_detail',args=[self.pa.pk])).status_code,404)

    def test_staff_messages_do_not_follow_a_logged_out_account(self):
        self.client.force_login(self.admin)
        response=self.client.post(reverse('admin:core_patient_change',args=[self.pb.pk]),{'full_name':'Bob Private','date_of_birth':'1990-01-01','gender':'Other','appforge_account':self.b.pk,'_save':'Save'})
        self.assertEqual(response.status_code,302)
        self.assertFalse(self.client.cookies.get('messages') and self.client.cookies['messages'].value)
        self.client.post(reverse('logout'))
        self.client.force_login(self.a)
        self.assertNotContains(self.client.get(reverse('patient_list')),self.pb.full_name)

    def test_non_superusers_cannot_change_bindings(self):
        for user in (self.staff,self.a,self.b):
            self.client.force_login(user)
            self.client.post(reverse('patient_update',args=[self.pa.pk]),{'full_name':'Alice Private','date_of_birth':'1990-01-01','gender':'Other','appforge_account':self.b.pk})
            self.pa.refresh_from_db(); self.assertEqual(self.pa.appforge_account_id,self.a.pk)
            self.client.post(reverse('admin:core_patient_change',args=[self.pa.pk]),{'full_name':'Alice Private','date_of_birth':'1990-01-01','gender':'Other','appforge_account':self.b.pk,'_save':'Save'})
            self.pa.refresh_from_db(); self.assertEqual(self.pa.appforge_account_id,self.a.pk)

    def test_duplicate_binding_rejected_and_staff_can_use_selectors(self):
        self.client.force_login(self.admin)
        response=self.client.post(reverse('admin:core_patient_change',args=[self.pb.pk]),{'full_name':'Bob Private','date_of_birth':'1990-01-01','gender':'Other','appforge_account':self.a.pk,'_save':'Save'})
        self.assertEqual(response.status_code,200)
        self.pb.refresh_from_db(); self.assertEqual(self.pb.appforge_account_id,self.b.pk)
        self.client.force_login(self.staff)
        choices=self.client.get(reverse('appointment_create')).context['form'].fields['patient'].queryset
        self.assertEqual(set(choices.values_list('pk',flat=True)),{self.pa.pk,self.pb.pk})
