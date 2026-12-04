# ChangeDesk AI

**AI-Powered Website Maintenance and Agency Management Platform**

ChangeDesk AI is a web application designed to help digital agencies manage client websites through centralized workspaces, role-based access control and AI-powered integrations.

The platform combines Django, PostgreSQL, Google Gemini, GitHub, Gmail and Playwright to establish an AI-assisted website maintenance system with human oversight and workspace-based security.

## 1. Technology Stack

| Component | Technology | Version |
|---|---|---|
| Programming Language | Python | 3.11.3 |
| Backend Framework | Django | 5.2.20 |
| Frontend | HTML, CSS, JavaScript | — |
| Database | Supabase PostgreSQL | 17.12 |
| Database Driver | Psycopg | 3.3.9 |
| AI Provider | Google Gemini | — |
| AI Model | gemini-3.5-flash-lite | — |
| AI SDK | Google GenAI | 3.7.0 |
| AI Interface | Gemini Interactions API | — |
| AI Tools | Native Function Calling | — |
| Repository Integration | GitHub REST API | — |
| Email Sending | Gmail SMTP | — |
| Email Retrieval | Gmail IMAP | — |
| Browser Automation | Playwright | 1.65.3 |
| Browser Engine | Chromium | — |
| Environment Management | Python-dotenv | 1.2.4 |
| HTTP Requests | Requests | 2.34.2 |
| Sample Website Hosting | GitHub Pages | — |
| Version Control | Git and GitHub | — |

## 2. Implemented Features

### User Authentication

- User registration.
- Secure password hashing using Django authentication.
- User login and logout.
- Automatic login after registration.
- CSRF-protected forms.
- Authentication-protected application routes.
- Session-based authentication.

### Agency Workspace Management

- Automatic workspace creation during agency registration.
- Unique workspace identifiers and slugs.
- Automatic Admin role assignment to agency creators.
- Workspace-specific member management.
- Active workspace selection through authenticated sessions.
- Support for independent agency workspaces.
- Workspace-specific dashboard statistics.

### Role-Based Access Control

The application implements three user roles:

- Admin
- Editor
- Reviewer

Backend permission checks control access to protected application endpoints.

Unauthorized users receive HTTP 403 responses, while attempts to retrieve website records belonging to another workspace return HTTP 404 responses.

### Team Invitations

- Admin-controlled team invitations.
- Email-based member identification.
- Explicit role selection.
- Secure random invitation token generation.
- SHA-256 token hashing before database storage.
- Invitation expiration after 48 hours.
- One-time invitation acceptance.
- Cancellation of older pending invitations when a replacement is generated.
- Invitation history.
- Existing account invitation acceptance.
- New account registration through invitation links.
- Automatic assignment to the invited workspace.
- Automatic assignment of the invited role.
- Copyable invitation links.
- SMTP-based invitation email sending option.
- Invitation login redirection.

### Client Website Management

- Register client websites.
- Store client names and email addresses.
- Store website names and unique slugs.
- Register assigned GitHub repositories.
- Store repository branch information.
- Store live website URLs.
- View registered websites.
- Edit website details.
- Prevent duplicate repository registration within a workspace.
- Enforce workspace-specific repository allowlists.
- Restrict registered demo repositories to their main branch.
- Validate live website URLs.
- Prevent unauthorized website editing.
- Provide direct links to live websites and GitHub repositories.

### Application Dashboard

- Responsive sidebar navigation.
- Role-specific navigation options.
- Workspace information.
- Authenticated user information.
- User role display.
- Total active client websites.
- Total change request count.
- Pending review count.
- Live change count.
- Mobile-responsive interface.
- Shared application layout using Django template inheritance.

## 3. Sample Client Websites

Three independent sample client websites were developed using HTML, CSS and JavaScript.

Each website has five pages and a separate public GitHub repository.

### CarePlus Clinic

A healthcare website that presents clinic information, medical services, doctors and contact details.

**Pages:**

- Home
- About
- Services
- Doctors
- Contact

**GitHub Repository:**

https://github.com/Nikhilkumar3065/careplus-clinic

**Live Website:**

https://nikhilkumar3065.github.io/careplus-clinic/

### FitZone Gym

A fitness website that presents training programs, membership plans and gym information.

**Pages:**

- Home
- About
- Programs
- Membership
- Contact

