# Test the whole app by hand

About 20 minutes. Every step says what to click and what must happen. The same steps run by themselves with the commands at the end.

Steps 1 to 3 need companies. A new installation has none, says "No company is on file yet." and shows no numbers. How to bring them in is in the [README](../README.md#bring-in-companies). With the research of December 2026 the overview shows:

| Campaign | Researched | Research-ready | Qualified | Drafts |
|---|---|---|---|---|
| Nürnberg, HR | 115 | 30 | 0 | 180 |
| Bremen, HR | 82 | 1 | 0 | 6 |

**0 qualified leads is correct.** A lead counts only when a person has confirmed the facts, the buyer is verified and somebody there wants to talk. Nobody was contacted, so there cannot be one.

## Start

1. In the main folder run `pnpm dev` (or `./dev`). Expect three lines: the dashboard address, the calculator address and "Nothing is sent, called or published."
2. Open http://127.0.0.1:8000/dashboard/ and sign in. Expect the overview, with your name and "Sign out" at the top right.
3. If it says that port 8000 is in use by this app, answer `y`. It stops the old copy and starts the new one.

## How the parts fit together

```
city + persona ──> ranking of the research on file ──> drafts for each employer that is ready
 (Overview)              (Leads)                            (Outreach)

ads (Creatives) ──> lunch calculator, port 8001 ──> request and follow-up task (Inbound)

voice agent (Voice): a practice call with an invented company. It changes no lead.
```

## 1. Overview and switching city or persona

| Click | Expect | Why |
|---|---|---|
| Overview | City and persona in large letters and four numbers, as in the table above | They come from the newest saved run for this city and persona. They are not a sum: drafts are messages, six for each employer that has them |
| Download all 115 as CSV | The ranked list with points, facts, gaps, contact and sources | It names people, so keep it private |
| Change city or persona | A page with two dropdowns. Three closed parts below hold company size, price and points | |
| Persona: CFO, then Save | "Saved. The campaign is now for Nürnberg, CFO." and "No saved run for Nürnberg, CFO." | Saving only changes the settings. No run has used them yet |
| Rank and draft for Nürnberg, CFO | A new run and its number of drafts. The message says how many are written to the role, because no CFO is known there | It ranks the research on file again. It reads no website |
| City: Bremen, persona: HR, Save, Rank and draft | Other employers, and far fewer that are ready | Little was published about offices there |
| Back to Nürnberg, HR | The old numbers are there again at once | Runs are kept and never changed |
| Launch plan | One page: 6 of 20 leads for €4,550 | A forecast from assumptions. In German with Deutsch chosen, with the same numbers |

## 2. Leads

| Click | Expect | Why |
|---|---|---|
| Leads | A list of saved runs. "New drafts" is 0 for a repeated run | A repeated run keeps the drafts it had |
| A run | Its employers in order, with state and missing facts. "Settings of this run" shows what it was made with | |
| An employer | Two answers: is it ready for outreach, and is it a qualified lead (No) | Ready: enough public facts. Qualified: confirmed by people |
| Evidence, Details | Every fact with its web page and date | Nothing is used without a source |
| Contacts on file, Erase this person, Cancel | Nothing changes. A second click on "Erase this person" would delete the name for good | For somebody who asks to be deleted |
| Download as CSV | The same file as on the overview, for this run | It names people, so keep it private |

## 3. Outreach

| Click | Expect | Why |
|---|---|---|
| Outreach | The newest run in its saved order, one line per employer. A click opens its three emails and three LinkedIn messages, days 1 to 12. The buttons switch the persona | |
| Email 1 | The message in English and in German, what is not confirmed yet, and two buttons | The recipients are in Germany, so the German text is the one you approve. The English one is only for reading. Both use the same facts, listed at the bottom |
| Change the text, change a word, Save the text | "Needs review" | A changed text is never approved by an earlier decision |
| Approve this text | "Approved (not sent)" | There is no code that could send it |
| Reject this text, on another draft | "Rejected" | |

## 4. Voice, once in each language

1. Voice, choose English, "Start a simulated call". Expect a page that names the invented company "Acme Office".
2. "Start the call". The agent says that it is an AI and asks whether it may record. The browser asks for the microphone only after you agree.
3. Click "Yes, I agree to the recording". Then answer aloud its questions as an office manager: how many people eat lunch there, how lunch works today, whether you decide.
4. Accept one of the offered times. Expect a summary, "Simulated booking" and "Prepare the simulated presentation". No calendar entry exists.
5. Go back to Voice. The call is at the top of the list with the same result. Click "Play the recording" and hear both voices. Only a finished call with consent has this button.
6. Open the call again and choose "Delete the recording and any booking". Expect "Consent withdrawn, recording deleted" in the list, and no button to play it. Taking back the consent also cancels the simulated booking.
7. Start again with Deutsch. The page, the voice and the summary are now German. Click "Nein, nicht aufzeichnen". Expect that the call ends and nothing is recorded.
8. Leads, open the newest run and a company marked Research-ready. Choose a language and click "Practise the call for ...". The call page names that company as "Practice for". End the call. Expect the result, next step and summary on the company's page, while its place, score and "A qualified lead? No" stay the same.

If the page says that something is missing, the [speech tools](../backend/README.md#simulated-voice-call) are not installed or the local language model is not running. `./dev` starts the model and prints "ready" once it is loaded. If that line is missing, stop the app and start it again.

## 5. Creatives

| Click | Expect | Why |
|---|---|---|
| Creatives | "English ads (30)" and "German ads (30)": 10 ideas, each with its carousel, picture and video side by side | |
| An ad | The ad large, every text a person must vouch for, and the simulated results | The numbers are invented and say so |
| Show the German version | The same idea in German | |
| Tick the box, Release this ad | "Released by" and your name. The box and button are gone | A release cannot be taken back. Nothing is published |

## 6. Inbound

| Click | Expect | Why |
|---|---|---|
| Inbound, Open the calculator page | The public calculator, without a login | It shows no CRM data |
| 200 employees, Compare costs | Three options side by side with yearly costs | Calculated only from the numbers on the page |
| Talk about the business case, invented details, Save the request | A confirmation | |
| Back to Inbound | One request with one open task | Saved once, also after a double click |
| Mark as done | "Done" | |
| Contact and origin, Delete this request, twice | The request and its task are gone | |

## 7. Language

Choose Deutsch at the top right on any page. Expect the same page in German, at the same address, with the same data. Company names and each ad keep their own language. The German messages stay the same, and the English version for reading is gone. Choosing a language never saves, starts or approves anything.

## 8. Stop

`Ctrl+C` in the terminal. Expect "Stopping." Both addresses no longer answer. The next start shows the same data.

## The same test without clicking

Stop the app first, because the test needs ports 8000 and 8001. It uses a data folder of its own and changes nothing in yours.

```sh
cd backend
uv run --with playwright==1.66.1 pytest -m e2e tests/e2e/test_operator_walkthrough.py   # sections 1 to 6
uv run --with playwright==1.66.1 pytest -m e2e tests/e2e/test_every_page.py             # every page and button, both languages
```

`test_every_page.py` starts on the overview and follows every link. It fails for a dead link, a page in another design, a word in the wrong language, a technical name and a button that is not in its list. The calls in these tests use a stand-in for the voice. Real speech is tested by `tests/live`. A real microphone can only be tested by you, in section 4.
