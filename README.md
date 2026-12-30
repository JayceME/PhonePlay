# PhoneStage

Shows your iPhone screen in a window on your Windows laptop, ready to share in
Discord or add to OBS. It is a friendly front end for
[UxPlay](https://github.com/FDH2/UxPlay) 1.74, which does the AirPlay work.

![PhoneStage](demo/cover.png)

[Watch the demo](demo/phonestage-wide.mp4)

## Install (once)

1. Extract the whole zip.
2. Double-click `install.bat`. It installs MSYS2, builds UxPlay and adds a
   PhoneStage shortcut to your desktop. It needs a few GB of free space.
3. Click Yes when Windows asks about the firewall.

If Windows SmartScreen blocks `install.bat`, choose More info > Run anyway.

## Use

1. Open PhoneStage and press Start.
2. On the iPhone: Control Centre > Screen Mirroring > PhoneStage.
3. In Discord, share the window called "PhoneStage - Phone Screen" and turn on
   your camera.

Netflix and other protected video shows a black screen. That can't be changed.

## Phone can't see the laptop?

University Wi-Fi often hides devices from each other. Turn on Mobile hotspot in
Windows, join it from the iPhone, then press Stop and Start.

## Uninstall

Delete the desktop shortcut and `%LOCALAPPDATA%\PhoneStage`, uninstall MSYS2 in
Windows Settings, and remove the "PhoneStage" rule in Windows Firewall.

## Credit

The `airplay-receiver` folder is a copy of [UxPlay](https://github.com/FDH2/UxPlay) 1.74,
by F. Duncanh and contributors, which is based on RPiPlay by Florian Draschbacher.
It connects to the iPhone and shows its picture and sound. One line of code is changed,
in `airplay-receiver/uxplay.cpp`, so that log messages are sent immediately.

PhoneStage adds the Windows app, the interface, the window controls and the installer.

## Licence

GPL v3 (see `LICENSE`), the same as UxPlay. If you share PhoneStage, include the source
code and keep the credit above.

Not affiliated with or endorsed by Apple, Discord, Moonton, Spotify or Duolingo.
