from decimal import Decimal
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Instrument, ReferenceStandard, Calibration

class CalibrationTests(TestCase):
    def test_calibration_dates_and_staff_permissions(self):
        technician=User.objects.create_user('technician',password='test')
        manager=User.objects.create_user('manager',password='test')
        Group.objects.create(name='calibration_technician').user_set.add(technician)
        Group.objects.create(name='calibration_manager').user_set.add(manager)
        instrument=Instrument.objects.create(asset_number='CAL-1',name='Gauge')
        standard=ReferenceStandard.objects.create(name='Reference gauge',unit='bar')
        data={'instrument':instrument.pk,'standard':standard.pk,'performed_on':'2026-02-01',
              'next_due':'2026-01-01','measurement':'1.25','result':'pass'}
        self.client.force_login(technician)
        self.assertContains(self.client.post(reverse('calibration_create'),data),'Next due date must not precede the calibration date.')
        self.assertFalse(Calibration.objects.exists())
        data['next_due']='2027-02-01'
        self.assertEqual(self.client.post(reverse('calibration_create'),data).status_code,302)
        item=Calibration.objects.get()
        response=self.client.post(reverse('calibration_update',args=[item.pk]),{**data,'measurement':'3.00'},follow=True)
        self.assertContains(response,"You don&#x27;t have permission to do that.",html=False)
        item.refresh_from_db(); self.assertEqual(item.measurement,Decimal('1.25'))
        self.client.force_login(manager)
        self.assertEqual(self.client.post(reverse('calibration_update',args=[item.pk]),{**data,'measurement':'3.00'}).status_code,302)
        item.refresh_from_db(); self.assertEqual(item.measurement,Decimal('3.00'))
        outsider=User.objects.create_user('outsider',password='test'); self.client.force_login(outsider)
        for url in (reverse('calibration_list'),reverse('calibration_detail',args=[item.pk])):
            self.assertContains(self.client.get(url,follow=True),"You don&#x27;t have permission to do that.",html=False)
