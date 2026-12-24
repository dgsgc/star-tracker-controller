# Testing a Pentax

The Pentax code is written but **has never been run on a real camera**. This check takes about 15 minutes, indoors with the lens cap
on. No tracker needed. It takes two photos and changes the camera's ISO and Bulb timer; it doesn't touch the photos on your card.

**Bodies it's written for:** K-70, K-1, K-1 II, and older K bodies such as the K-5, K-30, K-50 and K-3. Not the KP, K-3 II, K-3 III
or 645Z: the program it uses can't set their Bulb timer.

There are two ways: with a **Windows PC**, or with a **Raspberry Pi**. Windows is the easier one, and shows whether the camera can take timed photos
over USB. The Pi also tests the rig's own code.

## With a Windows PC
1. Download `pktriggercord-0.85.00-win.zip` from [pktriggercord's release page](https://github.com/asalamon74/pktriggercord/releases/tag/v0.85.00)
   and unzip it into a folder. It's the program that talks to the camera.
2. Unzip [the camera check](https://github.com/dgsgc/star-tracker-controller/releases/download/pentax-check-1/pentax-camera-check.zip) into the same
   folder and double-click `pentax_check_windows.cmd`. If Windows warns about it, choose
   **More info**, then **Run anyway**.
3. Do what it says. It reads the settings, then takes a 10-second and a 30-second photo.
4. Send back `pentax-report.txt`, pass or fail ([step 4](#4-send-the-result) says where). Keep the two `check_...dng` photos in case they're asked for.

It installs nothing. If the camera isn't found, right-click the file and choose **Run as administrator**.

## With a Raspberry Pi
This installs the full Star Tracker Controller, so it tests everything the rig does with the camera. No tracker needed.

You need:
- The camera, a charged battery and its USB lead.
- A Raspberry Pi Zero 2 W, 3, 4 or 5. A Pi Zero 2 W also needs a micro-USB adapter for the camera's lead.
- **A spare microSD card,** 32 GB or larger, that can be wiped. Don't use a card with another project on it: this sets the Pi up as a rig.

### 1. Install
1. Put Raspberry Pi OS Lite (64-bit) on the card and install Star Tracker Controller: [steps 1 and 2 here](../README.md#install).
2. Then add the program that talks to the camera, [pktriggercord](https://github.com/asalamon74/pktriggercord). It takes a few minutes and ends with
   "Done":
   ```sh
   sh ~/star-tracker-controller/tools/install_pentax.sh
   ```

### 2. Set up the camera
1. In the setup menu, set **USB Connection** to **MSC**.
2. Turn the mode dial to **B**, and put the lens cap on.
3. Set the lens or body to **manual focus**, drive mode to **single**, and turn off **shake reduction** and **long-exposure noise
   reduction**.
4. Plug it into the Pi and switch it on.

### 3. Run the check
```sh
sudo systemctl stop star-tracker-controller
```
```sh
~/star-tracker-controller/venv/bin/python ~/star-tracker-controller/tools/camera_check.py --try-bulb
```
```sh
sudo systemctl start star-tracker-controller
```
You should hear the shutter open and close twice: once for 10 seconds, once for 30. **If the shutter stays open, switch the camera off**,
and say so in your report.

If that passes, try it from your phone: open `http://<hostname>.local`, answer the three short steps (for the K-70: pixel size 3.9,
image width 6000), and take a few 30-second frames with **Shoot without a plan**. The page should show each frame as it arrives.

### 4. Send the result
Paste everything between "paste from here" and "to here" into a
[camera report](https://github.com/dgsgc/star-tracker-controller/issues/new?template=camera-report.yml), pass or fail. Please add:
- how long the shutter really stayed open each time, roughly;
- whether the phone page showed the frames, if you tried it;
- whether the camera needed switching off and on afterwards.

## If it can't find the camera
- Unplug it, check **USB Connection** is still MSC, switch the camera on and plug it back in.
- On a Pi with a desktop, close any window that opens for the camera's card.
- Still nothing: run `lsusb` and `pktriggercord-cli --status`, and paste what they say into the report.
