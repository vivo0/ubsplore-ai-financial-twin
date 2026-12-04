# UBSPLORE — AI Financial Twin: Specification

> Based on the original AI Financial Twin concept and innovation framework conceived and developed by Stefania Stan.

| | |
|---|---|
| Version | 1.0, 2026-12-04 |
| Status | Describes the submitted prototype |
| Data | Synthetic data used for UBS challenge |
| Writing style | Simplified Technical English rules (ASD-STE100), applied to prose |

## 1. Purpose and scope

UBSPLORE lets a person explore the financial results of a life decision before the person makes it.
The system calculates conditional results under explicit assumptions.
The system does not forecast one future and does not give financial advice.

In scope:

- A financial state for each fictional profile, built from the synthetic records.
- A financial state built from figures that a person declares.
- Decisions written in plain language and translated into typed actions.
- A month-by-month simulation with a baseline and one or more alternatives.
- Many possible futures for each plan, with the same random events for all plans.
- Explanations that contain only numbers the engine calculated.

Out of scope:

- Real client data.
- Product recommendations.
- A statement that one decision is the correct one.

## 2. Glossary

| Term | Meaning |
|---|---|
| Profile | One fictional person in the synthetic data set, for example `P00001` (Alexia) |
| Twin state | The financial state of a profile at the start date: cash, investments, pension, debts, income, expenses, goals |
| Action | One typed change to the twin state over time. The six kinds are `flow`, `job`, `change`, `transfer`, `loan`, `asset` |
| Plan | A list of actions, with optional assumption overrides, goals and limits |
| Baseline | The plan with no actions: the person continues as observed |
| World | One path of the economy: prices, wages, short rate, equity return, exchange rates, unemployment |
| Central world | The world built directly from the default assumptions, with no random events |
| Trajectory | The result of one simulation: one ledger for each month, key figures and checks |
| Assumption | A model parameter with a value, a range, a unit and a source |
| Limit | A condition the person does not want to break, for example "never below 10,000 CHF" |
| Provenance | The label of a value: `observed`, `calculated` or `assumption` |

## 3. System overview

```
plain-language sentence                       interface actions
        |                                            |
        v                                            v
  ai/composer  -->  typed actions  -->  engine/language (check, clamp, describe)
                                                     |
  Data/*.csv --> twin/ (ingest, reconcile, state) --> engine/simulate --> Trajectory
                                                     |
                 engine/worlds, analysis, constraints, attribution
                                                     |
                          api/main (FastAPI) --> ai/explainer --> src/ui (React)
```

| Component | Folder | Responsibility |
|---|---|---|
| Twin | `twin/` | Reads the records, reconciles them and builds the twin state |
| Engine | `engine/` | Calculates all financial numbers. It is deterministic |
| AI layer | `ai/` | Translates language into actions, goals and limits. Explains engine facts |
| Contracts | `contracts/models.py` | Pydantic v2 models that all components share |
| API | `api/main.py` | REST service and static host for the interface |
| Interface | `src/ui/` | React 19 and TypeScript application built with Vite |
| Parameters | `params/` | Assumptions, indicative tax table, decision catalogue, example plans |

The basic rule of the design is the separation between language and calculation.
The language model writes actions and text. The Python code calculates every number.

## 4. Inputs

### 4.1 Synthetic data (not in this repository)

The organizers supply the `Data/` folder. The twin reads these files:

| File | Use |
|---|---|
| `synthetic-profiles.csv` | Identity, age, city, employment status of 1,200 profiles |
| `synthetic-transactions.zip` | About 552,000 transactions in 15 categories, 24 months |
| `synthetic-cash-balances.csv` | Monthly opening and closing balances, used for reconciliation |
| `synthetic-accounts.csv`, `synthetic-assets.csv` | Opening cash and investments |
| `synthetic-liabilities.csv` | Opening debts |
| `synthetic-goals.csv` | Goals with target amount and date |
| `life-events.csv` | Proposed decisions, shown as suggested forks. The twin never executes them |

### 4.2 Parameters (in this repository)

- `params/assumptions.csv` holds 68 assumptions. Each row has a value, a minimum, a maximum, a unit, a source type and a source.
- The source type is `official`, `public_data` or `team_assumption`.
- `params/tax_effective.csv` holds an indicative table of effective income tax rates for region `CH-VD`.
- `params/decisions/catalog.json` and `params/examples.json` hold six example plans written in the action language.
- `data_cache/worlds_b0.npz` holds 1,000 prebuilt macro worlds of 120 months each.

