loadAPI(17);
host.setShouldFailOnDeprecatedUse(false);
host.defineController("Masterbus UI", "Masterbus UI Meter", "1.0.0", "e68abf98-cc22-45fb-9994-ef89677ab0cd", "Jan Ekbom");
host.defineMidiPorts(0, 1);

// Sends the master track level to Masterbus UI on MIDI channel 15:
//   CC 1 = left VU,   CC 2 = right VU   (addVuMeterObserver, peak = false)
//   CC 3 = left peak, CC 4 = right peak (addVuMeterObserver, peak = true)
// Values are 0-127. Peak in dBFS = 60 * log10(value / 127), checked against
// Bitwig's K-20 meter; Masterbus UI does the conversion.

var out;
var last = {};

function init() {
    out = host.getMidiOutPort(0);
    var master = host.createMasterTrack(0);
    for (var c = 0; c < 2; c++) {
        observe(master, c, false, 1 + c);
        observe(master, c, true, 3 + c);
    }
    println("Masterbus UI Meter: sending master track level on channel 15");
}

function observe(track, channel, peak, cc) {
    track.addVuMeterObserver(128, channel, peak, function (v) {
        v = Math.max(0, Math.min(127, v));
        if (v !== last[cc]) {
            last[cc] = v;
            out.sendMidi(0xBE, cc, v);  // 0xBE = control change, channel 15
        }
    });
}

function flush() {}
function exit() {}
