#!/usr/bin/env python3
"""
qcar_detector.py -- live object detection on a QCar 2, reported to the station.

Looks through the front camera, runs YOLOv8, and sends a small SIGNED report
(what it sees, where, how sure) to the station hub several times a second.
Nothing here drives the car. It only looks and reports.

Examples (run from the folder that holds yolov8n.pt):
  python3 qcar_detector.py --station 192.168.1.50 --name qcar_a
  python3 qcar_detector.py --station 192.168.1.50 --name qcar_a --image front_gstreamer.jpg
  python3 qcar_detector.py --station 127.0.0.1 --fake          # no camera, no YOLO
  python3 qcar_detector.py --station 127.0.0.1 --fake --unsigned   # a forged report
"""
import argparse
import hashlib
import hmac
import json
import os
import socket
import sys
import time

# The same camera pipeline as camera_view.py (front CSI camera is sensor-id 2).
GST = ('nvarguscamerasrc sensor-id={cam} ! '
       'video/x-raw(memory:NVMM),format=NV12,width=820,height=616,framerate=80/1 ! '
       'nvvidconv ! video/x-raw,format=BGRx ! '
       'videoconvert ! video/x-raw,format=BGR ! '
       'appsink drop=1 max-buffers=1')


def sign(msg, key):
    body = json.dumps(msg, sort_keys=True, separators=(',', ':')).encode()
    return hmac.new(key.encode(), body, hashlib.sha256).hexdigest()


def packet(msg, key, unsigned=False):
    msg = dict(msg)
    if not unsigned:
        msg['sig'] = sign(msg, key)
    return json.dumps(msg).encode()


class CameraSource:
    def __init__(self, cam):
        import cv2
        self.cap = cv2.VideoCapture(GST.format(cam=cam), cv2.CAP_GSTREAMER)
        if not self.cap.isOpened():
            sys.exit('Could not open camera sensor-id %s. Is another program using it?' % cam)
        self.bad = 0

    def read(self):
        ok, frame = self.cap.read()
        if ok:
            self.bad = 0
            return frame
        self.bad += 1
        if self.bad > 25:
            sys.exit('Camera stopped giving frames.')
        time.sleep(0.2)
        return None


class PipeCameraSource:
    """Camera frames straight from gst-launch, for cars whose OpenCV has no GStreamer.

    gst-launch writes raw BGR frames into a private pipe; a background thread keeps
    only the newest frame, so we never process stale video.
    """
    W, H = 820, 616

    @staticmethod
    def default_cmd(cam, fd):
        caps = ('video/x-raw(memory:NVMM),format=NV12,width=%d,height=%d,framerate=80/1'
                % (PipeCameraSource.W, PipeCameraSource.H))
        return ['gst-launch-1.0', '-q', 'nvarguscamerasrc', 'sensor-id=%d' % cam, '!', caps,
                '!', 'nvvidconv', '!', 'video/x-raw,format=BGRx',
                '!', 'videoconvert', '!', 'video/x-raw,format=BGR',
                '!', 'queue', 'max-size-buffers=1', 'leaky=downstream',
                '!', 'fdsink', 'fd=%d' % fd, 'sync=false']

    def __init__(self, cam, cmd_builder=None):
        import atexit
        import subprocess
        import threading
        self.size = self.W * self.H * 3
        self.lock = threading.Lock()
        self.latest = None
        self.count = 0
        self.seen = 0
        r, w = os.pipe()
        cmd = (cmd_builder or (lambda fd: self.default_cmd(cam, fd)))(w)
        # Raw frames go through our own pipe (fd w), so any text the camera
        # library prints can never get mixed into the video data.
        self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     pass_fds=(w,))
        os.close(w)
        self.r = r
        atexit.register(self.close)
        threading.Thread(target=self._pump, daemon=True).start()
        t0 = time.time()
        while self.count == 0:
            if time.time() - t0 > 10:
                self.close()
                sys.exit('No frames from gst-launch after 10 s (camera sensor-id %s).' % cam)
            time.sleep(0.05)

    def _pump(self):
        import numpy as np
        buf = bytearray()
        while True:
            try:
                chunk = os.read(self.r, 1 << 20)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            while len(buf) >= self.size:
                frame = np.frombuffer(bytes(buf[:self.size]), dtype=np.uint8).reshape(self.H, self.W, 3)
                del buf[:self.size]
                with self.lock:
                    self.latest = frame
                    self.count += 1

    def read(self):
        t0 = time.time()
        while time.time() - t0 < 1.0:
            with self.lock:
                if self.count != self.seen:
                    self.seen = self.count
                    return self.latest
            if self.proc.poll() is not None:
                sys.exit('gst-launch stopped (camera error).')
            time.sleep(0.005)
        return None

    def close(self):
        try:
            self.proc.terminate()
        except Exception:
            pass


