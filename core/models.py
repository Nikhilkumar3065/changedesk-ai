from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models


# ==========================================
# 1. Workspace
# ==========================================

class Workspace(models.Model):

    name = models.CharField(max_length=150)

    slug = models.SlugField(
        max_length=180,
        unique=True
    )

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name


# ==========================================
# Common Workspace Model
# ==========================================

class WorkspaceScopedModel(models.Model):

    workspace = models.ForeignKey(
        Workspace,
        on_delete=models.CASCADE
    )

    class Meta:
        abstract = True


# ==========================================
# 2. Workspace Member
# ==========================================

class WorkspaceMember(WorkspaceScopedModel):

    ROLE_CHOICES = [
        ('admin', 'Admin'),
        ('editor', 'Editor'),
        ('reviewer', 'Reviewer'),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='workspace_memberships'
    )

    role = models.CharField(
        max_length=20,
        choices=ROLE_CHOICES,
        default='editor'
    )

    is_active = models.BooleanField(default=True)

    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:

        constraints = [
            models.UniqueConstraint(
                fields=['workspace', 'user'],
                name='unique_workspace_member'
            )
        ]

    def __str__(self):
        return (
            f"{self.user.username} - "
            f"{self.workspace.name} - {self.role}"
        )


# ==========================================
# 3. Invitation
# ==========================================

class Invitation(WorkspaceScopedModel):

    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('accepted', 'Accepted'),
        ('expired', 'Expired'),
        ('cancelled', 'Cancelled'),
    ]

    email = models.EmailField()

    role = models.CharField(
        max_length=20,
        choices=WorkspaceMember.ROLE_CHOICES
    )

    token_hash = models.CharField(
        max_length=128,
        unique=True
    )

    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='sent_workspace_invitations'
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='pending'
    )

    expires_at = models.DateTimeField()

    accepted_at = models.DateTimeField(
        null=True,
        blank=True
    )

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.email} - {self.role}"


# ==========================================
# 4. Client Site
# ==========================================

class ClientSite(WorkspaceScopedModel):

    client_name = models.CharField(max_length=150)

    client_email = models.EmailField()

    site_name = models.CharField(max_length=150)

    site_slug = models.SlugField(max_length=180)

    github_owner = models.CharField(max_length=150)

    github_repo = models.CharField(max_length=150)

    github_branch = models.CharField(
        max_length=150,
        default='main'
    )

    live_url = models.URLField(max_length=1000)

    credential_alias = models.CharField(
        max_length=100,
        default='demo_github'
    )

    is_active = models.BooleanField(default=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='created_client_sites'
    )

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:

        constraints = [
            models.UniqueConstraint(
                fields=['workspace', 'site_slug'],
                name='unique_workspace_site_slug'
            ),
            models.UniqueConstraint(
                fields=[
                    'workspace',
                    'github_owner',
                    'github_repo'
                ],
                name='unique_workspace_repository'
            )
        ]

        ordering = ['-created_at']

    def __str__(self):
        return self.site_name

    @property
    def repository_url(self):
        return (
            f"https://github.com/"
            f"{self.github_owner}/{self.github_repo}"
        )


class CredentialConnectionStatus(models.TextChoices):
    NOT_TESTED = 'not_tested', 'Not Tested'
    CONNECTED = 'connected', 'Connected'
    FAILED = 'failed', 'Failed'


# ==========================================
# 5. Mailbox
# ==========================================

class Mailbox(WorkspaceScopedModel):

    email_address = models.EmailField(unique=True)

    smtp_host = models.CharField(
        max_length=255,
        default='smtp.gmail.com'
    )

    smtp_port = models.PositiveIntegerField(default=465)

    imap_host = models.CharField(
        max_length=255,
        default='imap.gmail.com'
    )

    imap_port = models.PositiveIntegerField(default=993)

    credential_alias = models.CharField(max_length=100)

    encrypted_app_password = models.TextField(
        blank=True,
        default='',
        editable=False
    )

    connection_status = models.CharField(
        max_length=20,
        choices=CredentialConnectionStatus.choices,
        default=CredentialConnectionStatus.NOT_TESTED
    )

    last_tested_at = models.DateTimeField(null=True, blank=True)

    last_uid = models.PositiveBigIntegerField(default=0)

    uid_validity = models.PositiveBigIntegerField(default=0)

    is_active = models.BooleanField(default=True)

    last_synced_at = models.DateTimeField(
        null=True,
        blank=True
    )

    created_at = models.DateTimeField(auto_now_add=True)

    # Legacy records can remain null until their next update.
    updated_at = models.DateTimeField(auto_now=True, null=True)

    def __str__(self):
        return self.email_address


