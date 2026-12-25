# Results

Written by `uv run python -m training.score`. Don't edit it by hand: change the script. The
[definitions](definitions.md) were fixed before this was run.

**Rule ships** (`rule-83bb5f92`).

## The four failures

When the first alert opened, compared with the reported start:

| Failure | Reported start | Reported end | Rule | Model |
|---|---|---|---|---|
| 1 | 2020-04-18 00:00 | 2020-04-18 23:59 | 1 h 50 min after | 1 h 04 min after |
| 2 | 2020-05-29 23:30 | 2020-05-30 06:00 | 1 h 06 min after | 0 h 27 min after |
| 3 | 2020-06-05 10:00 | 2020-06-07 14:30 | 1 h 07 min after | 47 h 04 min before, but it closed again before the start |
| 4 | 2020-07-15 14:30 | 2020-07-15 19:00 | 7 h 31 min before | 36 h 01 min before, but it closed again before the start |

An early alert that closed again counts as caught under the definitions, but it may be luck: it
could have been about something else.

| | Rule | Model |
|---|---|---|
| Failures caught | 4 of 4 | 4 of 4 |
| False alarms | 8 | 12 |
| Weeks judged | 13.82 | 13.82 |
| False alarms per week | 0.58 | 0.87 |

## Every false alarm

A false alarm is any alert outside the four failure windows, including the ones where the machine
was clearly doing something unusual.

**Rule**

| Opened | Hours open | Time under load, last 4 h | Top signals |
|---|---|---|---|
| 2020-04-20 06:50 | 21.6 | 40% | under_load, motor_on, TP3 |
| 2020-05-13 15:14 | 15.3 | 41% | under_load, DV_pressure, H1 |
| 2020-05-19 23:32 | 32.4 | 41% | under_load, DV_pressure, H1 |
| 2020-06-02 21:52 | 1.6 | 46% | under_load, H1, TP3 |
| 2020-06-22 16:52 | 63.5 | 40% | under_load, H1, TP2 |
| 2020-07-08 18:36 | 6.8 | 39% | under_load, H1, TP2 |
| 2020-07-17 06:48 | 2.4 | 50% | under_load, H1, TP3 |
| 2020-07-22 08:34 | 7.7 | 40% | under_load, motor_on, Motor_current |

**Model**

| Opened | Hours open | Time under load, last 4 h | Top signals |
|---|---|---|---|
| 2020-04-20 05:22 | 23.8 | 17% | under_load, motor_on, H1 |
| 2020-04-25 01:04 | 50.5 | 20% | H1, under_load, Motor_current |
| 2020-04-29 04:04 | 3.7 | 37% | H1, DV_pressure, TP3 |
| 2020-05-13 14:22 | 16.2 | 21% | DV_pressure, H1, under_load |
| 2020-05-19 02:20 | 5.6 | 29% | under_load, H1, Motor_current |
| 2020-05-19 23:04 | 32.9 | 31% | DV_pressure, under_load, H1 |
| 2020-06-01 15:45 | 3.5 | 34% | H1, DV_pressure, Motor_current |
| 2020-06-02 21:52 | 1.9 | 46% | under_load, H1, motor_on |
| 2020-06-22 16:47 | 63.6 | 39% | H1, Motor_current, TP2 |
| 2020-07-08 18:12 | 4.6 | 34% | under_load, TP3, motor_on |
| 2020-07-17 06:48 | 2.5 | 50% | under_load, TP3, TP2 |
| 2020-07-22 07:16 | 9.6 | 19% | under_load, motor_on, DV_pressure |