def opencv_has_gstreamer():
    try:
        import cv2
        return any('GStreamer' in l and 'YES' in l for l in cv2.getBuildInformation().splitlines())
    except Exception:
        return False


class ImageSource:
    def __init__(self, path):
        import cv2
        self.frame = cv2.imread(path)
        if self.frame is None:
            sys.exit('Could not read image %s' % path)

    def read(self):
        return self.frame


class YoloDetector:
    def __init__(self, model_path, imgsz, conf):
        if not os.path.exists(model_path):
            sys.exit('Model file %s not found here. Run from the folder that holds it.' % model_path)
        from ultralytics import YOLO
        self.model = YOLO(model_path)
        self.imgsz = imgsz
        self.conf = conf

    def detect(self, frame):
        r = self.model(frame, imgsz=self.imgsz, conf=self.conf, verbose=False)[0]
        out = []
        for b in r.boxes:
            x1, y1, x2, y2 = [int(v) for v in b.xyxy[0].tolist()]
            out.append({'cls': self.model.names[int(b.cls[0])],
                        'conf': round(float(b.conf[0]), 3),
                        'box': [x1, y1, x2, y2]})
        return out


class Streamer:
    """Tiny web server on the car: watch what the camera sees, with the detection boxes drawn on it.

    Open  http://<car-ip>:PORT/            to look in a browser
          http://<car-ip>:PORT/stream      live video (MJPEG) for other pages
          http://<car-ip>:PORT/snapshot.jpg  one picture
    """
    COLORS = {'person': (74, 222, 128), 'traffic light': (71, 224, 253), 'truck': (60, 146, 251),
              'car': (252, 165, 147), 'fire': (113, 113, 248), 'fire truck': (180, 114, 244)}

    def __init__(self, port, width=640):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        self.jpg = None
        self.cv = threading.Condition()
        self.width = width
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path.startswith('/snapshot'):
                    with outer.cv:
                        outer.cv.wait_for(lambda: outer.jpg is not None, timeout=3)
                        jpg = outer.jpg
                    if jpg is None:
                        self.send_error(503, 'no frame yet')
                        return
                    self.send_response(200)
                    self.send_header('Content-Type', 'image/jpeg')
                    self.send_header('Content-Length', str(len(jpg)))
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('Access-Control-Allow-Origin', '*')
                    self.end_headers()
                    self.wfile.write(jpg)
                elif self.path.startswith('/stream'):
                    self.send_response(200)
                    self.send_header('Content-Type', 'multipart/x-mixed-replace; boundary=frame')
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('Access-Control-Allow-Origin', '*')
                    self.end_headers()
                    last = None
                    try:
                        while True:
                            with outer.cv:
                                outer.cv.wait_for(lambda: outer.jpg is not None and outer.jpg is not last, timeout=5)
                                jpg = outer.jpg
                            if jpg is None or jpg is last:
                                continue
                            last = jpg
                            self.wfile.write(b'--frame\r\nContent-Type: image/jpeg\r\nContent-Length: '
                                             + str(len(jpg)).encode() + b'\r\n\r\n' + jpg + b'\r\n')
                            self.wfile.flush()
                    except Exception:
                        pass
                else:
                    page = b'<html><body style="margin:0;background:#000"><img src="/stream" style="display:block;width:100vw;height:100vh;object-fit:contain"></body></html>'
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/html')
                    self.send_header('Content-Length', str(len(page)))
                    self.end_headers()
                    self.wfile.write(page)

        self.server = ThreadingHTTPServer(('0.0.0.0', port), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def push(self, frame, dets, ms):
        import cv2
        img = frame
        if self.width and frame.shape[1] > self.width:
            k = self.width / frame.shape[1]
            img = cv2.resize(frame, (self.width, int(frame.shape[0] * k)))
        else:
            k = 1.0
        if img is frame:
            img = frame.copy()
        for d in dets:
            x1, y1, x2, y2 = [int(v * k) for v in d['box']]
            col = self.COLORS.get(d['cls'], (255, 255, 255))
            cv2.rectangle(img, (x1, y1), (x2, y2), col, 2)
            label = '%s %.2f' % (d['cls'], d['conf'])
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
            cv2.rectangle(img, (x1, max(0, y1 - th - 8)), (x1 + tw + 8, y1), col, -1)
            cv2.putText(img, label, (x1 + 4, max(th, y1 - 5)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (20, 20, 20), 1, cv2.LINE_AA)
        cv2.putText(img, 'detected in %d ms' % ms, (8, img.shape[0] - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2, cv2.LINE_AA)
        ok, buf = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, 75])
        if ok:
            with self.cv:
                self.jpg = buf.tobytes()
                self.cv.notify_all()


class FakeDetector:
    """Cycles through a few made-up scenes so the hub can be tested with no hardware."""
    SCENES = [[], [('person', 0.91)], [('person', 0.88), ('dog', 0.62)], [('stop sign', 0.95)]]

    def detect(self, frame):
        scene = self.SCENES[int(time.time() // 6) % len(self.SCENES)]
        return [{'cls': c, 'conf': p, 'box': [100, 100, 300, 400]} for c, p in scene]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--station', required=True, help="station's IP address")
    ap.add_argument('--port', type=int, default=9100)
    ap.add_argument('--name', default=socket.gethostname(), help='name shown on the dashboard')
    ap.add_argument('--key', default=os.environ.get('DEMO_KEY', 'sinha-demo-dec7'),
                    help='shared signing key (or set DEMO_KEY)')
    ap.add_argument('--cam', type=int, default=2, help='CSI camera sensor-id (2 = front)')
    ap.add_argument('--model', default='yolov8n.pt')
    ap.add_argument('--imgsz', type=int, default=320)
    ap.add_argument('--conf', type=float, default=0.45)
    ap.add_argument('--rate', type=float, default=4.0, help='reports per second')
    ap.add_argument('--camera-mode', choices=['auto', 'opencv', 'pipe'], default='auto',
                    help="how to read the camera: 'pipe' = via gst-launch (for OpenCV without GStreamer)")
    ap.add_argument('--snapshot', metavar='FILE.jpg',
                    help='save one camera picture to this file, then exit (for aiming and checking the view)')
    ap.add_argument('--focus', action='store_true',
                    help='live sharpness meter for adjusting the lens focus (Ctrl+C to stop)')
    ap.add_argument('--image', help='use this still image instead of the camera (testing)')
    ap.add_argument('--stream-port', type=int, default=0, metavar='PORT',
                    help='also serve live video with the boxes drawn on it at http://<car-ip>:PORT/ (e.g. 8081)')
    ap.add_argument('--crop', metavar='X,Y,W,H',
                    help="use only this part of the camera frame (fractions 0-1), e.g. 0.16,0.23,0.65,0.57 to look at just the laptop screen")
    ap.add_argument('--hub', metavar='URL',
                    help="also post detections to the hub web app, e.g. http://192.168.4.32:8000 (shows boxes on the kiosk and camera wall)")
    ap.add_argument('--car', default='a', help="which car this is for the hub: a or b (default a)")
    ap.add_argument('--fake', action='store_true', help='made-up detections, no camera or YOLO')
    ap.add_argument('--unsigned', action='store_true', help='send reports WITHOUT a signature (forgery demo)')
    args = ap.parse_args()

    if args.fake:
        source, det = None, FakeDetector()
    else:
        if args.image:
            source = ImageSource(args.image)
        else:
            mode = args.camera_mode
            if mode == 'auto':
                mode = 'opencv' if opencv_has_gstreamer() else 'pipe'
            print('camera mode: %s' % mode)
            source = CameraSource(args.cam) if mode == 'opencv' else PipeCameraSource(args.cam)
        if args.snapshot:
            import cv2
            t0 = time.time()
            frame = None
            while time.time() - t0 < 3.0:       # let the camera's auto-exposure settle
                f = source.read()
                if f is not None:
                    frame = f
            if frame is None:
                sys.exit('No picture received.')
            cv2.imwrite(args.snapshot, frame)
            print('saved %s  size %dx%d  average brightness %.0f of 255'
                  % (args.snapshot, frame.shape[1], frame.shape[0], float(frame.mean())))
            return
        if args.focus:
            import cv2
            best = 0.0
            print('Focus meter. Point the camera at something with fine detail (a page of text),')
            print('turn the lens a little at a time, and watch for the number to go UP. Ctrl+C to stop.')
            while True:
                f = source.read()
                if f is None:
                    continue
                h, w = f.shape[:2]
                roi = f[h // 4:3 * h // 4, w // 4:3 * w // 4]
                score = float(cv2.Laplacian(cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())
                best = max(best, score)
                bar = '#' * int(min(score / max(best, 1e-6), 1.0) * 40)
                print('sharpness %7.1f   best so far %7.1f   %s' % (score, best, bar))
                time.sleep(0.2)
        det = YoloDetector(args.model, args.imgsz, args.conf)

    crop = [float(v) for v in args.crop.split(',')] if args.crop else None
    hub_post = None
    if args.hub:
        import queue, threading, urllib.request
        hub_q = queue.Queue(maxsize=1)

        def _hub_worker():
            url = args.hub.rstrip('/') + '/api/det'
            while True:
                data = hub_q.get()
                try:
                    rq = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'})
                    urllib.request.urlopen(rq, timeout=1.0).read()
                except Exception:
                    pass        # hub down or slow: never hold up the car
        threading.Thread(target=_hub_worker, daemon=True).start()

        def hub_post(dets, ms, w, h):
            body = {'car': args.car, 'latency_ms': ms, 'boxes': [
                {'label': d['cls'], 'conf': d['conf'], 'x': d['box'][0] / w, 'y': d['box'][1] / h,
                 'w': (d['box'][2] - d['box'][0]) / w, 'h': (d['box'][3] - d['box'][1]) / h} for d in dets]}
            try:
                hub_q.get_nowait()
            except queue.Empty:
                pass
            hub_q.put(json.dumps(body).encode())
        print('also sending detections to the hub at %s as car "%s"' % (args.hub, args.car))
    streamer = None
    if args.stream_port and source is not None:
        streamer = Streamer(args.stream_port)
        print('watch the camera at  http://<this car\'s ip>:%d/' % args.stream_port)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    addr = (args.station, args.port)
    seq = int(time.time() * 1000)   # a restart always starts higher, so it is not mistaken for a replay
    period = 1.0 / args.rate
    print('%s reporting to %s:%d  (%s)' % (args.name, args.station, args.port,
          'UNSIGNED' if args.unsigned else 'signed'))
    last_print = 0.0
    while True:
        t0 = time.time()
        frame = None
        if source is not None:
            frame = source.read()
            if frame is None:
                continue
            if crop is not None:
                fh, fw = frame.shape[:2]
                x0, y0 = int(crop[0] * fw), int(crop[1] * fh)
                frame = frame[y0:y0 + int(crop[3] * fh), x0:x0 + int(crop[2] * fw)]
        dets = det.detect(frame)
        ms = int((time.time() - t0) * 1000)
        h, w = (frame.shape[0], frame.shape[1]) if frame is not None else (616, 820)
        if streamer is not None and frame is not None:
            streamer.push(frame, dets, ms)
        if hub_post is not None:
            hub_post(dets, ms, w, h)
        seq += 1
        msg = {'v': 1, 'src': args.name, 'seq': seq, 'ts': round(time.time(), 3),
               'w': w, 'h': h, 'ms': ms, 'dets': dets}
        try:
            sock.sendto(packet(msg, args.key, args.unsigned), addr)
        except OSError as e:
            print('send failed: %s' % e)
        if t0 - last_print > 1.0:
            seen = ', '.join('%s %.2f' % (d['cls'], d['conf']) for d in dets) or 'nothing'
            print('%s  sees: %s  (%d ms)' % (time.strftime('%H:%M:%S'), seen, ms))
            last_print = t0
        time.sleep(max(0.0, period - (time.time() - t0)))


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\nstopped.')