# ==========================================
# 6. Change Request
# ==========================================

class ChangeRequest(WorkspaceScopedModel):

    SOURCE_CHOICES = [
        ('form', 'Request Form'),
        ('email', 'Client Email'),
        ('health_scan', 'Health Scan'),
    ]

    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('clarification_required', 'Clarification Required'),
        ('plan_pending', 'Plan Pending'),
        ('plan_ready', 'Plan Ready'),
        ('approved', 'Approved'),
        ('ai_building', 'AI Building'),
        ('checking', 'Checking'),
        ('needs_human_review', 'Needs Human Review'),
        ('needs_human', 'Needs Human'),
        ('sent_back', 'Sent Back'),
        ('deploying', 'Deploying'),
        ('live', 'Live'),
        ('failed', 'Failed'),
        ('rolled_back', 'Rolled Back'),
        ('cancelled', 'Cancelled'),
    ]

    site = models.ForeignKey(
        ClientSite,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='change_requests'
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_change_requests'
    )

    source = models.CharField(
        max_length=20,
        choices=SOURCE_CHOICES,
        default='form'
    )

    title = models.CharField(max_length=255)

    description = models.TextField()

    requester_email = models.EmailField(blank=True)

    target_page = models.CharField(
        max_length=500,
        blank=True
    )

    status = models.CharField(
        max_length=30,
        choices=STATUS_CHOICES,
        default='draft'
    )

    retry_count = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    live_at = models.DateTimeField(null=True, blank=True)

    class Meta:

        ordering = ['-created_at']

        indexes = [
            models.Index(
                fields=['workspace', 'status']
            )
        ]

    def __str__(self):
        return self.title


# ==========================================
# 7. Email Thread
# ==========================================

class EmailThread(WorkspaceScopedModel):

    mailbox = models.ForeignKey(
        Mailbox,
        on_delete=models.PROTECT,
        related_name='email_threads'
    )

    change_request = models.ForeignKey(
        ChangeRequest,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='email_threads'
    )

    subject = models.TextField()

    sender_email = models.EmailField()

    original_message_id = models.TextField()

    latest_message_id = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:

        constraints = [
            models.UniqueConstraint(
                fields=['mailbox', 'original_message_id'],
                name='unique_mailbox_email_thread'
            )
        ]

    def __str__(self):
        return self.subject


# ==========================================
# 8. Email Message
# ==========================================

