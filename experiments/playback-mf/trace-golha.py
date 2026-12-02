"""Optional same-user Winsock tracing of our own isolated Golha worker (Frida)."""
import json
from pathlib import Path
import sys
import threading

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root / 'bin/trace-tools'))
import frida

exe = root / 'bin/Release/net8.0-windows/MfRadio.exe'
probe = r'''
const sockets = new Map();
function endpoint(sa) {
  if (sa.isNull() || sa.readU16() !== 2) return null;
  return Array.from(new Uint8Array(sa.add(4).readByteArray(4))).join('.') + ':' +
    (sa.add(2).readU8()*256 + sa.add(3).readU8());
}
function report(kind,s,p,n) {
  const peer = sockets.get(s.toString());
  if (!peer || n <= 0 || p.isNull()) return;
  const bytes = Array.from(new Uint8Array(p.readByteArray(Math.min(n,4096))));
  const text = String.fromCharCode(...bytes);
  const signature = text.split('\r\n').filter(line => /^(DESCRIBE |SETUP |PLAY |RTSP\/|Transport:|RTP-Info:)/i.test(line));
  const prefix = bytes.slice(0, 12).map(x => x.toString(16).padStart(2,'0')).join('');
  if (!signature.length && bytes[0] !== 0x24) return;
  if (bytes[0] === 0x24) {
    const key = s.toString() + ':media';
    if (sockets.has(key)) return;
    sockets.set(key, peer);
  }
  send({pid:Process.id, kind, socket:s.toString(), peer, n, prefix, signature});
}
Process.attachModuleObserver({onAdded(m) {
  if (m.name.toLowerCase() !== 'ws2_32.dll') return;
  for (const name of ['connect','WSAConnect']) Interceptor.attach(m.getExportByName(name), {onEnter(a) {
    const peer=endpoint(a[1]);
    if (!peer) return;
    sockets.set(a[0].toString(), peer);
    send({pid:Process.id,kind:name,socket:a[0].toString(),peer});
  }});
  Interceptor.attach(m.getExportByName('closesocket'), {onEnter(a) { sockets.delete(a[0].toString()); }});
  Interceptor.attach(m.getExportByName('send'), {onEnter(a) { report('send',a[0],a[1],a[2].toInt32()); }});
  Interceptor.attach(m.getExportByName('WSASend'), {onEnter(a) {
    if (!a[1].isNull() && a[2].toUInt32()) report('WSASend',a[0],a[1].add(Process.pointerSize).readPointer(),a[1].readU32());
  }});
  Interceptor.attach(m.getExportByName('recv'), {onEnter(a) { this.s=a[0];this.p=a[1]; },
    onLeave(r) { report('recv',this.s,this.p,r.toInt32()); }});
  Interceptor.attach(m.getExportByName('WSARecv'), {onEnter(a) { this.s=a[0];this.b=a[1];this.n=a[3]; },
    onLeave(r) { if (r.toInt32()===0 && !this.n.isNull() && !this.b.isNull())
      report('WSARecv',this.s,this.b.add(Process.pointerSize).readPointer(),this.n.readU32()); }});
}});
'''

device = frida.get_local_device()
pid = device.spawn([str(exe), 'worker', 'mms://www.radiogolha.net/RadioGolha', '0.1'], stdio='pipe')
heard = threading.Event()
lock = threading.Lock()
evidence = (root / 'golha-rtsp.jsonl').open('w', encoding='utf-8')


def record(message):
    with lock:
        print(json.dumps(message), file=evidence, flush=True)


def output(p, fd, data):
    if p == pid and data:
        record({'pid': p, 'fd': fd, 'output': data.decode(errors='replace').strip()})
        if b'output-clock' in data:
            heard.set()

device.on('output', output)
try:
    session = device.attach(pid)
    script = session.create_script(probe)
    script.on('message', lambda msg, _: print(json.dumps(msg), flush=True))
    script.load()
    device.resume(pid)
    if not heard.wait(30):
        raise SystemExit('Worker had no output clock in 30 s')
    device.input(pid, b'stop\n')
finally:
    try:
        device.kill(pid)
    except frida.ProcessNotFoundError:
        pass
