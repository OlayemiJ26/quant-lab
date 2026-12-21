/ Historical database: serves the date-partitioned tables written by the RDB.
/   q hdb.q -p 5012     env: QLAB_HDB (default /data/hdb)

.qlab.hdbDir:$[count h:getenv`QLAB_HDB; h; "/data/hdb"];
if[not count key hsym `$.qlab.hdbDir; system "mkdir -p ",.qlab.hdbDir];
system "cd ",.qlab.hdbDir;
@[system; "l ."; {-1 "hdb: nothing to load yet (",x,")"}];
-1 "hdb ready at ",.qlab.hdbDir;
