from django.test import TestCase
from django.urls import reverse
from django.contrib.auth.models import User
from core.models import Author, Book

class PaginationAndSearchTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_superuser(username="adminuser", password="pw")
        self.author = Author.objects.create(full_name="Test Author")
        
        # Create 25 books (PAGE_SIZE is 20)
        for i in range(25):
            Book.objects.create(title=f"Test Book {i}", isbn=f"ISBN-{i}", author=self.author)

    def test_book_list_pagination(self):
        self.client.force_login(self.admin_user)
        response = self.client.get(reverse("book_list"))
        
        self.assertEqual(response.status_code, 200)
        
        # Check context
        self.assertTrue(response.context["is_paginated"])
        self.assertEqual(len(response.context["object_list"]), 20)
        
        # Go to page 2
        response_p2 = self.client.get(reverse("book_list") + "?page=2")
        self.assertEqual(response_p2.status_code, 200)
        self.assertEqual(len(response_p2.context["object_list"]), 5)

    def test_book_search(self):
        self.client.force_login(self.admin_user)
        
        # Make one book that uniquely matches
        Book.objects.create(title="Unique Harry Potter", isbn="HP-123", author=self.author)
        
        response = self.client.get(reverse("book_list") + "?q=Harry")
        self.assertEqual(response.status_code, 200)
        
        objects = response.context["object_list"]
        self.assertEqual(len(objects), 1)
        self.assertEqual(objects[0].title, "Unique Harry Potter")
