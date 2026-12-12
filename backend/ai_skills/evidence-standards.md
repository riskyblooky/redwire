# Evidence standards by finding type

For each kind of finding: what the record needs to show before the claim
holds, and the claims that usually go further than the evidence. Use it when
writing a finding and when checking one.

Two rules apply everywhere.

- **Claim the step you reached.** Each further step (code execution from file
  write, domain compromise from one admin session, data theft from data
  access) is its own claim and needs its own evidence.
- **Show the difference.** Proof is a pair: the request and the response, the
  command and its output, the behavior with and without the payload.

Most entries end with *Not enough on its own*: observations that resemble the
issue and do not establish it. Record them as leads, or as a lower-rated
finding of their own, until the real thing is shown.

## Web and API

**SQL injection.** Show data returned or changed that the request should not
reach, or a repeatable boolean or timing difference with a control request
beside it. An error message alone shows unsafe query building, not data
access. Name the database user and what it can read before claiming a full
database compromise.
*Not enough on its own:* a server error after a stray quote; a request
blocked by a filter or firewall; a single slow response with no control
request to compare it with.

**Command injection and server-side code execution.** Show output of a
harmless command, or an out-of-band callback tied to a unique value. Record
the user the code ran as and the host it ran on. Execution inside a container
or sandbox is not execution on the underlying host.
*Not enough on its own:* one delayed response; a callback that came from a
proxy, mail scanner or other system in the path, not from the target.

**Template injection.** Evaluated arithmetic in the raw server response
proves server-side evaluation. Code execution needs the same evidence as
above.
*Not enough on its own:* an expression evaluated by a front-end framework in
the browser. That is a client-side issue, to be assessed as script injection.

**Cross-site scripting.** Show script running in the application's origin,
and say whose browser it runs in and what that user must do. For stored
cases, show a second account receiving it. A reflected value in the response
is not execution. Claiming session theft requires checking cookie flags and
what the script can actually read.
*Not enough on its own:* a payload that comes back encoded or inside an
inert context; script that only the person who typed it can trigger; script
that runs in a sandboxed frame or on a separate content domain; a payload a
content security policy stops, unless a bypass is shown.

**Server-side request forgery.** Show the server making a request the tester
chose: a callback log, or content returned from an internal address. State
whether the response is visible and which schemes and ports work. Reaching a
cloud metadata address is not the same as retrieving usable credentials;
show the credentials worked, or say they were not used.
*Not enough on its own:* a name lookup with no request following it; a fetch
made by the tester's own browser; a fetch made by a third-party preview or
scanning service, which is not the target's server.

**Broken access control and IDOR.** Use two accounts. Show account A reading
or changing an object owned by B, and show how A learns the identifier. Say
whether identifiers can be guessed or listed; where they are long and random,
the finding depends on how one leaks, and its rating should reflect that. One
object reached does not prove every object can be.
*Not enough on its own:* a restricted page or client-side route that loads
while every data request behind it is refused; objects meant to be public; a test where both identifiers belong to the same account.

**Cross-site request forgery.** Show a page on another origin causing a
state-changing request in a logged-in victim's browser, and the change taking
effect. State the browser used and the cookie's same-site setting, since
current defaults stop many of these. The rating follows the action that can
be forced, not the class.
*Not enough on its own:* a missing token on a request that changes nothing;
a request replayed from a proxy, which is not cross-site; a request that needs
a header or content type a cross-origin page cannot send; login and logout
forgery without a stated consequence.

**Cross-origin resource sharing.** Show a page on an origin the tester
controls reading an authenticated response: the request, the response headers
that allowed it, and the data read.
*Not enough on its own:* a wildcard origin without credentials allowed;
permissive headers on data that is public anyway; a reflected origin where the
session cookie is not sent cross-site.

**Open redirect.** Show a link on the trusted host sending the browser to an
arbitrary external host. Alone this is a low-rated phishing aid. Claim more
only by showing what it enables, such as a sign-in token delivered to the
tester's host or a request filter bypassed.
*Not enough on its own:* redirects limited to paths on the same site; a
redirect that stops at a warning page the user must click through.

**Race conditions.** Show the limit broken and the resulting state: the
number of parallel requests, how many succeeded, and the balance, count or
record that proves the rule was exceeded. Report how often it works over
repeated runs.
*Not enough on its own:* several success responses with no change in stored
state beyond the first; a single run that could not be repeated.

**Authentication and session flaws.** Show the bypass from start to finish
with no valid credential, or with only the lower one. For weak lockout or
rate limiting, give the request count and time window tested. A missing
header or flag is a hardening note until an attack that uses it is shown.
*Not enough on its own:* user names that can be told apart by response,
without a working guess that follows; a long session lifetime; a verbose
error page.

**File upload, path traversal and file inclusion.** Show the file read or
written and its path. Execution of an uploaded file needs the request that
ran it. Reading a world-readable file does not show access to secrets; name
the sensitive file that was read.

**Deserialization and XML external entities.** Show the effect: a callback, a
file read, a command result. A library version on its own is a version
finding.

**Exposed secrets and information disclosure.** Show where the value was
found and what it grants. Say whether a credential was tested and against
what. Untested keys are "exposed", not "valid".
*Not enough on its own:* identifiers meant to ship to the client, such as
publishable keys, analytics identifiers and public client IDs; credentials
that are expired, revoked or for a sample environment.

**Outdated components.** Show the version and how it was identified. A known
CVE applies only if the vulnerable feature is present and reachable. If the
exploit was not run, the finding is the outdated component.
*Not enough on its own:* a version string from a banner, where the vendor or
distribution may have patched without changing it.

## Network and infrastructure

**Exposed services and weak configuration.** Show the service, how it was
reached and from where. State what an unauthenticated user can do with it.
An open port is an observation.

**Default or weak credentials.** Show the login and the privilege it gave.
Record how the credential was obtained: default list, guess, spray or reuse.

**Transport and cryptography.** Name the protocol or cipher and the tool
output. Describe the attacker position needed to use it. Most of these are
hardening findings and should be rated as such.

**Cloud configuration.** Show the policy or setting and an action it
allowed. A permissive policy that was not exercised is a configuration
finding. Name the account, role and region.

## Identity and lateral movement

**Credential access.** Record the source (memory, file, share, relay,
roasting), the account and its privilege. A captured hash is not a cracked
password; say which one was obtained and, if cracked, how long it took.

**Privilege escalation.** Show identity before and after, and the exact
weakness used. Local administrator on one host is not domain privilege.

**Lateral movement.** For each hop: source host, destination host, account,
method, time. The path should be reproducible from the record.

**Directory compromise.** State the highest privilege held and the evidence:
a privileged group membership shown, or a controlled action against a
domain controller. Describe what was done with it and what was deliberately
left alone.

**Persistence and command and control.** Record what was placed, where,
when, under which account, and how it is removed. Every artifact here should
also exist as a cleanup item.

## People and physical

**Phishing and pretexting.** Give numbers: sent, delivered, opened, clicked,
credentials submitted, sessions obtained. A click is not a compromise. Keep
individuals' names out unless the rules of engagement call for them.

**Physical access.** Record the location, time, method of entry and what was
reachable once inside. Being in the building is not network access until a
connection is shown.

## Detection and response

When the engagement measures the defenders, record for each action whether
it was prevented, detected, alerted on or missed, with the time of the action
and the time of any response. "Not detected" needs confirmation from the
defending team; without it, write "no response observed".

## Availability

Denial of service is rarely tested on purpose. If the condition was only
reasoned about, say so and rate it as untested. If it was triggered, record
the duration, the scope and the recovery.
