# What is really in MetroPT-3

Written by `uv run python -m training.check_data`. Don't edit it by hand: change the script.

The file has 1,516,948 readings from 2020-02-01 00:00 to 2020-09-01 03:59. They are in time order, with
0 repeated times and 0 out of order.

![Time under load per day](img/timeline.png)

## What matters for this project

1. **A failure looks like constant load, and there may be little warning.** In all four, the
   compressor ends up running under load without a break, starting close to the reported time.
   Only failure 4 clearly built up: the compressor was under load
   39% of the day before, against
   6% in February.
2. **The quiet months are not all quiet.** 6 more stretches of 4
   hours or more look the same, and nobody reported a failure. 4 of them fall
   between 1 March and 15 April, the period that sets the alert threshold.
3. **The on/off signals can't always be trusted.** For 28.4
   hours all eight read 0 at once, although `COMP` and `DV_eletric` should be opposites. Some of
   that is on the day before failure 1. For another
   31.4 hours the load signal says "loaded" while the
   compressor makes no pressure.
4. **February doesn't show everything that is normal.** `Oil_level` and `Caudal_impulses` never change in February, and
   do later.
5. **The sensors and the failure reports seem to share a clock,** because the constant load starts
   so close to the reported times.

## Where the file disagrees with the dataset page

| The page says | The file says |
| --- | --- |
| Logged at 1 Hz, and further down, collected at 0.1 Hz | 0.1 Hz. The usual step is 10 seconds, and 99.98% of steps are 9 to 13 seconds |
| No missing values | No empty cells, but only 82.4% of the time is covered. There are 331 gaps of over a minute, 160 of them over an hour. The longest is 48.0 hours, from 2020-04-25 01:10 |
| February to August 2020 | It runs to 2020-09-01 03:59 |
| The second failure is numbered 1, with maintenance on 30 April | The constant load is on 29 and 30 May, as in the start and end columns, so the note should say 30 May |
| `Oil_level` is active when the oil is low | It is active 90.4% of the time, so active probably means the level is fine |
| `DV_pressure` at zero means the compressor is under load | It is also near zero in 99.8% of readings that are not under load, so zero tells you nothing |
| The motor draws about 7 A under load | The median is 5.9 A under load and 3.8 A when idling |
| The data was normalised | Values are in bar, °C and A |

`COMP` is the mirror image of `DV_eletric` in 98.9% of readings, as
the page says it should be. `LPS` should mean less than 7 bar, and `TP3` is under 7 bar in
84.1% of the readings where it is on.

## The four failures

| Failure | Reported start | Reported end | Constant load began | Data during it |
| --- | --- | --- | --- | --- |
| 1 | 2020-04-18 00:00 | 2020-04-18 23:59 | 2020-04-18 00:23 (24 minutes after) | 100% |
| 2 | 2020-05-29 23:30 | 2020-05-30 06:00 | 2020-05-29 23:14 (15 minutes before) | 100% |
| 3 | 2020-06-05 10:00 | 2020-06-07 14:30 | 2020-06-05 09:48 (12 minutes before) | 92% |
| 4 | 2020-07-15 14:30 | 2020-07-15 19:00 | 2020-07-15 14:25 (5 minutes before) | 100% |

![Signals around each failure](img/failures.png)

Averages for February, for the 24 hours before each reported start, and during each failure:

| Signal | Feb | 1: before | 1: during | 2: before | 2: during | 3: before | 3: during | 4: before | 4: during |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `TP2` | 0.54 | 0.19 | 8.52 | 1.24 | 8.18 | 0.99 | 7.89 | 3.62 | 8.27 |
| `TP3` | 8.96 | 8.47 | 8.81 | 9.02 | 8.4 | 9.02 | 8.02 | 9.11 | 8.21 |
| `H1` | 8.4 | 8.25 | 0.08 | 7.75 | 0.07 | 7.97 | -0.01 | 5.49 | 0.24 |
| `DV_pressure` | -0.02 | -0.02 | 1.88 | 0.01 | 1.92 | 0.0 | 2.02 | -0.0 | -0.01 |
| `Reservoirs` | 8.96 | 8.47 | 8.81 | 9.02 | 8.4 | 9.02 | 8.02 | 9.11 | 8.2 |
| `Oil_temperature` | 56.31 | 50.45 | 74.13 | 66.25 | 75.87 | 63.83 | 75.52 | 72.79 | 83.91 |
| `Motor_current` | 1.25 | 0.45 | 5.6 | 2.13 | 5.57 | 1.78 | 5.49 | 4.37 | 5.51 |
| `COMP` | 0.94 | 0.83 | 0.01 | 0.86 | 0.01 | 0.89 | 0.0 | 0.61 | 0.03 |
| `DV_eletric` | 0.06 | 0.02 | 0.99 | 0.14 | 0.99 | 0.11 | 1.0 | 0.39 | 0.97 |
| `Towers` | 0.97 | 0.85 | 0.5 | 0.93 | 0.5 | 0.94 | 0.5 | 0.8 | 0.51 |
| `MPG` | 0.94 | 0.83 | 0.01 | 0.86 | 0.01 | 0.89 | 0.0 | 0.61 | 0.03 |
| `LPS` | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.01 | 0.0 | 0.33 |
| `Pressure_switch` | 1.0 | 0.86 | 0.99 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 |
| `Oil_level` | 1.0 | 0.86 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 |
| `Caudal_impulses` | 1.0 | 0.86 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 |

## Every stretch of 4 hours or more under constant load

| From | To | Hours | Reported? |
| --- | --- | --- | --- |
| 2020-03-12 00:16 | 2020-03-12 11:49 | 11.6 | No |
| 2020-03-27 07:12 | 2020-03-27 11:38 | 4.4 | No |
| 2020-03-28 23:05 | 2020-03-29 19:49 | 20.7 | No |
| 2020-04-12 11:50 | 2020-04-12 23:36 | 11.8 | No |
| 2020-04-18 00:23 | 2020-04-19 01:55 | 25.5 | Failure 1 |
| 2020-05-13 13:44 | 2020-05-14 00:56 | 11.2 | No |
| 2020-05-19 22:22 | 2020-05-20 19:48 | 21.4 | No |
| 2020-05-29 23:14 | 2020-05-30 05:56 | 6.7 | Failure 2 |
| 2020-06-05 09:48 | 2020-06-06 15:55 | 30.1 | Failure 3 |
| 2020-06-06 19:42 | 2020-06-07 02:13 | 6.5 | Failure 3 |
| 2020-06-07 03:05 | 2020-06-07 14:19 | 11.2 | Failure 3 |

## Source

Davari, N., Veloso, B., Ribeiro, R. and Gama, J. (2021). MetroPT-3 Dataset. UCI Machine Learning
Repository. https://doi.org/10.24432/C5VW3R. Licence: CC BY 4.0.
