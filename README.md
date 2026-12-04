# ChangeDesk AI

### AI-Powered Website Maintenance and Agency Management Platform

ChangeDesk AI is a multi-tenant web application designed to help digital agencies manage client websites and automate website change requests using artificial intelligence with human oversight.

The platform receives website change requests through forms and emails, identifies the appropriate client website, generates structured change plans, obtains Editor approval and executes authorized website modifications using native AI function calling.

AI-generated modifications are committed to isolated GitHub branches and submitted as pull requests without automatically modifying the live website.

---

## Technology Stack

| Component | Technology |
|---|---|
| Programming Language | Python 3.11.3 |
| Backend Framework | Django 5.2.20 |
| Frontend | HTML, CSS, JavaScript |
| Database | Supabase PostgreSQL |
| Database Driver | Psycopg |
| AI Provider | Google Gemini |
| AI Model | gemini-3.5-flash-lite |
| AI SDK | Google GenAI |
| AI Interface | Gemini Interactions API |
| AI Tools | Native Function Calling |
| Repository Integration | GitHub REST API |
| Email Sending | Gmail SMTP |
| Email Retrieval | Gmail IMAP |
| Credential Encryption | Cryptography - Fernet |
| Browser Automation | Playwright |
| Browser Engine | Chromium |
| Environment Management | Python-dotenv |
| HTTP Requests | Requests |
| Sample Website Hosting | GitHub Pages |
| Version Control | Git and GitHub |

Exact installed dependency versions are available in `requirements.txt`.

---

## Application Features

### 1. User Authentication

- User registration.
- User login and logout.
- Secure password hashing.
- Session-based authentication.
- CSRF-protected forms.
- Authentication-protected application routes.
- Automatic workspace creation during registration.
- Automatic Admin role assignment to agency creators.

### 2. Multi-Tenant Agency Management

- Independent agency workspaces.
- Workspace-specific users.
- Workspace-specific client websites.
- Workspace-specific change requests.
- Workspace-specific GitHub credentials.
- Workspace-specific Gmail inboxes.
- Workspace-specific AI execution limits.
- Workspace-specific AI execution logs.
- Backend-enforced workspace isolation.

### 3. Role-Based Access Control

The platform supports three user roles:

- Admin
- Editor
- Reviewer

Permissions are centralized in `core/permissions.py`.

Backend authorization checks prevent unauthorized access to application resources.

Unauthorized actions return HTTP 403 responses, while inaccessible workspace resources return HTTP 404 responses.

### 4. Team Management

- Admin-controlled team invitations.
- Email-based invitations.
- Explicit role selection.
- Secure invitation token generation.
- SHA-256 invitation token hashing.
- Invitation expiration.
- One-time invitation acceptance.
- Invitation history.
- Existing user invitation acceptance.
- New user registration through invitation links.
- Automatic workspace and role assignment.
- Copyable invitation links.

### 5. Client Website Management

- Register client websites.
- Edit client website information.
- Store client names and email addresses.
- Store website names and slugs.
- Store GitHub repository information.
- Store default branch information.
- Store live website URLs.
- Validate repository access.
- Prevent duplicate repository registrations.
- Workspace-specific repository allowlists.
- Restrict unauthorized website access.

### 6. Agency Settings

Each agency can independently configure:

- GitHub account owner.
- GitHub personal access token.
- Gmail inbox address.
- Gmail application password.
- Maximum AI tool calls.
- Maximum AI interaction rounds.
- Maximum execution duration.
- Maximum output tokens.
- Maximum estimated cost.
- Maximum concurrent runs per website.
- Maximum automatic repair attempts.

GitHub access tokens and Gmail application passwords are encrypted before database storage using Fernet encryption.

The Settings interface provides connection verification for:

- GitHub REST API.
- Gmail SMTP.
- Gmail IMAP.

### 7. Change Request Management

Change requests can originate from:

- Application forms.
- Incoming client emails.

The system supports:

- Change request creation.
- Request listing.
- Request details.
- Request filtering.
- Website assignment.
- Target page identification.
- Request source tracking.
- Request status tracking.
- Request description management.
- Workspace-based access restrictions.

### 8. Email Processing

- Independent Gmail inboxes for each agency.
- Gmail IMAP synchronization.
- Incoming email parsing.
- Automatic change request creation during inbox synchronization.
- Email-based website identification.
- Duplicate email prevention.
- IMAP UID synchronization tracking.
- Original email thread preservation.
- Client clarification emails.
- Clarification reply processing.
- Existing request updates from client replies.
- Request received acknowledgement emails.
- Email delivery status tracking.

Incoming emails are processed using workspace-specific mailbox credentials.

Email synchronization currently runs through Django management commands.

