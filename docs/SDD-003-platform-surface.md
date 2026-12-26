# SDD-003 — The Platform's Real Surface: a web app, passwordless, designed around what the platform is for

> **Since web app 0.9.0, [SDD-004](SDD-004-ui-ux.md) says how the pages look, how sharing works and what a browser may remember. Where the two differ, SDD-004 holds.**
>
> Status: **approved by the operator on 2026-12-25** ("Create repo and approve"), as amended in §0.1. Bits P1 to P3
> and P5 are built, P4 (SMS) is not. The operator judged P1's walk (§7) and started P2 the same day ("Start P2 login").
> What came after the bits is in §0.5 to §0.8.
> Owner: operator-directed 2026-12-25 ("the platform will not look like this at all… a real web app with SSR"); agent-authored, humbly.
> Builds on: SDD-001 (the platform beneath), `FactualReport.md` (the vision), the improvement list's evidence.
> A job will be made for the Claude AI session to take the build over; this doc is the design it should not have to guess at.

## 0. What the operator said, verbatim, so nothing is lost

- "8732 is the admin panel, the platform will not look like this at all."
- "we will make a job for the claude ai to take over."
- "we will use a passwordless mechanism with email or sms temporary passwords and auto-refresh sessions."
- "its going to require thinking about the UI/UX truly and deeply for what this platform is meant to be, not only an API with an interface but a real web app with SSR."
- On auth configuration: "based on if its configured or not. if none of both are configured then its no auth / dev."
- On this doc: "do not think yourself better in any angle so be humble and do your best."

## 0.1 Amendments, approved with the document

Where they differ from the text below, these hold.

| # | Amendment | Changes |
|---|---|---|
| 1 | **The web app has a repository of its own**, this one. The Engine, the daemon, `fr` and the admin panel stay in NTNRT. | §3, §8 |
| 2 | **The app reaches the daemon only over its HTTP API, `/api/v1`.** It never opens the daemon's store or Redis. The promise is `factualexec/schema/api-1.0.json` in NTNRT. | §3, §5.3, §6 |
| 3 | **The reference is not the job id.** It is a random key of its own (144 bits), of which the app stores only the fingerprint. The daemon's job ids are shorter and appear in its admin panel. | §4.4 |
| 4 | **Sessions are the app's own business** (P2), as a result of 2. The daemon's sessions serve its admin panel. | §5.3 |
| 5 | **Without a login the app serves its own computer only.** Another address is a configuration error. | §5.1 |
| 6 | **A code to type, not a link to click.** Mail scanners open links and can use them up. | §5.2 |

The question that was open here, whether NIST accepts a code by email, is answered in §0.2.

### P1: what the walk showed

27 blind narratives went through the pages, and every item the Engine listed was on its page.

- **Found and fixed in the daemon** (NTNRT 0.6.0): a report of more than 30 seconds was made twice and blocked the queue; an
  Engine error was called "refused", which would have blamed the person's text; the names kept apart were thrown away.
- **Open in the Engine:** labels instead of names make long, repetitive texts slow (20,000 characters: 34 instead of 7
  seconds). 10,000 characters from several of the narratives joined together ended without a report
  (`DetailsLostError`). It fails safely: no name gets out.
- **Estimates fit short texts only.** Solved with NTNRT 0.11.1: the daemon now works them out from the length of the text.
- **To judge by a person:** is the report understandable? One sentence can stand in up to four sections, and some stand in the
  wrong one: "Officer 1 claimed I was going 58 in a 45, but his radar gun was never calibrated" is under "What the writer
  says did not happen".

## 0.2 The login, as built (P2)

### A code by email is a weak proof, so it protects little

