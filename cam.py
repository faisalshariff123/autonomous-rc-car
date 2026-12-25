import subprocess, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CMD = ["rpicam-vid", "-n", "-t", "0", "--codec", "mjpeg", "--width", "640", "--height", "480",
       "--framerate", "15", "--flicker-period", "10000us", "--flush", "-v", "0", "-o", "-"]
PAGE = b"<body style='margin:0;background:#000'><img src='/video' style='height:100vh;display:block;margin:auto'>"
frame, new = None, threading.Condition()

class Web(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(200)
        if self.path != "/video":
            self.send_header("Content-Type", "text/html"); self.end_headers()
            self.wfile.write(PAGE); return
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=f"); self.end_headers()
        try:
            while True:
                with new:
                    new.wait(); f = frame
                self.wfile.write(b"--f\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(f) + f + b"\r\n")
        except OSError: pass

server = ThreadingHTTPServer(("0.0.0.0", 8000), Web)
server.daemon_threads = True
threading.Thread(target=server.serve_forever, daemon=True).start()
print("open http://10.42.0.1:8000   (Ctrl+C to stop)", flush=True)
cam, buf = subprocess.Popen(CMD, stdout=subprocess.PIPE), b""
try:
    while chunk := cam.stdout.read1(65536):
        buf += chunk
        while (end := buf.find(b"\xff\xd9")) >= 0:
            start = buf.find(b"\xff\xd8")
            if 0 <= start < end:
                with new:
                    frame = buf[start:end + 2]; new.notify_all()
            buf = buf[end + 2:]
    print("camera stopped, exit code", cam.wait())
except KeyboardInterrupt: pass
finally: cam.terminate()
