# Masterbus UI for Bitwig

A hardware-style control surface for Linux that switches the devices on Bitwig Studio's master track on and off. Twelve lit buttons, one per device, with a separate setup for writing (**COMPOSE**) and for finishing (**MASTER**), a **MATCH** button that lowers the monitor level so you can compare the two at the same loudness, solo and mute for your group tracks, presets, VU meters and a digital peak meter.

Masterbus UI makes no sound itself. It is a PyQt5 window that sends MIDI to Bitwig, and all audio processing happens in the devices on your master track. It is a sibling of [Triband UI](https://github.com/Zebaztian2525/triband-ui), but works on its own: you do not need Triband UI to use it.

![Masterbus UI](docs/masterbus-ui.png)

## Features

- **CHAIN:** the first 12 devices at the top level of the master track, in the order they appear. No mapping: the Masterbus UI Meter script finds the devices itself and shows their names from Bitwig. Click to switch a device on or off; the lamps show what Bitwig reports, also when you click a device in Bitwig. Empty places are grey and locked.
- **COMPOSE / MASTER:** each mode remembers which devices are on, by name, not by place. Switching mode sets them all at once, and the same setup works in songs where the chain looks different.
- **MATCH:** switches a Tool on a Control Room track after the master on, only in MASTER mode, and **MATCH LEVEL** sets its gain from -36 dB to 0 dB. Use it to bring the mastered sound down to the level of the unmastered one and compare fairly.
- **GROUPS:** solo and mute for the first 8 group tracks at the top level of the project, in the order they appear. No mapping: the Masterbus UI Meter script finds the groups itself, whatever they are called, and shows their names from Bitwig above the buttons, with a thin stripe in each group's colour from Bitwig. The lamps show what Bitwig reports, also when you click solo or mute in Bitwig.
- **EDIT:** give a device a short display name, such as "ReelBus" for TB_ReelBus_v4. Underscores in Bitwig names are shown as spaces, so long plugin names wrap instead of being cut.
- **PEAK:** digital peak meter in dBFS for left and right, with a two-second peak hold.
- VU meters driven by Bitwig's master track level
- Scalable window: drag a corner and everything grows or shrinks in the same proportion, down to 60 % of the original size. The size is remembered.
- Presets: open, save and save as, and settings are remembered between sessions

## Requirements

- Linux with ALSA (tested on Deepin 25, Debian based)
- Bitwig Studio (controller API 17 or later)
- Python 3, PyQt5, mido, python-rtmidi, alsa-utils

## Installation

### Debian package

```bash
sudo dpkg -i masterbus-ui_1.3.0_all.deb
sudo apt install -f
```

The package installs the program, a menu entry, an icon, the Bitwig meter script in `/usr/share/masterbus-ui/bitwig/`, and two small configuration files that load the virtual MIDI module at boot with a single device (`midi_devs=1`, the same setting as Triband UI, so the two packages agree). Load it once now so you don't have to reboot:

```bash
sudo modprobe snd-virmidi midi_devs=1
```

Start **Masterbus UI** from the application menu or with `masterbus-ui` in a terminal.

### From source

```bash
sudo apt install python3-pyqt5 python3-mido python3-rtmidi alsa-utils
sudo modprobe snd-virmidi midi_devs=1
python3 masterbus_ui.py
```

### Building the package

```bash
./build-deb.sh
```

The script copies `masterbus_ui.py`, `MasterbusUIMeter.control.js` and the icons into `masterbus-ui-deb/`, sets the file permissions and builds `masterbus-ui_<version>_all.deb` in the repository root. The version is read from `masterbus-ui-deb/DEBIAN/control`. Edit the program files in the repository root only; the copies in `masterbus-ui-deb/` are overwritten on every build. The icons are drawn by `make-icon.py`.

## Setting up Bitwig

| Bitwig controller | Port | Direction | What it does |
|---|---|---|---|
| Generic MIDI Keyboard | Virtual Raw MIDI/1 | Into Bitwig | Receives MATCH and MATCH LEVEL, the only two mappings Masterbus UI needs. |
| Masterbus UI Meter | Virtual Raw MIDI/3 | Into and out of Bitwig | Handles CHAIN and GROUPS and sends the master track level to the meters. Needs both input and output on /3. |

Both are needed. Without the Masterbus UI Meter, only MATCH and MATCH LEVEL work; without the Generic MIDI Keyboard, everything except MATCH works.

### 1. The control connection

MATCH and MATCH LEVEL reach Bitwig through a **Generic MIDI Keyboard** controller on **Virtual Raw MIDI/1**. Bitwig does not have one until you add it.

Masterbus UI connects itself to the first *Virtual Raw MIDI* device when it starts.

In Bitwig: **Settings → Controllers → Add Controller → Generic → Generic MIDI Keyboard**, and choose **Virtual Raw MIDI/1** as MIDI input.

If you already use Triband UI, you have added this controller already, and the two programs share it. Do not add a second one. Masterbus UI sends on MIDI channel 4, which Triband UI does not use.

### 2. The Masterbus UI Meter script

The Masterbus UI Meter script drives CHAIN, GROUPS and the meters. Copy it into the folder **MasterbusUIMeter** in your Bitwig scripts folder:

```bash
mkdir -p "$HOME/Bitwig Studio/Controller Scripts/MasterbusUIMeter"
cp /usr/share/masterbus-ui/bitwig/MasterbusUIMeter.control.js "$HOME/Bitwig Studio/Controller Scripts/MasterbusUIMeter/"
```

Restart Bitwig, then **Add Controller → Masterbus UI → Masterbus UI Meter**, and choose **Virtual Raw MIDI/3** as both MIDI *input* and MIDI *output*. The script sends to Masterbus UI and also listens to it, so it needs both. Virtual Raw MIDI/2 is used by the Triband UI Meter.

If you added the controller with an earlier version of the script, which only had an output, check that the input is set to Virtual Raw MIDI/3 after copying the new script. If there is no input setting, remove the controller and add it again. The meters show the master track's final level, after everything on the master bus.

### 3. The MATCH Tool in the Control Room

Bitwig has no built-in Control Room like Cubase, but you can build one with a track that comes after the master. Everything on that track only affects what you hear, never what you export.

**Set up the Control Room track:**

1. Add a new effect track and name it **Control Room**.
2. Leave its input at **No input**, and set its output to **Studio**.
3. Set the **Master** track's output to **Control Room**.
4. Put monitoring-only devices on the Control Room track, such as the MATCH Tool, room correction or headphone plugins.

![The Control Room track after the Master track, with the MATCH Tool first](docs/control-room.png)

When you export, export the Master track. The Control Room track comes after it, so nothing on it ends up in the file.

**Add the MATCH Tool:**

1. Add a **Tool** device first on the Control Room track, before any room correction or headphone plugins.
2. Select **MASTER** in Masterbus UI and switch **MATCH** on.
3. Right-click the Tool's on/off button, choose **Map to Controller**, and click **MATCH** twice (off and on again), so Bitwig hears CC 40.
4. Right-click the Tool's **Gain**, choose **Map to Controller**, and turn **MATCH LEVEL**.

Keep the Gain mapping at its full range. Masterbus UI expects CC 0–127 to cover the Tool's whole range, -36 dB to +36 dB, and only uses CC 0–64 (-36 dB to 0 dB). With a narrower mapping range, the dB value under the knob no longer matches the Tool.

The Tool is on only when MATCH is on **and** the mode is MASTER. In COMPOSE it is always off, so switching between COMPOSE and MASTER with MATCH on compares the two chains at matched loudness.

### 4. CHAIN needs no mapping

The script reads the devices at the top level of the master track, so CHAIN works in every project as soon as the script is added. A device inside a container (Chain, FX Layer and so on) is not shown on its own; the container is one place.

COMPOSE and MASTER remember each device by its Bitwig name. A second device with the same name is remembered as "EQ+ #2", a third as "EQ+ #3", counted from the start of the chain. Hover over a place to see the name it is remembered by.

### 5. Mappings live in the project

Bitwig stores controller mappings in the **project**, not in presets. The only mappings Masterbus UI needs are MATCH and MATCH LEVEL. Masterbus UI's presets hold which devices are on in each mode, MATCH and MATCH LEVEL; they do not hold any mappings. Opening a preset in Masterbus UI never maps anything in Bitwig, and a new Bitwig project needs its own MATCH mappings.

A template project carries the mappings from song to song; see [Workflow](#workflow).

## Upgrading from 1.2

Install the new package and copy the new Masterbus UI Meter script into your Bitwig scripts folder, as in [step 2](#2-the-masterbus-ui-meter-script), then restart Bitwig. The group colours need the new script; nothing else changes.

## Upgrading from 1.0 or 1.1

1. Install the new package and copy the new Masterbus UI Meter script into your Bitwig scripts folder, as in [step 2](#2-the-masterbus-ui-meter-script), then restart Bitwig. Check that the script has Virtual Raw MIDI/3 as both input and output.
2. Remove the old slot mappings on CC 20–31, MIDI channel 4, from the Generic MIDI Keyboard in your template and your projects: CHAIN no longer sends them, so they are no longer needed. Keep the MATCH mappings on CC 40 and 41.

Your presets carry over: the slot names and on/off states of each mode become the same setup by device name. If a slot name was not the device's name in Bitwig, switch that device on or off once in each mode.

## Workflow

### 1. Control Room

Set up a Control Room track after the Master track, as in [step 3](#3-the-match-tool-in-the-control-room): route the Master track to it, and it to your hardware output (in my setup the output is called *Studio*). The MATCH Tool and listening tools such as Big Listen live on that track, so they only change what you hear and are never part of an export.

### 2. A template

Save a project that holds the master chain, the Triband UI chain if you use it, the Control Room and all your mappings, and use it as a template. Mappings are stored in the project, not in presets, so the template is what carries them from song to song.

### 3. New songs

Start from the template and save it under the song's name.

### 4. Older songs

Open the template, drag the groups in from the old song, and save the template under the song's name. That way all the mappings and the Control Room come along.

Older projects may have old mappings of their own on the same CC numbers, for example from an earlier version of your chain. If they come along, two things answer to the same control. In that case remove the old mappings.

## Using Masterbus UI

![EDIT mode with a device selected](docs/masterbus-ui-edit.png)

| Action | How |
|---|---|
| Switch a device on or off | Click its place in CHAIN. The lamp lights when Bitwig confirms it. Grey places are empty and locked. |
| Switch between COMPOSE and MASTER | Click **COMPOSE** or **MASTER** |
| Switch the MATCH Tool on or off | Click **MATCH** |
| Turn MATCH LEVEL | Drag up/down, or use the mouse wheel (about 1.1 dB per notch) |
| Fine-tune MATCH LEVEL | Hold **Ctrl** while dragging or turning the wheel (0.5625 dB per notch) |
| Reset MATCH LEVEL to 0 dB | Right-click the knob |
| Give a device a display name | **EDIT**, click the device, type a short name, then **RENAME** (or Enter). The name belongs to that Bitwig name ("EQ+" and "EQ+ #2" each have their own) and is used in all projects. |
| Remove a display name | **EDIT**, click the device, then **CLEAR** |
| Make the window larger or smaller | Drag a corner. Everything scales in the same proportion, and the window keeps its shape. The smallest size is 60 % of the original, where the text is still readable. |
| Solo or mute a group | Click **S** or **M** under the group's number. The lamp lights when Bitwig confirms it. Grey groups do not exist in the project and are locked. |
| Reset the peak hold | Click the PEAK display |
| Send all values to Bitwig, and fetch CHAIN and GROUPS again | **F5** |
| Save | **SAVE** or Ctrl+S |
| Save as | **SAVE AS** or Ctrl+Shift+S |
| Open preset | **OPEN** or Ctrl+O |

Opening a preset only changes the window. Nothing is sent to Bitwig until you press **F5**, so opening a file never changes a project by accident.

The exceptions are program start and switching mode: when Masterbus UI starts, it sends the last used preset, and switching between COMPOSE and MASTER sets every device the new mode remembers. Devices a mode has no memory of, such as one you have just added, are left as they are in Bitwig until you click them.

A click directly on a device in Bitwig changes the lamp, but not what COMPOSE and MASTER remember. The next F5 or mode switch sets the device back.

Settings and presets are stored in `~/.config/masterbus-ui/`. Display names are kept in `display-names.json` there and the window size in `window.json`, both shared by all presets.

## MIDI implementation

**From Masterbus UI to Bitwig** (port *Masterbus UI*, MIDI channel 4):

| Control | CC | Values |
|---|---|---|
| MATCH Tool on/off | 40 | 127 = on (MATCH on and mode MASTER), 0 = off |
| MATCH LEVEL (Tool Gain) | 41 | 0–64, dB = CC × 72 / 128 − 36 (0 = −36 dB, 64 = 0 dB) |
| Request the whole CHAIN and group state | 49 | any value; sent at start and on F5 |
| Toggle solo of group 1–8 | 50–57 | any value |
| Toggle mute of group 1–8 | 60–67 | any value |
| Switch device 1–12 on or off | 80–91 | 127 = on, 0 = off (the script reads 64–127 as on) |

Empty places and groups that do not exist send nothing. CC 49–91 are read by the Masterbus UI Meter script, not by the Generic MIDI Keyboard, so they need no mapping.

**From Bitwig to Masterbus UI** (Masterbus UI Meter script, MIDI channel 15):

| Value | CC | Values |
|---|---|---|
| VU left / right | 1 / 2 | 0–127 |
| Peak left / right | 3 / 4 | 0–127, dBFS = 60 × log10(value / 127), 127 = 0 dBFS |
| Solo of group 1–8 | 50–57 | 127 = on, 0 = off |
| Mute of group 1–8 | 60–67 | 127 = on, 0 = off |
| Group 1–8 exists | 70–77 | 127 = yes, 0 = no |
| Name of group 1–8 | SysEx | `F0 7D 4D 42 01 <group 0–7> <name> F7` |
| Colour of group 1–8 | SysEx | `F0 7D 4D 42 03 <group 0–7> <r> <g> <b> F7`, r, g and b 0–127 |
| Device 1–12 is on | 80–91 | 127 = on, 0 = off (also 0 for an empty place) |
| Name of device 1–12 | SysEx | `F0 7D 4D 42 02 <device 0–11> <name> F7` |

The group and device values, names and colours are sent whenever something changes in Bitwig, and all of them again after CC 49.

In the colour message, `03` means group colour. Bitwig gives each colour component as 0.0–1.0; the script sends it as 0–127 and Masterbus UI shows it as 0–255. Colours are only sent for groups that exist, and a group without a colour has no stripe.

In the name messages, `7D` is the manufacturer ID for non-commercial use, `4D 42` is "MB", and `01` means group name and `02` device name. SysEx data bytes are 7-bit, so each character of the name is sent as two bytes: the high and the low 7 bits of its Unicode code point. That covers å, ä, ö and other accented letters; characters above U+3FFF arrive as "?". Names are at most 32 characters, and an empty name means the group or device does not exist. GROUPS shows the names in capitals, cut to fit above the buttons; hover over a name to see all of it.

Both scales were checked in Bitwig: the Tool's Gain against what the Tool shows, and the peak values against Bitwig's K-20 meter with a steady tone.

## Troubleshooting

**Nothing responds at all.**
Check that Masterbus UI printed `Connected ... to ...` in the terminal, that the Generic MIDI Keyboard controller uses Virtual Raw MIDI/1, and that the project's audio engine is active.

**CHAIN stays grey.**
Check that the *Masterbus UI Meter* controller has Virtual Raw MIDI/3 as both input and output, and that it is version 1.3.0 (Settings → Controllers). Press F5 to ask for the chain again.

**MATCH does not respond.**
Check that the Tool's on/off button and Gain are mapped in this project, as in [step 3](#3-the-match-tool-in-the-control-room).

**The meters don't move.**
Check that the *Masterbus UI Meter* controller is added in Bitwig with Virtual Raw MIDI/3 as both input and output, and that Masterbus UI printed `Meter: connected ...`.

**All GROUPS stay grey.**
Check that the *Masterbus UI Meter* controller has Virtual Raw MIDI/3 as **input** as well as output, and that the project has group tracks at the top level (groups inside other groups are not counted). Press F5 to ask for the group state again.

**Watching the MIDI.**
`aseqdump -p "Masterbus UI"` shows everything the window sends. aseqdump counts channels from 0, so channel 4 shows as `3`.

## Works well with

Masterbus UI controls what is on in the master chain: COMPOSE or MASTER, the devices and the groups. It is deliberately not a monitoring tool.

For monitoring, a dedicated listening plugin on the Control Room track fits well alongside it. A tip from my own setup: I use **Big Listen** by Big Man Labs. It covers mono, side, difference and L/R swap checks, A/B against reference tracks with its own level matching, and LUFS, true peak and correlation metering.

Note the difference between the two kinds of matching. Masterbus UI's MATCH compares your mix with and without mastering, while a reference tool compares your mix with other songs.

## Known limitations

- **One-way control for MATCH.** Masterbus UI cannot read the Tool or its gain back from Bitwig. Whatever you change on the Tool directly is overwritten the next time you press F5, switch mode or touch MATCH.
- CHAIN shows only the first 12 devices at the top level of the master track. Devices inside containers are not shown on their own.
- COMPOSE, MASTER and the display names follow the name and its number. If you remove the first of two EQ+, the second one becomes "EQ+" and takes over that memory and display name.
- GROUPS shows only the first 8 top-level groups, and long names are cut to fit.
- MATCH LEVEL moves in steps of 0.5625 dB, the resolution of one MIDI CC over the Tool's range.
- The meters show the master track level.
- Linux only.

## Disclaimer

Bitwig and Bitwig Studio are trademarks of Bitwig GmbH. This project is not affiliated with or endorsed by Bitwig GmbH.

## License

MIT. See [LICENSE](LICENSE).