## 5. Functional requirements

### 5.1 Twin state

- **FR-1** The twin classifies each transaction category as recurring income, scheduled income, fixed expense, variable expense, scheduled expense, irregular expense or unexpected expense.
- **FR-2** The twin stops with an error if the data contain a category that is not classified.
- **FR-3** The base monthly rhythm is the mean of the last 12 observed months.
- **FR-4** Scheduled items keep their observed months of the year and their mean amount for each payment.
- **FR-5** Unexpected expenses stay outside the base rhythm. The twin derives their frequency and their amounts for each profile.
- **FR-6** Cash is the last observed balance. Investments and debts are the opening snapshot, labelled as an assumption.
- **FR-7** Each value in the twin state has a provenance label and a source.
- **FR-8** A person can declare starting figures instead of selecting a synthetic profile. The system rejects figures that contradict each other.
- **FR-9** The server does not store a declared profile. The profile travels with each request.

### 5.2 Reconciliation

The twin compares its monthly totals with `synthetic-cash-balances.csv`. Five checks run for each profile:

| Check | Rule |
|---|---|
| R1 | Sum of the transactions of the month = stated net transactions |
| R2 | Opening balance + net = closing balance |
| R3 | Opening balance of a month = closing balance of the month before |
| R4 | Opening balance of the first month = starting balance of account, profile and cash asset |
| R5 | The status "negative balance requires financing" agrees with a closing balance below zero |

The tolerance is 0.011 CHF.

### 5.3 Action language

- **FR-10** A plan is a list of actions. The person does not select from a fixed menu of scenarios.
- **FR-11** The six action kinds are:

| Kind | Meaning | Required field |
|---|---|---|
| `flow` | A new income or expense: monthly, yearly or one time | `amount` |
| `job` | A job with a gross yearly salary, a share of full time and real growth | `gross_annual` |
| `change` | Scale, set or stop an existing income or expense category | `target`, `op` |
| `transfer` | A movement between cash, investments and pension | `amount` |
| `loan` | A loan with a rate, a term and a repayment type | `amount` |
| `asset` | The purchase or sale of an asset, for example a home or a car | `amount` |

- **FR-12** Each action has a start month, an optional end month and a condition: `always`, `while_in_debt`, `while_debt_free` or `while_unemployed`.
- **FR-13** Each number in an action states its source: `user`, `registry` or `estimate`.
- **FR-14** A field can refer to an assumption with the form `@key`. The engine resolves the reference when it simulates.
- **FR-15** `engine/language.py` checks each action list before simulation. It removes actions that do not apply and gives a reason.
- **FR-16** The check moves a value that is outside its plausible range to the nearest bound and adds a warning.
- **FR-17** The check describes each accepted action in plain words. The person can read the description before the numbers.

### 5.4 Simulation engine

`simulate(state, plan, world)` returns a trajectory. It is a pure function: the same inputs give the same result.

Each month the engine does these steps in this sequence:

1. Income: gross salary, social deductions, pension contributions, net pay. Observed income is already net.
2. Taxes, expenses indexed to prices, interest and one-time movements.
3. Returns on investments and pension savings.
4. Liquidity cascade: sell investments, then draw credit to the cap, then mark the plan as not sustainable.
5. Credit repayment with the cash above the reserve.
6. Consistency checks.

- **FR-18** The engine does not set a negative balance to zero. It records the shortfall and the first month in which the plan is not sustainable.
- **FR-19** The credit rate is the short rate plus a spread. The rate does not exceed the legal maximum in the assumptions.
- **FR-20** Rent stays fixed during a year and changes one time each year by a share of inflation.
- **FR-21** At retirement age, a pension replaces work income at an assumed share of the last net income.
- **FR-22** For a home purchase with a mortgage, the engine reports the rules a Swiss bank applies. The engine still simulates the plan.
- **FR-23** Each trajectory reports nominal CHF and real CHF. Real CHF uses the price index of the world.

Each month must satisfy these identities, with a tolerance of 0.000001 CHF:

```
cash[t]      = cash[t-1]      + sum(flows) + transfers into cash
net_worth[t] = net_worth[t-1] + sum(flows) + sum(non_cash)
```

The engine also checks three more conditions: no forbidden negative balance, only finite values, and credit below the cap.
The trajectory reports the number of failed checks in `checks.n_failed`.

### 5.5 Worlds and uncertainty

