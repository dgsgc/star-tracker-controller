# Testing a Pentax

The Pentax code is written but **has never been run on a real camera**. This check takes about 15 minutes, indoors with the lens cap
on. No tracker needed. It takes two photos and changes the camera's ISO and Bulb timer; it doesn't touch the photos on your card.

**Bodies it's written for:** K-70, K-1, K-1 II, and older K bodies such as the K-5, K-30, K-50 and K-3. Not the KP, K-3 II, K-3 III
or 645Z: the program it uses can't set their Bulb timer.

## You need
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
git clone -b more-cameras https://github.com/dgsgc/star-tracker-controller.git ~/star-tracker-controller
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
