Piper
=====

Piper is a GTK+ application to configure gaming mice. Piper is merely a
graphical frontend to the ratbagd DBus daemon, see [the libratbag
README](https://github.com/libratbag/libratbag/blob/master/README.md#running-ratbagd-as-dbus-activated-systemd-service)
for instructions on how to run ratbagd.

If you are running piper from git, we recommend using libratbag from git
as well to make sure the latest bugfixes are applied.

Supported Devices
=================
Piper is merely a frontend, the list of supported devices depends on
libratbag. See [the libratbag device
files](https://github.com/libratbag/libratbag/tree/master/data/devices) for
a list of all known devices.  The device-specific protocols usually have to
be reverse-engineered and the features available may vary to the
manufacturer's advertized features.

Screenshots
===========

![resolution configuration screenshot](https://github.com/libratbag/piper/blob/wiki/screenshots/piper-resolutionpage.png)

![button configuration screenshot](https://github.com/libratbag/piper/blob/wiki/screenshots/piper-buttonpage.png)

![LED configuration screenshot](https://github.com/libratbag/piper/blob/wiki/screenshots/piper-ledpage.png)

And if you see the mousetrap, something isn't right. Usually this means that
either ratbagd is not running (like in this screenshot), ratbagd needs to be
updated to a newer version, or some other unexpected error occured.

![The error page](https://github.com/libratbag/piper/blob/wiki/screenshots/piper-errorpage.png)

Installing Piper
================

See [our Wiki](https://github.com/libratbag/piper/wiki/Installation) for how to install Piper.

Building Piper from git
=======================

Piper uses the [meson build system](http://mesonbuild.com/). Run the following
commands to clone Piper and initialize the build:

```sh
git clone https://github.com/libratbag/piper.git
cd piper
meson builddir --prefix=/usr/
```

To build or re-build after code-changes and install, run:

```sh
ninja -C builddir
sudo ninja -C builddir install
```

Note: `builddir` is the build output directory and can be changed to any other
directory name.

See [our Wiki](https://github.com/libratbag/piper/wiki/Installation) for what
to do when you encounter missing dependencies.

Contributing
============

Yes please. It's best to contact us first to see what you could do. Note that
the devices displayed by Piper come from libratbag.

For quicker development iteration, there is a special binary `piper.devel`
that uses data files from the git directory. This removes the need to
install piper after every code change.

```sh
ninja -C builddir
./builddir/piper.devel
```
Note that this still requires ratbagd to run on the system bus.

Piper tries to conform to Python's PEP8 style guide using the `black` formatter.
Checking if code is formatted is done as a part of the test suite.

You can check if your code passes tests before submitting changes using the
following command:

```sh
meson test -C builddir
```

Using the device drawing
------------------------

Most of a device is configured from the drawing rather than from a list. Each
part that can be configured carries a colored dot at the end of its leader line:

* hover a button or an LED **on the drawing itself** and it lights up, and its
  dot opens out to show what it currently does,
* hover the dot for the same effect, and click either one to configure it,
* the button in the header reveals every label at once, for when you want to
  read the whole device at a glance rather than one part at a time.

The dot colors are derived from the desktop accent color, one hue each.

Testing the adaptive layout
---------------------------

Piper's window rearranges itself below 800sp: the device drawing is dropped and
the settings fall back to plain lists, including one listing every button. The
drawing also scales down as the window narrows, so it is worth dragging the
window edge continuously rather than only checking the two end states.

libadwaita can simulate small screens without one, so this is testable on a
desktop:

* press <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>M</kbd> in the window, or
* start Piper with `ADW_DEBUG_ADAPTIVE_PREVIEW=1`, or
* open the GTK Inspector and use the Adaptive Preview group on its Adwaita page.

The preview offers device and shell presets, rotation, and bezel and cutout
simulation.

Three related variables are useful for the parts of the interface that follow
system preferences — the accent colour the hotspots take their hues from, and
the light and dark variants of the wash behind the drawing:

```sh
ADW_DEBUG_COLOR_SCHEME=prefer-dark piper
ADW_DEBUG_ACCENT_COLOR=green piper
ADW_DEBUG_HIGH_CONTRAST=1 piper
```

The LED animations stop when animations are switched off, and also when the
reduced motion preference is set; the LEDs still show their configured colour,
they just stop moving. The hover glow stops fading in and appears at once.

Source
======

```sh
git clone https://github.com/libratbag/piper.git
```

Bugs
====

Bugs can be reported in the issue tracker on our GitHub repo:
https://github.com/libratbag/piper/issues

License
=======

Licensed under the GPLv2. See the
[COPYING](https://github.com/libratbag/piper/blob/master/COPYING) file for the
full license information.
