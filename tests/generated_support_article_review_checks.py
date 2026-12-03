"""Generated support article review and staff permission checks."""
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Article, Tag, ArticleTag


class SupportArticleReviewTests(TestCase):
    def test_review_publication_and_direct_denials(self):
        contributor = User.objects.create_user('contributor', password='test')
        manager = User.objects.create_user('manager', password='test')
        Group.objects.create(name='contributor').user_set.add(contributor)
        Group.objects.create(name='knowledge_manager').user_set.add(manager)
        tag = Tag.objects.create(name='Password help')
        self.client.force_login(contributor)
        data = {'title': 'Reset guidance', 'body': 'Contact support.'}
        self.assertEqual(self.client.post(reverse('article_create'), data).status_code, 302)
        article = Article.objects.get()
        tag_data = {'article': article.pk, 'tag': tag.pk}
        self.assertEqual(self.client.post(reverse('articletag_create'), tag_data).status_code, 302)
        self.client.post(reverse('articletag_create'), tag_data)
        self.assertEqual(ArticleTag.objects.count(), 1)
        def transition(action, revision):
            return self.client.post(reverse('article_transition', kwargs={'pk': article.pk, 'action': action}), {'revision': revision})
        transition('publish', 0)
        article.refresh_from_db(); self.assertEqual((article.status, article.appforge_revision), ('draft', 0))
        self.client.force_login(manager)
        transition('publish', 0)
        article.refresh_from_db(); self.assertEqual((article.status, article.appforge_revision), ('draft', 0))
        self.client.force_login(contributor)
        transition('submit', 0)
        article.refresh_from_db(); self.assertEqual((article.status, article.appforge_revision), ('submitted', 1))
        self.client.post(reverse('article_update', args=[article.pk]), {**data, 'body': 'Changed'})
        article.refresh_from_db(); self.assertEqual(article.body, 'Contact support.')
        transition('publish', 1)
        article.refresh_from_db(); self.assertEqual((article.status, article.appforge_revision), ('submitted', 1))
        self.client.force_login(manager)
        transition('publish', 0)
        article.refresh_from_db(); self.assertEqual((article.status, article.appforge_revision), ('submitted', 1))
        transition('publish', 1)
        article.refresh_from_db(); self.assertEqual((article.status, article.appforge_revision), ('published', 2))
        outsider = User.objects.create_user('outsider', password='test'); self.client.force_login(outsider)
        for url in (reverse('article_list'), reverse('article_detail', args=[article.pk])):
            self.assertContains(self.client.get(url, follow=True), "You don&#x27;t have permission to do that.", html=False)
