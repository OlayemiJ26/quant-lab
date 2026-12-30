/ Quant Lab table schemas. Times are UTC timestamps (ns).
/ trade.time = exchange time; quote.time = our receive time (Binance quotes carry no
/ exchange time); bar.time = bar start. Bars are keyed so a repeated bar replaces itself.

trade:([] time:`timestamp$(); sym:`symbol$(); venue:`symbol$(); tradeId:`long$();
  price:`float$(); qty:`float$(); side:`symbol$(); ingestTime:`timestamp$());

quote:([] time:`timestamp$(); sym:`symbol$(); venue:`symbol$(); updateId:`long$();
  bid:`float$(); bidSize:`float$(); ask:`float$(); askSize:`float$(); exchTime:`timestamp$());

bar1s:([sym:`symbol$(); venue:`symbol$(); time:`timestamp$()] open:`float$(); high:`float$();
  low:`float$(); close:`float$(); volume:`float$(); quoteVolume:`float$(); trades:`long$());

bar1m:`sym`venue`time xkey 0#0!bar1s;

/ Daily series: keyed by publication time too, so revisions keep the earlier print and a
/ query can ask what was known at any moment. obsDate is the day the value is for; "value"
/ and "date" are avoided as names (a q keyword, and the HDB's partition column).
daily:([series:`symbol$(); obsDate:`date$(); published:`timestamp$()] val:`float$();
  source:`symbol$());

/ Treasury prices per day (FedInvest), keyed like daily so a revision keeps the earlier print.
/ Prices per 100 face, clean; buy is null when the source gives none.
bondPrice:([cusip:`symbol$(); obsDate:`date$(); published:`timestamp$()] secType:`symbol$();
  coupon:`float$(); maturity:`date$(); buy:`float$(); sell:`float$(); eod:`float$();
  source:`symbol$());

.qlab.tables:`trade`quote`bar1s`bar1m`daily`bondPrice;
.qlab.keyed:`bar1s`bar1m`daily`bondPrice;
.qlab.keys:`bar1s`bar1m`daily`bondPrice!(`sym`venue`time;`sym`venue`time;`series`obsDate`published;
  `cusip`obsDate`published);
.qlab.timeCols:`time`ingestTime`exchTime`published;   / sent as raw longs, cast here
