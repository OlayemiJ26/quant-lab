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
  if[`maturity in key d; d[`maturity]:"d"$d`maturity];
  $[t in .qlab.keyed; t upsert .qlab.keys[t] xkey flip d; t insert flip d];
  if[t=`trade; .qlab.lat:neg[.qlab.latN] sublist .qlab.lat,"j"$.z.p-d`time];
  if[t=`quote; `latestQuote upsert select by sym, venue from flip d];   / last row of each
  .qlab.rows[t]+:count first d;
  count first d}

/ Save one table's rows for date d to the HDB, keep the rest in memory. Market data is
/ filed by its time; daily series and bond prices by the day they were published.
.qlab.byPublished:`daily`bondPrice;
.qlab.partCol:`trade`quote`bar1s`bar1m`daily`bondPrice!`sym`sym`sym`sym`series`cusip;
.qlab.dayOf:{[t;x]$[t in .qlab.byPublished; `date$x`published; `date$x`time]};
.qlab.saveTable:{[d;t]
  rows:0!value t;                      / "all" is a q keyword, hence "rows"
  keep:rows where not d=.qlab.dayOf[t;rows];
  day:rows where d=.qlab.dayOf[t;rows];
  / Redelivered trades would inflate volumes, so trades are de-duplicated. Quotes are not:
  / distinct on a full day of quotes needs several copies in memory, and a repeated quote
  / changes nothing a reader uses. Keyed tables are unique already.
  t set $[t=`trade; distinct day; day];
  n:count value t;
  if[n; .Q.dpft[.qlab.hdbDir;d;.qlab.partCol t;t]];
  t set $[t in .qlab.keyed; .qlab.keys[t] xkey keep; keep];
  n}

.qlab.eod:{[d]
  saved:.qlab.tables!.qlab.saveTable[d] each .qlab.tables;
  -1 "eod ",string[d],": saved ",.Q.s1 saved;
  .Q.gc[];                              / give the freed day back to the system
  @[{h:hopen x; h(`.qlab.reload;::); hclose h}; .qlab.hdbPort; {-1 "hdb reload failed: ",x}];
  .qlab.today:d+1;                      / one day at a time, so a day missed is caught up
  saved}

/ A failed end of day (out of memory, disk) is logged and retried every 10 minutes; the
/ day stays in memory meanwhile. Seen on the first server run, when it failed silently.
.qlab.eodRetryAt:0Np;
.qlab.tryEod:{
  if[.z.d<=.qlab.today; :()];
  if[not null[.qlab.eodRetryAt] or .z.p>=.qlab.eodRetryAt; :()];
  @[{.qlab.eod x; .qlab.eodRetryAt:0Np}; .qlab.today;
    {-1 "eod ",string[.qlab.today]," FAILED: ",x,"; retrying in 10 minutes";
     .qlab.eodRetryAt:.z.p+0D00:10}]}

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

.z.ts:{.qlab.tryEod[]};
\t 1000
-1 "rdb ready, today ",string .qlab.today;
