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

.qlab.tables:`trade`quote`bar1s`bar1m;
.qlab.keyed:`bar1s`bar1m;
.qlab.timeCols:`time`ingestTime`exchTime;   / sent as raw longs, cast here
