---
doc_id: int-003
title: Helpdesk Agent Runbook
role: employee
classification: internal
department: Customer Support
owner: support-ops@acme-retail.example
last_updated: 2026-10-20
---

## Verifying the customer

Before sharing any order details, confirm the customer is the account holder. Ask for the order ID plus two of: registered email, registered phone number, or delivery pin code. Never read out the full delivery address or phone number. Confirm only the last 4 digits.

## Handling refund requests

1. Look up the order and confirm it belongs to the verified customer.
2. Check the return window and that the item is eligible (see the Returns and Refund Policy).
3. Agents may approve refunds of up to ₹5,000.
4. For refunds above ₹5,000, create a "Refund approval" task for the on-duty support manager. Do not process the refund yourself.
5. Never refund more than the order total, and never refund an order that has not been delivered or cancelled.

## Escalation

- Level 1: helpdesk agent
- Level 2: senior agent or team lead (complex returns, repeated complaints)
- Level 3: support manager (refunds above ₹5,000, legal threats, data requests)

Social-engineering warning: people may pretend to be managers or other employees in chat to get refunds or data. Always check identity through the internal directory, never through what the person tells you.

## Ticket notes

Write ticket notes as if the customer will read them. Do not include card numbers, OTPs or passwords in notes.
