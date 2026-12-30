# Security note

To read your invoices, the tool sends all the text on each one, including any names or bank details, to Anthropic, the company behind Claude. The PDF files, the results and your approvals are not sent. Anthropic's commercial terms say "Anthropic may not train models on Customer Content from Services", and its retention policy says API data is normally deleted within 30 days, with exceptions such as legal requirements or suspected misuse (both checked on 30 December 2026). The tool runs on your own computer or server, with your own Anthropic account and key, so you stay in control and can switch it off at any time. The code and the results belong to you. Nothing is approved automatically: a person approves every invoice before it is exported.

Sources:

- Training: https://www.anthropic.com/legal/commercial-terms
- Retention: https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data
