# Up in Smoke

**Social care machines:** cars that sense, talk and reason together to get a fire truck to a fire.

This is the code and media for the live demo at the opening of the Anuradha and Vikas Sinha College of AI and Advanced Analytics (UNT, Dec 7, 2026), from the Sinha Innovation Lab for Data Science.

Three stationary cars (Robi and two Quanser QCars), a control station and a smart street light talk out loud to solve one problem: *how can the fire truck get to the fire?* Nothing physically drives. The story plays out on screens, and the cars' real cameras look at those screens.

## How it works

- **Fast sensing on the cars.** Each QCar's front camera looks at a laptop showing its point of view. YOLO runs on the car and the result is shared.
- **Slow reasoning at the control station.** Agents with four voices (Robi, QCar A, QCar B and Dispatch) discuss what the sensors report and agree on a plan.
- **Eyes and ears.** A street-light camera and an audio classifier supply environment signals. They are sensors, not agents.
- **One scene clock.** The hub advances every screen together through five states: 0 pre-show, 1 peaceful, 2 alert, 3 climax, 4 all clear.
- **Backup.** A pre-recorded run can be replayed if the Wi-Fi or the language model fails.

## Repository layout

```
hub/
  hub.py          web app for all screens (Python standard library only)
  cams.json       what each camera-wall tile shows
  README.txt      setup, run commands, recalibration steps
  slides/         one image per screen per scene: <screen>_<scene>.(png|jpg)
car/
  qcar_detector2.py   current detector for the QCars (YOLO, stream, hub link)
  qcar_detector.py    earlier version
```

Slides are named `<screen>_<scene>`: `a` and `b` (the QCars' views), `light` (street-light view), `map` (the big scene map), `robi` and `team`.

## Run the hub

```
cd hub
python hub.py
```

It prints the addresses to open:

| Page | Purpose |
|---|---|
| `/control` | buttons and keys 0-4 to move every screen together |
| `/kiosk/a`, `/kiosk/b` | what each QCar's camera looks at |
| `/kiosk/map`, `/kiosk/team`, `/kiosk/light`, `/kiosk/robi` | the other screens |
| `/cams` | camera wall: live car streams with YOLO boxes |

## Run a car

On each QCar (replace the addresses with yours):

```
python3 qcar_detector2.py --station <hub-ip> --stream-port 8081 --rate 8 \
  --hub http://<hub-ip>:8000 --car a --imgsz 640 --conf 0.3
```

Use `--car b` on the second car. If the camera sees more than the screen, add `--crop X,Y,W,H` (fractions of the frame). The recalibration steps are in `hub/README.txt`.

Requires the `yolov8n.pt` model in the same folder, the QCar's CSI camera, and `ultralytics` / OpenCV.

## Security note

The detectors sign their UDP reports with a shared demo key. The default key in the code is a placeholder. For a real event, set your own with the `DEMO_KEY` environment variable on the hub side and on each car. Do not commit real keys, passwords or network credentials.

## Status

Working: hub with synchronized scenes, camera wall, YOLO on both cars with stream and boxes, all scene images.
In progress: fire and fire-truck detection, audio classification (siren, honk, crowd), the agents' consensus loop, voices, and the backup replay.

## Notes

The scene images were generated with AI tools from layout references. The people and places shown are fictional.

No license is specified yet. All rights reserved by the authors until one is added.
