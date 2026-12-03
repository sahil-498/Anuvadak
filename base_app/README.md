# LibraryManager – Reference Django Project

This is a hand-written reference Django project generated from the `library.json` app specification. It is the canonical example that the AppForge code generator will turn into Jinja2 templates.

---

## Project Layout

```
base_app/
├── config/          # Django project package (settings, urls, wsgi, asgi)
├── core/            # The single app — models, views, forms, registry, URLs
│   ├── management/commands/setup_roles.py
│   ├── registry.py  # ← Single source of truth for entities & permissions
│   ├── models.py
│   ├── forms.py
│   ├── views.py
│   └── urls.py
├── templates/
│   ├── base.html
│   ├── core/        # Entity list/detail/create/update/delete + dashboard
│   └── registration/  # Login, signup, password-reset pages
├── static/
│   ├── theme.css       # Theme CSS variables (midnight theme)
│   └── css/app.css     # Main stylesheet using CSS variables
├── manage.py
├── requirements.txt
├── Procfile
└── .env.example
```

---

## Quick Start

### 1. Create and activate a virtual environment

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS/Linux
source .venv/bin/activate
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Set up environment variables

```bash
cp .env.example .env
# Edit .env — at minimum change SECRET_KEY and ADMIN_PASSWORD
```

### 4. Apply migrations

```bash
python manage.py migrate
```

### 5. Create roles and default admin

```bash
python manage.py setup_roles
```

This command:
- Creates a Django Group for each role (`admin`, `librarian`, `member`)
- Assigns model-level permissions to each group per the registry
- Creates a superuser with `ADMIN_USERNAME` / `ADMIN_PASSWORD` from `.env`

### 6. Run the development server

```bash
python manage.py runserver
```

Visit **http://127.0.0.1:8000/** — log in with the admin credentials you set.

---

## Role Permissions (from spec)

| Entity  | admin | librarian | member |
|---------|-------|-----------|--------|
| Author  | CRUD  | CRUD      | R      |
| Book    | CRUD  | CRUD      | R      |
| Member  | CRUD  | RU        | —      |
| Loan    | CRUD  | CRUD      | R      |

Permission letters map to Django model permissions:
- `c` → `add`
- `r` → `view`
- `u` → `change`
- `d` → `delete`

---

## Design Notes

- **`core/registry.py`** is the only file listing entity names, field metadata, and role permissions. Views, forms, URLs, sidebar, and dashboard all read from it — nothing is hard-coded elsewhere.
- New users created via signup have **no role**. An admin assigns roles via the Django admin or a future role-management view.
- Passwords reset emails go to the **console** backend (stdout) in development.
- Static files are served by **WhiteNoise** in both dev and production.
- The DATABASE_URL helper in `config/settings.py` parses `sqlite:///` and `postgres://` schemes without extra packages.
