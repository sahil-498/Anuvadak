"""
core/models.py
==============
Django models for the LibraryManager spec.

Foreign keys use string references ("core.Book") so the order of class
definitions doesn't matter.

Field types are mapped from the spec:
  text        → CharField(max_length=255)
  longtext    → TextField
  integer     → IntegerField
  decimal     → DecimalField(max_digits=14, decimal_places=4)
  boolean     → BooleanField(default=False)
  date        → DateField
  datetime    → DateTimeField
  choice      → CharField with choices
  foreignkey  → ForeignKey
"""
from django.db import models


class Author(models.Model):
    full_name = models.CharField(max_length=255)
    nationality = models.CharField(max_length=255, blank=True, default="")
    birth_year = models.IntegerField(null=True, blank=True)

    class Meta:
        ordering = ["full_name"]
        verbose_name = "Author"
        verbose_name_plural = "Authors"

    def __str__(self) -> str:
        return self.full_name


class Book(models.Model):
    GENRE_CHOICES = [
        ("Fiction", "Fiction"),
        ("Non-Fiction", "Non-Fiction"),
        ("Science", "Science"),
        ("History", "History"),
        ("Biography", "Biography"),
        ("Children", "Children"),
    ]

    title = models.CharField(max_length=255)
    isbn = models.CharField(max_length=255, unique=True)
    genre = models.CharField(max_length=50, choices=GENRE_CHOICES, blank=True, default="")
    author = models.ForeignKey(
        "core.Author",
        on_delete=models.PROTECT,
        related_name="books",
    )
    published_on = models.DateField(null=True, blank=True)
    description = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["title"]
        verbose_name = "Book"
        verbose_name_plural = "Books"

    def __str__(self) -> str:
        return self.title


class Member(models.Model):
    MEMBERSHIP_TYPE_CHOICES = [
        ("Standard", "Standard"),
        ("Premium", "Premium"),
        ("Student", "Student"),
    ]

    full_name = models.CharField(max_length=255)
    email = models.CharField(max_length=255, unique=True)
    membership_type = models.CharField(max_length=50, choices=MEMBERSHIP_TYPE_CHOICES)
    joined_on = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["full_name"]
        verbose_name = "Member"
        verbose_name_plural = "Members"

    def __str__(self) -> str:
        return self.full_name


class Loan(models.Model):
    book = models.ForeignKey(
        "core.Book",
        on_delete=models.PROTECT,
        related_name="loans",
    )
    borrower = models.ForeignKey(
        "core.Member",
        on_delete=models.PROTECT,
        related_name="loans",
    )
    loaned_on = models.DateField()
    due_on = models.DateField()
    returned = models.BooleanField(default=False)

    class Meta:
        ordering = ["-loaned_on"]
        verbose_name = "Loan"
        verbose_name_plural = "Loans"

    def __str__(self) -> str:
        return f"{self.book} → {self.borrower} ({self.loaned_on})"