### 9. AI Website Identification

ChangeDesk AI identifies the relevant website and target page using:

- Client request title.
- Client request description.
- Registered website names.
- Repository names.
- Client email information.
- Website page content.
- Client clarification replies.
- Gemini AI.

The system restricts website identification to the assigned agency's registered websites.

Ambiguous or incomplete requests are marked as clarification required.

### 10. Client Clarification

When a request does not contain sufficient information:

1. The request is marked as clarification required.
2. A clarification email is sent in the original email thread.
3. The client's reply is retrieved during inbox synchronization.
4. The existing request is updated.
5. Website and page identification is performed again.

Duplicate clarification notifications are prevented.

The reply is associated with the existing request instead of creating another change request.

### 11. AI-Generated Change Plans

Gemini generates structured change plans containing:

- Request summary.
- Identified website.
- Target pages.
- Target files.
- Planned modifications.

Planning uses read-only website content.

The system validates:

- Plan structure.
- Required fields.
- Authorized repository files.
- Target page information.
- Target file information.

Each change plan is stored with a version number and status.

No website files are modified during planning.

### 12. Human Plan Approval

Editors can:

- Review generated change plans.
- Approve plans.
- Reject plans.
- Regenerate plans.

The application records:

- Approved plan version.
- Approving Editor.
- Approval timestamp.

Regenerated plans receive a new version number and require fresh approval.

An approved plan cannot be silently replaced through the normal planning workflow.

AI execution requires an approved change plan.

### 13. Restricted GitHub Service

The GitHub service provides controlled operations for:

- Repository information.
- Authorized branch information.
- Repository file listing.
- File reading.
- File searching.
- Staging authorized file modifications.
- Creating isolated AI branches.
- Committing changes.
- Retrieving changed files.
- Retrieving commit differences.
- Creating pull requests.

The repository, credentials and branch are determined by the backend.

The initial execution service supports existing HTML, CSS and JavaScript files within authorized demo repositories.

### 14. Native AI Function Calling

ChangeDesk AI uses actual native function calling through the Gemini Interactions API.

AI model:

`gemini-3.5-flash-lite`

Available native tools:

| Tool | Description |
|---|---|
| list_files | Lists authorized website files |
| read_file | Reads authorized website file content |
| search_files | Searches website content |
| write_file | Stages changes to an approved target file |

The backend validates tool names, arguments and file paths before executing operations.

AI does not receive:

- GitHub access tokens.
- Gmail passwords.
- Database credentials.
- Arbitrary repository access.
- Arbitrary shell access.
- Direct merge operations.
- Deployment permissions.

### 15. AI Execution Service

The AI execution service validates:

- Editor authorization.
- Workspace ownership.
- Change request ownership.
- Approved change plan.
- Assigned client website.
- GitHub credentials.
- Approved target files.
- Configured execution limits.

Execution operations include:

1. Creating an AI Run record.
2. Acquiring a website execution slot.
3. Loading the authorized website.
4. Sending the approved change plan to Gemini.
5. Processing native AI tool calls.
6. Validating tool arguments.
7. Executing authorized operations.
8. Recording tool execution results.
9. Tracking token usage.
10. Tracking estimated model cost.
11. Verifying staged changes.
12. Publishing changes to an isolated branch when requested.
13. Creating a GitHub pull request.
14. Recording actual file differences.
15. Updating execution status.

The execution service is available through Django management commands.

### 16. AI Branches and Pull Requests

AI modifications are published to isolated GitHub branches.

Branch naming convention:

```text
ai/change-<request_id>
```

Retry branch naming convention:

```text
ai/change-<request_id>-attempt-<attempt_number>
```

The backend records:

- AI branch name.
- Base commit SHA.
- Head commit SHA.
- Pull request number.
- Pull request URL.
- Modified files.
- Added lines.
- Deleted lines.
- Actual file differences.

Pull requests contain:

- Change request ID.
- AI Run ID.
- Website name.
- Approved plan version.
- Approved plan summary.
- Modified files.
- Intended changes.
- AI model information.

The AI execution service does not automatically merge pull requests or publish changes to the live website.

### 17. AI Run Logs

The Run Log interface displays:

- AI Run ID.
- Workspace.
- Client website.
- Change request ID.
- Attempt number.
- AI model name.
- Approved plan reference.
- Execution status.
- Input tokens.
- Output tokens.
- Thinking tokens.
- Total tokens.
- Estimated model cost.
- Tool call count.
- AI interaction rounds.
- Execution duration.
- Configured execution limits.
- Execution start time.
- Completion time.
- Tool execution history.
- Sanitized tool arguments.
- Tool execution results.
- Tool execution duration.
- Execution errors.
- Termination reason.
- GitHub branch.
- Base commit.
- Head commit.
- Pull request URL.
- Actual file differences.

