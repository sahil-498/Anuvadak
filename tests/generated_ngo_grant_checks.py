from decimal import Decimal
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Funder, Program, GrantApplication

class GrantApplicationTests(TestCase):
    def test_application_review_and_writer_isolation(self):
        first=User.objects.create_user('writer_a',password='test')
        second=User.objects.create_user('writer_b',password='test')
        manager=User.objects.create_user('manager',password='test')
        Group.objects.create(name='grant_writer').user_set.add(first,second)
        Group.objects.create(name='grants_manager').user_set.add(manager)
        funder=Funder.objects.create(name='Funder')
        program=Program.objects.create(name='Program')
        data={'funder':funder.pk,'program':program.pk,'amount':'0','currency':'INR','deadline':'2026-12-01','purpose':'Local program'}
        self.client.force_login(first)
        self.assertContains(self.client.post(reverse('grantapplication_create'),data),'Amount must be at least 0.01.')
        self.assertFalse(GrantApplication.objects.exists())
        data['amount']='100.00'
        self.assertEqual(self.client.post(reverse('grantapplication_create'),data).status_code,302)
        item=GrantApplication.objects.get()
        def action(name,revision):
            return self.client.post(reverse('grantapplication_transition',kwargs={'pk':item.pk,'action':name}),{'revision':revision})
        self.client.force_login(manager); action('approve_submission',0)
        item.refresh_from_db(); self.assertEqual((item.status,item.appforge_revision),('draft',0))
        self.client.force_login(second)
        self.assertNotIn(item,list(self.client.get(reverse('grantapplication_list')).context['object_list']))
        self.assertNotIn(item,list(self.client.get(reverse('grantapplication_list'),{'q':'Local program'}).context['object_list']))
        self.assertEqual(self.client.get(reverse('grantapplication_detail',args=[item.pk])).status_code,404)
        self.assertEqual(action('submit',0).status_code,404)
        self.client.force_login(first); action('submit',0)
        item.refresh_from_db(); self.assertEqual((item.status,item.appforge_revision),('submitted',1))
        self.client.post(reverse('grantapplication_update',args=[item.pk]),{**data,'amount':'999.00'})
        item.refresh_from_db(); self.assertEqual(item.amount,Decimal('100.00'))
        action('approve_submission',1)
        item.refresh_from_db(); self.assertEqual((item.status,item.appforge_revision),('submitted',1))
        self.client.force_login(manager); action('approve_submission',0)
        item.refresh_from_db(); self.assertEqual((item.status,item.appforge_revision),('submitted',1))
        action('approve_submission',1)
        item.refresh_from_db(); self.assertEqual((item.status,item.appforge_revision),('approved_for_submission',2))
