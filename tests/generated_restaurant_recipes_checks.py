"""Generated recipe entry, validation and kitchen permissions."""
from decimal import Decimal
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from core.models import Ingredient, Recipe, RecipeIngredient


class RestaurantRecipesTests(TestCase):
    def test_recipe_ingredients_validation_and_edit_denial(self):
        chef = User.objects.create_user('chef', password='test')
        manager = User.objects.create_user('manager', password='test')
        Group.objects.create(name='chef').user_set.add(chef)
        Group.objects.create(name='kitchen_manager').user_set.add(manager)
        ingredient = Ingredient.objects.create(name='Rice', unit='grams')
        self.client.force_login(chef)
        self.assertEqual(self.client.post(reverse('recipe_create'), {'name':'Rice bowl', 'instructions':'Cook rice.'}).status_code, 302)
        recipe = Recipe.objects.get()
        data = {'recipe': recipe.pk, 'ingredient': ingredient.pk, 'quantity': '0'}
        self.assertContains(self.client.post(reverse('recipeingredient_create'), data), 'Quantity must be at least 0.01.')
        self.assertFalse(RecipeIngredient.objects.exists())
        data['quantity'] = '125.50'
        self.assertEqual(self.client.post(reverse('recipeingredient_create'), data).status_code, 302)
        line = RecipeIngredient.objects.get()
        self.client.post(reverse('recipeingredient_create'), data)
        self.assertEqual(RecipeIngredient.objects.count(), 1)
        denied = self.client.post(reverse('recipeingredient_update', args=[line.pk]), {**data, 'quantity':'200.00'}, follow=True)
        self.assertContains(denied, "You don&#x27;t have permission to do that.", html=False)
        line.refresh_from_db(); self.assertEqual(line.quantity, Decimal('125.50'))
        self.client.force_login(manager)
        self.assertEqual(self.client.post(reverse('recipeingredient_update', args=[line.pk]), {**data, 'quantity':'200.00'}).status_code, 302)
        line.refresh_from_db(); self.assertEqual(line.quantity, Decimal('200.00'))
        outsider = User.objects.create_user('outsider', password='test')
        self.client.force_login(outsider)
        for url in (reverse('recipe_list'), reverse('recipe_detail', args=[recipe.pk])):
            self.assertContains(self.client.get(url, follow=True), "You don&#x27;t have permission to do that.", html=False)