Execution history is restricted to the selected workspace and change request.

### 18. Application Dashboard

- Responsive sidebar navigation.
- Role-specific navigation.
- Workspace information.
- Authenticated user information.
- User role display.
- Client website statistics.
- Change request statistics.
- Pending review statistics.
- Live change statistics.
- Shared Django template layout.
- Mobile-responsive interface.

---

## System Architecture

```text
                         User Browser
                              |
                              v
                       Django Application
                              |
              +---------------+---------------+
              |               |               |
              v               v               v
        Authentication   Agency Settings   Client Sites
           and RBAC
              |               |               |
              +---------------+---------------+
                              |
                              v
                     Supabase PostgreSQL
                              |
                              v
                      Change Requests
                        /          \
                       /            \
                Form Request     Gmail Inbox
                                     |
                                     v
                              Email Processing
                                     |
                         +-----------+
                         |
                         v
                Website Identification
                         |
                         v
                  Client Clarification
                    (if required)
                         |
                         v
                 AI-Generated Change Plan
                         |
                         v
                    Editor Approval
                         |
                         v
                 Gemini Interactions API
                         |
                         v
                 Native Function Calling
                         |
                         v
                 Restricted GitHub Service
                         |
                         v
                   Isolated AI Branch
                         |
                         v
                    GitHub Commit
                         |
                         v
                    Pull Request
                         |
                         v
                     AI Run Logs
```

---

## Website Change Workflow

```text
Client Request
      |
      v
Website and Page Identification
      |
      v
Clarification (if required)
      |
      v
AI-Generated Change Plan
      |
      v
Editor Review and Approval
      |
      v
AI Execution
      |
      v
Authorized File Modifications
      |
      v
Isolated GitHub Branch
      |
      v
Commit Changes
      |
      v
Create Pull Request
      |
      v
Checking
```

The implemented request-to-pull-request workflow preserves the main branch and prevents automatic publication of AI-generated changes.

---

## Request Statuses

| Status | Description |
|---|---|
| draft | Request created as a draft |
| clarification_required | Additional client information is required |
| plan_pending | Request is awaiting AI planning |
| plan_ready | AI-generated plan is available |
| approved | Editor approved the change plan |
| ai_building | AI execution is running |
| checking | Changes are awaiting validation |
| needs_human_review | Changes require human review |
| needs_human | Human intervention is required |
| sent_back | Changes were returned for correction |
| deploying | Deployment is being processed |
| live | Approved changes are live |
| failed | Request processing failed |
| rolled_back | Previously deployed changes were reverted |
| cancelled | Request was cancelled |

These statuses are defined in the database model to support the website maintenance lifecycle.

The verified execution workflow currently reaches the `checking` status.

---

## AI Execution Limits

Each agency can configure its own execution limits.

Default configuration:

| Limit | Default Value |
|---|---:|
| Maximum tool calls | 25 |
| Maximum AI rounds | 15 |
| Maximum execution duration | 180 seconds |
| Maximum output tokens | 8192 |
| Maximum estimated cost | $0.25 |
| Maximum concurrent runs per website | 1 |
| Maximum automatic repair attempts | 1 |

Execution limits are saved with each AI Run.

Token usage, tool calls, interaction rounds and estimated costs are checked throughout the execution loop.

Estimated cost represents calculated model usage based on configured pricing, not actual billing.

Network operations may occasionally extend beyond the configured execution deadline.

---

## Role-Based Permissions

| Feature | Admin | Editor | Reviewer |
|---|---|---|---|
| View Dashboard | Yes | Yes | Yes |
| View Client Websites | Yes | Yes | Yes |
| Register Client Websites | Yes | No | No |
| Edit Client Websites | Yes | No | No |
| Manage Team Members | Yes | No | No |
| Invite Members | Yes | No | No |
| Manage Agency Settings | Yes | No | No |
| View Change Requests | Yes | Yes | Yes |
| Create Form Requests | No | Yes | No |
| Approve Change Plans | No | Yes | No |
| Reject Change Plans | No | Yes | No |
| Regenerate Change Plans | No | Yes | No |
| Execute Approved AI Changes | No | Yes | No |
| View AI Run Logs | Yes | Yes | Yes |

Permission rules are centralized in:

```text
core/permissions.py
```

AI execution management commands are intended for trusted application operators and validate the specified Editor's workspace membership.

---

## Sample Client Websites

Three independent sample client websites are used to demonstrate website maintenance requests.

Each website has a separate GitHub repository and live GitHub Pages deployment.

### CarePlus Clinic

