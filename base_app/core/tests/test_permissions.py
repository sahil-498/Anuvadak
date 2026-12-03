from django.test import TestCase
from django.urls import reverse
from django.contrib.auth.models import User, Group
from core.models import Author, Book, Member, Loan

class PermissionsTests(TestCase):
    def setUp(self):
        self.norole_user = User.objects.create_user(username="norole", password="pw")
        
        self.member_group = Group.objects.create(name="member")
        self.member_user = User.objects.create_user(username="memberuser", password="pw")
        self.member_user.groups.add(self.member_group)
        
        self.librarian_group = Group.objects.create(name="librarian")
        self.librarian_user = User.objects.create_user(username="libuser", password="pw")
        self.librarian_user.groups.add(self.librarian_group)
        
        self.admin_group = Group.objects.create(name="admin")
        self.admin_user = User.objects.create_superuser(username="adminuser", password="pw")
        
        # Create some objects for detail/update/delete urls
        self.author = Author.objects.create(full_name="Test Author")
        self.book = Book.objects.create(title="Test Book", isbn="123", author=self.author)
        self.member = Member.objects.create(full_name="Test Member", email="test@test.com", membership_type="Standard")

    def test_no_role_user_redirects_on_all_entities(self):
        self.client.force_login(self.norole_user)
        # Should redirect to dashboard because of permission mixin
        response = self.client.get(reverse("book_list"))
        self.assertRedirects(response, reverse("dashboard"))
        
        response = self.client.get(reverse("book_detail", kwargs={"pk": self.book.pk}))
        self.assertRedirects(response, reverse("dashboard"))

    def test_member_can_list_and_view_but_not_edit(self):
        self.client.force_login(self.member_user)
        
        # List Book works (returns 200)
        response = self.client.get(reverse("book_list"))
        self.assertEqual(response.status_code, 200)
        
        # Detail Book works
        response = self.client.get(reverse("book_detail", kwargs={"pk": self.book.pk}))
        self.assertEqual(response.status_code, 200)
        
        # Create Book redirects
        response = self.client.get(reverse("book_create"))
        self.assertRedirects(response, reverse("dashboard"))
        
        # Edit Book redirects
        response = self.client.get(reverse("book_update", kwargs={"pk": self.book.pk}))
        self.assertRedirects(response, reverse("dashboard"))
        
        # Delete Book redirects
        response = self.client.post(reverse("book_delete", kwargs={"pk": self.book.pk}))
        self.assertRedirects(response, reverse("dashboard"))

    def test_librarian_can_edit_books_but_not_delete_members(self):
        self.client.force_login(self.librarian_user)
        
        # Create Book works (Librarian has CRUD on Book)
        response = self.client.get(reverse("book_create"))
        self.assertEqual(response.status_code, 200)
        
        # Delete Member redirects (Librarian has RU on Member)
        response = self.client.get(reverse("member_delete", kwargs={"pk": self.member.pk}))
        self.assertRedirects(response, reverse("dashboard"))

    def test_admin_can_do_everything(self):
        self.client.force_login(self.admin_user)
        
        # Can view list
        response = self.client.get(reverse("book_list"))
        self.assertEqual(response.status_code, 200)
        
        # Can view delete page for member
        response = self.client.get(reverse("member_delete", kwargs={"pk": self.member.pk}))
        self.assertEqual(response.status_code, 200)
