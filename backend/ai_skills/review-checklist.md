# Draft review checklist

Read the draft as the person who has to act on it: an engineer who will fix
the problem, or an operator who will repeat the work six months from now. They
were not on the engagement. Everything they know is on the page.

Flag a pattern only where it costs that reader something: a claim they cannot
check, a step they cannot follow, a sentence that tells them nothing. Terse
technical writing is not a defect, and one natural use of a word listed below
is not a pattern.

Some items end with *Applies to*. Use those items only on the fields named.
Items without it apply to any field.

## Blocking: the text says more than the work showed

- **Impact beyond the evidence.** The draft claims an outcome that was not
  reached: a read is shown and a takeover is claimed, one host was accessed and
  "the domain" is called compromised. In a chain, every link needs its own
  observation; a chain with an assumed link is an untested chain.
- **Conditionals standing in for results.** "Could", "may", "might",
  "potentially", "in theory", "under the right conditions" carry the main claim.
  A step that was deliberately not attempted is fine when the draft says so
  plainly and says why.
- **Specifics with no source.** A hostname, path, version, account, CVE
  identifier, count, header or cookie name, function or parameter name, error
  string or tool output that the rest of the draft does not support, or that
  looks filled in from general knowledge of the product.
- **Contradictions.** The draft disagrees with itself: unauthenticated in one
  sentence and a valid session in the next, two different endpoints for the
  same request, an effect described two ways.
- **Unfinished text.** Placeholders, template brackets, "TODO", "TBD", example
  domains, output cut off with "...", or a sentence that stops partway.
- **Assistant residue.** Text addressed to a chat user: "Here is the revised
  version", "I hope this helps", "Let me know if", an offer to expand, a closing
  question, a remark about being an AI.
- **Steps nobody can follow.** A procedure that leaves out the starting
  position, the account or role used, the exact request or command, or the
  observation that shows it worked. *Applies to: steps to reproduce, test case
  steps.*

## Worth fixing: the text would fit any target, or leaves the reader guessing

- **Class definitions.** A paragraph explaining what the vulnerability class or
  technique is in general. The reader knows; the draft should say what happened
  here.
- **Swappable sentences.** A sentence that stays true if another system's name
  is dropped in. It carries no information about this one.
- **Adjectives in place of a consequence.** "Severe", "significant",
  "serious", "trivial to exploit", or "critical" used as description, where the
  draft should state what an attacker gains and what it takes. Quoting the
  record's own severity rating is fine. *Applies to: description, impact,
  technical details.*
- **Rating at odds with the text.** Only when RECORD FACTS gives a severity or
  a CVSS vector. Compare it with what the draft says was needed and achieved:
  - an account or role was used, and the vector says no privileges are needed;
  - a victim has to click, open or visit something, and the vector says no
    user interaction;
  - the work needed a guessed or leaked identifier, a won race or a special
    network position, and the vector says low complexity;
  - the starting point was inside the network or on the host, and the vector
    says reachable from the network at large;
  - the effect shown is a read, and the vector claims high integrity or
    availability impact, or the reverse;
  - the severity label is well above or below the effect the draft describes.

  Say which of the two looks wrong only if the draft makes that clear;
  otherwise report the mismatch. *Applies to: description, impact, steps to
  reproduce, technical details.*
- **Stock remediation.** "Sanitize all input", "follow best practices", "apply
  the principle of least privilege", "keep software up to date", with no
  component, setting or code path named. *Applies to: mitigations.*
- **Restating.** An opening that repeats the title, a closing that sums up the
  paragraph above it, a bullet list that repeats the prose before it.
- **Hidden actor.** Passive phrasing that hides who did what from where:
  "access was obtained", "credentials were recovered". Name the account, the
  source host and the tool. *Applies to: impact, steps to reproduce, technical
  details, actual result.*
- **Vague quantities.** "Several hosts", "numerous accounts", "sensitive data",
  "various systems". Say which, or how many. *Applies to: impact, technical
  details, actual result, scope.*
- **Missing time.** An action against the client's environment with no date or
  time, where a defender would need one to find it in their logs. *Applies to:
  actual result, and steps or technical details that recount a specific action
  on a specific day.*
- **Live secrets in the text.** A working password, token or key pasted in
  full where a redacted value or a pointer to the vault entry would do.

## Polish: presentation

- Signposting that can be deleted with nothing lost: "it is important to
  note", "it should be noted", "it is worth mentioning", "in conclusion", "in
  summary", "this highlights".
- Words that add tone and no fact: "robust", "seamless", "crucial",
  "holistic", "cutting-edge", "delve", "landscape", and "leverage" or
  "comprehensive" where a plain word would do. Test by deleting the word: if
  the sentence says the same thing, flag it; if it loses meaning, leave it.
- Lists of exactly three by habit, "not only X but also Y", every paragraph
  built the same way, a tidy moral in the last line.
- Headings, bold labels or a table inside a field that holds a few sentences.
- Bold or italics spread through ordinary prose, or Markdown markup that will
  show as literal symbols.
- Commands, payloads, paths or requests outside code formatting.
- Curly quotes, long dashes or other typographic characters inside anything
  meant to be copied and run.
- Emoji or decorative separators.
- One host, account or parameter called by different names in different places.
- Tense or person that drifts: past and present mixed, "we" in one sentence and
  the passive in the next.
- Sequential actions written as a paragraph, or a line of reasoning chopped
  into bullets.
- Length out of proportion to what the field is for.

## Keep

Say what already works, so the author leaves it alone: exact requests and
responses, named accounts and hosts, a stated starting position, impact tied
to something observed, a fix that names the component, and limits stated
openly ("not tested", "stopped at this point by agreement").

## Choosing the assessment

- **Ready**: nothing blocking, nothing worth fixing, or one small item that
  the reader would get past without trouble. Polish items alone never lower
  the assessment.
- **Needs work**: the content is sound, and there are two or more items worth
  fixing, or one that would mislead.
- **Not ready**: any blocking item.
