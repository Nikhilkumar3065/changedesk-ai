# ChangeDesk AI

### AI-Powered Website Change Management Platform

ChangeDesk AI is a multi-tenant, AI-powered website maintenance and change management platform that enables digital agencies to receive client website change requests, generate AI-assisted implementation plans, modify website files, validate changes, review modifications, deploy approved changes, and perform individual rollbacks.

The platform combines artificial intelligence, GitHub automation, automated website validation, email communication, and human approval to provide a controlled website maintenance workflow.

---

## Technology Badges

![Python](https://img.shields.io/badge/Python-3.11.3-blue?logo=python&logoColor=white)
![Django](https://img.shields.io/badge/Django-5.2.20-092E20?logo=django&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Database-4169E1?logo=postgresql&logoColor=white)
![Supabase](https://img.shields.io/badge/Supabase-Database-3ECF8E?logo=supabase&logoColor=white)
![Gemini](https://img.shields.io/badge/Google-Gemini_AI-4285F4?logo=google&logoColor=white)
![HTML](https://img.shields.io/badge/HTML5-Frontend-E34F26?logo=html5&logoColor=white)
![CSS](https://img.shields.io/badge/CSS3-Styling-1572B6?logo=css3&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-Frontend-F7DF1E?logo=javascript&logoColor=black)
![GitHub](https://img.shields.io/badge/GitHub-Version_Control-181717?logo=github&logoColor=white)
![Playwright](https://img.shields.io/badge/Playwright-Browser_Automation-2EAD33?logo=playwright&logoColor=white)
![Gmail](https://img.shields.io/badge/Gmail-Email_Integration-EA4335?logo=gmail&logoColor=white)
![Tests](https://img.shields.io/badge/Regression_Tests-121_Passed-success)

---

## Table of Contents

- [Project Overview](#project-overview)
- [Problem Statement](#problem-statement)
- [Project Objectives](#project-objectives)
- [Key Features](#key-features)
- [Languages Used](#languages-used)
- [Technology Stack](#technology-stack)
- [Tools and Technologies](#tools-and-technologies)
- [AI Model](#ai-model)
- [System Architecture](#system-architecture)
- [Application Workflow](#application-workflow)
- [User Roles and Permissions](#user-roles-and-permissions)
- [Application Modules](#application-modules)
- [AI Native Tool Calling](#ai-native-tool-calling)
- [Automated Validation](#automated-validation)
- [Automatic Repair](#automatic-repair)
- [Website Preview](#website-preview)
- [Human Review](#human-review)
- [Deployment and Rollback](#deployment-and-rollback)
- [Email Notification System](#email-notification-system)
- [Background Worker](#background-worker)
- [Database Architecture](#database-architecture)
- [Project Structure](#project-structure)
- [Sample Client Websites](#sample-client-websites)
- [Installation and Setup](#installation-and-setup)
- [Application Commands](#application-commands)
- [Security Features](#security-features)
- [Testing and Verification](#testing-and-verification)
- [Actual Project Demonstration](#actual-project-demonstration)
- [Project Benefits](#project-benefits)
- [Author](#author)

---

## Project Overview

Digital agencies frequently receive website maintenance requests from clients through emails and other communication channels.

These requests may include:

- Updating contact information.
- Changing website headings.
- Updating membership prices.
- Modifying opening hours.
- Updating promotional content.
- Correcting broken internal links.
- Adding missing image alt attributes.
- Correcting HTML page titles.
- Replacing approved website images.

Traditionally, these changes require developers to manually understand the request, locate the correct website files, implement modifications, perform testing, and publish the updated website.

ChangeDesk AI automates this workflow using artificial intelligence while maintaining human control over implementation authorization and production deployment.

The application allows multiple digital agencies to independently manage their client websites, team members, email accounts, GitHub credentials, AI executions, approvals, and deployment history.

---

## Problem Statement

Manual website maintenance creates several challenges for digital agencies:

- Time-consuming handling of client change requests.
- Difficulty identifying the correct website and page.
- Repetitive development tasks.
- Delays in implementing minor website changes.
- Risk of modifying unrelated website content.
- Inconsistent testing and validation.
- Limited visibility into change history.
- Difficulty tracking AI-generated modifications.
- Risk of unauthorized production deployment.
- Difficulty reversing individual website changes.
- Lack of centralized client communication.

ChangeDesk AI addresses these challenges through a centralized, AI-assisted website change management system.

---

## Project Objectives

The primary objectives of ChangeDesk AI are:

- Automate repetitive website maintenance activities.
- Convert client requests into structured implementation plans.
- Integrate artificial intelligence with real development tools.
- Maintain human approval before AI execution and production deployment.
- Protect website repositories from unauthorized changes.
- Validate AI-generated modifications automatically.
- Provide visual and technical evidence of website changes.
- Maintain client communication within original email conversations.
- Track AI execution costs, tokens, and tool usage.
- Support individual website change rollback.
- Maintain secure data isolation between digital agencies.

---

## Key Features

| Feature | Description |
|---|---|
| Multi-Tenant Architecture | Supports multiple independent digital agency workspaces |
| User Authentication | Secure login, registration, and logout |
| Role-Based Access Control | Admin, Editor, and Reviewer permissions |
| Team Management | Invite and manage agency team members |
| Client Website Management | Register and manage client websites and repositories |
| Agency Settings | Configure agency-specific credentials and AI limits |
| Email Integration | Receive website change requests through Gmail |
| Request Forms | Create website change requests through the application |
| AI Request Identification | Identify the intended client website and target page |
| Client Clarification | Request additional information when necessary |
| AI Change Planning | Generate structured website modification plans |
| Plan Versioning | Preserve previous plans and approval history |
| Editor Approval | Authorize implementation before AI execution |
| Native AI Tool Calling | Allow Gemini to interact with restricted backend tools |
| GitHub Integration | Read files, create branches, publish commits, and open PRs |
| Background Processing | Execute authorized AI jobs through a durable worker |
| Automated Validation | Check links, image references, alt attributes, and titles |
| Automatic Repair | Attempt one controlled repair of eligible validation failures |
| Before-and-After Screenshots | Capture visual evidence from exact Git commits |
| Website Preview | Generate isolated, signed previews |
| Code Differences | Display actual modified lines |
| Human Review | Inspect AI-generated changes before deployment |
| Send Back | Return changes to the Editor with Reviewer feedback |
| AI Retry | Execute a new authorized attempt while preserving history |
| Failed-Check Override | Record reasoned approval for eligible unresolved checks |
| Production Deployment | Merge Reviewer-approved changes into the default branch |
| Live Verification | Verify publication and actual public website content |
| Email Notifications | Send received, ready, and live notifications |
| Individual Rollback | Reverse selected deployed changes |
| Execution Run Log | Track model usage, costs, tool calls, and outcomes |
| Image Asset Operations | Replace approved compatible PNG assets |
| Security Controls | Enforce workspace, repository, branch, and file restrictions |

---

## Languages Used

| Language | Version / Type | Purpose |
|---|---|---|
| Python | 3.11.3 | Backend development, AI integration, validation, automation |
| HTML | HTML5 | Application templates and client websites |
| CSS | CSS3 | User interface styling and responsive layouts |
| JavaScript | JavaScript | Frontend interactions and browser functionality |
| SQL | PostgreSQL SQL | Database operations and relational data management |
| Markdown | Markdown | Project documentation |
| PowerShell | Windows Shell | Local development and management commands |
| Bash | Shell | Server and deployment process commands |

---

## Technology Stack

| Layer | Technology |
|---|---|
| Frontend | HTML5, CSS3, JavaScript |
| Backend | Python, Django |
| Template Engine | Django Templates |
| Database | PostgreSQL |
| Cloud Database | Supabase |
| Database Driver | Psycopg |
| Artificial Intelligence | Google Gemini |
| AI Model | gemini-3.5-flash-lite |
| AI SDK | Google Gen AI SDK |
| AI Execution | Gemini Interactions API |
| AI Integration | Native Function Calling |
| Email Integration | Gmail SMTP and IMAP |
| Repository Management | GitHub REST and GraphQL APIs |
| Browser Automation | Playwright |
| Browser Engine | Chromium |
| Background Processing | Django Management Commands |
| Worker Coordination | PostgreSQL Advisory Locks |
| Client Website Hosting | GitHub Pages |
| Version Control | Git and GitHub |
| Environment Configuration | Environment Variables |
| Testing | Django Test Framework |

---

## Tools and Technologies

| Tool / Technology | Category | Usage in ChangeDesk AI |
|---|---|---|
| Python | Programming Language | Core backend logic and automation |
| Django | Web Framework | Authentication, routing, ORM, forms, and application services |
| Django ORM | Database Management | Database queries and relational model management |
| Django Templates | Frontend Rendering | Dynamic application pages |
| Django Management Commands | Automation | Worker execution, validation, notifications, and administrative operations |
| PostgreSQL | Relational Database | Persistent storage of application data |
| Supabase | Cloud Database | Hosting the PostgreSQL database |
| Psycopg | Database Driver | Connecting Django with PostgreSQL |
| Google Gemini | Artificial Intelligence | Request identification, planning, implementation, and repair |
| Google Gen AI SDK | AI Integration | Communication with Gemini |
| Gemini Interactions API | AI Execution | Native tool-based AI interactions |
| GitHub REST API | Repository Automation | Repository inspection, branch operations, PR management, and verification |
| GitHub GraphQL API | Repository Automation | Controlled commit creation and expected-head protection |
| GitHub Pages | Website Hosting | Public hosting of sample client websites |
| GitHub Actions | Publication Pipeline | Website publication and deployment status |
| Git | Version Control | Source code tracking and history |
| Gmail SMTP | Email Delivery | Sending client notifications and clarification emails |
| Gmail IMAP | Email Retrieval | Reading incoming client requests and replies |
| Python Requests | HTTP Communication | External API and HTTP operations |
| Playwright | Browser Automation | Screenshot generation and frontend verification |
| Chromium | Browser Engine | Rendering website snapshots and application pages |
| PostgreSQL Advisory Locks | Concurrency Control | Preventing conflicting worker operations |
| Credential Encryption | Security | Protecting stored mailbox and GitHub credentials |
| Signed Preview Tokens | Security | Controlled, expiring website preview access |
| Environment Variables | Configuration | Secure application configuration |
| Django Test Framework | Testing | Unit, integration, permission, and regression testing |
| unittest.mock | Testing | Isolating external API and SMTP operations |
| Visual Studio Code | IDE | Application development and debugging |
| PowerShell | Terminal | Windows development commands |

---

## AI Model

ChangeDesk AI uses the Google Gemini model:

```text
gemini-3.5-flash-lite
```

### AI Capabilities

The AI model is used for:

- Understanding client change requests.
- Identifying the correct client website.
- Identifying relevant website pages and files.
- Generating structured implementation plans.
- Reading authorized website source files.
- Implementing approved changes.
- Processing Reviewer feedback.
- Performing authorized validation repair attempts.
- Generating implementation summaries.

### Native Function Calling

Gemini interacts with backend functions through native tool calling rather than relying only on generated text responses.

The application controls which tools are available and validates every authorized operation before execution.

The AI cannot independently approve its own work, authorize production deployment, or bypass repository and workspace restrictions.

### AI Execution Limits

Each agency can configure AI execution limits.

Supported limits include:

| Setting | Purpose |
|---|---|
| Maximum Tool Calls | Restricts backend tool usage |
| Maximum AI Rounds | Limits model interaction rounds |
| Maximum Execution Duration | Restricts processing duration |
| Maximum Output Tokens | Controls generated output |
| Maximum Estimated Cost | Restricts estimated execution expense |
| Maximum Automatic Repair Attempts | Limits repair attempts |
| Maximum Concurrent Runs Per Website | Prevents conflicting AI executions |

Every AI Run stores a snapshot of the applicable execution settings.

---

## System Architecture

```mermaid
flowchart TD
    A[Client Email or Request Form] --> B[Django Application]
    B --> C[Request Identification]
    C --> D[Gemini AI Planning]
    D --> E[Editor Approval]
    E --> F[PostgreSQL Job Reservation]
    F --> G[Workflow Worker]
    G --> H[Gemini Native Tool Calling]
    H --> I[GitHub AI Branch and Pull Request]
    I --> J[Automated Validation]
    J --> K[Playwright Screenshots]
    K --> L[Automatic Repair When Eligible]
    L --> M[Human Review]
    M --> N{Reviewer Decision}
    N -->|Send Back| O[Editor Retry Authorization]
    O --> F
    N -->|Approve| P[Authorized GitHub Merge]
    P --> Q[GitHub Pages Publication]
    Q --> R[Live Website Verification]
    R --> S[Deployment History]
    S --> T[Individual Rollback]
    B <--> U[(Supabase PostgreSQL)]
    B <--> V[Gmail SMTP and IMAP]
    H <--> W[GitHub APIs]
```

### Architecture Components

| Component | Responsibility |
|---|---|
| Django Application | Frontend, authentication, authorization, and workflow management |
| PostgreSQL Database | Persistent storage and operation reservations |
| Gemini AI Service | Identification, planning, implementation, and repair |
| GitHub Service | Repository operations and commit verification |
| Validation Service | Automated website checks |
| Screenshot Service | Visual comparison evidence |
| Preview Service | Isolated website previews |
| Review Service | Reviewer decisions and retry authorization |
| Deployment Service | Authorized merging and live verification |
| Rollback Service | Individual change reversal |
| Notification Service | Client email communication |
| Workflow Worker | Durable background processing |

---

## Application Workflow

```text
Client Submits Website Change Request
                |
                v
Website and Page Identification
                |
                v
AI Generates Change Plan
                |
                v
Editor Reviews and Approves Plan
                |
                v
Editor Queues AI Execution
                |
                v
Background Worker Processes Request
                |
                v
Gemini Reads Authorized Website Files
                |
                v
Gemini Implements Approved Changes
                |
                v
Isolated AI Branch Created
                |
                v
GitHub Commit and Pull Request
                |
                v
Automated Website Validation
                |
                v
Before-and-After Screenshots
                |
                v
Automatic Repair When Eligible
                |
                v
Human Review
                |
       +--------+--------+
       |                 |
    Approve           Send Back
       |                 |
       v                 v
Authorized Merge     Reviewer Feedback
       |                 |
       v                 v
Live Verification    Authorized AI Retry
       |
       v
Deployment History
       |
       v
Individual Rollback When Requested
```

---

## User Roles and Permissions

ChangeDesk AI implements three primary agency roles.

### Admin

The Admin is responsible for managing the agency workspace and its configuration.

Responsibilities include:

- Managing team members.
- Inviting new users.
- Managing client websites.
- Configuring agency mailbox credentials.
- Configuring GitHub credentials.
- Managing AI execution settings.
- Viewing agency requests and dashboard information.

### Editor

The Editor is responsible for preparing and authorizing website modifications.

Responsibilities include:

- Creating change requests.
- Reviewing incoming client requests.
- Generating AI change plans.
- Editing draft plans.
- Approving implementation plans.
- Starting authorized AI execution.
- Reviewing execution logs.
- Processing Reviewer feedback.
- Authorizing AI retries.

### Reviewer

The Reviewer is responsible for reviewing implementation evidence and authorizing website deployment.

Responsibilities include:

- Inspecting original client requests.
- Reviewing approved plans.
- Comparing website screenshots.
- Inspecting actual code differences.
- Reviewing automated validation results.
- Approving website modifications.
- Sending changes back with feedback.
- Recording eligible failed-check overrides with reasons.
- Authorizing GitHub merges.
- Verifying live deployments.
- Performing individual rollbacks.

### Permission Matrix

| Functionality | Admin | Editor | Reviewer |
|---|:---:|:---:|:---:|
| View Dashboard | Yes | Yes | Yes |
| View Client Websites | Yes | Yes | Yes |
| Manage Client Websites | Yes | No | No |
| Manage Team Members | Yes | No | No |
| Configure Mailbox | Yes | No | No |
| Configure GitHub Access | Yes | No | No |
| Manage AI Settings | Yes | No | No |
| View Change Requests | Yes | Yes | Yes |
| Create Change Requests | No | Yes | No |
| Edit Draft Plans | No | Yes | No |
| Approve Change Plans | No | Yes | No |
| Run AI | No | Yes | No |
| Authorize AI Retry | No | Yes | No |
| Review Website Changes | No | No | Yes |
| Approve Deployment | No | No | Yes |
| Send Back Changes | No | No | Yes |
| Merge Approved Changes | No | No | Yes |
| Verify Live Deployment | No | No | Yes |
| Rollback Changes | No | No | Yes |

---

## Application Modules

### 1. Authentication Module

Provides secure user registration, authentication, logout, session management, and access control.

### 2. Workspace Management Module

Allows multiple digital agencies to independently manage their data and operations.

Each workspace maintains its own:

- Team members.
- Client websites.
- Mailbox configuration.
- GitHub credentials.
- AI execution settings.
- Change requests.
- AI Runs.
- Review history.
- Deployment history.

### 3. Team Management Module

Supports agency team invitations and role assignment.

Users can accept invitation links and join their authorized agency workspace.

### 4. Client Website Management Module

Maintains registered client website information, including:

- Website name.
- Client name.
- Client email.
- Repository owner.
- Repository name.
- Default branch.
- Registered website URL.

### 5. Agency Settings Module

Provides agency-specific configuration for:

- Gmail mailbox credentials.
- GitHub repository access.
- AI execution limits.
- Connection status.
- Credential management.

Sensitive credentials are stored securely and are not exposed to the frontend.

### 6. Change Request Management Module

Supports website change requests originating from:

- Client email.
- Application request form.

Each request stores its description, source, website, target page, requester details, status, and execution history.

### 7. Client Clarification Module

When a client request does not contain sufficient information, the application supports requesting clarification through the original email conversation.

Clarification information is associated with the existing change request.

### 8. AI Planning Module

Generates a structured website implementation plan containing:

- Change summary.
- Target website pages.
- Authorized files.
- Planned modifications.

The Editor must approve the plan before implementation begins.

### 9. Plan Versioning Module

Supports draft plans, editing, approval, rejection, and controlled revision.

Previous approved plan contents and approval history are preserved.

Reviewer feedback can require a newly approved plan version before retry.

### 10. AI Execution Module

Executes approved website changes using Gemini native tool calling.

The AI operates within authorized repository and file boundaries.

### 11. Run Log Module

Provides execution transparency by displaying:

- AI model.
- Execution attempt.
- Approved plan.
- Tool call history.
- Tool arguments and safe results.
- Input token usage.
- Output token usage.
- Thinking tokens when recorded.
- Total tokens.
- Estimated execution cost.
- Execution duration.
- Configured execution limits.
- GitHub branch and PR details.
- Modified files.
- Automatic repair outcome.
- Termination reason.

### 12. Validation Module

Automatically checks modified website pages and records the results against the associated AI commit.

### 13. Screenshot Module

Captures website screenshots before and after AI implementation using Playwright and Chromium.

### 14. Preview Module

Generates isolated website previews using exact repository snapshots and signed, expiring access links.

### 15. Human Review Module

Provides Reviewer approval, Send Back, reasoned override, and feedback-based retry functionality.

### 16. Deployment Module

Merges Reviewer-approved changes and verifies the actual public website before marking the deployment live.

### 17. Notification Module

Provides received, ready-for-review, and approved-and-live email notifications.

### 18. Rollback Module

Supports reversing individual deployed changes without rewriting Git history.

### 19. Workflow Worker Module

Processes durable AI execution jobs, inbox polling, validation, repair, and notification dispatch.

### 20. Image Asset Module

Supports controlled replacement of existing compatible PNG assets using explicitly authorized image sources within the same repository.

Binary file integrity is checked using image validation and content hashes.

---

## AI Native Tool Calling

The following table describes the main tool capabilities exposed through the AI execution service.

| Tool Capability | Description |
|---|---|
| List Files | Lists permitted website repository files |
| Read File | Reads authorized website source files |
| Search Content | Locates relevant website content where supported |
| Write File | Stages authorized website modifications |
| Image Asset Replacement | Replaces an approved PNG with a compatible authorized repository asset |

GitHub branch creation, commit publishing, and pull request creation are controlled by backend services.

### Tool Security

Every tool operation is restricted by:

- Workspace ownership.
- Registered website identity.
- Authorized GitHub repository.
- Approved change plan.
- Authorized file paths.
- Isolated AI branch.
- Expected commit identity.
- Execution limits.

The AI cannot obtain unrestricted filesystem or network access.

---

## Automated Validation

After AI-generated changes are published to an isolated branch, the application performs automated website validation.

| Validation Check | Description |
|---|---|
| Broken Internal Links | Detects invalid internal website links |
| Missing Alt Attributes | Detects images without required alt attributes |
| Missing Images | Detects unavailable local image references |
| Missing Page Titles | Detects missing or invalid HTML title elements |

Validation results contain:

- Page path.
- Check type.
- Validation status.
- Validation attempt number.
- Associated commit SHA.
- Detailed findings.

Automated checks are performed against the actual AI-generated website snapshot.

Human review remains necessary because successful HTML checks do not guarantee that every change matches the client's request.

---

## Automatic Repair

When an eligible automated validation check fails, ChangeDesk AI can initiate one controlled automatic repair attempt.

The repair workflow includes:

1. Identify the failed validation check.
2. Verify repair eligibility.
3. Verify the remaining execution budget.
4. Reserve the automatic repair attempt.
5. Provide the relevant failure information to Gemini.
6. Allow restricted repair tool operations.
7. Verify that the repair remains within the authorized scope.
8. Publish the repair when verification succeeds.
9. Perform another validation attempt.

If the repair cannot be completed safely, the request is marked:

```text
Needs Human
```

The application blocks unrelated HTML modifications, unauthorized file writes, unsafe markup, and violations of approved repair scope.

Actual blocked repair attempts and the resulting security decisions are preserved in the Run Log.

---

## Website Preview

The application supports isolated before-and-after website previews.

Preview functionality includes:

- Base commit snapshots.
- AI head commit snapshots.
- Associated HTML, CSS, JavaScript, and supported assets.
- Signed preview access.
- Expiring preview links.
- Separate preview origin.
- Workspace-aware authorization.
- Exact commit verification.

### Before-and-After Screenshots

Playwright renders the original and modified website pages using Chromium.

Screenshots are captured at:

```text
1440 × 900
```

The Reviewer can compare:

- Original website appearance.
- AI-modified website appearance.
- Actual changed lines.
- Automated validation results.

Preview links shared with external clients require a client-accessible HTTPS preview origin.

---

## Human Review

The human review interface provides:

- Original client request.
- Client clarification information.
- Approved change plan.
- Authorized files.
- GitHub pull request details.
- Before-and-after screenshots.
- Validation results.
- Actual code differences.
- Automatic repair information.
- AI execution statistics.

### Approve

An authorized Reviewer can approve an eligible change after inspecting its implementation evidence.

Approval is associated with the exact reviewed commit.

### Send Back

The Reviewer can reject the current implementation and provide corrective feedback.

The previous AI Run, plan, screenshots, validation checks, and pull request are preserved.

### AI Retry

An Editor can authorize a fresh AI attempt following a valid Send Back decision.

The application can require a new approved plan version when the Reviewer requests plan revision.

### Failed-Check Approval

Eligible unresolved validation failures can be approved only with an explicit Reviewer reason.

Security-blocked or uncertain AI operations cannot bypass their restrictions through this feature.

---

## Deployment and Rollback

### Deployment

The production deployment process requires:

1. Valid Editor-approved plan.
2. Completed AI execution.
3. Required review evidence.
4. Authorized Reviewer approval.
5. Verified pull request identity.
6. Verified approved head commit.
7. Authorized GitHub merge.
8. GitHub Pages publication.
9. Public website content verification.

The application does not mark a change live merely because a GitHub merge has completed.

The published website must match the verified deployment evidence.

### Individual Rollback

ChangeDesk AI supports reversing an individual deployed change.

Rollback functionality:

- Requires authorized Reviewer confirmation.
- Records a rollback reason.
- Verifies the original deployment.
- Preserves unrelated subsequent changes when safely possible.
- Detects conflicting modifications.
- Creates a new auditable Git commit.
- Preserves original repository history.
- Preserves original deployment records.
- Verifies rollback publication.
- Prevents duplicate rollback of the same change.

The application blocks conflicting or uncertain operations instead of automatically overwriting unrelated website content.

---

## Email Notification System

ChangeDesk AI integrates with Gmail using SMTP and IMAP.

### Incoming Email Processing

IMAP is used to:

- Read incoming client change requests.
- Identify clarification replies.
- Associate messages with existing requests.
- Preserve original message identifiers.
- Prevent duplicate message processing.
- Process agency mailboxes independently.

### Outgoing Email Notifications

SMTP is used for the following notification types:

| Notification | Purpose |
|---|---|
| Request Received | Confirms receipt of a client website request |
| Clarification | Requests additional information when necessary |
| Ready for Review | Provides a preview of the prepared website changes |
| Approved and Live | Provides the verified live website link |

### Email Threading

Email-originated requests preserve the original conversation using:

- Original message ID.
- In-Reply-To header.
- References header.
- Original subject.
- Original client recipient.
- Authorized agency mailbox.

### Delivery Protection

The notification system includes:

- Delivery reservation.
- Duplicate prevention.
- Delivery status tracking.
- Confirmed failure handling.
- Uncertain delivery handling.
- Workspace-specific mailbox authorization.

Requests without an original email thread are handled without fabricating conversation history.

---

## Background Worker

ChangeDesk AI uses a durable background processing mechanism built with Django management commands and PostgreSQL.

The worker processes authorized AI executions without requiring the browser to remain blocked during the entire execution.

### Worker Responsibilities

- Claim queued AI executions.
- Verify execution authorization.
- Enforce configured limits.
- Execute Gemini tool interactions.
- Publish authorized website modifications.
- Perform automated validation.
- Generate screenshots.
- Process eligible automatic repairs.
- Update request statuses.
- Poll configured agency mailboxes.
- Dispatch eligible client notifications.
- Handle interrupted operations.

### Concurrency Protection

PostgreSQL advisory locks and atomic database operations prevent conflicting workers from claiming the same job.

The worker requires a direct or session-pooled PostgreSQL connection that supports session advisory locks.

### Interrupted-Run Recovery

The application preserves execution records across restarts.

Operations with uncertain external effects are blocked for reconciliation instead of being blindly repeated.

---

## Database Architecture

ChangeDesk AI uses PostgreSQL hosted on Supabase.

The database stores relational application data with workspace ownership and persistent operation history.

### Main Database Entities

| Entity | Purpose |
|---|---|
| User | Application authentication accounts |
| Workspace | Independent digital agency |
| Workspace Member | Workspace membership and role assignment |
| Invitation | Team member invitation records |
| Client Website | Registered websites and repository information |
| Mailbox | Agency email configuration |
| GitHub Credential | Encrypted agency GitHub access |
| AI Execution Settings | Configurable agency execution limits |
| Change Request | Client website modification request |
| Email Thread | Original client email conversation |
| Email Message | Incoming and outgoing email records |
| Change Plan | AI-generated implementation plans and versions |
| AI Run | AI execution history |
| Tool Call Log | Native tool calls and execution audit information |
| File Change | Modified files and code differences |
| Check Result | Automated validation findings |
| Screenshot | Before-and-after visual evidence |
| Review | Reviewer approval and Send Back decisions |
| Deployment | Website deployment and rollback history |

### Database Relationships

```text
Workspace
    |
    +-- Workspace Members
    +-- Invitations
    +-- Client Websites
    +-- Mailboxes
    +-- GitHub Credentials
    +-- AI Execution Settings
    |
    +-- Change Requests
            |
            +-- Email Threads
            |       |
            |       +-- Email Messages
            |
            +-- Change Plans
            |
            +-- AI Runs
                    |
                    +-- Tool Call Logs
                    +-- File Changes
                    +-- Validation Results
                    +-- Screenshots
                    +-- Reviews
                    +-- Deployments
                            |
                            +-- Rollback Records
```

---

## Project Structure

The main application is organized into configuration, core application modules, services, templates, management commands, and regression tests.

```text
changedesk-ai/
|
|-- config/
|   |-- settings.py
|   |-- test_settings.py
|   |-- preview_settings.py
|   |-- preview_urls.py
|   |-- urls.py
|   |-- asgi.py
|   |-- wsgi.py
|
|-- core/
|   |-- migrations/
|   |
|   |-- services/
|   |   |-- ai_service.py
|   |   |-- ai_tools.py
|   |   |-- github_service.py
|   |   |-- email_service.py
|   |   |-- identification_service.py
|   |   |-- planning_service.py
|   |   |-- notification_service.py
|   |   |-- validation_context.py
|   |   |-- validation_service.py
|   |   |-- validation_workflow.py
|   |   |-- validation_status.py
|   |   |-- screenshot_service.py
|   |   |-- preview_service.py
|   |   |-- preview_storage.py
|   |   |-- repair_service.py
|   |   |-- repair_scope.py
|   |   |-- repair_execution.py
|   |   |-- repair_github_service.py
|   |   |-- repair_publish_service.py
|   |   |-- review_service.py
|   |   |-- deployment_service.py
|   |   |-- rollback_service.py
|   |   |-- workflow_service.py
|   |   |-- image_assets.py
|   |
|   |-- management/
|   |   |-- commands/
|   |       |-- run_ai.py
|   |       |-- validate_changes.py
|   |       |-- notify_received.py
|   |       |-- workflow_worker.py
|   |
|   |-- templates/
|   |   |-- core/
|   |       |-- base.html
|   |       |-- login.html
|   |       |-- request_detail.html
|   |       |-- validation_detail.html
|   |       |-- run_log.html
|   |
|   |-- models.py
|   |-- forms.py
|   |-- permissions.py
|   |-- views.py
|   |-- request_views.py
|   |-- validation_views.py
|   |-- preview_views.py
|   |-- run_log_views.py
|   |-- urls.py
|   |
|   |-- tests.py
|   |-- test_settings_models.py
|   |-- test_encryption.py
|   |-- test_repair.py
|   |-- test_ready_notification.py
|   |-- test_rollback.py
|   |-- test_workflow.py
|
|-- screenshots/
|-- .env.example
|-- .gitignore
|-- manage.py
|-- requirements.txt
|-- README.md
```

The structure above highlights the primary application files and services.

Runtime-generated screenshots, temporary previews, local credentials, virtual environments, and caches are excluded from version control.

---

## Sample Client Websites

ChangeDesk AI includes three independent sample client websites built using HTML, CSS, and JavaScript.

### 1. CarePlus Clinic

A healthcare website containing:

- Home page.
- About page.
- Services page.
- Doctors page.
- Contact page.

Repository:

https://github.com/Nikhilkumar3065/careplus-clinic

Live Website:

https://nikhilkumar3065.github.io/careplus-clinic/

### 2. FitZone Gym

A fitness website containing:

- Home page.
- About page.
- Membership page.
- Programs page.
- Contact page.

Repository:

https://github.com/Nikhilkumar3065/fitzone-gym

Live Website:

https://nikhilkumar3065.github.io/fitzone-gym/

### 3. Spice Garden Restaurant

A restaurant website containing:

- Home page.
- About page.
- Menu page.
- Gallery page.
- Contact page.

Repository:

https://github.com/Nikhilkumar3065/spice-garden-restaurant

Live Website:

https://nikhilkumar3065.github.io/spice-garden-restaurant/

### Website Summary

| Website | Category | Repository | Live Website |
|---|---|---|---|
| CarePlus Clinic | Healthcare | [GitHub](https://github.com/Nikhilkumar3065/careplus-clinic) | [Visit Website](https://nikhilkumar3065.github.io/careplus-clinic/) |
| FitZone Gym | Fitness | [GitHub](https://github.com/Nikhilkumar3065/fitzone-gym) | [Visit Website](https://nikhilkumar3065.github.io/fitzone-gym/) |
| Spice Garden Restaurant | Restaurant | [GitHub](https://github.com/Nikhilkumar3065/spice-garden-restaurant) | [Visit Website](https://nikhilkumar3065.github.io/spice-garden-restaurant/) |

The sample websites provide realistic environments for testing AI-assisted website maintenance, automated validation, deployment, and rollback.

---

## Installation and Setup

### Prerequisites

Install or configure the following:

- Python 3.11
- Git
- PostgreSQL or Supabase PostgreSQL
- Google Gemini API access
- GitHub account and authorized repository access
- Gmail mailbox with appropriate SMTP and IMAP access
- Visual Studio Code or another code editor

### Step 1: Clone the Repository

```bash
git clone https://github.com/Nikhilkumar3065/changedesk-ai.git
```

```bash
cd changedesk-ai
```

### Step 2: Create a Virtual Environment

```bash
python -m venv venv
```

### Step 3: Activate the Virtual Environment

Windows PowerShell:

```powershell
.\venv\Scripts\Activate.ps1
```

Windows Command Prompt:

```cmd
venv\Scripts\activate
```

Linux or macOS:

```bash
source venv/bin/activate
```

### Step 4: Install Dependencies

```bash
pip install -r requirements.txt
```

### Step 5: Configure Environment Variables

Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

Linux or macOS:

```bash
cp .env.example .env
```

Open the `.env` file and configure the values required by the existing application settings.

The environment configuration includes settings for:

- Django secret key.
- Database connection.
- Gemini API access.
- Credential encryption.
- Application host configuration.
- Preview origin.
- Production security configuration.

Use `.env.example` as the source of the exact supported configuration names.

Agency-specific GitHub and Gmail credentials are managed through the application settings.

Never commit actual credentials or the configured `.env` file to GitHub.

### Step 6: Install Playwright Chromium

```bash
python -m playwright install chromium
```

### Step 7: Apply Database Migrations

```bash
python manage.py migrate
```

### Step 8: Verify Django Configuration

```bash
python manage.py check
```

### Step 9: Start the Django Application

```bash
python manage.py runserver
```

Open:

```text
http://127.0.0.1:8000/
```

### Step 10: Start the Isolated Preview Service

Open a separate terminal with the virtual environment activated.

```bash
python manage.py runserver localhost:8001 --settings=config.preview_settings
```

The local preview origin is:

```text
http://localhost:8001
```

External client preview links must use a separately configured HTTPS preview origin.

### Step 11: Start the Workflow Worker

Open another terminal with the virtual environment activated.

```bash
python manage.py workflow_worker --interval 15 --inbox-interval 60
```

The worker processes authorized jobs and periodically checks configured inboxes.

Use a direct or session-pooled PostgreSQL connection to support advisory locking.

---

## Application Commands

### Start the Application

```bash
python manage.py runserver
```

### Start the Preview Application

```bash
python manage.py runserver localhost:8001 --settings=config.preview_settings
```

### Check Application Configuration

```bash
python manage.py check
```

### Check Preview Configuration

```bash
python manage.py check --settings=config.preview_settings
```

### Apply Migrations

```bash
python manage.py migrate
```

### Check Migration Status

```bash
python manage.py showmigrations
```

### Start the Background Worker

```bash
python manage.py workflow_worker --interval 15 --inbox-interval 60
```

### Process One Worker Cycle

```bash
python manage.py workflow_worker --once
```

The unrestricted cycle can also process configured inboxes and eligible notifications.

### Process One Authorized Request

```bash
python manage.py workflow_worker --once --workspace-id ID --request-id ID
```

Replace `ID` with the authorized workspace and request identifiers.

This mode processes the specified queued request without polling inboxes or dispatching unrelated notifications.

### Run Website Validation

```bash
python manage.py validate_changes --workspace-id ID --run-id ID
```

### Process Ready-for-Review Notification

```bash
python manage.py notify_received --ready --workspace-id ID --run-id ID
```

### Process Approved-and-Live Notification

```bash
python manage.py notify_received --live --workspace-id ID --deployment-id ID
```

Notification commands require eligible records and configured agency credentials.

### Run Regression Tests

```bash
python manage.py test core --settings=config.test_settings
```

### Open Django Shell

```bash
python manage.py shell
```

---

## Security Features

Security is a core component of ChangeDesk AI.

| Security Feature | Description |
|---|---|
| Workspace Isolation | Prevents agencies from accessing each other's data |
| Role-Based Authorization | Restricts operations according to user permissions |
| Authentication | Protects application functionality |
| CSRF Protection | Protects state-changing browser requests |
| Encrypted Credentials | Protects stored mailbox and GitHub credentials |
| Environment Configuration | Prevents secrets from being embedded in source code |
| Repository Restrictions | Limits AI operations to the registered repository |
| File Scope Enforcement | Prevents unauthorized file modification |
| Branch Isolation | Keeps AI modifications separate from production |
| Expected-Head Verification | Protects commit operations against unexpected branch changes |
| Human Approval | Prevents unauthorized production deployment |
| Execution Limits | Restricts AI resource consumption |
| Repair Scope Verification | Prevents unrelated automatic repair modifications |
| Safe HTML Verification | Rejects unauthorized or unsafe repair content |
| Signed Previews | Provides expiring preview access |
| Isolated Preview Origin | Separates website preview content from the agency application |
| Path Validation | Prevents unsafe file paths and traversal |
| Notification Deduplication | Prevents repeated notification delivery attempts |
| Worker Concurrency Protection | Prevents duplicate processing |
| Rollback Conflict Detection | Protects later unrelated website changes |
| Audit Logging | Preserves execution and decision history |
| Safe Failure Handling | Blocks uncertain or inconsistent operations |

GitHub merge operations verify the repository base immediately before merging and inspect the resulting commit afterward.

Uncertain merge outcomes require reconciliation rather than automatic repetition.

---

## Change Request Statuses

The application tracks requests throughout their lifecycle.

| Status | Description |
|---|---|
| Plan Pending | Waiting for an implementation plan |
| Plan Ready | Draft plan available for Editor review |
| Approved | Implementation plan authorized |
| Queued | AI execution reserved for worker processing |
| AI Building | AI implementation in progress |
| Checking | Website validation in progress |
| Needs Human Review | Implementation available for Reviewer inspection |
| Needs Human | Execution or validation requires human attention |
| Sent Back | Reviewer has requested corrections |
| Deploying | Approved changes are undergoing deployment verification |
| Live | Public website publication has been verified |
| Rolled Back | Selected deployment has been reversed and verified |

---

## Testing and Verification

ChangeDesk AI includes automated unit, integration, permission, and regression tests.

### Test Coverage

| Testing Area | Verification |
|---|---|
| Authentication and Permissions | Verified |
| Workspace Isolation | Verified |
| Agency Settings | Verified |
| Credential Encryption | Verified |
| AI Execution Limits | Verified |
| Native Tool Restrictions | Verified |
| Repository Authorization | Verified |
| Plan Approval and Revision | Verified |
| Automatic Validation | Verified |
| Repair Scope and Failure Handling | Verified |
| Screenshot Evidence | Verified |
| Preview Authorization | Verified |
| Reviewer Approval | Verified |
| Reviewer Send Back | Verified |
| AI Retry | Verified |
| Failed-Check Override | Isolated tests |
| GitHub Merge | Actual and isolated verification |
| Live Website Verification | Actual verification |
| Ready Notification | Mocked SMTP verification |
| Live Notification | Mocked SMTP verification |
| Individual Rollback | Actual and isolated verification |
| Worker Execution | Actual and isolated verification |
| Interrupted-Run Recovery | Isolated tests |
| Restricted PNG Operations | Isolated binary tests |
| Frontend Rendering | Django Client and Chromium |

### Regression Test Results

```text
Total Regression Tests: 121
Passed: 121
Failed: 0
```

Additional verification includes:

- Django application system checks.
- Isolated preview system checks.
- PostgreSQL connection verification.
- Advisory lock verification.
- Database migration verification.
- Git whitespace checks.
- Secret scanning.
- Browser-based frontend testing.

Actual automatic repair attempts demonstrated security-blocked failure handling and the Needs Human fallback.

Automated tests use isolated data and mock external operations where required to avoid unintended website changes or client email delivery.

---

## Actual Project Demonstration

### CarePlus Clinic — Website Contact Number Update

The application was demonstrated using an actual website change request.

Client requirement:

```text
Change the existing contact number to 9876543210
on the CarePlus Clinic contact page.
```

### Demonstration Workflow

1. A website change request was created.
2. Gemini generated a structured implementation plan.
3. The Editor approved the plan.
4. Gemini modified the authorized website file.
5. An isolated AI branch and pull request were created.
6. Automated validation checks were performed.
7. Before-and-after screenshots were captured.
8. The Reviewer identified an unrelated modification.
9. The Reviewer sent the change back with corrective feedback.
10. The Editor approved a revised implementation plan.
11. Gemini executed a new authorized attempt.
12. The corrected implementation modified only the requested phone number.
13. All four automated validation checks passed.
14. The Reviewer approved the corrected change.
15. The approved pull request was merged.
16. GitHub Pages published the updated website.
17. The application verified the actual live website content.
18. The Reviewer initiated an individual rollback.
19. The rollback was merged and published.
20. The original website content was restored and verified.

### Actual AI Execution Information

| Field | Value |
|---|---|
| Website | CarePlus Clinic |
| Change Request ID | 1 |
| Successful Retry Run | 9 |
| Execution Attempt | 3 |
| Request Retry Count | 1 |
| Approved Plan Version | 2 |
| AI Model | gemini-3.5-flash-lite |
| Modified File | contact.html |
| Input Tokens | 22,541 |
| Output Tokens | 2,535 |
| Total Tokens | 25,076 |
| Native Tool Calls | 4 |
| AI Interaction Rounds | 5 |
| Estimated AI Cost | $0.013100 |
| Recorded AI Execution Duration | 60.031 seconds |
| Validation Result | 4/4 Passed |
| Deployment Result | Verified Live |
| Rollback Result | Verified Live |

The estimated AI cost is calculated from recorded usage and configured pricing and does not necessarily represent actual billing.

### Actual Code Difference

```diff
- +91 00000 11111
+ 9876543210
```

The corrected implementation preserved the original service icon and unrelated website content.

### Deployment Evidence

CarePlus Clinic Deployment Pull Request:

https://github.com/Nikhilkumar3065/careplus-clinic/pull/3

Deployment Merge Commit:

```text
e08586318126e19d16ec526317490b6c944b0258
```

### Rollback Evidence

CarePlus Clinic Rollback Pull Request:

https://github.com/Nikhilkumar3065/careplus-clinic/pull/4

Rollback Merge Commit:

```text
fd7c2e01bed36a47d083ecc8315beae082e986e7
```

### Verified Result

| Stage | Result |
|---|---|
| Original Phone Number | +91 00000 11111 |
| Deployed Phone Number | 9876543210 |
| Restored Phone Number | +91 00000 11111 |
| Original Repository Content | Restored |
| Unrelated Website Content | Preserved |
| Original Deployment History | Preserved |
| Rollback History | Preserved |
| Duplicate Rollback | Blocked |

The rollback restored the complete pre-deployment Git tree while preserving both the deployment and rollback commits in repository history.

---

## Project Benefits

### For Digital Agencies

- Centralized website maintenance.
- Reduced repetitive development work.
- Structured client request management.
- Improved team collaboration.
- Controlled AI-assisted implementation.
- Transparent approval workflows.
- Traceable deployment history.

### For Developers and Editors

- AI-generated implementation plans.
- Restricted repository automation.
- Reduced manual file inspection.
- Automated website validation.
- Execution logs and cost visibility.
- Feedback-driven AI retries.

### For Reviewers

- Before-and-after visual evidence.
- Actual code differences.
- Automated validation results.
- Controlled approval decisions.
- Verified production deployment.
- Individual change rollback.

### For Clients

- Structured website change requests.
- Improved communication.
- Preview-based change visibility.
- Email status notifications.
- Human-reviewed website modifications.

---

## Conclusion

ChangeDesk AI demonstrates how artificial intelligence can be integrated with real software development tools to automate website maintenance while maintaining security, transparency, and human control.

By combining Django, PostgreSQL, Gemini native function calling, GitHub automation, Gmail integration, Playwright, and role-based workflows, the platform provides a structured approach to managing website changes across multiple digital agencies.

The application supports the complete operational workflow of receiving requests, preparing plans, executing authorized modifications, validating website changes, reviewing implementation evidence, deploying approved updates, and reversing individual changes.

---

## Main Project Repository

https://github.com/Nikhilkumar3065/changedesk-ai

---



## Project Name

**ChangeDesk AI**

AI-Powered Website Maintenance and Change Management Platform

---

Developed using Python, Django, PostgreSQL, Google Gemini, GitHub APIs, Gmail, and Playwright.