A healthcare website presenting clinic information, medical services, doctors and contact information.

Pages:

- Home
- About
- Services
- Doctors
- Contact

GitHub Repository:

https://github.com/Nikhilkumar3065/careplus-clinic

Live Website:

https://nikhilkumar3065.github.io/careplus-clinic/

### FitZone Gym

A fitness website presenting gym information, training programs and membership plans.

Pages:

- Home
- About
- Programs
- Membership
- Contact

GitHub Repository:

https://github.com/Nikhilkumar3065/fitzone-gym

Live Website:

https://nikhilkumar3065.github.io/fitzone-gym/

### Spice Garden Restaurant

A restaurant website presenting restaurant information, food menus, gallery and contact details.

Pages:

- Home
- About
- Menu
- Gallery
- Contact

GitHub Repository:

https://github.com/Nikhilkumar3065/spice-garden-restaurant

Live Website:

https://nikhilkumar3065.github.io/spice-garden-restaurant/

---

## Sample Website Defects

The sample websites contain intentional maintenance issues.

These include:

- Broken internal links.
- Missing image alt attributes.
- Missing HTML page titles.
- Oversized image files.
- Outdated contact information.

These defects provide realistic website maintenance and AI evaluation scenarios.

---

## Demonstration Workspaces

The development environment contains two independent agency workspaces.

### Digital Agency A

Assigned websites:

- CarePlus Clinic
- FitZone Gym

Team members:

| Username | Role |
|---|---|
| agency_admin_a | Admin |
| agency_editor_a | Editor |
| agency_reviewer_a | Reviewer |

### Digital Agency B

Assigned website:

- Spice Garden Restaurant

Team members:

| Username | Role |
|---|---|
| agency_admin_b | Admin |

Each agency uses independent GitHub credentials, Gmail inbox configuration and AI execution limits.

Demo account passwords, Gmail passwords and GitHub tokens are not published in the repository.

---

## PostgreSQL Database Schema

The application uses PostgreSQL hosted on Supabase.

Database models, relationships, constraints and migrations are managed through Django ORM.

The database contains 20 application tables in addition to Django's built-in authentication, administration and session tables.

Tenant-owned application tables contain workspace foreign keys.

### Table 1: core_workspace

Stores agency workspace information.

| Field | Description |
|---|---|
| id | Primary key |
| name | Workspace name |
| slug | Unique workspace identifier |
| created_at | Creation timestamp |
| updated_at | Last update timestamp |

### Table 2: core_workspacemember

Stores workspace members and assigned roles.

| Field | Description |
|---|---|
| id | Primary key |
| workspace_id | Associated workspace |
| user_id | Associated Django user |
| role | Admin, Editor or Reviewer |
| is_active | Membership status |
| joined_at | Membership creation timestamp |

### Table 3: core_invitation

Stores team invitations.

Important fields:

- id
- workspace_id
- email
- role
- token_hash
- invited_by_id
- status
- expires_at
- accepted_at
- created_at

### Table 4: core_clientsite

Stores client website information.

Important fields:

- id
- workspace_id
- client_name
- client_email
- site_name
- site_slug
- github_owner
- github_repo
- github_branch
- live_url
- credential_alias
- is_active
- created_by_id
- created_at
- updated_at

### Table 5: core_mailbox

Stores agency email inbox configuration.

Important fields:

- id
- workspace_id
- email_address
- encrypted_app_password
- connection_status
- last_tested_at
- last_uid
- uid_validity
- last_synced_at
- is_active
- updated_at

### Table 6: core_changerequest

Stores website modification requests.

Important fields:

- id
- workspace_id
- site_id
- created_by_id
- source
- title
- description
- requester_email
- target_page
- status
- retry_count
- created_at
- updated_at
- live_at

Supported request sources:

- form
- email
- health_scan

### Table 7: core_emailthread

Stores email conversation relationships.

Important fields:

- id
- workspace_id
- mailbox_id
- change_request_id
- subject
- sender_email
- original_message_id
- latest_message_id
- created_at

### Table 8: core_emailmessage

Stores incoming and outgoing email messages.

Important fields:

- id
- workspace_id
- mailbox_id
- thread_id
- direction
- message_id
- in_reply_to
- references
- sender
- recipient
- subject
- body
- notification_type
- delivery_status
- imap_uid
- created_at

Notification types include:

- request
- clarification
- clarification_reply
- received
- ready
- live
- other

### Table 9: core_changeplan

Stores versioned AI-generated change plans.

| Field | Description |
|---|---|
| id | Primary key |
| workspace_id | Associated workspace |
| change_request_id | Associated request |
| version_number | Plan version |
| summary | AI-generated request summary |
| target_pages | Target page list |
| target_files | Authorized target file list |
| planned_changes | Intended modification list |
| status | Plan approval status |
| approved_by_id | Approving Editor |
| approved_at | Approval timestamp |
| created_at | Creation timestamp |