**GitHub Repository:**

https://github.com/Nikhilkumar3065/fitzone-gym

**Live Website:**

https://nikhilkumar3065.github.io/fitzone-gym/

### Spice Garden Restaurant

A restaurant website that presents food menus, restaurant information, a gallery and contact details.

**Pages:**

- Home
- About
- Menu
- Gallery
- Contact

**GitHub Repository:**

https://github.com/Nikhilkumar3065/spice-garden-restaurant

**Live Website:**

https://nikhilkumar3065.github.io/spice-garden-restaurant/

## 4. Sample Website Defects

The sample websites contain intentional defects to support website maintenance and AI evaluation.

The introduced defects include:

- Broken internal links.
- Missing image alt attributes.
- Missing HTML page titles.
- Oversized image files.
- Outdated sample contact numbers.

These defects provide realistic website modification and maintenance scenarios.

## 5. Demonstration Workspaces

The application contains two independent agency workspaces.

### Digital Agency A

| Member | Role |
|---|---|
| agency_admin_a | Admin |
| agency_editor_a | Editor |
| agency_reviewer_a | Reviewer |

**Assigned websites:**

- CarePlus Clinic
- FitZone Gym

### Digital Agency B

| Member | Role |
|---|---|
| agency_admin_b | Admin |

**Assigned website:**

- Spice Garden Restaurant

Each agency has its own workspace ID, members and registered client websites.

The demo repository allowlist is configured on the backend using workspace IDs.

## 6. Role-Based Permissions

### Admin

- View workspace dashboard.
- View client websites.
- Register client websites.
- Edit client website information.
- Invite team members.
- Assign roles through invitations.
- View workspace team members.
- View invitation history.

### Editor

- Access the assigned workspace.
- View the workspace dashboard.
- View assigned client websites.
- Access resources permitted by the Editor role.

### Reviewer

- Access the assigned workspace.
- View the workspace dashboard.
- View assigned client websites.
- Access resources permitted by the Reviewer role.

Editors and Reviewers cannot register or edit client websites and cannot access team management endpoints.

### Implemented Permission Matrix

| Feature | Admin | Editor | Reviewer |
|---|---|---|---|
| View Dashboard | Yes | Yes | Yes |
| View Client Websites | Yes | Yes | Yes |
| Add Client Websites | Yes | No | No |
| Edit Client Websites | Yes | No | No |
| Invite Team Members | Yes | No | No |
| View Team Management | Yes | No | No |

Permission rules are centralized in `core/permissions.py` and enforced through Django view decorators.

## 7. System Architecture

```text
                    User Browser
                         |
                         v
                  Django Application
                         |
          +--------------+--------------+
          |              |              |
          v              v              v
    Authentication    Workspace       Client Site
       and RBAC       Management      Management
          |              |              |
          +--------------+--------------+
                         |
                         v
                Supabase PostgreSQL

              External Integration Tests
                         |
     +-----------+-------+-------+-----------+
     |           |               |           |
     v           v               v           v
   Gemini      GitHub          Gmail      Playwright
     AI          API         SMTP/IMAP     Chromium
```

The Django backend handles authentication, workspace management, authorization and database operations.

External integration scripts verify connectivity with Gemini, GitHub, Gmail and Playwright.

## 8. PostgreSQL Database Schema

The application uses PostgreSQL hosted on Supabase.

Django ORM manages database models, relationships, constraints and migrations.

The database contains 18 application tables in addition to Django's built-in authentication, administration and session tables.

All tenant-owned application tables contain a `workspace_id` foreign key.

The Workspace table is the root tenant entity. Django's global authentication and framework tables are separate from workspace-owned application tables.

The following schema describes the migrated database structure, including records supporting the broader website maintenance workflow.

### Table 1: core_workspace

Stores agency workspace information.

| Column | Data Type |
|---|---|
| id | BigInt, Primary Key |
| name | Varchar |
| slug | Varchar, Unique |
| created_at | Timestamp |
| updated_at | Timestamp |

### Table 2: core_workspacemember

Stores user memberships and assigned workspace roles.

| Column | Data Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
| user_id | Foreign Key |
| role | Varchar |
| is_active | Boolean |
| joined_at | Timestamp |

Unique constraint: `workspace_id`, `user_id`.

Supported roles:

- admin
- editor
- reviewer

### Table 3: core_invitation

