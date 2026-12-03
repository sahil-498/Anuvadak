from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Room, Claimant, FoundItem

class LostAndFoundTests(TestCase):
    def test_return_requires_claimant_and_authorized_manager(self):
        receptionist=User.objects.create_user('reception',password='test')
        manager=User.objects.create_user('manager',password='test')
        Group.objects.create(name='receptionist').user_set.add(receptionist)
        Group.objects.create(name='hotel_manager').user_set.add(manager)
        room=Room.objects.create(number='101')
        claimant=Claimant.objects.create(name='Sample claimant')
        self.client.force_login(receptionist)
        data={'description':'Blue umbrella','found_on':'2026-01-01','room':room.pk}
        self.assertEqual(self.client.post(reverse('founditem_create'),data).status_code,302)
        item=FoundItem.objects.get()
        def action(revision): return self.client.post(reverse('founditem_transition',kwargs={'pk':item.pk,'action':'record_return'}),{'revision':revision})
        action(0); item.refresh_from_db(); self.assertEqual((item.status,item.appforge_revision),('found',0))
        self.client.force_login(manager)
        response=action(0); self.assertRedirects(response,reverse('founditem_detail',args=[item.pk]))
        item.refresh_from_db(); self.assertEqual((item.status,item.appforge_revision),('found',0))
        self.assertEqual(self.client.post(reverse('founditem_update',args=[item.pk]),{**data,'claimant':claimant.pk}).status_code,302)
        action(1); item.refresh_from_db(); self.assertEqual((item.status,item.appforge_revision),('returned',2))
        action(2); item.refresh_from_db(); self.assertEqual((item.status,item.appforge_revision),('returned',2))
        self.client.post(reverse('founditem_update',args=[item.pk]),{**data,'description':'Changed','claimant':claimant.pk})
        item.refresh_from_db(); self.assertEqual(item.description,'Blue umbrella')
        outsider=User.objects.create_user('outsider',password='test'); self.client.force_login(outsider)
        for url in (reverse('claimant_list'),reverse('founditem_detail',args=[item.pk])):
            self.assertContains(self.client.get(url,follow=True),"You don&#x27;t have permission to do that.",html=False)