class EmailMessage(WorkspaceScopedModel):

    DIRECTION_CHOICES = [
        ('incoming', 'Incoming'),
        ('outgoing', 'Outgoing'),
    ]

    NOTIFICATION_CHOICES = [
        ('request', 'Client Request'),
        ('clarification', 'Clarification'),
        ('clarification_reply', 'Clarification Reply'),
        ('received', 'Request Received'),
        ('ready', 'Ready for Review'),
        ('live', 'Live Notification'),
        ('other', 'Other'),
    ]

    DELIVERY_CHOICES = [
        ('pending', 'Pending'),
        ('sent', 'Sent'),
        ('received', 'Received'),
        ('failed', 'Failed'),
    ]

    mailbox = models.ForeignKey(
        Mailbox,
        on_delete=models.PROTECT,
        related_name='email_messages'
    )

    thread = models.ForeignKey(
        EmailThread,
        on_delete=models.CASCADE,
        related_name='messages'
    )

    direction = models.CharField(
        max_length=20,
        choices=DIRECTION_CHOICES
    )

    message_id = models.TextField()

    in_reply_to = models.TextField(blank=True)

    references = models.TextField(blank=True)

    sender = models.EmailField()

    recipient = models.EmailField()

    subject = models.TextField()

    body = models.TextField()

    notification_type = models.CharField(
        max_length=30,
        choices=NOTIFICATION_CHOICES,
        default='other'
    )

    delivery_status = models.CharField(
        max_length=20,
        choices=DELIVERY_CHOICES,
        default='pending'
    )

    imap_uid = models.PositiveBigIntegerField(
        null=True,
        blank=True
    )

    workflow_state = models.CharField(max_length=8, blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:

        ordering = ['created_at']

        constraints = [
            models.UniqueConstraint(
                fields=['mailbox', 'message_id'],
                name='unique_mailbox_message_id'
            )
        ]

    def __str__(self):
        return self.subject


class WebWorkflowJob(WorkspaceScopedModel):
    """Durable reservations for inbox and planning actions without an AI run."""

    ACTIVE = ("pending", "running")
    STATUS_CHOICES = [
        ("pending", "Queued"), ("running", "Processing"),
        ("completed", "Completed"), ("failed", "Failed"),
    ]

    mailbox = models.ForeignKey(Mailbox, on_delete=models.CASCADE, null=True)
    change_request = models.ForeignKey(ChangeRequest, on_delete=models.CASCADE, null=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="pending")
    message = models.CharField(max_length=255, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(mailbox__isnull=False, change_request__isnull=True)
                    | models.Q(mailbox__isnull=True, change_request__isnull=False)
                ),
                name="web_workflow_one_target",
            ),
            models.UniqueConstraint(
                fields=["mailbox"], condition=models.Q(status__in=("pending", "running")),
                name="web_workflow_active_mailbox",
            ),
            models.UniqueConstraint(
                fields=["change_request"], condition=models.Q(status__in=("pending", "running")),
                name="web_workflow_active_plan",
            ),
        ]


# ==========================================
# 9. Change Plan
# ==========================================

class ChangePlan(WorkspaceScopedModel):

    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('superseded', 'Superseded'),
    ]

    change_request = models.ForeignKey(
        ChangeRequest,
        on_delete=models.CASCADE,
        related_name='plans'
    )

    version_number = models.PositiveIntegerField(default=1)

    summary = models.TextField()

    target_pages = models.JSONField(default=list, blank=True)

    target_files = models.JSONField(default=list, blank=True)

    planned_changes = models.JSONField(default=list, blank=True)

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='draft'
    )

    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='approved_change_plans'
    )

    approved_at = models.DateTimeField(
        null=True,
        blank=True
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:

        ordering = ['-version_number']

        constraints = [
            models.UniqueConstraint(
                fields=['change_request', 'version_number'],
                name='unique_change_plan_version'
            )
        ]

    def __str__(self):
        return (
            f"{self.change_request.title} "
            f"- Version {self.version_number}"
        )


# ==========================================
# 10. AI Run
# ==========================================

class AIRun(WorkspaceScopedModel):

    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('running', 'Running'),
        ('checking', 'Checking'),
        ('completed', 'Completed'),
        ('needs_human', 'Needs Human'),
        ('failed', 'Failed'),
    ]

    change_request = models.ForeignKey(
        ChangeRequest,
        on_delete=models.PROTECT,
        related_name='ai_runs'
    )

    change_plan = models.ForeignKey(
        ChangePlan,
        on_delete=models.PROTECT,
        related_name='ai_runs'
    )

    attempt_number = models.PositiveIntegerField(default=1)

    model_name = models.CharField(max_length=150)

    branch_name = models.CharField(
        max_length=255,
        blank=True
    )

    base_commit_sha = models.CharField(
        max_length=64,
        blank=True
    )

    head_commit_sha = models.CharField(
        max_length=64,
        blank=True
    )

    pull_request_number = models.PositiveIntegerField(
        null=True,
        blank=True
    )

    pull_request_url = models.URLField(
        max_length=1000,
        blank=True
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='pending'
    )

    input_tokens = models.PositiveBigIntegerField(default=0)

    output_tokens = models.PositiveBigIntegerField(default=0)

    thinking_tokens = models.PositiveBigIntegerField(default=0)

    total_tokens = models.PositiveBigIntegerField(default=0)

    estimated_cost = models.DecimalField(
        max_digits=12,
        decimal_places=6,
        null=True,
        blank=True
    )

    tool_call_count = models.PositiveIntegerField(default=0)

    execution_limits = models.JSONField(default=dict, blank=True)

    ai_round_count = models.PositiveIntegerField(default=0)

    termination_reason = models.CharField(max_length=100, blank=True, default='')

    execution_seconds = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        default=0
    )

    error_message = models.TextField(blank=True)

    auto_fix_attempted = models.BooleanField(default=False)

    started_at = models.DateTimeField(auto_now_add=True)

    completed_at = models.DateTimeField(
        null=True,
        blank=True
    )

    class Meta:

        ordering = ['-started_at']

        constraints = [
            models.UniqueConstraint(
                fields=['change_request', 'attempt_number'],
                name='unique_ai_run_attempt'
            )
        ]

    def __str__(self):
        return f"AI Run #{self.pk} - {self.status}"


