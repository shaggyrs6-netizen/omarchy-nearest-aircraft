const fs = require('fs'), vm = require('vm'), assert = require('assert');
const code = fs.readFileSync(__dirname+'/../UiSafe.js','utf8').replace(/^\.pragma library\s*/, '');
const ui = {}; vm.createContext(ui); vm.runInContext(code,ui);
for (const input of ['<img src="https://invalid/x">','&lt;img src=x&gt;','<svg/onload=bad>','A\nB']) {
  assert(!/[<>&\x00-\x1f]/.test(ui.plain(input)));
}
assert.equal(ui.validLink('javascript:alert(1)','fr24'),false);
assert.equal(ui.validLink('file:///etc/passwd','adsbx'),false);
assert.equal(ui.validLink('https://www.flightradar24.com.evil.invalid/data/aircraft/a','fr24'),false);
assert(ui.validLink('https://www.flightradar24.com/data/aircraft/n123ab','fr24'));
assert(ui.validLink('https://globe.adsbexchange.com/?icao=abc123','adsbx'));
assert(!ui.validLink('https://globe.adsbexchange.com/?icao=abc123&other=bad','adsbx'));
const sample={state:'ok',generatedAt:100,nearest:{positionTime:100}};
assert(ui.current(sample,110));assert(!ui.current(sample,121));
assert(!ui.current({...sample,state:'paused'},101));
assert.equal(ui.countdown(161,100), '01:01');
assert.equal(ui.countdown(160.2,100), '01:01');
assert.equal(ui.countdown(3701,100), '1:00:01');
assert.equal(ui.countdown(100,100), '');
assert.equal(ui.countdown(NaN,100), '');
assert.equal(ui.countdown('800',100), '');
for(const file of ['PlainText.qml','BarWidget.qml','AircraftCard.qml']) {
  const s=fs.readFileSync(__dirname+'/../'+file,'utf8');
  if(file==='PlainText.qml')assert(s.includes('textFormat: Text.PlainText'));
  else assert(!/(^|\n)\s*Text\s*\{/.test(s),'Use the PlainText component for network and file data');
}
console.log('UI safety: markup, URL allowlists, stale data and plain-text sinks passed');

for (const value of [1,2,70,100]) assert.equal(ui.rangeMiles(value),value);
for (const value of [0,101,1.5,null,true,'1',NaN,Infinity]) assert.equal(ui.rangeMiles(value),70);

assert.equal(ui.parseWatchTails(' n456zz, g-abcd  N456ZZ '), 'N456ZZ,G-ABCD');
assert.equal(ui.parseWatchTails('N456ZZ/'), null);
assert.equal(ui.tracker(undefined), 'adsbx');
for (const provider of ['radarbox', 'flightaware']) {
  assert(ui.validLink(ui.trackerUrl({tail:'N456ZZ'}, provider), provider));
  assert(ui.validLink(ui.trackerUrl({}, provider), provider));
  assert(!ui.validLink(ui.trackerUrl({tail:'N456ZZ/other'}, provider), provider));
}

assert.equal(ui.atcHint('approachEast'), 'approachEast');
assert.equal(ui.atcHint('https://example.com'), '');
for (const hint of ['memphis', 'memphisSmyrna', 'memphisClarksville']) {
  assert.equal(ui.atcHint(hint), hint);
  assert.equal(ui.liveAtcUrl(hint), 'https://www.liveatc.net/search/?icao=zme');
}
for (const [hint, mount] of Object.entries({
  approachEast: 'kbna_app_east', approachWest: 'kbna_app_west',
  nashvilleFinal: 'kbna_app_final', tower: 'kbna_twr'
})) {
  assert.equal(ui.liveAtcUrl(hint, 'KBNA'), 'https://www.liveatc.net/hlisten.php?mount=' + mount + '&icao=kbna');
  assert.equal(ui.liveAtcDirectoryUrl(hint, 'KBNA'), 'https://www.liveatc.net/search/?icao=kbna');
  assert.equal(ui.nashvillePlayer(hint, 'KATL'), '');
}
assert.equal(ui.nashvillePlayer('constructor', 'KBNA'), '');
assert.equal(ui.nashvillePlayer('approachEast', 'KBNA&extra=1'), '');
assert.equal(ui.liveAtcUrl('nashville', 'KBNA'), 'https://www.liveatc.net/search/?icao=kbna');
assert.equal(ui.liveAtcUrl('atlantaFinalNorth'), 'https://www.liveatc.net/search/?icao=katl');
assert.equal(ui.liveAtcUrl('regionalCenter', 'ZAN'), 'https://www.liveatc.net/search/?icao=zan');
assert.equal(ui.liveAtcUrl('regionalCenter', 'ZME&x=1'), '');
assert.equal(ui.liveAtcUrl('center', 'ZTL'), 'https://www.liveatc.net/search/?icao=ztl');
assert.equal(ui.liveAtcUrl('airportApproach', 'KMIA'), 'https://www.liveatc.net/search/?icao=kmia');
assert.equal(ui.liveAtcUrl('center', 'ZMA'), 'https://www.liveatc.net/search/?icao=zma');
assert.equal(ui.liveAtcUrl('airport', '7FL'), 'https://www.liveatc.net/search/?icao=7fl');
assert.equal(ui.liveAtcUrl('center', 'TJZS'), 'https://www.liveatc.net/search/?icao=tjzs');
assert.equal(ui.liveAtcUrl('center', 'KMIA'), '');
assert.equal(ui.liveAtcUrl('airport', 'KATL&x=1'), '');
assert.equal(ui.liveAtcUrl('airportApproach', ['KMIA']), '');
assert.equal(ui.liveAtcDirectoryChecked('kmia'), true);
assert.equal(ui.liveAtcDirectoryChecked('ksea'), false);
assert.equal(ui.liveAtcUrl(undefined), '');
assert.equal(ui.liveAtcUrl('https://example.com'), '');

for (const key of ['notifyLanding','notifyEmergency','notifyAirborne','notifyEntry','showTrend']) {
  assert(ui.option({},key));
  assert(!ui.option({[key]:false},key));
}
assert(!ui.option(null,'notifyRadio'));
assert(!ui.option(null,'expireFollow'));
assert(!ui.option({},'constructor'));
assert(!ui.frequency('120.500<svg>'));
assert(!ui.safeId('<img src=x>'));
const received=[], contacts={};
function report(rows,t) {
  ui.observeContacts(contacts,rows,t,{ready:true},(type,id,text)=>received.push([type,id,text]));
}
report([['abc123','N123AB','outside','',100]],100);
report([['abc123','N123AB','inside','',110],['abc123','N123AB','outside','',108]],110);
report([['abc123','N123AB','inside','',111]],111);
assert.equal(received.length,1);
assert.equal(received[0][0],'notifyEntry');
report([['abc123','<img>','inside','7700',120],['abcdef','N777','inside','7500',30]],120);
assert.equal(received.length,2);
assert.equal(received[1][2],'ABC123 · 7700');
report([['abc123','N123AB','inside','7700',121]],121);
assert.equal(received.length,2);
console.log('Flight settings, notification transitions, stale reports and markup safety passed');