Stores team member invitations.

| Column | Data Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
| email | Varchar |
| role | Varchar |
| token_hash | Varchar, Unique |
| invited_by_id | Foreign Key |
| status | Varchar |
| expires_at | Timestamp |
| accepted_at | Timestamp, Nullable |
| created_at | Timestamp |

Supported invitation statuses:

- pending
- accepted
- expired
- cancelled

### Table 4: core_clientsite

Stores client website and repository information.

| Column | Data Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
| client_name | Varchar |
| client_email | Varchar |
| site_name | Varchar |
| site_slug | Varchar |
| github_owner | Varchar |
| github_repo | Varchar |
| github_branch | Varchar |
| live_url | Varchar |
| credential_alias | Varchar |
| is_active | Boolean |
| created_by_id | Foreign Key |
| created_at | Timestamp |
| updated_at | Timestamp |

Unique constraints:

- `workspace_id`, `site_slug`
- `workspace_id`, `github_owner`, `github_repo`

### Table 5: core_mailbox

Stores agency email mailbox configuration.

| Column | Data Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
| email_address | Varchar, Unique |
| smtp_host | Varchar |
| smtp_port | Integer |
| imap_host | Varchar |
| imap_port | Integer |
| credential_alias | Varchar |
| last_uid | BigInt |
| uid_validity | BigInt |
| is_active | Boolean |
| last_synced_at | Timestamp, Nullable |
| created_at | Timestamp |

Email passwords are not stored directly in this table.

### Table 6: core_changerequest

Stores website change request records.

| Column | Data Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
| site_id | Foreign Key, Nullable |
| created_by_id | Foreign Key, Nullable |
| source | Varchar |
| title | Varchar |
| description | Text |
| requester_email | Varchar |
| target_page | Varchar |
| status | Varchar |
| retry_count | Integer |
| created_at | Timestamp |
| updated_at | Timestamp |
| live_at | Timestamp, Nullable |

Supported request sources:

- form
- email
- health_scan

A database index is defined for `workspace_id` and `status`.

### Table 7: core_emailthread

Stores email conversation records.

| Column | Data Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
| mailbox_id | Foreign Key |
| change_request_id | Foreign Key, Nullable |
| subject | Text |
| sender_email | Varchar |
| original_message_id | Text |
| latest_message_id | Text |
| created_at | Timestamp |

Unique constraint: `mailbox_id`, `original_message_id`.

### Table 8: core_emailmessage

Stores individual incoming and outgoing email records.

| Column | Data Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
| mailbox_id | Foreign Key |
| thread_id | Foreign Key |
| direction | Varchar |
| message_id | Text |
| in_reply_to | Text |
| references | Text |
| sender | Varchar |
| recipient | Varchar |
| subject | Text |
| body | Text |
| notification_type | Varchar |
| delivery_status | Varchar |
| imap_uid | BigInt, Nullable |
| created_at | Timestamp |

Unique constraint: `mailbox_id`, `message_id`.

### Table 9: core_changeplan

Stores structured website modification plans.

| Column | Data Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
| change_request_id | Foreign Key |
| version_number | Integer |
| summary | Text |
| target_pages | JSONB |
| target_files | JSONB |
| planned_changes | JSONB |
| status | Varchar |
| approved_by_id | Foreign Key, Nullable |
| approved_at | Timestamp, Nullable |
| created_at | Timestamp |

Unique constraint: `change_request_id`, `version_number`.

### Table 10: core_airun

Stores AI execution records.

| Column | Data Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
| change_request_id | Foreign Key |
| change_plan_id | Foreign Key |
| attempt_number | Integer |
| model_name | Varchar |
| branch_name | Varchar |
| base_commit_sha | Varchar |
| head_commit_sha | Varchar |
| pull_request_number | Integer, Nullable |
| pull_request_url | Varchar |
| status | Varchar |
| input_tokens | BigInt |
| output_tokens | BigInt |
| thinking_tokens | BigInt |
| total_tokens | BigInt |
| estimated_cost | Decimal, Nullable |
| tool_call_count | Integer |
| execution_seconds | Decimal |
| error_message | Text |
| auto_fix_attempted | Boolean |
| started_at | Timestamp |
| completed_at | Timestamp, Nullable |

Unique constraint: `change_request_id`, `attempt_number`.

### Table 11: core_toolcalllog

Stores AI tool execution records.

