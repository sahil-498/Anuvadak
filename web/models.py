from django.conf import settings
from django.db import models
import uuid


class EmailSignupChallenge(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    username = models.CharField(max_length=150)
    email = models.EmailField()
    password_hash = models.CharField(max_length=128)
    code_digest = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    last_sent_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    send_count = models.PositiveSmallIntegerField(default=1)
    consumed = models.BooleanField(default=False)
    decoy = models.BooleanField(default=False)


class TerminalAccess(models.Model):
    class Meta:
        managed = False
        default_permissions = ()
        permissions = [("can_query_terminal", "Can query the SQL demo"),
                       ("can_modify_terminal", "Can modify the SQL demo")]


class TerminalPending(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    session_key = models.CharField(max_length=64, db_index=True)
    token_hash = models.CharField(max_length=64, unique=True)
    sql = models.TextField()
    expires_at = models.DateTimeField()
    claimed = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "session_key"], name="web_terminal_pending_session")]


class TerminalQueryAttempt(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    lease_until = models.DateTimeField(null=True, db_index=True)

    class Meta:
        indexes = [models.Index(fields=["user", "created_at"], name="web_terminal_user_created_idx")]


class SpecDraft(models.Model):
    class State(models.TextChoices):
        PREPARING = "preparing", "Preparing"
        PREPARATION_FAILED = "preparation_failed", "Preparation failed"
        READY = "ready", "Ready for review"
        BUILDING = "building", "Building"
        BUILT = "built", "Built"
        EXPIRED = "expired", "Draft contents expired"
        FAILED = "failed", "Build failed; retry available"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="spec_drafts")
    original_prompt = models.TextField()
    prompt_locale = models.CharField(max_length=5, default='en')
    interpreted_prompt = models.TextField(blank=True, default='')
    interpretation_confirmed = models.BooleanField(default=False)
    selected_theme = models.CharField(max_length=32)
    # No spec is available while preparing or after a failed preparation.
    spec = models.JSONField(null=True, blank=True)
    client_ip = models.CharField(max_length=64, db_index=True)
    source = models.CharField(max_length=32, blank=True, default="")
    usage = models.JSONField(default=dict)
    requirement_decisions = models.JSONField(default=dict)
    # Server-owned provenance, never taken from the editable specification.
    access_requirements = models.JSONField(default=list, null=True)
    state = models.CharField(max_length=32, choices=State.choices, default=State.PREPARING)
    revision = models.PositiveIntegerField(default=1)
    error_message = models.CharField(max_length=64, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)


class QuotaReservation(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="quota_reservations")
    draft = models.OneToOneField(SpecDraft, on_delete=models.CASCADE, related_name="quota_reservation")
    quota_date = models.DateField()
    slot = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "quota_date", "slot"], name="web_quota_owner_date_slot"),
            models.CheckConstraint(condition=models.Q(slot__gte=1), name="web_quota_slot_positive"),
        ]


class RequirementEvidence(models.Model):
    """Server-produced check result for one exact saved revision and inputs."""
    draft = models.ForeignKey(SpecDraft, on_delete=models.CASCADE, related_name='requirement_evidence')
    revision = models.PositiveIntegerField()
    input_hash = models.CharField(max_length=64)
    spec_hash = models.CharField(max_length=64)
    requirement_id = models.CharField(max_length=32)
    check_id = models.CharField(max_length=64)
    outcome = models.CharField(max_length=16)
    scope = models.CharField(max_length=240)
    created_at = models.DateTimeField(auto_now_add=True)


class GenerationRequest(models.Model):
    # Null preserves anonymous legacy records and unclaims files if an account is deleted.
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="generation_requests",
    )
    draft = models.ForeignKey(SpecDraft, on_delete=models.SET_NULL, null=True, blank=True, related_name="builds")
    draft_revision = models.PositiveIntegerField(null=True, blank=True)
    built_spec = models.JSONField(null=True, blank=True)
    client_ip = models.CharField(max_length=64, db_index=True)
    prompt = models.TextField()
    theme = models.CharField(max_length=32)
    source = models.CharField(max_length=32, blank=True, default="")
    app_name = models.CharField(max_length=64, blank=True, default="")
    zip_path = models.CharField(max_length=512, blank=True, default="")
    pdf_path = models.CharField(max_length=512, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    status = models.CharField(max_length=32, default="pending")
    error_message = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.app_name or 'Unsaved'} ({self.client_ip} at {self.created_at})"


class DeploymentHelpRequest(models.Model):
    class Status(models.TextChoices):
        NEW = 'new', 'New'
        IN_REVIEW = 'in_review', 'In review'
        RESOLVED = 'resolved', 'Resolved'

    reference = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='deployment_help_requests')
    build = models.ForeignKey(GenerationRequest, on_delete=models.CASCADE, related_name='deployment_help_requests')
    request_key = models.UUIDField()
    reply_email = models.EmailField()
    issue = models.TextField(max_length=4000)
    platform = models.CharField(max_length=80, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.NEW)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=['owner', 'request_key'], name='web_help_owner_request_key')]

    def __str__(self):
        return str(self.reference)


class BackgroundJob(models.Model):
    """A fenced execution claim; authoritative drafts and quotas remain separate."""
    class Operation(models.TextChoices):
        PREPARE = 'prepare', 'Prepare specification'
        BUILD = 'build', 'Build approved revision'

    class Status(models.TextChoices):
        QUEUED = 'queued', 'Queued'
        RUNNING = 'running', 'Running'
        SUCCEEDED = 'succeeded', 'Succeeded'
        FAILED = 'failed', 'Failed'
        INTERRUPTED = 'interrupted', 'Interrupted'

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='background_jobs')
    draft = models.ForeignKey(SpecDraft, on_delete=models.CASCADE, related_name='background_jobs')
    operation = models.CharField(max_length=16, choices=Operation.choices)
    revision = models.PositiveIntegerField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED, db_index=True)
    attempts = models.PositiveIntegerField(default=0)
    claim_token = models.CharField(max_length=64, blank=True, default='')
    published_attempt = models.CharField(max_length=32, blank=True, default='')
    request_key = models.CharField(max_length=64, null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    lease_until = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    result = models.ForeignKey(GenerationRequest, null=True, blank=True, on_delete=models.SET_NULL, related_name='background_jobs')
    error_code = models.CharField(max_length=64, blank=True, default='')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['draft', 'operation', 'revision'],
            condition=models.Q(status__in=['queued', 'running', 'interrupted']), name='web_one_active_revision_job'),
            models.UniqueConstraint(fields=['owner', 'request_key'], condition=models.Q(request_key__isnull=False), name='web_unique_job_request_key')]


class AuthenticationWindow(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    started_at = models.DateTimeField(db_index=True)
    attempts = models.PositiveIntegerField()


class JobMeasurement(models.Model):
    job = models.OneToOneField(BackgroundJob, on_delete=models.CASCADE, related_name='measurement')
    recorded_at = models.DateTimeField(db_index=True)
    values = models.JSONField(default=dict)


class WorkerHeartbeat(models.Model):
    worker_id = models.CharField(max_length=32, primary_key=True)
    seen_at = models.DateTimeField(db_index=True)


class WindowsBuild(models.Model):
    result = models.OneToOneField(GenerationRequest, on_delete=models.CASCADE, related_name='windows_build')
    state = models.CharField(max_length=12, default='queued', db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    claim = models.CharField(max_length=64, blank=True, default='')
    lease_until = models.DateTimeField(null=True)
