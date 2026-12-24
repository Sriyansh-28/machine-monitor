# What counts as "caught", and what gets built

Written on 24 December 2026, before training anything and before opening the data around any of
the four failures. At this point only readings from before 16 April 2020 had been looked at. The
commit history shows the order.

This is not a blind test in the strict sense. The dataset is public, papers have been written
about it, and the dataset page gives the failure dates. What this page does is fix the rules
before the score is known, so they can't be bent to fit it.

## Which data is used for what

| Period (time on the reading) | Used for |
|---|---|
| 1 February to 29 February 2020 | Learning what normal looks like |
| 1 March to 15 April 2020 | Setting the alert threshold |
| 16 April 2020 to the end | The final score, and nothing else |

16 April 00:00 is 48 hours before the first reported failure, which is where its window opens.

## Definitions

- **Failure window:** from 48 hours before the reported start to the reported end.
- **Caught:** an alert *opened* inside the failure window. An alert that opened earlier and was
  still open does not count.
- **Lead time:** how long before the reported start the first of those alerts opened. It is
  negative if the alert opened after the start.
- **False alarm:** an alert that opened outside all four windows. It counts even if the machine
  was clearly doing something odd, because nobody reported a failure.
- **False alarms per week:** false alarms divided by the weeks of data outside the windows that
  could be judged. Time without data doesn't count as quiet time.

There are four failures, so results are counts, one line per failure, and never a percentage.

## When an alert opens and closes

Both the rule and the model give each minute one score, and share this logic:

- A minute is judged on the **last 4 hours** up to its end, and only if at least half of the
  readings expected in that time are there. Otherwise the answer is "not enough data", which is
  neither good nor bad.
- An alert **opens** after 10 minutes in a row above the opening threshold. A minute without
  readings, or without enough data, breaks the row. The alert's time is the end of the tenth
  minute, the first moment at which anyone could have known.
- It **closes** at the first minute below the closing threshold, which is halfway between the
  normal level (the median of the threshold period) and the opening threshold.
- An open alert stays open while there is no data. No data is not the same as healthy.

**The opening threshold** is the lowest one that gives at most one alert per judged week from
1 March to 15 April, and still does at every higher threshold. It is found the same way for the
rule and for the model.

## The rule to beat

**Score:** the share of the last 4 hours that the compressor spent under load (`DV_eletric` = 1).

A leak has to be replaced with fresh air, and the compressor only makes air under load. That is
why the score is time under load rather than time with the motor running: the motor also idles
without making air.

## The model

**Score:** how far the last 4 hours are from February, taking into account how the signals
normally move together. This is the Mahalanobis distance, with a covariance estimated by
scikit-learn's `LedoitWolf`. In short, it is a z-score for several signals at once.

**Inputs,** each averaged over the same 4 hours: time under load, time with the motor running
(current of at least 2 A, halfway between "off" and "idling" on the dataset page), `TP2`, `TP3`,
`H1`, `DV_pressure`, `Oil_temperature` and `Motor_current`.

**Left out, judging by healthy data only:**

- `COMP` and `MPG` mirror `DV_eletric`, `Towers` follows it closely, and `Reservoirs` is the same
  pressure as `TP3`.
- `LPS`, `Pressure_switch`, `Oil_level` and `Caudal_impulses` barely change in February, so
  February can't say what is normal for them.

**Considered and rejected on healthy data:** an isolation forest. Its score levels off, so an
ordinary March minute scored almost as high as a day and a half under constant load.

## Which one ships

The model ships only if it is at least as good as the rule on both failures caught and false
alarms per week, and better on one of them. If they tie, or if each wins on one, the rule ships,
because it is simpler and easier to explain.

## Known before scoring

- **The threshold period is not clean.** It has several stretches of many hours of constant load
  that no failure report mentions. They count as alerts there, so they use up most of the budget.
- **The data and the failure reports may use different clocks.** Lead times could be off by an
  hour.