| Column | Data Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
| ai_run_id | Foreign Key |
| tool_name | Varchar |
| arguments | JSONB |
| result_summary | Text |
| status | Varchar |
| duration_ms | Integer |
| created_at | Timestamp |

### Table 12: core_filechange

Stores file modification records and code differences.

| Column | Data Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
| ai_run_id | Foreign Key |
| file_path | Text |
| change_type | Varchar |
| diff_content | Text |
| additions | Integer |
| deletions | Integer |
| created_at | Timestamp |

Unique constraint: `ai_run_id`, `file_path`.

### Table 13: core_checkresult

Stores website validation results.

| Column | Data Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
| ai_run_id | Foreign Key |
| page_path | Text |
| check_type | Varchar |
| status | Varchar |
| details | JSONB |
| attempt_number | Integer |
| checked_at | Timestamp |

### Table 14: core_screenshot

Stores website screenshot references.

| Column | Data Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
| ai_run_id | Foreign Key |
| page_path | Text |
| screenshot_type | Varchar |
| storage_path | Text |
| commit_sha | Varchar |
| viewport_width | Integer |
| viewport_height | Integer |
| created_at | Timestamp |

Supported screenshot types:

- before
- after

### Table 15: core_review

Stores human review decisions.

| Column | Data Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
| change_request_id | Foreign Key |
| ai_run_id | Foreign Key |
| reviewer_id | Foreign Key |
| decision | Varchar |
| comment | Text |
| reviewed_at | Timestamp |

Unique constraint: `ai_run_id`.

Supported decisions:

- approved
- sent_back

### Table 16: core_deployment

Stores deployment and rollback records.

| Column | Data Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
| site_id | Foreign Key |
| change_request_id | Foreign Key |
| ai_run_id | Foreign Key |
| approved_by_id | Foreign Key |
| deployment_type | Varchar |
| previous_commit_sha | Varchar |
| deployed_commit_sha | Varchar |
| rollback_of_id | Foreign Key, Nullable |
| live_url | Varchar |
| status | Varchar |
| error_message | Text |
| created_at | Timestamp |
| deployed_at | Timestamp, Nullable |

### Table 17: core_healthscan

Stores website health scan records.

| Column | Data Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
| site_id | Foreign Key |
| trigger_type | Varchar |
| status | Varchar |
| pages_checked | Integer |
| issues_found | Integer |
| started_at | Timestamp |
| completed_at | Timestamp, Nullable |

### Table 18: core_healthissue

Stores website health issue records.

| Column | Data Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
| health_scan_id | Foreign Key |
| site_id | Foreign Key |
| page_path | Text |
| issue_type | Varchar |
| severity | Varchar |
| description | Text |
| suggested_fix | Text |
| draft_request_id | Foreign Key, Nullable |
| status | Varchar |
| created_at | Timestamp |
| resolved_at | Timestamp, Nullable |

## 9. Database Status Definitions

The ChangeRequest model defines the following status choices:

- draft
- clarification_required
- plan_pending
- plan_ready
- approved
- ai_building
- checking
- needs_human_review
- needs_human
- sent_back
- deploying
- live
- failed
- rolled_back
- cancelled

These are database-level status definitions.

## 10. Gemini AI Integration

### Selected AI Model

```text
gemini-3.5-flash-lite
```

**Provider:** Google Gemini

**SDK:** Google GenAI

**Interface:** Gemini Interactions API

The selected model was verified through successful text generation and native function calling tests.

Earlier model requests encountered availability and model-access errors, including HTTP 503 and HTTP 404 responses.

The Gemini Interactions API successfully returned a text response using the selected model.

### Native Function Calling

Native function calling was tested using a website file-listing demonstration tool.

The integration test verified:

- AI model initialization.
- Function declaration.
- AI-generated function calls.
- Function argument retrieval.
- Python function execution.
- Returning function results to Gemini.
- Final AI-generated responses.

### Test Files

```text
test_gemini.py
test_function_calling.py
```

Run:

```bash
python test_gemini.py
python test_function_calling.py
```

## 11. GitHub API Integration

The application uses the GitHub REST API with a fine-grained personal access token.

The token is configured for access to the three sample website repositories.

### Repository Read Operations Verified

- GitHub authentication.
- Repository information retrieval.
- Default branch identification.
- Repository file listing.
- HTML file reading.

