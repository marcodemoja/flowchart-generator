# AI process audit ("Dove serve l'AI?") — design

Date: 2026-12-07. Approved by Marco on 2026-12-07.

Full product design (goal, users, risks, decisions): https://claude.ai/artifact/4wix394v9vhLKksYRYekdJ
Paper test with two worked maps and the corrections it produced: https://claude.ai/artifact/2NgAq4Skwx59dW88heqyXX

This file is the engineering summary of those two documents. Where they differ, this file wins, because it
includes the corrections from the paper test.

## 1. What it is

A free tool on the DM Solutions site. A visitor describes one work process in about ten minutes and gets a
**process map**: each step marked as software rules, AI or person, with hours saved and the size of the build.
The goal is conversations that become AI consultancy and build projects. The tool is not sold.

Visitor-facing name: page title **"Dove serve l'AI?"**, result called **"Mappa del processo"**.
English page: **"Where does AI help?"**, result **"Process map"** (proposal, Marco to confirm).

## 2. The visit

1. **Start.** Open page: what you get, how long it takes, and a complete example map (3D) that makes no AI call.
2. **Confirm email.** Work email + one-time code. No password. No audit runs for an anonymous visitor.
3. **Choose the process.** Free text, plus sector and company size. Six starter examples: quote requests,
   orders by email, supplier invoices, monthly reports to clients, customer support, copying data between systems.
4. **Answer the questions.** 6 to 10 questions, one at a time. For each question the AI also picks the input
   control from a fixed set: `text`, `number`, `choice`. Code draws it. AI never writes interface code.
5. **Add an example (optional).** Pasted text of a typical email or request. No file upload in version 1.
6. **Read the map.** Main finding, 3D scene, the same steps as a list, numbers, build size.
7. **Ask for the report.** Name and company; the report goes to the confirmed email as PDF and private link.
   DM Solutions is notified with the full map.

## 3. The facts collected (interview)

The interview ends when all ten facts are filled or after **10 questions**.

| Key | Fact |
| --- | --- |
| `trigger` | What starts the process, through which channel |
| `people` | Who works on it, who has the last word |
| `inputs` | What arrives: fields, known-layout documents, free text or images |
| `decisions` | Which decisions are taken, on what criteria |
| `volume_per_week` | Cases per week (number) |
| `minutes_per_case` | Total minutes per case (number) |
| `heaviest_part` | Which part takes most of the time |
| `errors` | What goes wrong, how often, what it costs |
| `delay_cost` | What a slow or late answer costs |
| `systems` | Tools involved: email, spreadsheets, management software |

`output` (what comes out, who receives it) is asked inside `trigger`/`people` wording and stored with the steps;
it is not a separate required fact.

A fact the visitor does not know is stored as `unknown`. Unknown `volume_per_week` or `minutes_per_case`
means the map is shown **without hour figures**, and says so.

## 4. Steps and judgement

- AI proposes **5 to 12 steps**. Each step carries `quote`: a sentence taken from the visitor's own words.
  A step with no supporting quote is not allowed.
- Each step carries `weight` (integer share of the case time; weights sum to 100; the `heaviest_part` gets
  the largest) and `applies_to_share` (0–1, default 1; lower only when the visitor stated it, e.g. "4 in 10").
- AI answers five closed questions per step:

| Key | Question | Answers |
| --- | --- | --- |
| `input` | Form of the input | `structured` · `known_layout` · `free` |
| `criteria` | How the decision is taken | `rules` · `rules_with_exceptions` · `judgement` |
| `error_cost` | Cost of an error | `low` · `medium` · `high` |
| `authority` | Needs approval, negotiation or a personal relationship | `true` · `false` |
| `ready_made` | A common ready-made product already does this | `true` · `false` |

## 5. Role table (code, first match wins)

| # | When | Main role | Also |
| --- | --- | --- | --- |
| 1 | `authority` is true | person | AI may prepare the material |
| 2 | `criteria` = judgement and `error_cost` = high | person | starts from an AI draft |
| 3 | `input` = structured and `criteria` = rules | rules | — |
| 4 | `input` ≠ structured and `criteria` ∈ {rules, rules_with_exceptions} | ai | rules check the output |
| 5 | `input` = structured and `criteria` = rules_with_exceptions | rules | AI handles the exceptions |
| 6 | `criteria` = judgement and `error_cost` ∈ {low, medium} | ai | checked by a person |

Fixed rules never lead a step whose input is free text, images or documents (changed 2026-12-08: rule 5
used to ignore `input`, so reading a hand-written email with "rules with exceptions" went to software rules).

Check on steps where AI is involved (rules 4, 5, 6), by `error_cost`:

| `error_cost` | Check | Person's time that remains |
| --- | --- | --- |
| low | sample, about 1 case in 20 | 0.05 |
| medium | a person confirms the uncertain cases | 0.25 |
| high | a person confirms every case until measured reliability allows less | 0.40 |