- **FR-24** The central world comes directly from the default assumptions and has no random events.
- **FR-25** The file `worlds_b0.npz` supplies 1,000 macro worlds. A Bayesian vector autoregression on public Swiss data produced them.
- **FR-26** If the file is absent, the engine builds 300 deterministic stress worlds from a fixed seed.
- **FR-27** Personal random events are job search time, job loss, unexpected expenses and the entry salary draw.
- **FR-28** The engine draws the random events one time for each world and uses the same draws for all plans. Differences between plans then come from the decisions and not from chance.
- **FR-29** The result for many worlds gives shares of worlds and ranges. The interface labels them as stress-test frequencies under assumed distributions, not as forecast probabilities.

### 5.6 Analysis

- **FR-30** Sensitivity: the engine sets one assumption at a time to its minimum and its maximum. It ranks the assumptions by their effect.
- **FR-31** Break-even: the engine finds the master's salary premium at which the master's plan equals the work plan in closing net worth.
- **FR-32** Goal seeking: the engine finds the assumption value that reaches a target.
- **FR-33** Back-test: the engine builds a twin on the first year of data and compares its projection with the observed second year.
- **FR-34** Replay: the engine updates the twin month by month over the observed history and records the surprises.

### 5.7 Limits

A limit never changes the simulation. The engine only reports whether a trajectory stays inside it.

| Kind | Type | Measure |
|---|---|---|
| `min_liquidity` | Floor | Cash + investments − flexible credit |
| `max_dsr` | Ceiling | Mandatory debt service ÷ net income |
| `max_credit` | Ceiling | Flexible credit in use, plus shortfall |
| `no_new_credit` | Ceiling | Total new borrowing from the start of the simulation |

- **FR-35** Each result gives: met or not met, the first month of breach, the number of months in breach, the worst value and the margin.
- **FR-36** A margin of zero or more means the limit is met. A negative margin means a breach of that size.
- **FR-37** A month with debt service and no net income counts as a breach of `max_dsr`.

### 5.8 Difference attribution

- **FR-38** The engine explains the gap between a plan and the baseline as an exact accounting identity.
- **FR-39** The gap is the sum of the differences in each ledger line: income, taxes, contributions, expenses, interest, returns.
- **FR-40** The engine estimates nothing. The only residual is cent rounding, and the result reports it.

### 5.9 AI layer

The AI layer calls the language model through OpenRouter. The default model is `anthropic/claude-haiku-5.5`. The variable `AI_MODEL` changes it.

- **FR-41** The composer translates a sentence into actions with a strict JSON schema.
- **FR-42** The composer marks each number it estimates as `estimate`. The interface shows estimates so that the person can correct them.
- **FR-43** If the engine cannot represent a request, the answer says so. The model does not invent a result.
- **FR-44** The explainer receives a table of engine facts with codes `F1`, `F2` and so on.
- **FR-45** The explainer writes text with `{{F#}}` placeholders only. The code rejects any text that contains a digit outside a placeholder.
- **FR-46** If the model fails or the code rejects the text, a deterministic explanation written by the code replaces it.
- **FR-47** The model translates goals and limits from the words of the person into engine objects.
- **FR-48** For a declared profile, the model extracts only stated financial facts. Identity fields are not sent to the model.
- **FR-49** A statement typed in the chat applies only to the path on which the person typed it, from that month. The baseline and the other paths keep their numbers.

### 5.10 Interface

- **FR-50** The start screen lets the person select a language, select a synthetic profile or declare starting figures, and write goals.
- **FR-51** The main view is an isometric pixel-art map. Each plan is a road that leaves the baseline at the month of the decision.
- **FR-52** The colour of a road changes with the liquidity on that path.
- **FR-53** The person adds a decision in a text box or from example moves. The person can branch from any month of any path.
- **FR-54** A side panel shows the state, the comparison with the baseline, the limits, the assumptions and the world.
- **FR-55** A chart shows the current path against the baseline. The person can pin paths to compare them.
- **FR-56** A "why different" view shows the attribution of the gap between two paths.
- **FR-57** The interface distinguishes observed inputs, assumptions, calculated results, uncertainty and limitations.
- **FR-58** The interface is available in Italian, English, German and French, and has a layout for mobile screens.

## 6. API

Base URL in local use: `http://localhost:8000`. The interactive documentation is at `/docs`.