# ==========================================
# 11. Tool Call Log
# ==========================================

class ToolCallLog(WorkspaceScopedModel):

    STATUS_CHOICES = [
        ('success', 'Success'),
        ('failed', 'Failed'),
        ('blocked', 'Blocked'),
    ]

    ai_run = models.ForeignKey(
        AIRun,
        on_delete=models.CASCADE,
        related_name='tool_calls'
    )

    tool_name = models.CharField(max_length=150)

    arguments = models.JSONField(default=dict, blank=True)

    result_summary = models.TextField(blank=True)

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES
    )

    duration_ms = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f"{self.tool_name} - {self.status}"


# ==========================================
# 12. File Change
# ==========================================

class FileChange(WorkspaceScopedModel):

    CHANGE_CHOICES = [
        ('added', 'Added'),
        ('modified', 'Modified'),
        ('deleted', 'Deleted'),
    ]

    ai_run = models.ForeignKey(
        AIRun,
        on_delete=models.CASCADE,
        related_name='file_changes'
    )

    file_path = models.TextField()

    change_type = models.CharField(
        max_length=20,
        choices=CHANGE_CHOICES
    )

    diff_content = models.TextField(blank=True)

    additions = models.PositiveIntegerField(default=0)

    deletions = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:

        constraints = [
            models.UniqueConstraint(
                fields=['ai_run', 'file_path'],
                name='unique_run_file_change'
            )
        ]

    def __str__(self):
        return self.file_path


# ==========================================
# 13. Check Result
# ==========================================

class CheckResult(WorkspaceScopedModel):

    CHECK_CHOICES = [
        ('broken_link', 'Broken Link'),
        ('missing_alt', 'Missing Alt Attribute'),
        ('missing_title', 'Missing Page Title'),
        ('missing_image', 'Missing Image'),
        ('large_image', 'Oversized Image'),
        ('screenshot', 'Screenshot Check'),
    ]

    STATUS_CHOICES = [
        ('passed', 'Passed'),
        ('failed', 'Failed'),
        ('warning', 'Warning'),
        ('error', 'Error'),
    ]

    ai_run = models.ForeignKey(
        AIRun,
        on_delete=models.CASCADE,
        related_name='check_results'
    )

    page_path = models.TextField()

    check_type = models.CharField(
        max_length=30,
        choices=CHECK_CHOICES
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES
    )

    details = models.JSONField(default=dict, blank=True)

    attempt_number = models.PositiveIntegerField(default=1)

    checked_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return (
            f"{self.check_type} - "
            f"{self.page_path} - {self.status}"
        )


# ==========================================
# 14. Screenshot
# ==========================================

class Screenshot(WorkspaceScopedModel):

    TYPE_CHOICES = [
        ('before', 'Before Change'),
        ('after', 'After Change'),
    ]

    ai_run = models.ForeignKey(
        AIRun,
        on_delete=models.CASCADE,
        related_name='screenshots'
    )

    page_path = models.TextField()

    screenshot_type = models.CharField(
        max_length=20,
        choices=TYPE_CHOICES
    )

    storage_path = models.TextField()

    commit_sha = models.CharField(max_length=64)

    viewport_width = models.PositiveIntegerField(default=1440)

    viewport_height = models.PositiveIntegerField(default=900)

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.page_path} - {self.screenshot_type}"


