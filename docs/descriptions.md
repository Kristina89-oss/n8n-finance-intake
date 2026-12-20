# Descriptions for the case

## 1. Upwork portfolio (horizontal video)

**Title** (63 characters):
n8n Finance Document Intake: E-mail to Verified Records + Slack

**Description** (544 characters, fits the 600 limit):
A working n8n automation that reads a finance mailbox, checks the sender, unpacks ZIP archives, and identifies the customer and document type. Rules decide first; an AI model is only a fallback, and unsure cases go to a person. Each document becomes one record in a downstream API, with retries, and Slack tells the team what happened in plain language. Duplicates are blocked at three levels. Rules, customers and allowed senders live in tables that staff can edit. Tested with 18 end-to-end scenarios. Demo uses synthetic data and a mock API.

**Skills to tag:** n8n, Workflow Automation, API Integration, Slack, IMAP / Gmail, AI / LLM integration, Docker, Process Automation

**Longer version** (for the project page, a cover letter, or a proposal):

Finance back offices get remittance advices, statements and deduction reports by e-mail, often inside ZIP archives. Someone has to open every file, work out who it is from, type it in, and hope nothing is missed or entered twice.

I built an n8n system that does this sorting on its own:
- Reads the mailbox and accepts only approved senders. Every attachment is handled separately, and ZIP archives are unpacked. Nested, corrupt or oversized archives are rejected with a stated reason.
- Identifies the customer and the document type with rules first (file names, subjects, CSV headers, content). An AI model reads only the documents the rules cannot place, answers in a fixed format, and anything below the confidence threshold goes to a person.
- Sends exactly one record per document to the downstream API. If the API is busy or returns errors, it retries; a duplicate is recognised and skipped.
- Writes every step to an audit log and tells the team in Slack what happened, how sure the system was, and what to do next.
- Keeps customers, rules, settings and allowed senders in editable tables. A small web form lets a manager add a new sender without opening the workflows.
- Includes a test harness with a mock API that can fail on demand. All 18 scenarios pass: duplicates, replayed e-mails, broken archives, rate limits, expired tokens and more.

Stack: n8n, Gmail/IMAP, an LLM for the fallback step, Slack, Docker.
The demo runs on synthetic documents and a mock API. Pointing it at a real mailbox and finance system takes a few settings and your own rows in the rules table.

## 2. YouTube description (short)

Reference: the description of the sample Short repeats the voice-over in short paragraphs, closes with a one-line summary, then links and hashtags. This one follows the same shape.

**Title:**
I Built a Finance Inbox That Sorts Itself (n8n + Claude Code) #shorts

**Description:**
I built a finance inbox that sorts itself. Zero manual work.

It reads e-mail attachments (invoices, statements, ZIP files), checks the sender, finds the customer, and sends one clean record to the finance system. Then Slack tells the team what happened.

Unknown document? It does not guess. It stops, and tells you what to do.

New supplier? A manager adds the address in a simple form. No developer needed.

Every step is logged, and every file has its own fingerprint, so the same document is never processed twice. Rules come first. AI is only a backup. Tested on 18 scenarios.

Built with n8n, AI and Claude Code. All data in the demo is synthetic.

#shorts #n8n #ClaudeCode #automation #AIAgent #FinanceAutomation #WorkflowAutomation #AIforBusiness