Plan statuses:

- draft
- approved
- rejected
- superseded

### Table 10: core_airun

Stores AI execution attempts.

Important fields:

- id
- workspace_id
- change_request_id
- change_plan_id
- attempt_number
- model_name
- branch_name
- base_commit_sha
- head_commit_sha
- pull_request_number
- pull_request_url
- status
- input_tokens
- output_tokens
- thinking_tokens
- total_tokens
- estimated_cost
- tool_call_count
- ai_round_count
- execution_limits
- execution_seconds
- termination_reason
- error_message
- auto_fix_attempted
- started_at
- completed_at

### Table 11: core_toolcalllog

Stores native AI tool execution history.

| Field | Description |
|---|---|
| id | Primary key |
| workspace_id | Associated workspace |
| ai_run_id | Associated AI Run |
| tool_name | Native function name |
| arguments | Sanitized tool arguments |
| result_summary | Tool execution summary |
| status | Success, failed or blocked |
| duration_ms | Execution duration |
| created_at | Execution timestamp |

### Table 12: core_filechange

Stores actual committed file modifications.

| Field | Description |
|---|---|
| id | Primary key |
| workspace_id | Associated workspace |
| ai_run_id | Associated AI Run |
| file_path | Modified repository file |
| change_type | Added, modified or deleted |
| diff_content | Actual file differences |
| additions | Added line count |
| deletions | Deleted line count |
| created_at | Creation timestamp |

### Table 13: core_checkresult

Database model for website validation results.

Supports recording website checks such as:

- Broken links.
- Missing image alt attributes.
- Missing page titles.
- Missing images.
- Oversized images.
- Screenshot checks.

### Table 14: core_screenshot

Database model for website screenshot records and visual comparison artifacts.

### Table 15: core_review

Database model for human review decisions and review information.

### Table 16: core_deployment

Database model for website deployment and rollback records.

### Table 17: core_healthscan

Database model for website health scan executions.

### Table 18: core_healthissue

Database model for website maintenance issues detected during health scans.

### Table 19: core_githubcredential

Stores encrypted agency-specific GitHub credentials.

| Field | Description |
|---|---|
| id | Primary key |
| workspace_id | Associated workspace |
| github_owner | GitHub account owner |
| encrypted_token | Encrypted GitHub access token |
| is_active | Credential status |
| connection_status | Connection verification status |
| last_tested_at | Last connection test |
| created_at | Creation timestamp |
| updated_at | Last update timestamp |

### Table 20: core_aiexecutionsettings

Stores agency-specific AI execution limits.

| Field | Description |
|---|---|
| id | Primary key |
| workspace_id | Associated workspace |
| max_tool_calls | Maximum native tool calls |
| max_ai_rounds | Maximum AI rounds |
| max_execution_seconds | Maximum execution duration |
| max_output_tokens | Maximum output token allowance |
| max_estimated_cost | Maximum estimated model cost |
| max_auto_fix_attempts | Maximum automatic repairs |
| max_concurrent_runs_per_site | Website execution concurrency limit |

The complete database definitions, field types, constraints and relationships are maintained in:

```text
core/models.py
core/migrations/
```

---

## Database Relationships

```text
Workspace
    |
    +-- WorkspaceMember
    |
    +-- Invitation
    |
    +-- GitHubCredential
    |
    +-- AIExecutionSettings
    |
    +-- Mailbox
    |      |
    |      +-- EmailThread
    |             |
    |             +-- EmailMessage
    |
    +-- ClientSite
           |
           +-- ChangeRequest
           |      |
           |      +-- EmailThread
           |      |
           |      +-- ChangePlan
           |      |
           |      +-- AIRun
           |             |
           |             +-- ToolCallLog
           |             |
           |             +-- FileChange
           |             |
           |             +-- CheckResult
           |             |
           |             +-- Screenshot
           |
           +-- HealthScan
                  |
                  +-- HealthIssue
```

---

## Security Implementation

### Authentication Security

- Django password hashing.
- Session-based authentication.
- CSRF protection.
- Authentication-protected routes.
- Secure invitation tokens.

### Workspace Security

- Workspace-specific database queries.
- Workspace-specific member authorization.
- Workspace-specific website access.
- Workspace-specific change request access.
- Workspace-specific AI execution records.
- Workspace-specific credentials.

### Credential Security

- Fernet-encrypted GitHub access tokens.
- Fernet-encrypted Gmail application passwords.
- Environment-based encryption key.
- Secret values excluded from normal application logs.
- Private environment configuration excluded from Git.