# ==========================================
# 15. Review
# ==========================================

class Review(WorkspaceScopedModel):

    DECISION_CHOICES = [
        ('approved', 'Approved'),
        ('sent_back', 'Sent Back'),
    ]

    change_request = models.ForeignKey(
        ChangeRequest,
        on_delete=models.PROTECT,
        related_name='reviews'
    )

    ai_run = models.ForeignKey(
        AIRun,
        on_delete=models.PROTECT,
        related_name='reviews'
    )

    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='change_reviews'
    )

    decision = models.CharField(
        max_length=20,
        choices=DECISION_CHOICES
    )

    comment = models.TextField(blank=True)

    reviewed_at = models.DateTimeField(auto_now_add=True)

    class Meta:

        ordering = ['-reviewed_at']

        constraints = [
            models.UniqueConstraint(
                fields=['ai_run'],
                name='unique_final_run_review'
            )
        ]

    def __str__(self):
        return f"{self.change_request.title} - {self.decision}"


# ==========================================
# 16. Deployment
# ==========================================

class Deployment(WorkspaceScopedModel):

    TYPE_CHOICES = [
        ('deployment', 'Deployment'),
        ('rollback', 'Rollback'),
    ]

    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('deploying', 'Deploying'),
        ('live', 'Live'),
        ('failed', 'Failed'),
    ]

    site = models.ForeignKey(
        ClientSite,
        on_delete=models.PROTECT,
        related_name='deployments'
    )

    change_request = models.ForeignKey(
        ChangeRequest,
        on_delete=models.PROTECT,
        related_name='deployments'
    )

    ai_run = models.ForeignKey(
        AIRun,
        on_delete=models.PROTECT,
        related_name='deployments'
    )

    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='approved_deployments'
    )

    deployment_type = models.CharField(
        max_length=20,
        choices=TYPE_CHOICES,
        default='deployment'
    )

    previous_commit_sha = models.CharField(
        max_length=64,
        blank=True
    )

    deployed_commit_sha = models.CharField(
        max_length=64,
        blank=True
    )

    rollback_of = models.ForeignKey(
        'self',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='rollbacks'
    )

    live_url = models.URLField(max_length=1000)

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='pending'
    )

    error_message = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    deployed_at = models.DateTimeField(
        null=True,
        blank=True
    )

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.site.site_name} - {self.deployment_type}"


# ==========================================
# 17. Health Scan
# ==========================================

class HealthScan(WorkspaceScopedModel):

    TRIGGER_CHOICES = [
        ('manual', 'Manual'),
        ('scheduled', 'Scheduled'),
    ]

    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('running', 'Running'),
        ('completed', 'Completed'),
        ('failed', 'Failed'),
    ]

    site = models.ForeignKey(
        ClientSite,
        on_delete=models.PROTECT,
        related_name='health_scans'
    )

    trigger_type = models.CharField(
        max_length=20,
        choices=TRIGGER_CHOICES,
        default='manual'
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='pending'
    )

    pages_checked = models.PositiveIntegerField(default=0)

    issues_found = models.PositiveIntegerField(default=0)
    external_link_warnings = models.JSONField(null=True, blank=True)

    started_at = models.DateTimeField(auto_now_add=True)

    completed_at = models.DateTimeField(
        null=True,
        blank=True
    )

    class Meta:
        ordering = ['-started_at']

    def __str__(self):
        return f"{self.site.site_name} - Health Scan #{self.pk}"


# ==========================================
# 18. Health Issue
# ==========================================

