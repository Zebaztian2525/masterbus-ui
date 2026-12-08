loadAPI(17);
host.setShouldFailOnDeprecatedUse(false);
host.defineController("Masterbus UI", "Masterbus UI Meter", "1.3.0", "e68abf98-cc22-45fb-9994-ef89677ab0cd", "Jan Ekbom");
host.defineMidiPorts(1, 1);  // Virtual Raw MIDI/3 both in and out

// METERS. Sends the master track level to Masterbus UI on MIDI channel 15:
//   CC 1 = left VU,   CC 2 = right VU   (addVuMeterObserver, peak = false)
//   CC 3 = left peak, CC 4 = right peak (addVuMeterObserver, peak = true)
// Values are 0-127. Peak in dBFS = 60 * log10(value / 127), checked against
// Bitwig's K-20 meter; Masterbus UI does the conversion.
//
// GROUPS. Solo and mute for the group tracks at the top level of the project,
// in the order they appear, at most 8. Found by the script, so nothing needs
// mapping and group names do not matter.
//   In, channel 4 (from Masterbus UI):
//     CC 50-57 = toggle solo of group 1-8 (any value)
//     CC 60-67 = toggle mute of group 1-8 (any value)
//     CC 49    = send the whole group state again (Masterbus UI sends it at
//                start and on F5, so the lamps are right from the beginning)
//   Out, channel 15 (to Masterbus UI), sent whenever something changes in
//   Bitwig, also when solo or mute is clicked in Bitwig itself:
//     CC 50-57 = solo of group 1-8,  127 = on, 0 = off
//     CC 60-67 = mute of group 1-8,  127 = on, 0 = off
//     CC 70-77 = group 1-8 exists,   127 = yes, 0 = no
//     SysEx    = name of group 1-8, sent when it changes and after CC 49:
//                F0 7D 4D 42 01 <group 0-7> <name> F7
//                (7D = non-commercial ID, 4D 42 = "MB", 01 = group name).
//                SysEx data bytes are 7-bit, so each character is sent as
//                two bytes, high and low 7 bits of its code (up to U+3FFF,
//                which covers å, ä, ö and other accented letters; anything
//                above is sent as "?"). At most 32 characters. An empty
//                name means the group does not exist.
//     SysEx    = colour of group 1-8, sent when it changes and after CC 49:
//                F0 7D 4D 42 03 <group 0-7> <r> <g> <b> F7
//                (03 = group colour; r, g and b are 0-127). Only sent for
//                groups that exist.
//
// CHAIN. On/off for the devices at the top level of the master track, in the
// order they appear, at most 12. Found by the script, so nothing needs mapping.
// Devices inside containers (Chain, FX Layer and so on) are not counted; the
// container itself is one device.
//   In, channel 4 (from Masterbus UI):
//     CC 80-91 = switch device 1-12 on (64-127) or off (0-63)
//     CC 49    = also sends the whole chain state again
//   Out, channel 15 (to Masterbus UI), sent whenever something changes in
//   Bitwig, also when a device is switched on or off in Bitwig itself:
//     CC 80-91 = device 1-12 is on, 127 = on, 0 = off (also 0 for an empty place)
//     SysEx    = name of device 1-12, same format as the group names but
//                with type 02: F0 7D 4D 42 02 <device 0-11> <name> F7.
//                An empty name means there is no device in that place.
//
// No clashes: channel 4 already uses CC 20-31, 40 and 41 (mapped in the
// Generic MIDI Keyboard) and 49-67 (groups); channel 15 uses CC 1-4 and 50-77.

var IN_CHANNEL = 3;        // MIDI channel 4
var OUT_STATUS = 0xBE;     // control change, MIDI channel 15
var MAX_GROUPS = 8;
var TOP_TRACKS = 64;       // top-level tracks looked through to find the groups
var CC_SOLO = 50, CC_MUTE = 60, CC_EXISTS = 70, CC_REQUEST = 49;
var SYSEX_NAME = "F07D4D4201";  // header of the group name message
var SYSEX_COLOR = "F07D4D4203"; // header of the group colour message
var MAX_NAME = 32;
var MAX_DEVICES = 12;
var CC_DEVICE = 80;              // in and out: device 1-12 on/off (CC 80-91)
var SYSEX_DEVICE = "F07D4D4202"; // header of the device name message

var out;
var last = {};             // last value sent per CC (meters and groups)
var lastName = [];         // last group name sent, per group
var lastColor = [];        // last group colour sent, per group, as hex "RRGGBB"
var trackColor = [];       // latest colour per top-level track, from Bitwig, 0-127
var lastDeviceName = [];   // last device name sent, per place in the chain
var tracks;
var devices;               // the devices at the top level of the master track

function init() {
    out = host.getMidiOutPort(0);
    host.getMidiInPort(0).setMidiCallback(onMidi);

    var master = host.createMasterTrack(0);
    for (var c = 0; c < 2; c++) {
        observeMeter(master, c, false, 1 + c);
        observeMeter(master, c, true, 3 + c);
    }

    // The master track's own device chain, top level only, from the first device
    devices = master.createDeviceBank(MAX_DEVICES);
    for (var d = 0; d < MAX_DEVICES; d++) {
        var dev = devices.getItemAt(d);
        dev.exists().markInterested();
        dev.isEnabled().markInterested();
        dev.name().markInterested();
    }

    // The tracks directly under the project root (not inside groups), without
    // effect tracks. Groups are picked out of these in flush().
    tracks = host.getProject().getRootTrackGroup().createMainTrackBank(TOP_TRACKS, 0, 0, false);
    for (var i = 0; i < TOP_TRACKS; i++) {
        var t = tracks.getItemAt(i);
        t.exists().markInterested();
        t.isGroup().markInterested();
        t.solo().markInterested();
        t.mute().markInterested();
        t.name().markInterested();
        observeColor(t, i);
    }
    println("Masterbus UI Meter 1.3.0: meters, groups and chain ready");
}

