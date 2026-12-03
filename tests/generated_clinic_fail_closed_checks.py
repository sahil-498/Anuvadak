"""Copied into a generated Clinic project for fail-closed access checks."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import Resolver404, resolve, reverse
from core.models import Appointment, Doctor, Invoice, Patient, Prescription
from core.registry import ROLE_LIST, get_entity


class ClinicFailClosedTests(TestCase):
    def setUp(self):
        self.receptionist = User.objects.create_user('receptionist', password='test')
        self.doctor_user = User.objects.create_user('doctor', password='test')
        self.patient_a = User.objects.create_user('patient-a', password='test', is_staff=True)
        self.patient_b = User.objects.create_user('patient-b', password='test', is_staff=True)
        Group.objects.get_or_create(name='receptionist')[0].user_set.add(self.receptionist)
        Group.objects.get_or_create(name='doctor')[0].user_set.add(self.doctor_user)
        # Even an externally created group with the old role name confers no access.
        Group.objects.get_or_create(name='patient')[0].user_set.add(self.patient_a, self.patient_b)
        self.doctor = Doctor.objects.create(full_name='Doctor Smith', specialty='General Practice', license_no='LIC-1')
        self.client.force_login(self.receptionist)
        for name in ('Alice Confidential', 'Bob Confidential'):
            response = self.client.post(reverse('patient_create'), {'full_name':name, 'date_of_birth':'1990-01-01', 'gender':'Other'})
            self.assertEqual(response.status_code, 302)
        self.record_a = Patient.objects.get(full_name='Alice Confidential')
        self.record_b = Patient.objects.get(full_name='Bob Confidential')
        response = self.client.post(reverse('appointment_create'), {
            'patient':self.record_a.pk, 'doctor':self.doctor.pk, 'scheduled_at':'2026-11-10T10:00',
            'appointment_type':'Consultation', 'status':'Scheduled', 'notes':'Private consultation'})
        self.assertEqual(response.status_code, 302)
        self.appointment = Appointment.objects.get()
        self.client.force_login(self.doctor_user)
        response = self.client.post(reverse('prescription_create'), {
            'appointment':self.appointment.pk, 'medication':'Private medicine', 'dosage':'1',
            'frequency':'Once daily', 'issued_on':'2026-11-10'})
        self.assertEqual(response.status_code, 302)
        self.prescription = Prescription.objects.get()
        self.client.force_login(self.receptionist)
        response = self.client.post(reverse('invoice_create'), {
            'patient':self.record_a.pk, 'amount':'50.00', 'payment_status':'Unpaid', 'issued_on':'2026-11-10'})
        self.assertEqual(response.status_code, 302)
        self.invoice = Invoice.objects.get()

    def test_staff_can_create_read_and_use_related_selectors(self):
        self.client.force_login(self.receptionist)
        self.assertContains(self.client.get(reverse('patient_list')), 'Alice Confidential')
        form = self.client.get(reverse('appointment_create')).context['form']
        self.assertEqual(set(form.fields['patient'].queryset.values_list('pk',flat=True)), {self.record_a.pk,self.record_b.pk})
        self.client.force_login(self.doctor_user)
        self.assertContains(self.client.get(reverse('appointment_detail',args=[self.appointment.pk])), 'Private consultation')
        self.assertEqual(self.client.get(reverse('patient_update',args=[self.record_a.pk])).status_code, 200)
        form = self.client.get(reverse('prescription_create')).context['form']
        self.assertIn(self.appointment, list(form.fields['appointment'].queryset))
        self.assertEqual(self.client.get(reverse('invoice_detail',args=[self.invoice.pk])).status_code, 200)
        # Doctor has read/update, not create, on appointments.
        self.assertRedirects(self.client.post(reverse('appointment_create'), {}), reverse('dashboard'))

    def test_both_patient_accounts_are_denied_all_record_paths(self):
        self.assertNotIn('patient', ROLE_LIST)
        records = [('doctor',self.doctor),('patient',self.record_a),('patient',self.record_b),
                   ('appointment',self.appointment),('prescription',self.prescription),('invoice',self.invoice)]
        for user in (self.patient_a,self.patient_b):
            self.client.force_login(user)
            dashboard = self.client.get(reverse('dashboard'))
            self.assertNotContains(dashboard, 'Alice Confidential')
            self.assertNotContains(dashboard, 'Bob Confidential')
            for name, obj in records:
                for url in (reverse(name+'_list')+'?q=Alice', reverse(name+'_detail',args=[obj.pk]),
                            reverse(name+'_update',args=[obj.pk]), reverse(name+'_delete',args=[obj.pk]),
                            reverse(name+'_create')):
                    self.assertRedirects(self.client.get(url), reverse('dashboard'))
                self.assertRedirects(self.client.post(reverse(name+'_update',args=[obj.pk]), {}), reverse('dashboard'))
            # Staff-marked users cannot use Django admin to bypass entity checks.
            self.assertEqual(self.client.get(reverse('admin:core_patient_changelist')).status_code, 403)
            self.assertEqual(self.client.get(reverse('admin:core_appointment_change',args=[self.appointment.pk])).status_code, 403)

    def test_no_clinic_report_or_record_export_routes_are_exposed(self):
        from core.report_specs import REPORTS
        self.assertEqual(REPORTS, [])
        for path in ('/reports/clinic-records/', '/export/', '/patient/export/', '/patient/export.csv'):
            with self.assertRaises(Resolver404): resolve(path)
