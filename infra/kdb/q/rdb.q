/ Real-time database: today's data in memory; at midnight UTC, saves the finished day to
/ the date-partitioned HDB and tells the HDB process to reload.
/   q rdb.q -p 5010     env: QLAB_HDB (default /data/hdb), QLAB_HDB_PORT (default 5012)

\l schema.q

.qlab.hdbDir:hsym `$$[count h:getenv`QLAB_HDB; h; "/data/hdb"];
.qlab.hdbPort:"J"$$[count p:getenv`QLAB_HDB_PORT; p; "5012"];
.qlab.today:.z.d;                 / UTC date
.qlab.rows:.qlab.tables!count each value each .qlab.tables;

/ Called by the kdb handler: t is a table name, d a dict of columns in schema order.
/ Time columns arrive as longs (ns since 2000, nulls as 0N) and are cast to timestamps.
.qlab.upd:{[t;d]
  d:@[d;.qlab.timeCols inter key d;"p"$];
  $[t in .qlab.keyed; t upsert `sym`venue`time xkey flip d; t insert flip d];
  .qlab.rows[t]+:count first d;
  count first d}

/ Save one table's rows for date d to the HDB, keep the rest in memory.
.qlab.saveTable:{[d;t]
  rows:0!value t;                      / "all" is a q keyword, hence "rows"
  keep:select from rows where not d=`date$time;
  t set distinct select from rows where d=`date$time;  / distinct drops redelivered rows
  n:count value t;
  if[n; .Q.dpft[.qlab.hdbDir;d;`sym;t]];
  t set $[t in .qlab.keyed; `sym`venue`time xkey keep; keep];
  n}

.qlab.eod:{[d]
  saved:.qlab.tables!.qlab.saveTable[d] each .qlab.tables;
  -1 "eod ",string[d],": saved ",.Q.s1 saved;
  @[{h:hopen x; h(system;"l ."); hclose h}; .qlab.hdbPort; {-1 "hdb reload failed: ",x}];
  .qlab.today:.z.d;
  saved}

/ For the Data and ops page: rows held, memory used, and the 16 GB community cap.
.qlab.stats:{`today`rows`memUsed`memHeap`memCap!(.qlab.today; count each value each .qlab.tables;
  .Q.w[]`used; .Q.w[]`heap; 16*1024*1024*1024)}

.z.ts:{if[.z.d>.qlab.today; .qlab.eod .qlab.today]};
\t 1000
-1 "rdb ready, today ",string .qlab.today;
