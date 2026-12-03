# ChangeDesk AI

ChangeDesk AI is an AI-powered website maintenance platform that helps agencies receive client change requests, generate modification plans, update website code, perform automated checks and deploy approved changes.

## 1. Project Objectives

- Manage multiple agencies using isolated workspaces.
- Manage client websites and GitHub repositories.
- Receive website change requests through forms and emails.
- Generate AI-powered website modification plans.
- Require editor approval before AI execution.
- Create isolated GitHub branches and pull requests.
- Perform automated website quality checks.
- Capture before-and-after screenshots.
- Require human reviewer approval before deployment.
- Send same-thread email notifications.
- Support website change rollback.
- Monitor website health and AI execution costs.

## 2. Technology Stack

| Component | Technology |
|---|---|
| Programming language | Python 3.11 |
| Backend | Django |
| Frontend | HTML, CSS, JavaScript, Bootstrap |
| Database | Supabase PostgreSQL 17.12 |
| Database driver | Psycopg |
| AI provider | Google Gemini |
| AI model | gemini-3.5-flash-lite |
| AI interface | Gemini Interactions API |
| AI tools | Native function calling |
| Repository integration | GitHub REST API |
| Email sending | Gmail SMTP |
| Email retrieval | Gmail IMAP |
| Browser automation | Playwright Chromium |
| Website parsing | BeautifulSoup (planned) |
| Sample website hosting | GitHub Pages |
| Main application hosting | Render (planned) |
| Screenshot storage | Private Supabase Storage (planned) |
| Version control | Git and GitHub |

## 3. Sample Client Websites

### CarePlus Clinic

Repository:
https://github.com/Nikhilkumar3065/careplus-clinic

Live website:
https://nikhilkumar3065.github.io/careplus-clinic/

Pages: Home, About, Services, Doctors and Contact.

### FitZone Gym

Repository:
https://github.com/Nikhilkumar3065/fitzone-gym

Live website:
https://nikhilkumar3065.github.io/fitzone-gym/

Pages: Home, About, Programs, Membership and Contact.

### Spice Garden Restaurant

Repository:
https://github.com/Nikhilkumar3065/spice-garden-restaurant

Live website:
https://nikhilkumar3065.github.io/spice-garden-restaurant/

Pages: Home, About, Menu, Gallery and Contact.

Each website contains intentional defects for AI evaluation:

- Broken internal link
- Missing image alt attribute
- Missing HTML page title
- Oversized image
- Outdated sample phone number

## 4. User Roles

### Admin

- Manage agency workspace.
- Invite team members.
- Assign member roles.
- Add and manage client websites.
- Configure agency email inbox.
- View dashboard and reports.

### Editor

- Create website change requests.
- Review and approve AI-generated plans.
- Initiate approved AI execution.
- Approve or delete website health-check draft requests.

### Reviewer

- Review AI-generated changes.
- View screenshots, file differences and automated checks.
- Approve or send back changes.
- Authorize deployment and rollback.

## 5. Application Workflow

1. Agency registers and creates a workspace.
2. Admin adds team members and client websites.
3. Client submits a website change request through email or a form.
4. AI identifies the requested website and page.
5. AI requests clarification if necessary.
6. AI generates a short change plan.
7. Editor approves the plan.
8. AI creates an isolated GitHub branch.
9. AI reads and modifies permitted website files.
10. AI commits changes and creates a pull request.
11. System performs automated website checks.
12. AI attempts one automatic repair if checks fail.
13. Reviewer examines screenshots, changes and check results.
14. Reviewer approves or sends back the changes.
15. Approved changes are merged and deployment is verified.
16. Client receives a live notification.
17. Authorized users can roll back deployed changes.

## 6. PostgreSQL Database Schema

The following schema is the proposed database design before implementation.

All tenant-owned application tables contain a workspace_id column. The Workspace table itself is the tenant root, and Django's global authentication and framework tables are exceptions.

### Table 1: core_workspace

Stores agency workspaces.

| Column | Type |
|---|---|
| id | BigInt, Primary Key |
| name | Varchar |
| slug | Varchar, Unique |
| created_at | Timestamp |
| updated_at | Timestamp |

### Table 2: core_workspacemember

