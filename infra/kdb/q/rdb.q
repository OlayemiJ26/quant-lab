/ Real-time database: today's data in memory; at midnight UTC, saves the finished day to
/ the date-partitioned HDB and tells the HDB process to reload.
/   q rdb.q -p 5010     env: QLAB_HDB (default /data/hdb), QLAB_HDB_PORT (default 5012)

\l schema.q

.qlab.hdbDir:hsym `$$[count h:getenv`QLAB_HDB; h; "/data/hdb"];
.qlab.hdbPort:"J"$$[count p:getenv`QLAB_HDB_PORT; p; "5012"];
.qlab.today:.z.d;                 / UTC date
.qlab.started:.z.p;               / lets the feed handler notice a restart (ADR 0009)
.qlab.rows:.qlab.tables!count each value each .qlab.tables;

/ Latest quote per symbol and venue, for the dashboard's live price. Kept in memory only:
/ not in .qlab.tables, so end of day never saves it. Reading it costs one row per symbol,
/ where searching the quote table would scan millions of rows on every poll.
latestQuote:`sym`venue xkey 0#quote;

/ Called by the kdb handler: t is a table name, d a dict of columns in schema order.
/ Time columns arrive as longs (ns since 2000, nulls as 0N) and are cast to timestamps.
.qlab.upd:{[t;d]
  d:@[d;.qlab.timeCols inter key d;"p"$];
  if[`obsDate in key d; d[`obsDate]:"d"$d`obsDate];    / days since 2000-01-01
  $[t in .qlab.keyed; t upsert .qlab.keys[t] xkey flip d; t insert flip d];
  if[t=`trade; .qlab.lat:neg[.qlab.latN] sublist .qlab.lat,"j"$.z.p-d`time];
  if[t=`quote; `latestQuote upsert select by sym, venue from flip d];   / last row of each
  .qlab.rows[t]+:count first d;
  count first d}

/ Save one table's rows for date d to the HDB, keep the rest in memory. Market data is
/ filed by its time; daily series by the day they were published.
.qlab.dayOf:{[t;x]$[t=`daily; `date$x`published; `date$x`time]};
.qlab.saveTable:{[d;t]
  rows:0!value t;                      / "all" is a q keyword, hence "rows"
  keep:rows where not d=.qlab.dayOf[t;rows];
  t set distinct rows where d=.qlab.dayOf[t;rows];     / distinct drops redelivered rows
  n:count value t;
  if[n; .Q.dpft[.qlab.hdbDir;d;$[t=`daily;`series;`sym];t]];
  t set $[t in .qlab.keyed; .qlab.keys[t] xkey keep; keep];
  n}

.qlab.eod:{[d]
  saved:.qlab.tables!.qlab.saveTable[d] each .qlab.tables;
  -1 "eod ",string[d],": saved ",.Q.s1 saved;
  @[{h:hopen x; h(`.qlab.reload;::); hclose h}; .qlab.hdbPort; {-1 "hdb reload failed: ",x}];
  .qlab.today:.z.d;
  saved}

/ Exchange time to arrival in kdb for the last 10,000 trades, in ns, for the p95 target.
/ Arrival is when .qlab.upd runs, so it includes Kafka and the handler's batching.
.qlab.latN:10000;
.qlab.lat:`long$();
.qlab.latency:{n:count l:asc .qlab.lat; q:{[l;n;p] $[n; l (n-1)&floor p*n; 0N]}[l;n];
  `count`p50`p95`p99`max!(n; q 0.5; q 0.95; q 0.99; $[n; last l; 0N])}

/ For the Data and ops page: rows held, memory used, and the 16 GB community cap.
.qlab.stats:{`today`rows`memUsed`memHeap`memCap`started!(.qlab.today;
  .qlab.tables!count each value each .qlab.tables; .Q.w[]`used; .Q.w[]`heap; 16*1024*1024*1024;
  "j"$.qlab.started)}

.z.ts:{if[.z.d>.qlab.today; .qlab.eod .qlab.today]};
\t 1000
-1 "rdb ready, today ",string .qlab.today;
