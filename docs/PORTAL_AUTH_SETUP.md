# Portal authentication setup

The portal keeps Django users, sessions, CSRF and permissions. New email/password signups are staged until a six-digit code is verified. Existing accounts continue to use their existing usernames and passwords; an unambiguous email address also works as the login identifier. A successful verification creates a Django user; unused signup challenges do not create active accounts. Only a keyed code digest is stored. Codes expire after ten minutes, have five verification attempts, and can be resent no more than four times, with a 60-second cooldown; sends also have an address-wide hourly limit and endpoints have IP limits. The signup response is the same whether an email is already associated with an account. Existing users must sign in before connecting a matching Google identity at `/accounts/link-google/`.

## Configuration

Set these on the Django web server only, through the deployment's secret-management mechanism. Do not place them in Vite variables, frontend files, logs or version control.

Install the root `requirements.txt` in the portal environment. Back up the intended portal database and run `python manage.py migrate` against it through the normal deployment procedure to apply both django-allauth's migrations and `web.0011`; this change does not run migrations on an existing database automatically.

- `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`: the Google OAuth web client. Both are required to show the Google button. Configure the exact callback URI for each origin: `https://<your-host>/accounts/google/login/callback/`, and for local development `http://127.0.0.1:8000/accounts/google/login/callback/` if that exact origin is used. Register only origins controlled by the operator.
- `APPFORGE_EMAIL_HOST`, `APPFORGE_EMAIL_PORT`, `APPFORGE_EMAIL_USER`, `APPFORGE_EMAIL_PASSWORD`, `APPFORGE_FROM_EMAIL`: the SMTP host, port, authentication and sender. SMTP uses STARTTLS. The application will not send codes if the sender is absent. Configure a working mail service and sender before enabling signup; test delivery separately with explicit authorization. Do not use a console mail backend in a real deployment, because it prints codes.
- `DJANGO_SECRET_KEY`: an existing strong server secret used to protect sessions and verification digests. Preserve it across processes and restarts; rotating it invalidates pending verification codes and sessions.

The Google flow uses django-allauth's server-side OAuth callback with an additional RS256 signature check against Google's certificate endpoint. It validates the issuer, audience and token lifetime, and identifies the account by the verified Google subject. Email-based social authentication and automatic connection are disabled. No provider tokens are persisted.

Phone verification is not enabled or implemented; it requires a separately approved SMS provider and a separate review. Automatic tests use an in-memory mail backend and simulated Google responses and do not send email or SMS or call Google.
