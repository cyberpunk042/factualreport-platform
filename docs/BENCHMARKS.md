# How fast is it?

**A report of one page is there in less than half a second. A page of the site takes 1 to 15 thousandths of a second.**

## Are we on the nanosecond scale?

No, and nothing here needs to be. A nanosecond is a billionth of a second, the time of a few processor steps. The Engine needs 1 to 4 *thousandths* of a second for each word, a million times more and above. It parses every sentence with a language model and then sends the text through 31 stages. For the person who waits, everything under about a tenth of a second feels immediate.

## Measured

On 26 December 2026, with `scripts/bench.py`, on a small rented machine. **This is not the ai-workstation.** Run it there to get its own numbers.

Intel(R) Xeon(R) Processor @ 2.10GHz, 4 cores, Linux, Python 3.11.18, Engine 0.14.0

| What | Usually (median) | 95 of 100 are within | Runs |
|---|---|---|---|
| The first report after a start: loads the language model | 2.3 s | – | 1 |
| Engine: one sentence, 11 words (3.0 ms a word) | 33 ms | 48 ms | 30 |
| Engine: the example, 171 words (2.1 ms a word) | 362 ms | 445 ms | 20 |
| Engine: the example, 10 times over, 1,710 words (1.7 ms a word) | 2.9 s | – | 3 |
| From sending the example to the report, through the queue | 430 ms | 458 ms | 10 |
| App: the first page | 1.6 ms | 2.0 ms | 200 |
| App: a report, with the account beside it | 13 ms | 15 ms | 100 |
| App: how the report was made | 14 ms | 16 ms | 100 |

12 examples sent at once:

| Workers | All are done after | Reports a minute |
|---|---|---|
| 1 | 5.1 s | 142 |
| 2 | 6.7 s | 107 |

"The example" is the invented case behind the page "See an example report". No network is in these numbers: a tunnel or a slow connection comes on top.

## What this tells us

- **With Engine 0.14.0, one worker is better than two.** Two make fewer reports a minute, because they are threads of one Python program, and only one of them can compute at a time. This is a limit of the daemon and not of the computer: with a process for each worker, the same four cores made several times as many in our tests. The daemon's installer writes `workers = 2`, so [the tutorial](TUTORIAL.md) changes it. The price: while a very long text is being made, the others wait for it.
- **The first report after a start is slow,** because it loads the language model. Make one yourself after each update. The check of the web app does that.
- **The rest is small.** The queue and the daemon add less than a tenth of a second to the Engine's own time.

## The AI step

It is off, and should stay off for now. The daemon can let a language model finish the wording. In the last recording on the ai-workstation, with 26 texts, this took 16.85 seconds a report on average, and **its result was used for none of the 26**: each time, the check that guards the facts kept the Engine's own wording ([the evaluation](https://github.com/cyberpunk042/Narrative-to-Neutral-Report-Transformer/blob/main/docs/eval/ai_review_eval.md)). So people would wait much longer for the same report.

## Measure it yourself

In a checkout of this repository, with the environment from [the README](../README.md#run-it). It takes about a minute and uses a daemon, a folder and a Redis database of its own:

```bash
REDIS_URL=redis://127.0.0.1:6379/8 python scripts/bench.py
```
