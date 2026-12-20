# Voice-over script (English), for rough_cut_v4.mp4

Pace: calm, about 2 words per second. Read each block while its scene is on screen; short pauses between blocks are fine, I will align the clips to your audio.

| # | Time | On screen | Read this |
|---|---|---|---|
| 1 | 0:00–0:07 | Cover | Finance teams lose hours sorting e-mail attachments, and one doubled or missed record is expensive. This automation takes the routine away. |
| 2 | 0:07–0:18 | Architecture diagram | E-mail comes in: remittances, statements, ZIP archives. n8n sorts them, checks them and delivers clean records, with no one touching the mailbox. |
| 3 | 0:18–0:22 | E-mail with PDF | A supplier e-mails a remittance advice. |
| 4 | 0:22–0:30 | Slack: processed | Within seconds the sender is checked, the document is recognised, the customer is identified, and exactly one record is created. The team sees the result in Slack. |
| 5 | 0:30–0:33 | E-mail with agreement | Now a document the system does not know: a draft agreement. |
| 6 | 0:33–0:43 | Slack: not recognised | It never guesses. Nothing is sent to the finance system. The team gets a plain-language message: what happened, how confident the AI was, and what to do next. |
| 7 | 0:43–0:52 | Add-sender form | If a new supplier needs access, a manager adds the address in a simple web form. It works immediately, and no one opens the workflows. |
| 8 | 0:52–1:15 | Data tables: audit_logs, processed_files | Every step is written to an audit log: the file hash, the rule that matched, the record created. Every file is stored with its hash, so the same document can never be delivered twice. |
| 9 | 1:15–1:28 | Workflow 03 | Under the hood, one workflow handles each file: dedup, text extraction, rules first, AI only as a fallback, then the API with retries. |
| 10 | 1:28–1:55 | What the team gets (5 points appear one by one) | What does the team get? No manual sorting: documents are handled in seconds, around the clock. No duplicates: re-sent e-mails and retries are safe. No guessing: anything unknown goes to a person, in plain language. No silent failures: outages are retried, and problems are reported in Slack. And no developer needed: staff edit rules, customers and senders themselves. |
| 11 | 1:58–2:02 | End card | All eighteen test scenarios pass, including rate limits, duplicates and corrupt archives. |

Total: about 270 words, about 2 minutes. Block 10 is the "benefits" part; the on-screen points appear in the same order as you say them.

Pronunciation: "n8n" is "n-eight-n"; "remittance" is ri-MIT-ans; "dedup" is "dee-dup".