Connects users to agency workspaces.

| Column | Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
| user_id | Foreign Key to Django User |
| role | Varchar |
| is_active | Boolean |
| joined_at | Timestamp |

Unique constraint: workspace_id and user_id.

### Table 3: core_invitation

Stores workspace member invitations.

| Column | Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
| email | Varchar |
| role | Varchar |
| token_hash | Varchar |
| invited_by_id | Foreign Key |
| status | Varchar |
| expires_at | Timestamp |
| accepted_at | Timestamp, Nullable |
| created_at | Timestamp |

### Table 4: core_clientsite

Stores client website information.

| Column | Type |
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
| live_url | Text |
| credential_alias | Varchar |
| is_active | Boolean |
| created_by_id | Foreign Key |
| created_at | Timestamp |
| updated_at | Timestamp |

### Table 5: core_mailbox

Stores agency email inbox configuration.

| Column | Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
| email_address | Varchar |
| smtp_host | Varchar |
| smtp_port | Integer |
| imap_host | Varchar |
| imap_port | Integer |
| credential_alias | Varchar |
| last_uid | BigInt |
| uid_validity | BigInt |
| is_active | Boolean |
| last_synced_at | Timestamp |
| created_at | Timestamp |

Passwords are not stored directly in this table.

### Table 6: core_changerequest

Stores incoming website change requests.

| Column | Type |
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

A site may be temporarily unassigned while clarification is required.

### Table 7: core_emailthread

Stores original client email conversations.

| Column | Type |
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

### Table 8: core_emailmessage

Stores individual incoming and outgoing email records.

| Column | Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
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

Duplicate incoming messages must be prevented using mailbox-scoped message identifiers.

### Table 9: core_changeplan

Stores AI-generated plans and editor approvals.

| Column | Type |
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

Unique constraint: change_request_id and version_number.

### Table 10: core_airun

Stores AI execution information.

| Column | Type |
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
| pull_request_url | Text |
| status | Varchar |
| input_tokens | Integer |
| output_tokens | Integer |
| thinking_tokens | Integer |
| total_tokens | Integer |
| estimated_cost | Decimal, Nullable |
| tool_call_count | Integer |
| execution_seconds | Decimal |
| error_message | Text |
| auto_fix_attempted | Boolean |
| started_at | Timestamp |
| completed_at | Timestamp, Nullable |

### Table 11: core_toolcalllog

Stores individual AI tool executions.

| Column | Type |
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

Credentials and secrets must be excluded from tool logs.

### Table 12: core_filechange

Stores files modified by AI.

| Column | Type |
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

### Table 13: core_checkresult

Stores automated post-change validation results.

| Column | Type |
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

Stores before-and-after screenshot references.

| Column | Type |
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

Screenshot files will be stored separately from the database.

### Table 15: core_review

Stores human reviewer decisions.

| Column | Type |
|---|---|
| id | BigInt, Primary Key |
| workspace_id | Foreign Key |
| change_request_id | Foreign Key |
| ai_run_id | Foreign Key |
| reviewer_id | Foreign Key |
| decision | Varchar |
| comment | Text |
| reviewed_at | Timestamp |

### Table 16: core_deployment

Stores deployment and rollback history.

| Column | Type |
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
| live_url | Text |
| status | Varchar |
| error_message | Text |
| created_at | Timestamp |
| deployed_at | Timestamp, Nullable |

### Table 17: core_healthscan

Stores manual and scheduled website health scans.

| Column | Type |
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

Stores individual website health issues.

| Column | Type |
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

## 7. Change Request Statuses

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

Status transitions must be validated by the backend.

## 8. AI Tools

The AI agent will use native function calling with restricted tools:

- list_files
- read_file
- search_files
- write_file

The backend controls branch creation, commits and pull requests.

AI access is restricted to the assigned client repository and approved website files.

Allowed file types:

- HTML
- CSS
- JavaScript
- JPG and JPEG
- PNG
- WEBP
- GIF
- SVG, subject to safe-content validation

The AI cannot access or modify environment files, credentials, application settings or other protected files.

The AI cannot directly merge pull requests or deploy changes.

## 9. Automated Website Checks

After every AI change, the system will check:

- Broken internal links
- Missing image alt attributes
- Missing page titles
- Missing or unreadable image files
- Oversized images during health scans

Playwright will capture before-and-after screenshots for every changed page.

If required validation fails, AI may attempt one automatic repair. If validation still fails, the request moves to Needs Human.

## 10. Security Requirements

- Workspace-based tenant isolation.
- Role-based access control.
- Validate workspace ownership for every database operation.
- Validate repository, branch and file permissions in backend tools.
- Reject unsafe file paths.
- Prevent unauthorized merges and deployments.
- Treat client emails and website content as untrusted data.
- Prevent prompt injection from overriding AI instructions.
- Store API keys and passwords outside source code.
- Redact sensitive information from logs.
- Require human approval for publishing changes.
- Maintain deployment and rollback history.

## 11. AI Execution Limits

AI executions will have configurable limits for:

- Maximum tool calls
- Maximum interaction rounds
- Maximum execution time
- Maximum token usage
- Maximum estimated execution cost

Final limit values must comply with the Project 1 requirements and will be documented before implementing the AI execution service.

## 12. Dashboard

The agency dashboard will display:

- Total client websites
- Request counts by status and website
- Requests awaiting approval
- Successfully deployed requests
- Average request-to-live time
- Sent-back count
- Estimated AI cost per request
- Website health issues

## 13. Environment Variables

Required configuration includes:

- GEMINI_API_KEY
- GEMINI_MODEL
- GITHUB_TOKEN
- GITHUB_OWNER
- EMAIL_HOST
- EMAIL_PORT
- EMAIL_HOST_USER
- EMAIL_HOST_PASSWORD
- IMAP_HOST
- IMAP_PORT
- DB_NAME
- DB_USER
- DB_PASSWORD
- DB_HOST
- DB_PORT
- DB_SSLMODE

Additional Django and storage settings will be documented during implementation.

Actual credentials must never be committed to GitHub.

## 14. Integration Testing

Integration tests completed on December 3, 2026:

| Integration | Result |
|---|---|
| Gemini text generation | Passed |
| Native function calling | Passed |
| GitHub authentication | Passed |
| GitHub read access | Passed for all three repositories |
| GitHub write access | Passed for CarePlus Clinic |
| GitHub branch creation | Passed |
| GitHub pull request creation | Passed |
| SMTP email sending | Passed |
| IMAP email retrieval | Passed |
| Email reply headers | Passed |
| Playwright screenshots | Passed for all three live websites |
| PostgreSQL connectivity | Passed |
| SQL query execution | Passed |

Selected AI model: gemini-3.5-flash-lite.

Verified API: Gemini Interactions API.

Earlier model tests encountered HTTP 503 availability errors and HTTP 404 model-access restrictions.

## 15. Evaluation

The completed application will include at least 20 sample website change requests with expected modified files.

A single evaluation command will report:

- Total test cases
- Passed test cases
- Failed test cases
- Pass percentage

Additional tests will verify workspace isolation, allowed file access, approval enforcement, malicious email handling and rollback correctness.

## 16. Development Phases

### Phase 1: Foundation

Sample websites, external integrations, database schema, Django setup, authentication, workspaces, roles and client website management.

### Phase 2: Requests and AI

Request forms, email ingestion, clarification, change planning, editor approval and AI repository modifications.

### Phase 3: Validation and Review

Automated checks, screenshots, diffs, reviewer approval, deployment, notifications and rollback.

### Phase 4: Health Monitoring and Evaluation

Scheduled health scans, dashboard, security testing, evaluation suite and final deployment.

## 17. Current Status

Completed:

- Three sample website repositories
- Three sample website deployments
- AI model verification
- Native function calling test
- GitHub integration tests
- SMTP and IMAP integration tests
- Email threading header tests
- Playwright screenshot tests
- PostgreSQL connection test
- Initial database schema documentation

Pending:

- Django application implementation
- Database migrations
- Workspace isolation
- Complete change request workflow
- Automated validation
- Human review and deployment
- Website health monitoring
- Evaluation suite
- Final application hosting

## Disclaimer

The three sample client websites represent fictional businesses. All business information, prices, contact details and demonstration forms are intended for software testing only.