### AI Execution Security

- Approved plan required before execution.
- Backend-controlled repository selection.
- Backend-controlled branch selection.
- Workspace-specific repository allowlists.
- Restricted native AI tools.
- Strict tool argument validation.
- Existing-file modification restrictions.
- Approved target file restrictions.
- Execution limits.
- Duplicate execution prevention.
- Website execution concurrency controls.

### Restricted Files and Directories

The AI execution service blocks access to restricted paths such as:

```text
.env
.env.*
.git/
.github/
config/
credentials.json
token.json
credentials.js
token.js
secrets.js
```

The service also blocks:

- Absolute paths.
- Path traversal.
- Unauthorized directories.
- Unsupported file types.
- Unauthorized file modifications.
- Direct AI commits to the main branch.
- Automatic pull request merging.

---

## Project Structure

```text
changedesk-ai/
|
|-- config/
|   |-- __init__.py
|   |-- settings.py
|   |-- test_settings.py
|   |-- urls.py
|   |-- asgi.py
|   |-- wsgi.py
|
|-- core/
|   |-- migrations/
|   |
|   |-- management/
|   |   |-- __init__.py
|   |   |-- commands/
|   |       |-- __init__.py
|   |       |-- sync_inboxes.py
|   |       |-- identify_requests.py
|   |       |-- clarify_requests.py
|   |       |-- notify_received.py
|   |       |-- generate_plans.py
|   |       |-- run_ai.py
|   |
|   |-- services/
|   |   |-- __init__.py
|   |   |-- email_service.py
|   |   |-- identification_service.py
|   |   |-- notification_service.py
|   |   |-- clarification_service.py
|   |   |-- planning_service.py
|   |   |-- github_service.py
|   |   |-- ai_tools.py
|   |   |-- ai_service.py
|   |
|   |-- templates/
|   |   |-- core/
|   |       |-- base.html
|   |       |-- settings.html
|   |       |-- request_form.html
|   |       |-- request_list.html
|   |       |-- request_detail.html
|   |       |-- run_log.html
|   |
|   |-- __init__.py
|   |-- admin.py
|   |-- apps.py
|   |-- models.py
|   |-- views.py
|   |-- forms.py
|   |-- permissions.py
|   |-- encryption.py
|   |-- settings_forms.py
|   |-- settings_views.py
|   |-- request_forms.py
|   |-- request_views.py
|   |-- run_log_views.py
|   |-- urls.py
|   |-- tests.py
|   |-- test_settings_models.py
|   |-- test_encryption.py
|
|-- test_files/
|   |-- test_database.py
|   |-- test_email_thread.py
|   |-- test_function_calling.py
|   |-- test_gemini.py
|   |-- test_github.py
|   |-- test_github_write.py
|   |-- test_gmail.py
|   |-- test_permissions.py
|   |-- test_playwright.py
|   |-- verify_agency_github.py
|   |-- verify_native_tools.py
|
|-- .env.example
|-- .gitignore
|-- manage.py
|-- requirements.txt
|-- README.md
```

---

## Installation and Setup

### Prerequisites

- Python 3.11 or compatible version.
- Git.
- PostgreSQL database.
- Gemini API key.
- Authorized GitHub repository access.
- Gmail account with application password.
- Internet connectivity.

### Step 1: Clone the Repository

```bash
git clone https://github.com/Nikhilkumar3065/changedesk-ai.git
cd changedesk-ai
```

### Step 2: Create a Virtual Environment

```bash
python -m venv venv
```

Activate on Windows:

```powershell
.\venv\Scripts\Activate.ps1
```

Activate on Linux or macOS:

```bash
source venv/bin/activate
```

### Step 3: Install Dependencies

```bash
python -m pip install -r requirements.txt
```

### Step 4: Install Playwright Chromium

```bash
python -m playwright install chromium
```

### Step 5: Configure Environment Variables

For a new installation, copy `.env.example` to `.env`.

Windows:

```powershell
Copy-Item .env.example .env
```

Linux or macOS:

```bash
cp .env.example .env
```

Configure the required environment variables:

```env
DJANGO_SECRET_KEY=
DJANGO_DEBUG=True
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
DJANGO_CSRF_TRUSTED_ORIGINS=

DB_NAME=postgres
DB_USER=
DB_PASSWORD=
DB_HOST=
DB_PORT=5432
DB_SSLMODE=require

GEMINI_API_KEY=
GEMINI_MODEL=gemini-3.5-flash-lite

CREDENTIAL_ENCRYPTION_KEY=

GITHUB_TOKEN=
GITHUB_OWNER=Nikhilkumar3065

EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=465
EMAIL_HOST_USER=
EMAIL_HOST_PASSWORD=

IMAP_HOST=imap.gmail.com
IMAP_PORT=993
```