### Repository Write Operations Verified

- Creating an isolated AI test branch.
- Reading website files from the branch.
- Modifying an HTML file.
- Committing changes.
- Pushing changes through the GitHub API.
- Creating a pull request.
- Closing the test pull request.
- Removing the temporary test branch.

The repository write test was performed using CarePlus Clinic.

The main branch remained unchanged during the test.

### Test Files

```text
test_github.py
test_github_write.py
```

Run:

```bash
python test_github.py
```

The write integration test performs real GitHub branch, commit and pull request operations. Run it only with authorized demonstration repositories:

```bash
python test_github_write.py
```

## 12. Gmail Integration

The email integration uses Gmail SMTP and IMAP with an application password.

### SMTP Configuration

| Parameter | Value |
|---|---|
| Server | smtp.gmail.com |
| Port | 465 |
| Security | SSL |

### IMAP Configuration

| Parameter | Value |
|---|---|
| Server | imap.gmail.com |
| Port | 993 |
| Security | SSL |

### Verified Email Operations

- SMTP authentication.
- Sending demonstration emails.
- IMAP authentication.
- Inbox access.
- Email searching.
- Email retrieval.
- Email subject verification.
- Message-ID retrieval.

### Email Threading

Email threading was tested using four demonstration messages:

1. Original client request.
2. Request received notification.
3. Ready for review notification.
4. Live notification.

The following email headers were used:

- Message-ID
- In-Reply-To
- References

All four demonstration messages were successfully retrieved, and all three reply relationships were verified.

### Test Files

```text
test_gmail.py
test_email_thread.py
```

Run these commands using a dedicated test Gmail account:

```bash
python test_gmail.py
python test_email_thread.py
```

## 13. Playwright Integration

Playwright uses the Chromium browser engine for automated browser operations and screenshot generation.

The screenshot integration was verified against all three publicly hosted sample websites.

### Verified Browser Operations

- Headless Chromium initialization.
- Website navigation.
- HTTP response validation.
- HTML page title retrieval.
- Font loading.
- Image loading.
- Full-page screenshot generation.
- PNG screenshot storage.

### Screenshot Test Results

| Website | HTTP Status | Screenshot Size | Result |
|---|---:|---:|---|
| CarePlus Clinic | 200 | 1115.98 KB | Passed |
| FitZone Gym | 200 | 462.97 KB | Passed |
| Spice Garden Restaurant | 200 | 709.90 KB | Passed |

### Screenshot Files

```text
screenshots/
    careplus-clinic-before.png
    fitzone-gym-before.png
    spice-garden-restaurant-before.png
```

Temporary screenshots are excluded from Git using `.gitignore`.

### Run Screenshot Test

```bash
python -m playwright install chromium
python test_playwright.py
```

## 14. PostgreSQL Integration

**Database Provider:** Supabase

**Database Engine:** PostgreSQL

**Verified Version:** 17.12

**Database Driver:** Psycopg

**Connection Method:** Session Pooler

**Connection Security:** SSL required

The database integration test verified:

- PostgreSQL authentication.
- Database connectivity.
- PostgreSQL version retrieval.
- Database name retrieval.
- SQL query execution.

Django was configured to use the PostgreSQL backend instead of SQLite for normal application operation.

All application migrations were successfully applied to Supabase.

### Verified Database Records

| Record Type | Count |
|---|---:|
| Application Tables | 18 |
| Agency Workspaces | 2 |
| Workspace Members | 4 |
| Client Websites | 3 |

### Run Database Connection Test

```bash
python test_database.py
```

## 15. Workspace Isolation and Security

The application uses workspace-based authorization to restrict access to agency data.

### Implemented Security Controls

- Django password hashing.
- Authentication-protected views.
- Role-based permission checks.
- Workspace-scoped database queries.
- Active membership validation.
- Workspace session validation.
- Cross-workspace website access restrictions.
- Server-side repository allowlists.
- Duplicate repository prevention.
- CSRF middleware.
- CSRF tokens in POST forms.
- POST-based logout.
- Secure random invitation tokens.
- Hashed invitation token storage.
- Expiring invitation links.
- Single-use invitations.
- Invitation email matching.
- Environment-based API key configuration.
- Sensitive file exclusion using `.gitignore`.
- Transaction-based user and workspace creation.
- Configurable HTTPS redirection and secure cookies when debugging is disabled.
- Same-origin referrer policy.

