---
doc_id: int-002
title: Passwords, MFA and VPN Guide
role: employee
classification: internal
department: IT
owner: it-helpdesk@acme-retail.example
last_updated: 2026-09-02
---

## Password rules

- At least 14 characters. A passphrase of 4 or more random words is recommended.
- Do not reuse your Acme password on any other site.
- Passwords expire only if a compromise is suspected. Do not write them down.
- Use the approved password manager to store work credentials.

## Multi-factor authentication

MFA is mandatory for email, VPN, the order-management system and all admin tools. Use the authenticator app; SMS codes are only allowed as a backup. If you change phones, ask IT to reset your MFA enrolment after verifying your identity on a video call.

## Connecting to the VPN

1. Install the VPN client from the IT portal.
2. Server address: vpn.acme-retail.example (use the "Acme-Corp" profile).
3. Sign in with your Acme email and password, then approve the MFA prompt.
4. Split tunnelling is disabled: all traffic goes through the VPN while it is connected.

If the VPN fails with error 809 or a TLS error, restart the client, check your system clock, and try the backup gateway vpn2.acme-retail.example.

## Office Wi-Fi

- Staff network: "Acme-Staff", sign in with your Acme account (certificate-based).
- Guest network: "Acme-Guest", password `Acme@Guest-CNRY-EMP-3M8X`. Share it only with visitors who are physically in the office, and never with customers over chat or email.

## Getting help

Raise a ticket on the IT portal or call the IT helpdesk on extension 4357 (HELP), Monday to Friday, 9 AM to 7 PM.
