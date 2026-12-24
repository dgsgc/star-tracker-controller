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
You need:
- The camera, a charged battery and its USB lead.
- Any Raspberry Pi with Raspberry Pi OS, on the internet. A Pi Zero 2 W also needs a micro-USB adapter for the camera's lead.

## 1. Set up the camera
1. In the setup menu, set **USB Connection** to **MSC**.
2. Turn the mode dial to **B**.
3. Set the lens or body to **manual focus**, drive mode to **single**, and turn off **shake reduction** and **long-exposure noise
   reduction**.

## 2. Set up the Pi
Type these on the Pi, one at a time:
```sh
sudo apt install -y git python3-pil
```
```sh
git clone https://github.com/dgsgc/star-tracker-controller.git ~/star-tracker-controller
```
```sh
sh ~/star-tracker-controller/tools/install_pentax.sh
```
The last one builds [pktriggercord](https://github.com/asalamon74/pktriggercord), the program that talks to the camera. It takes a few
minutes and ends with "Done".

## 3. Run the check
Plug the camera into the Pi and switch it on, then:
```sh
python3 ~/star-tracker-controller/tools/camera_check.py --try-bulb
```
You should hear the shutter open and close twice: once for 10 seconds, once for 30. **If the shutter stays open, switch the camera off**,
and say so in your report.

## 4. Send the result
Paste everything between "paste from here" and "to here" into a
[camera report](https://github.com/dgsgc/star-tracker-controller/issues/new?template=camera-report.yml), pass or fail. Please add:
- how long the shutter really stayed open each time, roughly;
- whether the camera needed switching off and on afterwards.

## If it can't find the camera
- Unplug it, check **USB Connection** is still MSC, switch the camera on and plug it back in.
- On a Pi with a desktop, a window may open for the camera's card. Eject the card there, then run the check again.
- Still nothing: run `lsusb` and `pktriggercord-cli --status`, and paste what they say into the report.