Global GitHub and email configuration is retained for standalone integration tests and global email functionality.

Agency-specific website execution and inbox synchronization use credentials stored through the agency Settings interface.

### Step 6: Generate Django Secret Key

For a new installation:

```bash
python -c "from dotenv import set_key; from django.core.management.utils import get_random_secret_key; set_key('.env', 'DJANGO_SECRET_KEY', get_random_secret_key())"
```

### Step 7: Generate Credential Encryption Key

For a new installation:

```bash
python -c "from cryptography.fernet import Fernet; from dotenv import set_key; set_key('.env', 'CREDENTIAL_ENCRYPTION_KEY', Fernet.generate_key().decode())"
```

Do not regenerate the encryption key for an existing installation containing encrypted credentials.

The encryption key must remain stable and be backed up securely.

### Step 8: Verify Configuration

```bash
python manage.py check
```

### Step 9: Apply Database Migrations

```bash
python manage.py migrate
```

Use a PostgreSQL database dedicated to ChangeDesk AI.

### Step 10: Start the Application

```bash
python manage.py runserver
```

Open:

http://127.0.0.1:8000/

### Step 11: Configure Agency Settings

Access the appropriate agency workspace and configure:

- Team members.
- Authorized client websites.
- GitHub credentials.
- Gmail inbox credentials.
- AI execution limits.

The demo repository allowlists are configured on the backend.

A fresh installation requires appropriate workspace records and repository allowlist configuration.

---

## Management Commands

All commands should be executed from the application root directory.

### Initialize Email Synchronization

```bash
python manage.py sync_inboxes --initialize
```

Initializes synchronization for newly configured mailboxes.

### Synchronize Incoming Emails

```bash
python manage.py sync_inboxes
```

Retrieves new client emails from configured agency inboxes.

### Identify Websites and Target Pages

```bash
python manage.py identify_requests
```

Identify a specific request:

```bash
python manage.py identify_requests --request-id 1
```

### Process Client Clarifications

```bash
python manage.py clarify_requests
```

Processes clarification replies and sends clarification questions when required.

### Send Received Notifications

```bash
python manage.py notify_received
```

Sends acknowledgement emails for eligible email-originated change requests.

### Generate AI Change Plans

```bash
python manage.py generate_plans
```

Generate a specific plan:

```bash
python manage.py generate_plans --request-id 1
```

### Execute an Approved Plan in Stage-Only Mode

```bash
python manage.py run_ai --workspace-id 1 --request-id 1 --editor agency_editor_a
```

Stage-only mode allows AI to modify files in memory without creating GitHub branches, commits or pull requests.

Staged modifications are discarded when the command finishes.

### Execute and Publish Approved Changes

```bash
python manage.py run_ai --workspace-id 1 --request-id 1 --editor agency_editor_a --publish
```

Publishing mode:

- Executes the approved change plan.
- Creates an isolated AI branch.
- Commits authorized file changes.
- Creates a GitHub pull request.
- Records execution details.
- Records actual file differences.

The command requires an eligible approved request.

The commands above use the demonstration workspace and request IDs.

---

## Testing

### Django System Checks

```bash
python manage.py check
```

### Dependency Verification

```bash
python -m pip check
```

### Migration Verification

```bash
python manage.py makemigrations --check --dry-run
```

### Automated Django Tests

```bash
python manage.py test core.tests core.test_settings_models core.test_encryption --settings=config.test_settings -v 1
```

Automated tests use isolated test settings and do not modify the development Supabase database.

Latest verified result:

```text
Found 36 test(s).
Creating test database for alias 'default'...
System check identified no issues (0 silenced).

....................................

Ran 36 tests in 2.001s

OK

Destroying test database for alias 'default'...
```

### Standalone Integration Tests

Standalone integration scripts are organized inside:

```text
test_files/
```

Database connection:

```bash
python -m test_files.test_database
```

Gemini API:

```bash
python -m test_files.test_gemini
```

Native function calling:

```bash
python -m test_files.test_function_calling
```

GitHub repository reading:

```bash
python -m test_files.test_github
```

GitHub writing:

```bash
python -m test_files.test_github_write
```

Gmail connectivity:

```bash
python -m test_files.test_gmail
```

Email threading:

```bash
python -m test_files.test_email_thread
```

Playwright:

```bash
python -m test_files.test_playwright
```

Native Gemini tools verification:

```bash
python manage.py shell -c "exec(open('test_files/verify_native_tools.py', encoding='utf-8').read())"
```

Agency-specific GitHub verification:

```bash
python manage.py shell -c "exec(open('test_files/verify_agency_github.py', encoding='utf-8').read())"
```

Standalone integration tests should be run only against authorized test environments.

Some integration scripts send actual emails or create temporary GitHub branches and pull requests.

---

## Verified Integration Results

| Integration | Result |
|---|---|
| PostgreSQL connectivity | Passed |
| Gemini API connectivity | Passed |
| Native Gemini function calling | Passed |
| GitHub repository reading | Passed |
| GitHub branch creation | Passed |
| GitHub commit creation | Passed |
| GitHub pull request creation | Passed |
| Agency GitHub credential isolation | Passed |
| Gmail SMTP authentication | Passed |
| Gmail IMAP authentication | Passed |
| Email threading | Passed |
| Incoming email synchronization | Passed |
| Email-based request creation | Passed |
| Clarification reply processing | Passed |
| Received acknowledgement emails | Passed |
| Playwright Chromium screenshots | Passed |
| AI website identification | Passed |
| AI change plan generation | Passed |
| Editor plan approval | Passed |
| AI stage-only execution | Passed |
| AI GitHub publishing | Passed |
| Python syntax verification | Passed |
| Django system checks | Passed |
| Automated Django tests | 36 passed |

---

## Demonstration Change Requests

| Request ID | Agency | Website | Requested Change |
|---|---|---|---|
| 1 | Digital Agency A | CarePlus Clinic | Update contact number |
| 2 | Digital Agency B | Spice Garden Restaurant | Update opening hours |
| 3 | Digital Agency A | FitZone Gym | Update membership price |

All three change requests successfully received AI-generated change plans.

---

## Demonstration: CarePlus Clinic AI Execution

### Original Request

Update the CarePlus Clinic contact number on the contact page.

### Approved Change

```text
Existing number: +91 00000 11111
Requested number: 9876543210
Target page: contact.html
Target file: contact.html
```

### Stage-Only Execution

| Metric | Recorded Value |
|---|---|
| Run ID | 1 |
| AI Model | gemini-3.5-flash-lite |
| AI Rounds | 5 |
| Tool Calls | 4 |
| Input Tokens | 19941 |
| Output Tokens | 2555 |
| Total Tokens | 22496 |
| Estimated Cost | $0.012370 |
| Execution Duration | 98.609 seconds |
| GitHub Commits | None |
| Pull Requests | None |

Actual staged difference:

```diff
- +91 00000 11111
+ 9876543210
```

Stage-only verification passed.

### GitHub Publishing Execution

| Metric | Recorded Value |
|---|---|
| Run ID | 2 |
| Attempt Number | 2 |
| AI Model | gemini-3.5-flash-lite |
| AI Rounds | 5 |
| Tool Calls | 4 |
| Input Tokens | 19948 |
| Output Tokens | 2577 |
| Thinking Tokens Recorded | 0 |
| Total Tokens | 22525 |
| Estimated Cost | $0.012427 |
| Execution Duration | 137.718 seconds |
| Modified Files | 1 |
| Added Lines | 2 |
| Deleted Lines | 2 |
| Run Status | Checking |

### Native Tool Execution History

| Tool | Result |
|---|---|
| list_files | Success |
| read_file | Success |
| write_file | Success |
| read_file | Success |

### AI Branch

```text
ai/change-1-attempt-2
```

### Base Commit

```text
5b2d3027674fedede042ae6c84b1c1c0853e466f
```

### Head Commit

```text
3574aa012e7e8259887a3d077a431bb59aa9476e
```

### GitHub Pull Request

https://github.com/Nikhilkumar3065/careplus-clinic/pull/2

The requested contact number was successfully modified and committed to the isolated AI branch.

The generated diff also contained an unintended icon modification, demonstrating the importance of automated validation and human review.

The publishing operation verified that the main branch remained unchanged.

No automatic pull request merge was performed.

---

## Development Database Verification

| Record | Verified Count |
|---|---:|
| Agency Workspaces | 2 |
| Client Websites | 3 |
| Change Requests | 3 |
| Change Plans | 3 |
| AI Runs | 2 |
| Tool Call Logs | 8 |
| Committed File Records | 1 |
| Email Threads | 2 |
| Received Notifications | 2 |

These counts represent the demonstrated development database at the time of verification.

---


## GitHub Repositories

### Main Application

https://github.com/Nikhilkumar3065/changedesk-ai

### Client Websites

- CarePlus Clinic:
  https://github.com/Nikhilkumar3065/careplus-clinic

- FitZone Gym:
  https://github.com/Nikhilkumar3065/fitzone-gym

- Spice Garden Restaurant:
  https://github.com/Nikhilkumar3065/spice-garden-restaurant