class HealthIssue(WorkspaceScopedModel):

    ISSUE_CHOICES = [
        ('broken_link', 'Broken Link'),
        ('missing_alt', 'Missing Alt Attribute'),
        ('missing_title', 'Missing Page Title'),
        ('large_image', 'Oversized Image'),
    ]

    SEVERITY_CHOICES = [
        ('low', 'Low'),
        ('medium', 'Medium'),
        ('high', 'High'),
    ]

    STATUS_CHOICES = [
        ('open', 'Open'),
        ('draft_created', 'Draft Created'),
        ('approved', 'Approved'),
        ('resolved', 'Resolved'),
        ('dismissed', 'Dismissed'),
    ]

    health_scan = models.ForeignKey(
        HealthScan,
        on_delete=models.CASCADE,
        related_name='issues'
    )

    site = models.ForeignKey(
        ClientSite,
        on_delete=models.PROTECT,
        related_name='health_issues'
    )

    page_path = models.TextField()

    issue_type = models.CharField(
        max_length=30,
        choices=ISSUE_CHOICES
    )

    severity = models.CharField(
        max_length=20,
        choices=SEVERITY_CHOICES,
        default='medium'
    )

    description = models.TextField()

    suggested_fix = models.TextField(blank=True)

    draft_request = models.ForeignKey(
        ChangeRequest,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='health_issues'
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='open'
    )

    created_at = models.DateTimeField(auto_now_add=True)

    resolved_at = models.DateTimeField(
        null=True,
        blank=True
    )

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.issue_type} - {self.page_path}"


# ==========================================
# 19. GitHub Credential
# ==========================================

class GitHubCredential(WorkspaceScopedModel):

    github_owner = models.CharField(max_length=150)

    encrypted_token = models.TextField(blank=True, default='', editable=False)

    is_active = models.BooleanField(default=True)

    connection_status = models.CharField(
        max_length=20,
        choices=CredentialConnectionStatus.choices,
        default=CredentialConnectionStatus.NOT_TESTED
    )

    last_tested_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['workspace'],
                name='unique_workspace_github_credential'
            )
        ]

    def __str__(self):
        return f"GitHub credential for workspace {self.workspace_id}"


# ==========================================
# 20. AI Execution Settings
# ==========================================

class AIExecutionSettings(WorkspaceScopedModel):

    max_tool_calls = models.PositiveIntegerField(
        default=25, validators=[MinValueValidator(1)]
    )

    max_ai_rounds = models.PositiveIntegerField(
        default=15, validators=[MinValueValidator(1)]
    )

    max_execution_seconds = models.PositiveIntegerField(
        default=180, validators=[MinValueValidator(1)]
    )

    max_output_tokens = models.PositiveIntegerField(
        default=8192, validators=[MinValueValidator(1)]
    )

    max_estimated_cost = models.DecimalField(
        max_digits=12,
        decimal_places=6,
        default=Decimal('0.25'),
        validators=[MinValueValidator(Decimal('0.000001'))]
    )

    max_auto_fix_attempts = models.PositiveIntegerField(
        default=1, validators=[MaxValueValidator(1)]
    )

    max_concurrent_runs_per_site = models.PositiveIntegerField(
        default=1, validators=[MinValueValidator(1)]
    )

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['workspace'],
                name='unique_workspace_ai_execution_settings'
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(max_tool_calls__gte=1)
                    & models.Q(max_ai_rounds__gte=1)
                    & models.Q(max_execution_seconds__gte=1)
                    & models.Q(max_output_tokens__gte=1)
                    & models.Q(max_estimated_cost__gt=0)
                    & models.Q(max_auto_fix_attempts__gte=0)
                    & models.Q(max_auto_fix_attempts__lte=1)
                    & models.Q(max_concurrent_runs_per_site__gte=1)
                ),
                name='valid_ai_execution_limits'
            )
        ]

    def __str__(self):
        return f"AI execution settings for workspace {self.workspace_id}"

    def limits_snapshot(self):
        """Return a JSON-compatible copy of the current execution limits."""
        return {
            'max_tool_calls': self.max_tool_calls,
            'max_ai_rounds': self.max_ai_rounds,
            'max_execution_seconds': self.max_execution_seconds,
            'max_output_tokens': self.max_output_tokens,
            'max_estimated_cost': str(self.max_estimated_cost),
            'max_auto_fix_attempts': self.max_auto_fix_attempts,
            'max_concurrent_runs_per_site': self.max_concurrent_runs_per_site,
        }
