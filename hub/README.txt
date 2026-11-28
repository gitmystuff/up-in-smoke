DEC 7 HUB  (no installs needed, just Python 3)

1. Double-click or run:   python hub.py
   It prints the control page and each screen's address.
2. On each laptop/monitor open its address in a browser, press F for full screen:
      /kiosk/map   flat screen 1 (scene map)
      /kiosk/team  flat screen 2 (meet the team)
      /kiosk/a     QCar A laptop
      /kiosk/b     QCar B laptop
3. Open /control to move every screen together (buttons, or keys 0-4, arrows, r = reset).
   Scene 0 = pre-show (team slide), 1 = peaceful, 2 = alert, 3 = climax, 4 = all clear.
4. Slides live in the 'slides' folder, named  <screen>_<scene>.png/jpg  (a_1.png, b_3.jpg ...).
   If a scene has no image for a screen, it keeps showing the last earlier one.
   Add or replace a file, then reload the page (or POST /api/reload).
5. Cars share what they detect:  POST /api/det  with JSON
   {"car":"a","latency_ms":42,"boxes":[{"label":"person","conf":0.9,"x":0.3,"y":0.5,"w":0.07,"h":0.3}]}
   (x,y,w,h are fractions of the camera frame). The page draws the boxes.
Windows may ask to allow Python through the firewall: allow it on private networks.

6. WATCH WHAT THE CARS SEE
   On each QCar run the detector with a stream port, e.g.:
       python3 qcar_detector.py --station <hub-ip> --name qcar_a --stream-port 8081 --rate 8
   Open  http://<car-ip>:8081/  in any browser to look through that car's front camera
   (boxes and detection time are drawn on the picture).
   The camera wall  /cams  shows four tiles (QCar A, QCar B, Robi, street light):
   put each camera's address in cams.json (the file has examples), then reload the page.

   cams.json values:  "kiosk:a"  = replicate what that kiosk page is showing (works with no car connected)
                      "http://<car-ip>:8081/stream" = the car's real camera with its real detections
                      ""  = empty tile
   Street light tile and /kiosk/light take images named light_1.png, light_2.png ...

7. CHEAT SHEET (tested at home, Nov 27)
   Kiosk pages are clean (no boxes). Boxes appear on the camera wall (/cams) only.
   Robi has a placeholder (/kiosk/robi shows robi_1.png, the truck back) until the real camera is live.

   On the QCar (SSH in, then):  cd ~/Documents/Quanser/dec_7
   QCar A (192.168.4.96 at home):
     python3 qcar_detector2.py --station <hub-ip> --stream-port 8081 --rate 8 --hub http://<hub-ip>:8000 --car a --imgsz 640 --conf 0.3
   QCar B (192.168.4.109 at home):
     python3 qcar_detector2.py --station <hub-ip> --stream-port 8081 --rate 8 --hub http://<hub-ip>:8000 --car b --imgsz 640 --conf 0.3 --crop 0.1,0.1,0.8,0.8
   (hub-ip at home was 192.168.4.32; all of these addresses CHANGE at work.)
   Model file yolov8n.pt lives in ~/Documents/Quanser/dec_7 on each car.
   Keep a hand on the e-stop. Ctrl+C stops the detector.

   cams.json at home:
     {"a":"http://192.168.4.96:8081/stream","b":"http://192.168.4.109:8081/stream","robi":"kiosk:robi","light":"kiosk:light"}

8. RECALIBRATING AT WORK (about 2 minutes per car)
   a) Place the kiosk laptop 30-50 cm in front of the car's front camera, screen facing it,
      brightness high, browser full screen (F11), kiosk page open (/kiosk/a or /kiosk/b).
   b) Run the detector with NO --crop and open  http://<car-ip>:8081/  (the page fits the window).
   c) The screen should fill most of the frame. If the dark lens edge or the room is visible,
      add --crop X,Y,W,H (fractions 0-1 of the frame: left, top, width, height).
      Example: --crop 0.1,0.1,0.8,0.8 trims 10% from every side. Send a screenshot to Claude to get exact numbers.
   d) A person needs to be about 40 pixels tall in the frame to be found reliably.
      Too slow (> 150 ms)? lower --imgsz to 480. Too many false boxes? raise --conf to 0.4.
   e) Update cams.json with each car's new IP, then reload /cams.