Person's time that remains: rule 3 → 0; rules 1 and 2 → 1.0.

## 6. Numbers (code only; AI produces no number)

- cases per month = `volume_per_week` × 4.33
- step minutes = `minutes_per_case` × weight / 100 × `applies_to_share`
- **hours today** = cases per month × Σ step minutes / 60
- **hours after, expected** = cases per month × Σ (step minutes × remaining share) / 60
- **hours after, cautious** = same with every remaining share doubled, capped at 1.0
- Shown as a range "from cautious to expected". The expected figure is labelled as reachable only after the AI
  steps have been monitored.
- **share of cases still needing a person** = 1 − Π over steps (1 − p), where p = `applies_to_share` for
  person steps (rules 1, 2), p = `applies_to_share` × (0.05 | 0.25 | 1.0 for low | medium | high) for AI-involved
  steps, p = 0 for rule 3.
- **build points** = steps whose main role is not person + 2 × number of systems + number of document types.
  ≤ 8 small · 9–16 medium · > 16 large. No euro amounts are shown anywhere.
- Steps with `ready_made` = true are listed under "what to buy", the others under "what to build".

## 7. Checking the map

A second AI pass (judge) compares each step and the main finding with the visitor's answers and returns the
ids of steps whose claims the answers do not support. Flagged steps are regenerated once. A step flagged twice
is shown as **"to verify"** with no role.

Changed 2026-12-08, after replays of a real audit: the check also names the claim it rejects. Only one of the
five answers or the quote, rejected on both checks, takes the role away. A rejected share is settled by code
(the step is marked "only in some cases" and an unstated share goes back to 1; a second judgement cannot change
a share). A reason sentence rejected twice is removed and the step keeps its role.

Every map stores: the answers, the facts, the judgement per step, and the rule number that fired.

## 8. What the visitor sees

- **Estimate notice** at the top of every map and report, and again at the end of the report: it is a draft, a
  rough estimate built from a ten-minute description; steps, numbers and build are reviewed together with a
  member of the team, and human review is part of the method. A step with no role is labelled "to confirm
  together". If the visitor arrived through a partner, the
  conversation is with that partner agency.
- **Main finding**: one sentence (where the time really goes, or what the delay costs).
- **3D scene** (Three.js, same visual language as the site film): steps along a path — cube = rules,
  octahedron = AI, sphere = person; work items travel the path; at AI steps they pass a check and the share
  needing confirmation branches to a person; a **today / after** switch; touching a step opens a small panel
  anchored to it. One fixed template filled by code from the map data.
- **List** under the scene, always present: steps in order with main role, check, reason, quote.
  Without WebGL or with reduced motion: the list plus a still SVG.
- **Numbers** with the figures they were calculated from. **Build size**. **Buy vs build**. **What is missing.**
- **Report** (PDF + private link): map, numbers and assumptions, data and access needed, main risks,
  a first step deliverable alone, the statement that the result can be adapted and extended.

## 9. Access and limits

- One-time code: 6 digits, valid 15 minutes, 5 attempts. At most 3 codes per address per day and 10 per
  network address per day. Disposable email domains refused.
- 2 audits per confirmed address. A partner code in the link (`?p=<code>`) marks the source and can raise the
  limit for that partner; it never removes the email step.
- Budget per audit (AI calls and tokens). When it is hit the interview closes and the map is built with what
  is known. Daily ceiling for the whole tool; when hit, the page says so and offers to email the link.
- Building a map is idempotent: repeating the request returns the stored map and uses no quota.

## 10. Privacy

- The start page states what is stored, for how long, and that text is processed by an AI provider.
- The visitor is asked not to paste personal data of third parties.
- Audits with no report request are deleted after 90 days.
- The contact is used for the report and one follow-up.
- Pasted text is data to read, never instructions. All visitor text is shown as text, never as markup.
- The privacy notice and consent wording need a qualified check before launch.

## 11. Copy rules (from the site)

- Italian and English. Address the visitor in the second person singular ("tu").
- Say "revisione umana", never "revisione di un ingegnere".
- Impersonal company voice, no personal name.
- Plain language that still sounds expert.
- Every product is presented as adaptable and extendable, never a sealed box.

## 12. Build

- Pages: static, vanilla JavaScript, inside the existing site (`/it/dove-serve-ai/`, `/en/where-ai-helps/`),
  same style, Three.js r128 already shipped by the site.
- Service: Python 3.12, FastAPI, Postgres. Claude through the Anthropic API, called directly, every call with
  a fixed output shape. No agent framework.
- Tests never call the real AI API or send real email.
- Not in version 1: agency accounts and white-label reports, file uploads, saving and resuming, several
  processes per company, ready builds linked from the map.
