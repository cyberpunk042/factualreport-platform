# SDD-004: the full UI/UX

**Status: approved by the operator and built, 2026-12-26 (web app 0.9.0).** §9 says what was built and where it differs from the proposal.

> "lets refocus on the platform... we are merely started... I need a full UI/UX" (operator, 2026-12-26)
>
> "Build this design" (operator, 2026-12-26)

A clickable design of every screen exists as a private artifact of the operator, "FactualReport platform design". It holds a real report of Engine 0.11.0 about an invented case. [SDD-003](SDD-003-platform-surface.md) still says what the platform is for. This document says how it looks and works.

## 1. What was wrong before

Looked at on 2026-12-26 with a report on an account of 13 sentences with labels:

| What | Seen |
|---|---|
| The report is one long column | 5,562 pixels on a screen of 1440 × 900, and 7,273 on a phone |
| Wide screens are wasted | The text uses 664 of 1440 pixels |
| The source of a line is on another page | 34 lines lead there, and each visit loses the place in the report |
| All parts look the same | Twelve sections with equal headings. What happened comes third, after people and numbers |
| No front door | The first page is a form. Nobody learns what comes out, or for whom it is |
| No place for one's reports | One address to keep, or everything is lost |
| The choice about names comes too early | It is asked before the person has written a word, though it matters only when somebody else reads the report |

## 2. The idea

**The account and the report stand side by side, and a marker shows what belongs together.** Choose a line of the report, and its sentences light up in the account. Choose a sentence, and every line made from it lights up. Checking is the heart of the product, so it gets the main screen.

From that follow the looks:

- **Yellow means "these belong together" or "please look here".** The one exception is the first page's main button.
- **Two typefaces:** a serif for the words of the writer, a sans serif for the words of the program. One always sees who speaks.
- Dark petrol for actions, white sheets on a light grey ground. No pictures of victims, no shields, no scales of justice.

## 3. The screens

| Screen | What it does | New? |
|---|---|---|
| Home | Shows a sentence before and after, what the platform does and does not do, where the text goes, and an example report | New |
| Write | A large sheet, questions for those who do not know where to begin, what to expect. Nothing is required | Rebuilt |
| Sign in | Address, then code. The text stays | Restyled |
| Being prepared | The six steps by name, each done, now or to come | Rebuilt |
| Report | Side by side with the account. What happened comes first. Views: Report, In order, People and details, Whole account, Versions, How it was made | Rebuilt |
| Share | Labels or names, what to look at before, "See it as others will", make and close a link | New |
| Save or delete | Paper, text, data, the list of names, and deleting everything | Moved together |
| My reports | Reports and drafts that this browser remembers, and a field for an address | New |

On a phone the account does not fit beside the report. There the sentence opens under the line that was chosen.

## 4. What the research says, and what we take from it

Only summaries and excerpts of these were read, not the full papers.

- The [U.S. Web Design System](https://designsystem.digital.gov/patterns/complete-a-complex-form/establish-trust/) recommends saving and coming back for long or stressful forms, and saying so at the start. **Taken:** drafts.
- A [guide for court websites](https://legalatoms.com/uncategorized-en/trauma-informed-website-design-courts-domestic-violence/) recommends a quick exit on sensitive pages, and to be clear about its limits. **Taken:** "Leave quickly". It cannot clear the browser's history, and the page has to say so.
- A [study on AI summaries of medical records](https://humanfactors.jmir.org/2026/1/e95644) used the same pattern: click a sentence, and the source opens beside it, marked. **Taken** for the report.
- [PaperTrail](https://arxiv.org/pdf/2602.21045v1), with 26 researchers: sources for every claim made readers more careful, but also cluttered the page. **Taken:** no sentence numbers in the report's lines. The marker appears only when asked for.

## 5. What it needs underneath

1. **Labels chosen when sharing** need both forms of a report. The Engine makes one per run, and the two differ in more than the names ("Reporter called Robert Dunphy at 937-555-0142." / "Reporter called Person 1."). So the copy with labels is a second run, made when somebody shares. A link must then open that copy only, and never the one with names.
2. **One link opens one version or all of them?** Today it opens all. With copies made at sharing, it should open the version that was shared.
3. **Reports have no names.** "Heating, January 2024" is typed by the writer. Where it is kept depends on decision 2 in §6.
4. **Everything has to work without JavaScript,** as now. Then choosing a line loads the page again with the sentences marked. It also has to keep the dark theme, the print layout, and the rule that no other site is contacted, so the fonts are served by us.

## 6. Decisions

The operator approved the direction with "Build this design". Questions 2 to 4 were built as proposed here.

| # | Question | Proposal |
|---|---|---|
| 1 | Is this the direction: look, structure, side by side? | Yes |
| 2 | May a browser remember drafts and addresses of reports? Whoever uses the same browser can then open them | Only if the person ticks it. The server still never learns who wrote what |
| 3 | Labels or names: chosen when sharing instead of before writing? | Yes, with labels as the default |
| 4 | "Leave quickly" on every page but the first? | Yes. Where it leads is a setting |

## 7. In which order to build

Each step can be used on its own.

1. **U1, the ground:** colours, fonts, buttons, header, dark theme, phone, for all pages that exist.
2. **U2, the report:** side by side, views, order of the parts.
3. **U3, writing and waiting.**
4. **U4, sharing with labels,** with the second run.
5. **U5, home and example report.**
6. **U6, "My reports", drafts and "Leave quickly".**

## 8. Not known yet

- **Whether people understand it.** No person but the operator has seen it.
- Whether side by side helps with very long accounts. A text of 40,000 characters (498 sentences) opens in 0.15 seconds, but nobody has worked with one. The limit of 100,000 characters was not tried.
- How it looks on real phones and in browsers other than Chromium.

## 9. As built

**The report.** Every line that comes from the account has a link to its sentences. A small script does the same without loading the page again. The report is one document with one view shown at a time; on paper all views come one after the other.

**In the whole account, each sentence has the number of its source** only if every sentence of the report fits its number. Otherwise the text stands there without numbers. A wrong source would be worse than none.

**Sharing.**

| Rule | How |
|---|---|
| Nothing is shared by itself | A new report has no address for others until its writer makes one |
| An address opens one version in one form | Labels or names. Later versions are not shared by themselves |
| The other form is a second run | Made when the writer looks at it or shares it, from the text that the daemon keeps. While it runs, others see a waiting page and no names |
| A copy that fails is not replaced by the other form | It can be made again, and the failed one is deleted |
| Addresses from before 0.9.0 keep working as they did | They open every version as it is. The page for sharing says so |
| Deleting takes the copies too | They hold the text as well |

**What a browser remembers.** Drafts, the addresses of reports, and the names that the writer gives them, in `localStorage`. The box is off at first, nothing is sent to the server, and "Forget everything in this browser" clears it. A test makes sure that no other file of the app stores anything.

**Different from the proposal:**

- The sentence numbers in the report's lines show when the mouse is over a line, when it is chosen, on a phone, and without a script. Else there would be no way to choose a line there.
- "Versions" became "What changed", and appears once there are two versions.
- The choice of names before writing is gone. A report that was made with labels before 0.9.0 keeps them in its next version.
- The page for writing says what "Leave quickly" cannot do.

**Checked on 2026-12-26,** in Chromium with the real daemon and Engine 0.11.0: the whole way from writing to deleting; signing in with a stand-in for the mail server; 16 pages in light and dark at 1300, 390 and 320 pixels, without sideways scrolling and without a finding of the accessibility checker axe; paper; choosing a line without JavaScript. The scripts in the browser have no tests in CI: only the pages and what the server does are tested there.
