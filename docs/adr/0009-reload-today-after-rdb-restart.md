# 0009: Reload today from Kafka after an RDB restart

Date: 2026-12-22. Status: accepted.

## Context
The RDB keeps today's rows in memory until end of day writes them to the HDB. On the first
server run, a deploy restarted the RDB: today's trades, bars and the daily rates vanished
from the dashboard. Kafka still held them, but the kdb handler had already committed those
offsets, and the loaders do not resend values they have already published.

## Decision
- The RDB records when it started (`.qlab.started`) and reports it in `.qlab.stats`.
- On start, the handler waits for the RDB. If every RDB table is empty, it reads every topic
  again from midnight UTC (consumer rewind by time, as the bar builder does in ADR 0006).
  Earlier days are already in the HDB, so nothing before midnight is read.
- While running, if the RDB's start time changes, the handler exits on purpose. Docker
  restarts it, it finds the RDB empty, and it reloads the day. Rows not yet sent were never
  acknowledged, so Kafka still has them.

This is the job a kdb tickerplant log does in a classic setup; here Kafka is that log.

## Consequences
- A reload replays today's quotes and trades, which takes seconds to a few minutes late in
  a busy day; the dashboard fills in as it runs.
- A legitimately empty RDB (just after midnight) triggers a reload of a few seconds of data.
  Harmless: nothing has been inserted yet, so nothing is duplicated.
- Kafka retention must cover a full day for every topic. It does (days, not hours).
- Bars that started before midnight but were published just after it may land in the RDB
  again. End of day files rows by their own time, so they go to the right day.