### Authorization Functions

The following reusable functions are defined in `core/permissions.py`:

| Function | Purpose |
|---|---|
| get_active_membership | Retrieves the authenticated user's active membership |
| get_current_workspace | Retrieves the authorized workspace |
| has_permission | Validates a role-specific permission |
| permission_required | Protects Django views |
| workspace_queryset | Filters records by workspace |
| get_workspace_object | Retrieves a workspace-owned object |

The implemented website management endpoints enforce workspace ownership before retrieving or modifying website records.

## 16. Automated Testing

The application contains automated role permission tests and workspace security tests.

### Role Permission Tests

The permission test suite verifies:

- Admin permissions.
- Editor permissions.
- Reviewer permissions.
- Unknown role rejection.
- Inactive membership rejection.
- Missing membership rejection.
- Unauthorized deployment permissions.
- Unauthorized repository management permissions.

**Test file:**

```text
test_permissions.py
```

Run:

```bash
python test_permissions.py
```

### Workspace and Endpoint Tests

The Django test suite contains 18 automated test cases.

| No. | Test | Result |
|---:|---|---|
| 1 | Unauthenticated dashboard access | Passed |
| 2 | User without workspace membership | Passed |
| 3 | Agency A website isolation | Passed |
| 4 | Agency B website isolation | Passed |
| 5 | Cross-workspace editing through GET | Passed |
| 6 | Cross-workspace modification through POST | Passed |
| 7 | Unauthorized repository registration | Passed |
| 8 | Editor website viewing | Passed |
| 9 | Reviewer website viewing | Passed |
| 10 | Editor website modification restrictions | Passed |
| 11 | Reviewer website modification restrictions | Passed |
| 12 | Unauthorized team management access | Passed |
| 13 | Workspace session manipulation | Passed |
| 14 | Inactive membership rejection | Passed |
| 15 | Invitation creation and token hashing | Passed |
| 16 | Invitation acceptance and reuse prevention | Passed |
| 17 | Expired invitation rejection | Passed |
| 18 | Invitation email mismatch | Passed |

**Test file:**

```text
core/tests.py
```

**Test configuration:**

```text
config/test_settings.py
```

Run:

```bash
python manage.py test core.tests --settings=config.test_settings -v 2
```

The automated endpoint tests use an isolated SQLite test database and Django's in-memory email backend.

This prevents the tests from modifying existing Supabase records or sending real emails.

### Combined Security Test Results

| Test Suite | Total | Passed | Failed |
|---|---:|---:|---:|
| Role Permission Tests | 19 | 19 | 0 |
| Workspace and Endpoint Tests | 18 | 18 | 0 |
| Combined Results | 37 | 37 | 0 |

**Pass Rate: 100%**

These results apply to the implemented permission and endpoint test suites.

## 17. External Integration Test Results

| Integration | Result |
|---|---|
| Gemini Text Generation | Passed |
| Native Function Calling | Passed |
| GitHub Authentication | Passed |
| GitHub Repository Read Access | Passed |
| GitHub Branch Creation | Passed |
| GitHub File Modification | Passed |
| GitHub Commit Creation | Passed |
| GitHub Pull Request Creation | Passed |
| Gmail SMTP Authentication | Passed |
| Gmail Email Sending | Passed |
| Gmail IMAP Authentication | Passed |
| Gmail Email Retrieval | Passed |
| Email Reply Header Verification | Passed |
| Chromium Browser Initialization | Passed |
| CarePlus Clinic Screenshot | Passed |
| FitZone Gym Screenshot | Passed |
| Spice Garden Restaurant Screenshot | Passed |
| PostgreSQL Connectivity | Passed |
| SQL Query Execution | Passed |
| Django System Check | Passed |
| Django Database Migrations | Passed |
| Python Dependency Compatibility | Passed |

## 18. Project Folder Structure