NIST SP 800-63B-4, final, says: "Email SHALL NOT be used for out-of-band authentication"
([source](https://github.com/usnistgov/800-63-4/blob/main/sp800-63b.html)). **This login therefore meets no NIST
authentication level.** OWASP ASVS 5.0 ([V6](https://github.com/OWASP/ASVS/blob/master/5.0/en/0x15-V6-Authentication.md),
[V7](https://github.com/OWASP/ASVS/blob/master/5.0/en/0x16-V7-Session-Management.md)) accepts such codes under conditions,
and those are kept.

The answer is not to drop email, which the operator chose, but to let it open nothing of value. **Signing in opens submitting
only. A report is opened by its reference alone** (§5.4). Whoever steals a code can hand in a text of their own, and nothing
else. If a later bit puts more behind the login, such as a list of one's reports, it needs a stronger way in first: passkeys.

### Rules

| What | Rule | Why |
|---|---|---|
| Code | 8 random digits, once, 10 minutes, 5 tries | ASVS 6.5.1, 6.5.3 to 6.5.5 |
| Bound to | the browser that asked, by a random cookie | ASVS 6.6.2: a code from elsewhere is worthless |
| One address | 5 codes an hour, 10 a day | At most 50 guesses a day at 100,000,000 codes |
| One connection | 20 codes an hour | Nobody uses the site to flood mailboxes |
| Everybody | 300 codes an hour | Protects the mail server's good name |
| Session | ends after 30 quiet minutes, and after 12 hours in any case | §5.3 |
| Sessions at once | not limited | Each opens submitting only |

- **Writing keeps a session alive.** The start page tells the server that somebody types. The waiting page does not count.
- **Nothing is stored of a person who has not signed in.** The text travels in the pages until the code is right.
- **Nobody is told that an address had enough codes.** Else one could learn who uses this site. The page looks the same, the
  mail server is asked the same way, and the limit stands on the page for everybody. The time it takes can still differ a little.
- **The database holds no code, no session token and no text**, only fingerprints. Addresses are in it for about a day.

### Where it differs from the text below

- **Sessions are in a SQLite file, not in Redis** (§5.3, §8). By amendments 2 and 4 the app does not touch the daemon's Redis.
  A second Redis only for sessions would be one more thing to run, and the limits would vanish with each restart.
- **A report is not bound to the email address** (§4.4). Nothing here needs it, and a link between a person and a complaint is
  better not kept without need. **P3 was built without it** (operator, 2026-12-25: "Start P3 unlinked").

### What it does not do

- **It does not stop a false copy of this site** that passes a code on within minutes. Only passkeys do.
- **Everybody with an email address can sign in.** There is no list of allowed addresses.
- **It was tested with a real SMTP server on the same machine, with TLS and a login, not yet with a mail provider.** Whether
  the messages end up in spam depends on the domain's SPF, DKIM and DMARC records.

## 0.3 Audit view, return and revision, as built (P3)

### Two addresses

§4.4 wants a reference to share and a way to revise with it. One address cannot do both: whoever got the report to read it could
then replace it. So each report has two.

| | The writer's | The reader's |
|---|---|---|
| Every version of the report, and how it was made | yes | yes |
| Comparison of the reports | yes | yes |
| The text as it was handed in, and its comparison | yes | no, but see below |
| The list behind the labels | yes | no |
| A new version | yes, after signing in | no |

The reader's is computed from the writer's by SHA-256, so there is no way back from it. Only its fingerprint is stored. Reports
from before P3 get theirs when their writer next opens them. The old address stays the writer's: **whoever was given it before
P3 can still open everything.**

**The report quotes the account.** It holds every sentence in the writer's words, some as the source of an event and the others as
they are: all 3,863 sentences of 354 reports were there. So the reader can put the account together, with labels if the writer
chose them. Until §0.7 the page said "but not your own text", which promised too much. Now it says that the sentences are quoted.

Without labels, the report itself holds the names, so the reader sees them there. That is the writer's choice on the first page.

### Why it says that

"How this report was made" shows, in this order: each event beside the sentence that tells it, the words that were replaced, what
to be careful with, what an AI model did, which rules matched, what happened when, and the fingerprints that let somebody repeat
the run.

- **A rule that matched is not a change.** The Engine notes "Mark an accusation as alleged: 'lied'" also where the report still
  says "lied". The page says so, and lists changes only from the Engine's own list of them.
- **That list had gaps** until §0.5. The Engine drops "clearly" and adds "allegedly" without listing it. The page says this too. The writer
  gets the one complete view: their own text beside the account in the report, with every difference marked.
- **The sentence behind a line was known for events only** until §0.7.

### Versions

"Change your text" opens the earlier text again and makes a new version under the same addresses. All versions stay, also in the
reader's view, and also if the new one fails. Two versions are compared part by part. The page warns that labels are given anew
("Officer 1" can be somebody else), and it says so if the program itself changed in between.

### What it does not do

- It could not call an address back. Since §0.6 the writer can close the reader's address.
- After a deletion (§0.6), the old texts and reports are gone. The log and the dates stay.
- It finds no lost address: nobody knows which address wrote which report.

## 0.4 Trust polish, as built (P5)

### What real reports showed

The 27 blind narratives were read through the pages once more, each with names and with labels.

- **Labels do not cover everything, and the pages did not say so.** Dates, vehicles and how people look stay in the report
  ("tall blond", "a 2016 blue Honda Civic"). The Engine's list of details names them all the same: 113 of 370 entries. The list
  looked as if they were gone. Now the start page, the report and the list each say what stays.
- **"Please check" showed bare words.** "hostile" helps nobody without its sentence. Now each sentence stands there once, with the
  words that counted underlined.
- **The text file was not the report on the page.** It was the Engine's print for the command line, which cuts sentences and uses
  its own terms. Now it has the words of the page. The Engine's print is still in the JSON file, as `text`.

After the change, all 2,102 entries of these 54 reports are on the page and in the text file, none of them cut.

### Acknowledgment

`FactualReport.md` §6 is said on the start page before the first text is sent. By sending it, the person accepts it. There is no
box to tick and no dialog. After that it is folded away until the browser closes. **It is not remembered longer on purpose:** a
lasting cookie would tell others who use the same device that somebody wrote a report here. Nothing about it is stored with the
report.

### Gaps

A report starts with "Before you rely on it": how many sentences could not be listed as events, or not in full, how many state something that
cannot be verified, and links to both. A report without such entries does not get called complete. What the program misses without
noticing is said at the end of every report.

### Print and files

Paper and file carry the version, the time, the same warnings, and the program that made them. The app never puts the address on
them, because whoever has the writer's can change the report. **A browser can: with "Headers and footers" on, it prints the page's
address at the edge.** A page cannot turn that off, so it warns next to the word "print". File names tell versions apart and say nothing about the content.

### Review against §4.5

| Must not be | Holds? |
|---|---|
| A chatbot | Yes. One text field, no replies, no persona |
| A moderation queue | Yes. No verb approves or rejects. "Please check" says that it "says nothing about who is right" |
| A social surface | Yes. No list of reports exists, not even for the writer |
| A black box | Partly. Rules, AI model, versions and every changed word are shown (§0.3, §0.5). Since §0.7 every line names its sentences |
| Dark-patterned | Yes. No measuring of visitors, no reminders, no question on leaving. A button copies the address |

Accessibility was checked with axe-core on ten pages, light and dark, with no violation, and no page is wider than a screen of 320
pixels. A program finds only part of the barriers. **No person who uses a screen reader has tried it, and no writer or caseworker
has read a report on it yet.** §7 asks for that, and it is still open.

## 0.5 Every changed word, as built

Since release 0.8.0 the Engine lists every place where the account in the report has other words than the writer (`changes`, result
format 1.5). It finds them by comparing the two texts, so no rule can change a word unnoticed. "How this report was made" shows that
list, sentence by sentence: what was left out, what was added, and what became what.

- **It covers the account, not the whole report.** The other parts tell single events in their own words. The page says so.
- **It covers the rules, not an AI model.** If a model rewrote the report afterwards, the page says that its changes are not listed.
- **Older reports keep the old list**, and the sentence that it can be incomplete.
- The report's own part "Words we replaced or left out" shows only some of them, and now says so.

## 0.6 Control over one's own report, as built

The texts are about abuse, fraud and assault. Until now a writer could not take one back, and an address that reached the wrong
person stayed open. The operator chose this as the first step after the bits (2026-12-26: "yes").

### Closing the address for others

- **The writer closes it with one click**, and it opens nothing any more, for good. A new one is made only when the writer asks.
- The new address is computed from the writer's and from how often one was closed. An old one can therefore never open the report
  again. Addresses that were shared before this was built go on working.
- **The writer's own address cannot be exchanged.** Whoever has it can do everything, also delete. The page says to give it to nobody.

### Deleting

- **One page says what goes and what stays, one button does it.** No login is asked for: the writer's address is the key (§5.4).
- Every version goes, with its text and its list of names, in the daemon (`DELETE /api/v1/jobs/<id>`, NTNRT 0.9.0). A version that
  is still being made is stopped. Then both addresses are forgotten.
- **The addresses go last.** If the daemon does not answer, the page says that not everything is deleted, and the same address can try
  again. A version that is handed in at the same moment is deleted too.
- **The words are overwritten in the daemon's database, not only released.** The message of an error can hold some, so it goes as well.

| Stays | Why |
|---|---|
| The daemon's log: when, which steps, when deleted, and a fingerprint of the text | It is the audit trail. The fingerprint gives no word back, but whoever has the same text can recognize it |
| What others saved or printed | Nobody can reach that, and the pages say so |
| Backups, and what a disk keeps of deleted files | The operator's side. The page names the backups |

### Deleting by itself

The operator decides, in the daemon's settings: `[store].delete_automatically = true` and `report_retention_days`. The app asks the
daemon and keeps no number of its own, so the page cannot promise something else than what happens. The start page says after how many
days, the writer's page says around which day. **It is off by default**, so that no update deletes anything.

`fr serve` does the deleting, and `fr web` answers the app. Both must use the same settings file.

## 0.7 The source of every line, as built

A reader has to be able to compare a line with what the writer said. Until now only events carried their sentence. The operator
chose this as the third step (2026-12-26: "Start source of lines").

- **Each line of the report says "From sentence 3"**, with a link to that sentence. Lines that are told several times, and people,
  can have more than one.
- **"How this report was made" lists every sentence of the account in order**, with the lines that come from it. So one can also
  see the other direction: what became of a sentence.
- **The Engine records the source where it makes the line** (`said_in` and `sentences`, result format 1.6). Nothing here is
  matched afterwards by comparing texts.
- **A person comes from the sentences that name them.** A "he" is left out, because whom it means is the program's reading. The
  Reporter has no source, since almost every sentence would be one. The account as a whole has none either.
- **The numbers are on the screen only.** On paper and in the text file there is no list that they could point to. The page "How
  this report was made" can be printed as well, and says every line in full.
- **Older reports stay as they are**: they show the sentence for events only. This needs NTNRT 0.10.0.

## 0.8 On a server, as built

The operator said "Start server setup" on 2026-12-26. [SERVER.md](SERVER.md) is the guide, and `deploy/` has the parts.

### What was wrong before

- **The daemon's service never started.** Its file called `fr` in a way that `fr` refuses. It would also have run as root. Fixed in NTNRT 0.10.1.
- **The API ran on a development server** that logged the number of every job. NTNRT 0.10.1 uses waitress.
- **Three ways for the address of a report to get into a log:** nginx's *error* log, which `access_log off` does not touch; this app's own log, when a page breaks or a visitor leaves early; and the block that `certbot --nginx` adds. The README had closed only the first log. Now nginx writes neither, every line of the app's log passes a filter, and certbot only fetches the certificate.

### Decisions

| Decision | Why |
|---|---|
| Two users | The web app is what strangers talk to. If it is broken into, the daemon's files are still closed. It can still ask the API for any report whose job number it knows |
| The daemon reaches no other computer | A narrative cannot leave. An AI model elsewhere has to be allowed by hand |
| Files of ours in `/usr/local/lib/systemd`, yours in `/etc` | An update can replace ours and never touches yours |
| Installers say first, do with `--apply` | The same habit as the daemon's script had |
| Backup with SQLite's own copy, database first | The newest entries are only in the `-wal` file. Files of jobs that the copy does not know are left out |
| Sign-in data stays out of backups | Email addresses are promised to go after about a day |
| `--check` makes a real report | The API answers even when the worker is down |

### What was tried

On Ubuntu 24.04 with systemd, nginx, a mail server with TLS and a certificate authority for tests: every step of the guide but the deploy key; a visit from the first page over the code to the report; a search of all logs for the address, which finds it with nginx's own settings and not with ours; the daemon killed in the middle of a report; wrong settings; all data lost and restored; a reboot; an update.

**Not tried:** a real mail provider, the real Let's Encrypt, IPv6, other systems.

## 1. Humility first — what this doc is and is not

This is a design draft written by one agent in one sitting, for a product whose
vision the operator holds and this doc only paraphrases. It is **not** the final
word on UX, on stack, or on scope. Every section below is a proposal to be
argued with, corrected, or thrown out. What it tries to protect is the operator's
four statements above; where it disagrees with them, it is wrong.

It also inherits the project's hardest-won lesson: **measure before building.**
The events milestone died because a table was guessed at; the progress model was
built late and nearly missed. So this SDD puts a measurement inside the build
(§7), not after it.

## 2. What the platform is for (the UX north star)

`FactualReport.md` §1: FactualReport is **not** a free-speech platform. It is
infrastructure that turns narrative into neutral, structured, auditable reports —
"format discipline, not judgment." The product surface must embody that, not
fight it:

1. **The report is the product.** Everything in the UI serves one moment: a
   person reads a neutral report and can trust it. No dashboards-as-decoration.
2. **Trust is the feature.** The person must be able to see *why* the report says
   what it says: which rules ran, which code version, what the model did or didn't
   change, what was kept apart, what is still missing. The event log already holds
   this; the UI must surface it, not hide it behind "AI magic."
3. **Neutrality is a posture, not a verdict.** The UI never implies the platform
   judged anyone. PLEASE CHECK entries are "here is what the writer claimed and
   what we could not verify" — never "this person is guilty."
4. **The input is sensitive.** Narratives are first-person complaints: abuse,
   fraud, assault, financial harm. The UI must feel like a place that handles
   that carefully — no gamification, no streaks, no "fun" copy, no dark patterns
   that keep people "engaged."
5. **Headless is the primary consumer** (SDD-001 §8). The web app is one consumer
   of the same event log the CLI reads. It must never become the *only* way in.

## 3. The two surfaces (and they are different products)

| | **Admin panel (8732, exists)** | **The platform surface (this SDD)** |
|---|---|---|
| Who | The operator / ops | End users: complainants, caseworkers, integrators |
| What | Queue, jobs, progress, health, gc, config | Submit a narrative, watch it, read the report, audit it |
| Auth | Operator's choice (today: token gate; can stay) | Passwordless (§5) |
| Stack | Flask, server-rendered-once, poll | SSR web app (§6) |
| Fate | Stays as the wrench | The product |

The admin panel is **not** deprecated and **not** merged into the product. It is
the ops tool. The product surface is a separate app over the same daemon and the
same event log. (This keeps the red-line rule: nothing existing is overwritten.)

## 4. The experience, step by step (the deep UI/UX thinking)

Walked as a first-time user, then a returning one, then an auditor.

### 4.1 First contact — "I have something to report"

- **One field, one button.** A large, calm text area. "Tell us what happened, in
  your words." No forms full of metadata before the person can speak. The platform
  normalizes; it does not interrogate.
- **No account wall at the first sentence.** If auth is configured (§5), the
  person can *write* and *see what will happen* before proving who they are; the
  wall comes at **submit**, not at the door. (If auth is off — dev — there is no
  wall at all.) This is the single most important UX decision in the doc: the
  person's trust starts with being heard, not with being checked.
- **Honest expectations before submit.** A short, plain statement (the
  acknowledgment model, `FactualReport.md` §6): your words will be normalized;
  tone and framing are not preserved; the report may differ in wording while
  keeping the facts; the platform does not endorse or validate; you can revise.
  Not a legal modal — a sentence or two, in the person's language, shown once and
  remembered.
- **What happens next, stated plainly.** "Your report is being prepared. You can
  watch it move through the stages, or close this page and come back — your
  reference is <id>." The progress model (B9) is already built; the product uses
  it as *reassurance*, not as a tech demo.

### 4.2 While it runs — "is it still alive?"

- **The progress model, humanized.** Not "stage 4/31 package" but "Preparing your
  report — reading what happened (4 of 31 steps)." The stage names are already
  meaningful; the UI translates them into what the *person* cares about: it is
  reading, it is separating names, it is checking claims. Elapsed and estimated
  remaining come from B9.
- **The LLM phase is its own visible step**, including when the guard rejects a
  rewrite: "A draft was suggested; it changed the facts, so we kept the
  rules-only report." Never silent (the guard's own contract). This is trust made
  visible.
- **No fake progress, no spinner theater.** If a stage is slow, say so. The
  platform's honesty is its brand.

### 4.3 The report — "what did I get?"

- **The report is the page.** Neutral, structured, sectioned (parties, account
  summary, observed events, denials, PLEASE CHECK, sentences without a listed
  event). Readable in a browser, printable, and downloadable (JSON + text).
- **Every label is traceable.** "Officer 1" → why it was labeled, what it stands
  for (if details were kept apart), which rule. The `details=separate` round trip
  means the person can hold both the report and the key; the UI should offer the
  key explicitly when it exists.
- **PLEASE CHECK is presented as care, not accusation.** "These are claims the
  writer made that we could not verify. They are listed so no one repeats them as
  fact." Each entry names the words that counted (the `because` field already
  exists). No red-alert-style alarm styling; calm, neutral, factual.
- **The gaps are shown.** "These sentences tell of something we could not list as
  an event" (step 1 of the events milestone). The platform's honesty about what
  it *misses* is part of the product. A report that pretends to be complete would
  be a lie; the UI must not let it look complete.

### 4.4 After — "I need to come back / I need to prove it"

- **A reference, not a password.** The job id is the person's handle. With auth,
  it is bound to their session/email; without, it is a bearer reference (the
  person keeps it). "Come back with your reference" works across devices.
- **The audit trail is a person-visible thing.** Every job has: when it was
  submitted, which code version made it (code_fingerprint), what each stage did,
  what the model did or didn't change, and the final report. An "audit view" that
  an auditor (or the person themselves) can read. This is the event log, rendered
  for humans — the platform's real differentiator.
- **The revision path.** `FactualReport.md` §6: "Revision is expected if the
  output does not reflect the user's intended factual claims." The product must
  make revising easy: re-submit against the same reference, see the old and new
  side by side, keep both in the audit trail. Not a "delete and start over."

### 4.5 What the UI must NOT be

- Not a chatbot. No "assistant" persona, no conversational framing.
- Not a moderation queue. No "approve/reject" verbs; the platform does not judge.
- Not a social surface. No feeds, no likes, no public profiles.
- Not a black box. No "AI decided" without the trace.
- Not dark-patterned. No engagement metrics, no retention hooks, no "are you sure
  you want to leave" on the one place that matters (leaving with your reference).

## 5. Auth: passwordless, configured-or-dev (the operator's model, made concrete)

**The rule, verbatim from the operator:** email or SMS temporary passwords, with
auto-refreshing sessions; and "based on if its configured or not. if none of both
are configured then its no auth / dev."

### 5.1 The three modes (one config block, no silent defaults)

| Mode | Config | Behaviour |
|---|---|---|
| **dev** | nothing configured | No auth. The platform behaves exactly as today. Clearly labeled as dev in the UI footer so nobody mistakes it for production. |
| **email** | `[auth].email` configured | Temporary password by email; session auto-refreshes. |
| **sms** | `[auth].sms` configured | Temporary password by SMS; session auto-refreshes. |

If **both** email and sms are configured, that is an operator choice (both
available, or a priority) — the doc proposes **both offered, person picks**, but
flags it as a decision for the operator. If **neither** is configured, dev mode:
no auth, and the UI says so. There is no half-state where auth is "on" but
nothing is configured — that is a config error, refused at load (the project's
existing posture: unknown/invalid config is an error, never a silent default).

### 5.2 The flow (email or SMS, same shape)

1. Person enters their email/phone at the submit wall (§4.1).
2. Platform sends a **temporary password** (a short code, single-use, short TTL —
   propose 10 minutes) via the configured channel.
3. Person enters the code; platform verifies it (constant-time, single-use,
   rate-limited per address/number to stop probing).
4. On success, platform issues a **session** (§5.3) and the submit proceeds.
5. The temporary password is dead after one use. It is never logged.

### 5.3 Auto-refreshing sessions

- A session is a token with a TTL (propose: 30 minutes idle, 12 hours absolute).
- **Auto-refresh:** while the person is active, the session renews itself (the
  app pings; the server extends the TTL). Idle past the TTL → logged out, and the
  reference (§4.4) is how they come back. This is the "auto-refresh sessions" the
  operator asked for: nobody types credentials mid-work.
- Sessions live on the **Redis cache plane** (`fr:cache:sessions:*`, already
  reserved and first occupied by B8f). Redis is cache, not truth: losing it logs
  people out, never loses a job or an audit trail. The existing SessionStore
  (B8f) is the seed; it grows refresh + email/sms issuance.
- **Fails closed:** if the cache plane is down, the temporary-password path still
  works (it is the bootstrap); a dead Redis logs people out, it does not lock them
  out of re-authenticating.

### 5.4 What auth must never do

- Never leak whether an address/number is registered (same response either way).
- Never log the code, the phone, or the email in the event log or reports.
- Never gate the *reading* of a report the person already holds a reference to
  (the reference is the credential for their own report; auth gates *submitting*
  and *auditing*, per §4.4 — exact split is a decision for the operator).
- Never become a reason the platform is unusable: if the email/SMS channel is
  down, the person is told plainly ("we cannot send a code right now; try again
  or contact the operator") — not a silent hang.

### 5.5 Sovereignty note

Email is sovereignty-clean: the operator can run their own SMTP (or use the
box's). SMS needs a provider (Twilio and similar) — a dependency and a cost, and
it leaves the box. The project's posture (sovereignty-clean, no heavy cloud deps)
suggests **email as the primary path, SMS as an optional add-on** — but this is
the operator's call, flagged not decided.

## 6. The stack: a real web app with SSR

The operator said "a real web app with SSR," not "an API with an interface."
Honest reading of what that requires, proposed (not decreed):

- **Server-side rendering, real routes.** Pages rendered on the server (the
  report page, the submit page, the audit view, the login wall), navigable by URL,
  back-button-correct, work without JavaScript for the core path (progressive
  enhancement: JS adds live progress on top, but the report reads without it).
- **Why not the current Flask-poll page:** it is a single page that polls; it is
  fine for an admin panel, but it is not "a real web app." SSR gives real URLs,
  real history, real accessibility, and a report that is a *document*, not a
  widget.
- **Stack proposal (humbly, for the operator/Claude session to confirm):** a
  server-rendered Python web app (the repo is Python; adding a node/React stack
  would be a second language and a second sovereignty risk). Concretely: keep
  Flask or move to a small SSR-friendly framework, render the report/submit/audit
  pages server-side, and use the existing SSE stream (B8c) + a thin progressive-
  enhancement layer for live progress. **No heavy frontend framework** unless the
  operator wants one — the project's posture is sovereignty-clean and small.
- **The daemon and event log are untouched.** This is a consumer of the same
  store the CLI and admin panel read (SDD-001's rule of construction: the platform
  is a consumer of the Engine, never a refactor of it).
- **It is a separate app from the admin panel** (§3), sharing the daemon, not the
  codebase's Flask page.

**Open for the operator / Claude session:** exact framework, whether the admin
panel moves to the same stack, and whether SSR is server-rendered-Python or a
hybrid. This doc proposes the *shape* (SSR, real routes, progressive enhancement,
no heavy framework by default) and leaves the *tooling* to whoever builds it.

## 7. Measurement inside the build (the project's hard-won lesson)

The events milestone died because a table was guessed at before it was measured.
So this SDD does not promise the product works — it promises it will be measured:

- **The auth flow is tested against a real channel** (a test SMTP / a mocked SMS
  gateway), not just a fake — the B1 lesson (fakeredis hid 3 real bugs; real
  Redis found them). The email path gets a real-transport test.
- **The UX is measured on real narratives**, not invented ones: the step-4 blind
  narratives and the CFPB archive exist. A person (or the operator) walks the
  first-contact → report → audit path on real text and says what is wrong.
- **A go/no-go, fixed in advance** (the milestone discipline): before building the
  full product, a **walking-skeleton** — submit → watch → report, with dev-mode
  auth and email auth — is built and walked on real narratives. If the walk shows
  the experience is not trustworthy (the person cannot tell what happened, or the
  report feels like a black box), the design is corrected before the audit view,
  revision path, and SMS are built. The skeleton is the measurement; the product
  follows it.

## 8. Build order (bits, as directed — the Claude session's job starts here)

| Bit | Deliverable | Depends on | Gate |
|-----|-------------|-----------|------|
| **P1** | Walking skeleton: SSR submit page → daemon → progress (B9) → SSR report page. Dev-mode auth (no auth). Walked on real narratives. | SDD-001 store/queue/progress | The §7 walk: a person can submit, watch, and read a real report without confusion |
| **P2** | Email temporary-password auth + auto-refresh sessions on the Redis cache plane. Test SMTP. | P1 | Real-transport test; the §5.4 never-do list holds |
| **P3** | Audit view (event log, human-rendered) + reference-based return + revision path. | P1 | An auditor can read why a report says what it says |
| **P4** | SMS temporary-password path. The operator chose the provider: "for sms it will be twilio" (2026-12-26). Email goes out over Resend's API. | P2 | Same shape as P2, real/mocked gateway test |
| **P5** | Trust polish: acknowledgment model, gaps shown, PLEASE CHECK presented as care, print/download. | P1–P3 | The §4.5 "must NOT be" list holds on review |

Each bit lands as its own PR, fetched-first against `origin/main` and checked
against open PRs before any work starts (the standing lesson, repeated at every
bit). The admin panel (8732) is untouched throughout.

## 9. Risks / honest notes

- **This is one agent's draft of the operator's vision.** §2 and §4 are the
  operator's product in this doc's words; if they read wrong, the doc is wrong.
  The Claude session that takes the build should treat §2/§4 as the contract and
  everything else as proposal.
- **SMS is a sovereignty cost.** Flagged in §5.5; the operator decides.
- **SSR is a real build, not a reskin.** §6 is honest that this is a second app,
  not a tweak to the Flask page. It is also the right call for "a real web app."
- **The walking skeleton is the discipline, not a formality.** If P1's walk fails,
  P2–P5 do not start. That is the whole point of §7.
- **Two sessions.** This surface is new ground (neither session has built it); the
  fetch-first + open-PRs rule applies at every bit, and the admin panel stays
  untouched so there is nothing to collide with.

## 10. Non-goals

- No public speech forum, no verdicts, no moderation (inherited from SDD-001 §13
  and `FactualReport.md` §7).
- No mobile-native app (the SSR app is responsive; native is downstream).
- No multi-tenant / public hosting in v1 (single box, middleware-first).
- No replacement of the admin panel or the CLI (both stay; this is a third
  consumer of the same event log).