| Method and path | Purpose |
|---|---|
| `GET /health` | Service state and number of profiles |
| `GET /profiles` | List and search the synthetic profiles |
| `POST /profiles/custom` | Build a twin state from declared figures |
| `GET /twin/{profile_id}` | Twin state of a profile |
| `GET /assumptions` | All assumptions with source and range |
| `GET /decisions`, `GET /examples` | Example plans in the action language |
| `GET /world` | The economic path around the person |
| `POST /validate` | Check a list of actions against a profile |
| `POST /simulate` | Simulate one plan |
| `POST /plan` | Simulate a list of composed actions without the language model |
| `POST /compare` | Compare plans in the central world with differences to the baseline |
| `POST /futures` | Simulate plans across the same macro worlds |
| `POST /attribution` | Split the gap between a plan and the baseline by ledger line |
| `POST /sensitivity` | Rank the assumptions by effect |
| `POST /solve`, `POST /solve_breakeven`, `GET /breakeven/{profile_id}` | Goal seeking and break-even |
| `POST /goals`, `POST /limits` | Translate goals and limits from plain language |
| `POST /ai/ask` | Sentence to actions, comparison and grounded explanation |
| `GET /replay/{profile_id}` | Month-by-month replay of the observed history |
| `GET /export/{profile_id}` | Scenario report with 15 fields |
| `GET /validation` | Live summary of the calculation checks |

Each response that contains results also contains the data provenance, a disclaimer and the limitations.
The API rejects an unknown assumption key or an unknown decision with status 422.

## 7. Non-functional requirements

- **NFR-1 Determinism.** The same state, plan, world and seed give the same trajectory.
- **NFR-2 Grounding.** No number in an explanation comes from the language model.
- **NFR-3 Transparency.** Each assumption shows its value, range, unit and source. The person can change it inside the range.
- **NFR-4 Data.** The system uses only synthetic data and public reference values. It stores no declared profile on the server: the profile travels with each request.
- **NFR-5 Secrets.** The code reads the API key from the environment or from `.env`. The repository contains no key.
- **NFR-6 Operation without a key.** Without an API key, all endpoints that do not need language still work.
- **NFR-7 Language.** Text written by the model follows the selected language. Text written by the code exists in English and Italian. German and French show the English text there.

## 8. Technology

| Layer | Technology |
|---|---|
| Backend | Python 3.13, FastAPI, Pydantic v2, pandas, NumPy, pyarrow |
| Language model | OpenRouter chat completions with strict JSON schema output |
| Interface | React 19, TypeScript 5, Vite 6, HTML canvas |
| Tests | pytest |
| Deployment | One web process: `uvicorn api.main:app` (see `Procfile`) |

## 9. Verification

| Check | Evidence |
|---|---|
| Automated tests | 101 tests passed on 2026-12-04 (`pytest tests -q`, with `Data/` present and the interface built) |
| Reconciliation with the supplied balances | 1,200 profiles, 28,800 profile-months, maximum difference 0 |
| Engine identities | Checked in each month of each trajectory and reported in `checks` |
| Hand calculations | Unit tests for a flat year, first-month interest, gross-to-net pay, the pension rule and the legal rate cap |
| Direction tests | Higher tuition, rate or duration gives a worse result. Higher salary gives a better result |
| Back-test | Median error about 2,400 CHF at the end of the second year. A constant balance gives about 30,800 CHF |

`GET /validation` returns the reconciliation and back-test numbers live.
The scripts in `tests/eval/` measure the language model on real questions. They call the model and are not part of the automated tests.

## 10. Known limits

- The income tax table is indicative. The team verified only the point at 100,000 CHF against the official calculator. Other Swiss cantons use the `CH-VD` table with a warning.
- Salaries abroad, living costs abroad and event probabilities are placeholders with wide ranges.
- The master's salary premium (12%, standard deviation 7 points) is a team assumption. For this reason the tool reports a break-even premium and not a verdict.
- Spending does not grow with income. Careers grow at a constant real rate.
- The horizon is 10 years. This horizon penalises education, because its return accrues over a full career.
- The macro model is not more accurate than simple benchmarks at 1 to 2 years. Its value is the coherence between variables.
- Investments and debts in the data are one snapshot. Pension savings start at zero.
- The observed overdraft becomes an illustrative credit facility at an assumed rate. It is not a real bank offer.
- The code that estimated the macro worlds is not in this repository. Only its output file is.
- Some source comments and assumption notes are in Italian.

## 11. Attribution and data

Based on the original AI Financial Twin concept and innovation framework conceived and developed by Stefania Stan.

All profiles and records are synthetic data used for UBS challenge. They are not real client records and they are not representative Swiss statistics.
The challenge materials and the synthetic data set belong to their rights holders. This repository does not redistribute them.