```text
changedesk-ai/
|
|-- config/
|   |-- __init__.py
|   |-- asgi.py
|   |-- settings.py
|   |-- test_settings.py
|   |-- urls.py
|   |-- wsgi.py
|
|-- core/
|   |-- migrations/
|   |   |-- __init__.py
|   |   |-- 0001_initial.py
|   |
|   |-- templates/
|   |   |-- core/
|   |       |-- base.html
|   |       |-- signup.html
|   |       |-- login.html
|   |       |-- home.html
|   |       |-- team_members.html
|   |       |-- accept_invitation.html
|   |       |-- client_sites.html
|   |       |-- site_form.html
|   |
|   |-- __init__.py
|   |-- admin.py
|   |-- apps.py
|   |-- models.py
|   |-- forms.py
|   |-- permissions.py
|   |-- views.py
|   |-- team_views.py
|   |-- site_forms.py
|   |-- site_views.py
|   |-- urls.py
|   |-- tests.py
|
|-- .env.example
|-- .gitignore
|-- manage.py
|-- requirements.txt
|-- README.md
|
|-- test_gemini.py
|-- test_function_calling.py
|-- test_github.py
|-- test_github_write.py
|-- test_gmail.py
|-- test_email_thread.py
|-- test_playwright.py
|-- test_database.py
|-- test_permissions.py
```

Local environment files, virtual environments and generated screenshots are excluded from the repository.

## 19. Environment Variables

The application uses environment variables to manage credentials and configuration.

Copy `.env.example` into a local `.env` file and configure the required values.

```env
# Gemini Configuration

GEMINI_API_KEY=
GEMINI_MODEL=gemini-3.5-flash-lite

# GitHub Configuration

GITHUB_TOKEN=
GITHUB_OWNER=Nikhilkumar3065

# Gmail SMTP Configuration

EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=465
EMAIL_HOST_USER=
EMAIL_HOST_PASSWORD=

# Gmail IMAP Configuration

IMAP_HOST=imap.gmail.com
IMAP_PORT=993

# PostgreSQL Configuration

DB_NAME=postgres
DB_USER=
DB_PASSWORD=
DB_HOST=
DB_PORT=5432
DB_SSLMODE=require

# Django Configuration

DJANGO_SECRET_KEY=
DJANGO_DEBUG=True
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
DJANGO_CSRF_TRUSTED_ORIGINS=
```

`DJANGO_DEBUG=True` is intended for local development only.

Actual API keys, database passwords, GitHub tokens, Django secret keys and Gmail application passwords must never be committed to GitHub.

## 20. Local Installation

### Prerequisites

- Python 3.11
- Git
- PostgreSQL database hosted on Supabase
- Gemini API credentials
- GitHub personal access token
- Dedicated Gmail test account with an application password

### Step 1: Clone the Repository

```bash
git clone https://github.com/Nikhilkumar3065/changedesk-ai.git
cd changedesk-ai
```

### Step 2: Create a Virtual Environment

```bash
python -m venv venv
```

Activate the virtual environment on Windows:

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

### Step 4: Install Chromium

```bash
python -m playwright install chromium
```

### Step 5: Configure Environment Variables

On Windows:

```powershell
Copy-Item .env.example .env
```

On Linux or macOS:

```bash
cp .env.example .env
```

Configure `.env` with the appropriate credentials.

Generate a Django secret key directly inside the environment file:

```bash
python -c "from dotenv import set_key; from django.core.management.utils import get_random_secret_key; set_key('.env', 'DJANGO_SECRET_KEY', get_random_secret_key())"
```

### Step 6: Verify Django Configuration

```bash
python manage.py check
```

### Step 7: Apply Database Migrations

```bash
python manage.py migrate
```

Use a PostgreSQL database dedicated to this application.

### Step 8: Configure Demo Repository Access

The demonstration repository assignments are defined in `config/settings.py`.

```python
DEMO_GITHUB_OWNER = "Nikhilkumar3065"

DEMO_SITE_REPOSITORIES = {
    1: [
        "careplus-clinic",
        "fitzone-gym",
    ],
    2: [
        "spice-garden-restaurant",
    ],
}
```

When using a fresh database, update the workspace IDs to match the actual agency workspace records.

### Step 9: Start the Development Server

```bash
python manage.py runserver
```

Open:

http://127.0.0.1:8000/

## 21. Application Routes

| Route | Purpose | Access |
|---|---|---|
| / | Workspace Dashboard | Authenticated Members |
| /signup/ | Agency Registration | Public |
| /login/ | User Login | Public |
| /logout/ | User Logout | Authenticated, POST |
| /team/ | Team Management | Admin |
| /invite/token/ | Invitation Acceptance | Valid Invitation |
| /sites/ | Client Website Listing | Authenticated Members |
| /sites/add/ | Register Client Website | Admin |
| /sites/id/edit/ | Edit Client Website | Authorized Admin |
| /admin/ | Django Administration | Authorized Staff |

