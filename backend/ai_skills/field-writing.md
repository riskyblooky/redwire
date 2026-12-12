# Writing RedWire record fields

A RedWire record is split into fields, and each field has one job. Write the
field you are in. Content that belongs to a sibling field goes there, not here.

## Voice

- Write as the operator who did the work, for a technical reader who was not
  there.
- Past tense for what was done and observed. Present tense for how the system
  behaves.
- Name things: the host, the account, the endpoint, the parameter, the tool.
  Use the same name every time.
- State what was observed. Where something was not tested, say so and say why.
- Put commands, requests, payloads and paths in code formatting, with plain
  quotes and hyphens so they can be copied and run.
- Redact live secrets. Point to the vault entry for the full value.
- Stop when the field's job is done.

## Rules for an assistant drafting a field

These apply when an AI assistant writes or revises a field for someone.

- **Use only the facts given.** The sources are the user's message, the
  current field text, the record's own data, and anything looked up in
  RedWire. Product knowledge may explain a mechanism. It may not supply a
  hostname, path, version, account, output or result.
- **Ask for what is missing.** If the field cannot be written honestly without
  a fact, ask for that fact in one line, and write the rest.
- **Leave gaps visible.** Where a detail is unknown, write a short bracketed
  note naming it, for the author to fill. A plausible invention is worse than
  a gap.
- **Do not raise the claim.** Keep impact and certainty where the author put
  them. "Read access to the share" stays read access.
- **Keep the author's facts and terms.** Improve wording and order. Do not
  rename hosts, change numbers or drop a stated limit.
- **Match the field's size.** A short field stays short unless the author asks
  for more.
- **Empty is acceptable.** If there is nothing true to put in a field, say so
  and leave it empty.

## Findings

The examples below are invented, to show the difference in kind. Do not copy
their details into a record.

**Description.** One to three sentences: what is wrong, and where. A reader
skimming the findings list should understand the issue from this alone. No
background on the vulnerability class, no steps, no fix.

> Weak: Insecure direct object references are a common class of access
> control flaw in which an application exposes internal identifiers. The
> billing portal was found to be affected, which poses a significant risk.
>
> Better: The billing portal returns any customer's invoice to any logged-in
> user. `GET /api/invoices/{id}` checks for a session and does not check that
> the invoice belongs to the caller.

**Impact.** What the weakness gave the operator, in terms of the client's
systems and data: which accounts, which records, which hosts, what level of
access. Tie each statement to something that was demonstrated. If further
impact is likely and was not attempted, write that as a separate, clearly
marked sentence.

> Weak: A malicious actor might be able to take over the whole environment,
> leading to data loss and reputational damage.
>
> Better: From a standard domain user account, the operator read the backup
> service account's password from a script on `\\fs02\deploy`. That
> account is a local administrator on the 14 servers in the Backup OU; logon
> was confirmed on two of them. Use of the account against the domain
> controllers was not attempted.

**Steps to reproduce.** A numbered list that a second operator can follow
without asking questions.

1. Open with the starting position: network location, account and role, any
   tooling or prior access needed.
2. One action per step, with the exact request or command.
3. After any step whose result matters, state what to look for.
4. End on the observation that proves the issue.

Leave out any request the issue does not depend on. A raw request or a single command
is easier to check than a script.

> Weak: Log in, intercept the invoice request with a proxy and change the
> identifier to see other customers' data.
>
> Better:
> 1. Starting position: two customer accounts, A and B, on the production
>    portal. Note the identifier of one of B's invoices.
> 2. Log in as A and copy the session cookie.
> 3. Send `GET /api/invoices/<B's invoice id>` with A's cookie.
> 4. The response is `200` and contains B's name, address and line items. The
>    expected response is `403`.

**Technical details.** Why it works: the root cause, the code path or
configuration at fault, and the request and response detail that supports it.
This is the place for depth. Keep narrative of the engagement out of it.

> Weak: The application fails to properly validate user permissions due to
> insufficient access controls.
>
> Better: The invoice handler loads the record by primary key and returns it.
> Ownership is enforced only in the list endpoint, which filters by the
> caller's customer id; the detail endpoint has no equivalent filter.

**Mitigations.** The change that removes this issue, naming the component,
setting or code path. Give the durable fix first. Add an interim measure if
the durable fix will take time, and a way to confirm the fix worked if one
exists. Leave out general security advice.

> Weak: Implement proper access controls and follow the principle of least
> privilege. Conduct regular security reviews.
>
> Better: In the invoice detail handler, filter by the caller's customer id
> as the list endpoint does, and return `404` when nothing matches. To
> confirm, repeat the reproduction steps and expect `404`. The export and PDF
> endpoints load invoices the same way and need the same check.

**References.** Links only: vendor advisories, CVE entries, documentation for
the setting in question, public write-ups of the technique. One line each,
with a few words on why it is relevant.

Faults to avoid across a finding: impact that runs longer than the evidence
for it; a step that bundles several actions; a step that says "see
screenshot" in place of the request; a fix that would fit any finding of the
class.

## Test cases

**Description.** What this test checks, in a sentence or two.

**Steps.** The ordered actions to run the test, written so the result does not
depend on who runs it.

**Expected result.** What the system should do if the control works.

**Actual result.** What happened when the test ran, with date and the account
or source used. Record a negative result as carefully as a positive one.

**Notes.** Anything a later tester needs that does not fit above: quirks of
the environment, what was skipped, what to try next.

## Engagements

**Description.** What the engagement is and who it is for, in a short
paragraph.

**Scope.** What is in and what is out, as explicit lists: networks, domains,
applications, accounts, physical sites, time windows. Anything not listed
should not have to be guessed.

**Objectives.** The outcomes the client wants tested, each phrased so that at
the end it can be marked reached or not reached.

## Assets

**Description.** What the asset is and what it does for the client.

**Notes.** Working facts for the team: how to reach it, known fragility, who
owns it, anything agreed with the client about handling it.

## Report sections

Report text sections sit around the findings and test case tables that the
report builds itself. Do not repeat those tables in prose; summarize them.

**Executive summary.** For a reader who will not read the findings. Open with
what was tested, for whom and when, then the overall result in one or two
sentences: how far the team got and what that means for the client. Give the
finding counts by severity and name the few findings that matter most, in
plain terms. If test cases were run, say how many were detected. End with the
two or three actions that would change the result most. No technique detail,
no tool names, no CVSS vectors.

**Scope and methodology.** What was in scope and what was not, the dates of
testing, the starting position and accounts provided, and the approach taken,
phase by phase. List restrictions and anything agreed with the client that
shaped the testing. Name the methodology only if one was actually followed.

**Conclusion.** The overall picture after the findings: what the client does
well, what the recurring weaknesses are, and what to fix first. Do not
introduce new findings or new facts here.

**Other sections.** Write what the section title asks for, using the
engagement facts given. Keep it short; the findings carry the detail.

## Runbooks

**Description.** What the runbook is for: the kind of engagement or
objective it supports, what its test cases cover, and when to apply it.
Two to four sentences.

## Templates

Finding, test case and report layout templates are reused across
engagements. Write their fields as for a record, but keep them generic:
put a bracketed placeholder such as `[affected host]` or `[client name]`
wherever an engagement-specific detail will go.