// Bitwig gives r, g and b as 0.0-1.0; kept per track as 0-127. flush()
// sends them per group, since which track is group n can change.
function observeColor(track, i) {
    track.color().addValueObserver(function (r, g, b) {
        trackColor[i] = [r, g, b].map(function (c) {
            return Math.max(0, Math.min(127, Math.round(c * 127)));
        });
    });
}

function observeMeter(track, channel, peak, cc) {
    track.addVuMeterObserver(128, channel, peak, function (v) {
        send(cc, Math.max(0, Math.min(127, v)));
    });
}

function send(cc, v) {
    if (v !== last[cc]) {
        last[cc] = v;
        out.sendMidi(OUT_STATUS, cc, v);
    }
}

// Bank positions of the top-level group tracks, in project order, at most MAX_GROUPS
function groupPositions() {
    var list = [];
    for (var i = 0; i < TOP_TRACKS && list.length < MAX_GROUPS; i++) {
        var t = tracks.getItemAt(i);
        if (t.exists().get() && t.isGroup().get()) list.push(i);
    }
    return list;
}

// The top-level group tracks, in project order, at most MAX_GROUPS
function groups() {
    return groupPositions().map(function (i) { return tracks.getItemAt(i); });
}

function onMidi(status, d1, d2) {
    if ((status & 0xF0) !== 0xB0 || (status & 0x0F) !== IN_CHANNEL) return;
    if (d1 === CC_REQUEST) {
        for (var n = 0; n < MAX_GROUPS; n++) {
            delete last[CC_SOLO + n];
            delete last[CC_MUTE + n];
            delete last[CC_EXISTS + n];
            delete lastName[n];
            delete lastColor[n];
        }
        for (var k = 0; k < MAX_DEVICES; k++) {
            delete last[CC_DEVICE + k];
            delete lastDeviceName[k];
        }
        return;  // flush() sends everything again
    }
    if (d1 >= CC_DEVICE && d1 < CC_DEVICE + MAX_DEVICES) {
        // Absolute, not a toggle: COMPOSE and MASTER send the state they want
        var dev = devices.getItemAt(d1 - CC_DEVICE);
        if (dev.exists().get()) dev.isEnabled().set(d2 >= 64);
        return;
    }
    var g = groups();
    if (d1 >= CC_SOLO && d1 < CC_SOLO + MAX_GROUPS) {
        var s = g[d1 - CC_SOLO];
        // Plain toggle: other soloed groups stay soloed. (toggleUsingPreferences,
        // which follows Bitwig's exclusive-solo setting, needs API 18 or later.)
        if (s) s.solo().toggle();
    } else if (d1 >= CC_MUTE && d1 < CC_MUTE + MAX_GROUPS) {
        var m = g[d1 - CC_MUTE];
        if (m) m.mute().toggle();
    }
}

// Called by Bitwig after anything has changed: send what differs
function flush() {
    var pos = groupPositions();
    for (var n = 0; n < MAX_GROUPS; n++) {
        var t = n < pos.length ? tracks.getItemAt(pos[n]) : null;
        send(CC_EXISTS + n, t ? 127 : 0);
        send(CC_SOLO + n, t && t.solo().get() ? 127 : 0);
        send(CC_MUTE + n, t && t.mute().get() ? 127 : 0);
        sendName(n, t ? t.name().get() : "");
        if (t) sendColor(n, trackColor[pos[n]]);
        else delete lastColor[n];  // a group that comes back gets its colour sent
    }
    for (var k = 0; k < MAX_DEVICES; k++) {
        var dev = devices.getItemAt(k);
        var here = dev.exists().get();
        send(CC_DEVICE + k, here && dev.isEnabled().get() ? 127 : 0);
        sendDeviceName(k, here ? dev.name().get() : "");
    }
}

function hex2(v) {
    return (v < 16 ? "0" : "") + v.toString(16).toUpperCase();
}

function sendName(n, name) {
    name = String(name || "").substr(0, MAX_NAME);
    if (name === lastName[n]) return;
    lastName[n] = name;
    sendNameSysex(SYSEX_NAME, n, name);
}

function sendColor(n, rgb) {
    if (!rgb) return;  // no colour from Bitwig yet
    var hex = hex2(rgb[0]) + hex2(rgb[1]) + hex2(rgb[2]);
    if (hex === lastColor[n]) return;
    lastColor[n] = hex;
    out.sendSysex(SYSEX_COLOR + hex2(n) + hex + "F7");
}

function sendDeviceName(n, name) {
    name = String(name || "").substr(0, MAX_NAME);
    if (name === lastDeviceName[n]) return;
    lastDeviceName[n] = name;
    sendNameSysex(SYSEX_DEVICE, n, name);
}

// header + place + name, each character as two 7-bit bytes, + F7
function sendNameSysex(header, n, name) {
    var msg = header + hex2(n);
    for (var i = 0; i < name.length; i++) {
        var c = name.charCodeAt(i);
        if (c < 32 || c > 0x3FFF) c = 0x3F;  // "?"
        msg += hex2(c >> 7) + hex2(c & 0x7F);
    }
    out.sendSysex(msg + "F7");
}

function exit() {}