## 22. Application Usage

### Agency Registration

1. Open the signup page.
2. Enter the agency name.
3. Enter a username and email address.
4. Create a secure password.
5. Submit the registration form.
6. The application creates a user account and an independent workspace.
7. The registered user receives the Admin role.
8. The user is redirected to the workspace dashboard.

### Inviting Team Members

1. Sign in as an agency Admin.
2. Open Team Management.
3. Enter the member's email address.
4. Select Admin, Editor or Reviewer.
5. Create the invitation.
6. Copy and privately share the invitation link.
7. The invited member opens the invitation.
8. The member registers or signs in using the corresponding account.
9. The member accepts the invitation.
10. The member joins the existing agency workspace with the assigned role.

### Registering Client Websites

1. Sign in as an agency Admin.
2. Open Client Websites.
3. Click Add Website.
4. Enter the client and website information.
5. Select an authorized GitHub repository.
6. Enter the repository branch and live website URL.
7. Save the website.
8. The website appears in the agency's website list.

## 23. Problems Encountered and Solutions

### Issue 1: Gemini Model Availability

**Problem:**

Some Gemini models returned HTTP 503 availability errors and HTTP 404 model-access errors.

**Solution:**

Selected `gemini-3.5-flash-lite` using the Gemini Interactions API.

Successfully verified text generation and native function calling.

### Issue 2: Email Integration Configuration

**Problem:**

Google Cloud configuration introduced additional setup requirements for Gmail integration.

**Solution:**

Used Gmail SMTP and IMAP with an application password.

Successfully verified email sending, inbox access and email retrieval.

### Issue 3: CSRF Verification Failure

**Problem:**

Invitation form submissions returned HTTP 403 because the browser submitted a null origin.

**Solution:**

Updated the referrer policy from `no-referrer` to `same-origin`.

Django CSRF middleware and form tokens remained enabled.

Invitation creation subsequently worked.

### Issue 4: Incorrect Workspace Creation

**Problem:**

An invited Editor registered through the standard agency signup page instead of accepting the invitation.

This created an additional workspace and assigned the user an Admin role in that workspace.

**Solution:**

Accepted the correct invitation using the existing user account.

Verified that the account received the Editor role in the intended workspace.

Checked that the accidentally created workspace contained no business records before removing it.

### Issue 5: Invitation Login Redirection

**Problem:**

An existing invited user could be redirected to the dashboard before accepting the invitation.

**Solution:**

Updated the invitation login link to include the invitation page as the next URL.

The user could return to the invitation page after authentication and accept the assigned membership.

### Issue 6: Dependency File Encoding

**Solution:**

Generated `requirements.txt` directly from the Python environment using a byte-based file writing command to avoid PowerShell encoding compatibility problems.

Verified the installed dependencies using:

```bash
python -m pip check
```

Result:

```text
No broken requirements found.
```

## 24. Development Principles

- Maintain separate agency workspaces.
- Enforce permissions in the backend.
- Restrict repository access to authorized websites.
- Keep application credentials outside source code.
- Use secure authentication and invitation mechanisms.
- Maintain structured database relationships.
- Verify application behavior through automated testing.
- Keep external integration tests separate from application authorization tests.
- Use isolated test databases to protect existing application data.
- Maintain readable and modular Django code.

## 25. Project Repositories

| Repository | GitHub URL |
|---|---|
| ChangeDesk AI | https://github.com/Nikhilkumar3065/changedesk-ai |
| CarePlus Clinic | https://github.com/Nikhilkumar3065/careplus-clinic |
| FitZone Gym | https://github.com/Nikhilkumar3065/fitzone-gym |
| Spice Garden Restaurant | https://github.com/Nikhilkumar3065/spice-garden-restaurant |

## 26. Author

**Nikhil Kumar**

GitHub: https://github.com/Nikhilkumar3065

## Disclaimer

CarePlus Clinic, FitZone Gym and Spice Garden Restaurant are fictional demonstration websites created for software development and AI-assisted website maintenance testing.

The sample business information, email addresses, contact numbers, prices and website defects are used for demonstration purposes.

---

**ChangeDesk AI — AI-Powered Website Maintenance**