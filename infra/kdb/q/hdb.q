/ Historical database: serves the date-partitioned tables written by the RDB.
/   q hdb.q -p 5012     env: QLAB_HDB (default /data/hdb)

.qlab.hdbDir:$[count h:getenv`QLAB_HDB; h; "/data/hdb"];
if[not count key hsym `$.qlab.hdbDir; system "mkdir -p ",.qlab.hdbDir];
system "cd ",.qlab.hdbDir;
/ End of day writes only tables that had rows, so some days lack a table; q cannot query a
/ table missing from any day. .Q.chk adds empty copies, then the database is (re)loaded.
.qlab.reload:{@[.Q.chk; `:.; {-1 "hdb: chk skipped (",x,")"}];
  @[system; "l ."; {-1 "hdb: nothing to load yet (",x,")"}]}
.qlab.reload[];
-1 "hdb ready at ",.qlab.hdbDir;
